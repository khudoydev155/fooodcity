"""
Phase B1 backend compatibility, security, and Mini App regression tests.

Runs offline using aiohttp.test_utils + an in-memory PostgreSQL query fake
and unittest.mock (no live database, storage, or Telegram network calls).
"""

import hashlib
import hmac
import json
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, unquote, urlencode, urlparse

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase
from psycopg.types.json import Jsonb

from bot.api import admin_api, payments_api, promo_api, router, web_api  # noqa: F401
from bot.api.router import _notify_customer_order_status, format_admin_order_notification, routes, setup_cors
from bot.api.payments_api import _notify_payment_success
from bot.api.security import (
    generate_web_customer_token,
    is_web_jwt_secret_valid,
    security_middleware,
    verify_web_customer_token,
)
from bot.config import config
from bot.database import db
from bot.handlers.courier import build_courier_message_text
from bot.handlers.customer import cmd_start, handle_contact
from bot.services import otp_service
from bot.services.payment_service import PaymentService
from bot.utils import rate_limiter


def build_tg_init_data(user_id: int, bot_token: str, first_name: str = "Ali") -> str:
    user_json = json.dumps({"id": user_id, "first_name": first_name, "language_code": "uz"}, separators=(",", ":"))
    pairs = {
        "auth_date": str(int(time.time())),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": user_json,
    }
    data_check_str = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc_hash = hmac.new(secret_key, data_check_str.encode(), hashlib.sha256).hexdigest()
    pairs["hash"] = calc_hash
    return urlencode(pairs)


class _FakeQuery:
    def __init__(self, store: "FakePostgres", table_name: str):
        self.store = store
        self.table_name = table_name
        self._op = "select"
        self._payload = None
        self._filters: list[tuple[str, str, object]] = []
        self._limit: int | None = None
        self._single = False
        self._count_mode: str | None = None
        self._order_col: str | None = None
        self._order_desc = False
        self._range: tuple[int, int] | None = None

    def select(self, _cols="*", count=None):
        self._op = "select"
        self._count_mode = count
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def upsert(self, payload, on_conflict=None):
        self._op = "upsert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def delete(self):
        self._op = "delete"
        return self

    def eq(self, col, val):
        self._filters.append(("eq", col, val))
        return self

    def neq(self, col, val):
        self._filters.append(("neq", col, val))
        return self

    def gt(self, col, val):
        self._filters.append(("gt", col, val))
        return self

    def gte(self, col, val):
        self._filters.append(("gte", col, val))
        return self

    def lte(self, col, val):
        self._filters.append(("lte", col, val))
        return self

    def lt(self, col, val):
        self._filters.append(("lt", col, val))
        return self

    def in_(self, col, vals):
        self._filters.append(("in", col, set(vals)))
        return self

    def like(self, col, pattern):
        self._filters.append(("like", col, pattern))
        return self

    def ilike(self, col, pattern):
        self._filters.append(("ilike", col, pattern))
        return self

    def or_(self, _expr):
        return self

    @property
    def not_(self):
        return self

    def order(self, col, desc=False):
        self._order_col = col
        self._order_desc = desc
        return self

    def limit(self, n):
        self._limit = n
        return self

    def range(self, start, end):
        self._range = (start, end)
        return self

    def single(self):
        self._single = True
        return self

    def _matches(self, row: dict) -> bool:
        for op, col, val in self._filters:
            cur = row.get(col)
            if op == "eq" and cur != val:
                return False
            if op == "neq" and cur == val:
                return False
            if op == "gt" and not (cur is not None and str(cur) > str(val) if not isinstance(cur, (int, float)) else cur > val):
                return False
            if op == "gte" and not (cur is not None and str(cur) >= str(val) if not isinstance(cur, (int, float)) else cur >= val):
                return False
            if op == "lt" and not (cur is not None and str(cur) < str(val) if not isinstance(cur, (int, float)) else cur < val):
                return False
            if op == "lte" and not (cur is not None and str(cur) <= str(val) if not isinstance(cur, (int, float)) else cur <= val):
                return False
            if op == "in" and cur not in val:
                return False
        return True

    def execute(self):
        rows = self.store.tables.setdefault(self.table_name, [])
        if self._op == "insert":
            item = dict(self._payload)
            if self.table_name == "web_auth_nonces" and "created_at" not in item:
                item["created_at"] = "2099-01-01T00:00:00+00:00"
            rows.append(item)
            return SimpleNamespace(data=[dict(item)], count=1)

        if self._op == "upsert":
            item = dict(self._payload)
            pk = "id" if "id" in item else "nonce"
            existing = next((r for r in rows if r.get(pk) == item.get(pk)), None)
            if existing:
                existing.update(item)
                return SimpleNamespace(data=[dict(existing)], count=1)
            item.setdefault("loyalty_points", 0)
            item.setdefault("total_orders", 0)
            item.setdefault("total_spent", 0)
            item.setdefault("is_blocked", False)
            item.setdefault("cash_payment_restricted", False)
            item.setdefault("cash_cancelled_count", 0)
            item.setdefault("cash_blocked_until", None)
            item.setdefault("cash_restricted_reason", None)
            rows.append(item)
            return SimpleNamespace(data=[dict(item)], count=1)

        matched = [r for r in rows if self._matches(r)]

        if self._op == "update":
            updated = []
            for r in matched:
                r.update(dict(self._payload))
                updated.append(dict(r))
            return SimpleNamespace(data=updated, count=len(updated))

        if self._op == "delete":
            kept = [r for r in rows if r not in matched]
            self.store.tables[self.table_name] = kept
            return SimpleNamespace(data=[dict(r) for r in matched], count=len(matched))

        result = [dict(r) for r in matched]
        if self._order_col:
            result.sort(key=lambda r: str(r.get(self._order_col) or ""), reverse=self._order_desc)
        total_count = len(result)
        if self._range is not None:
            result = result[self._range[0] : self._range[1] + 1]
        if self._limit is not None:
            result = result[: self._limit]
        if self._single:
            return SimpleNamespace(data=result[0] if result else None, count=total_count)
        return SimpleNamespace(data=result, count=total_count)


class FakePostgres:
    def __init__(self):
        self.rpc_calls: list[tuple[str, dict]] = []
        self.tables: dict[str, list[dict]] = {
            "categories": [
                {"id": "cat-1", "name_uz": "Burgerlar", "name_ru": "Бургеры", "name_en": "Burgers", "emoji": "🍔", "sort_order": 1, "is_active": True, "is_deleted": False}
            ],
            "menu_items": [
                {
                    "id": "item-1",
                    "category_id": "cat-1",
                    "name_uz": "Klassik Burger",
                    "name_ru": "Классический Бургер",
                    "name_en": "Classic Burger",
                    "price": 25000,
                    "emoji": "🍔",
                    "is_available": True,
                    "is_deleted": False,
                    "sort_order": 1,
                    "categories": {"id": "cat-1", "name_uz": "Burgerlar", "is_active": True, "is_deleted": False},
                }
            ],
            "users": [
                {
                    "id": 777001,
                    "username": "ali_tg",
                    "full_name": "Ali Valiyev",
                    "phone": "+998901234567",
                    "phone_verified_at": "2026-01-01T00:00:00+00:00",
                    "loyalty_points": 1000,
                    "total_orders": 2,
                    "total_spent": 120000,
                    "is_blocked": False,
                    "bot_blocked": False,
                    "cash_payment_restricted": False,
                    "cash_cancelled_count": 0,
                    "cash_blocked_until": None,
                    "cash_restricted_reason": None,
                },
                {
                    "id": 777002,
                    "username": "bob_tg",
                    "full_name": "Bobur Karimov",
                    "phone": "+998909998877",
                    "phone_verified_at": "2026-01-01T00:00:00+00:00",
                    "loyalty_points": 0,
                    "total_orders": 0,
                    "total_spent": 0,
                    "is_blocked": False,
                    "bot_blocked": False,
                    "cash_payment_restricted": False,
                    "cash_cancelled_count": 0,
                    "cash_blocked_until": None,
                    "cash_restricted_reason": None,
                },
                {
                    "id": -55,
                    "username": None,
                    "full_name": "Future Stage 2 Web User",
                    "phone": "+998911112233",
                    "is_blocked": False,
                    "bot_blocked": False,
                    "cash_payment_restricted": False,
                    "cash_cancelled_count": 0,
                    "cash_blocked_until": None,
                    "cash_restricted_reason": None,
                },
            ],
            "orders": [],
            "coupons": [
                {
                    "id": "coup-1",
                    "code": "FOOD10",
                    "discount_type": "percent",
                    "discount_value": 10,
                    "min_order_amount": 20000,
                    "max_uses": 100,
                    "used_count": 0,
                    "is_active": True,
                }
            ],
            "coupon_usage": [],
            "loyalty_transactions": [],
            "promotional_content": [],
            "payment_transactions": [],
            "admin_audit_logs": [],
            "couriers": [],
            "web_auth_nonces": [],
            "broadcast_jobs": [],
            "aiogram_fsm_states": [],
            "menu_item_images": [],
            "system_settings": [
                {
                    "id": "foodcity_bot",
                    "is_active": True,
                    "bot_disabled_message": "",
                    "click_service_id": "srv_1",
                    "click_merchant_id": "mrc_1",
                    "click_secret_key": "super_secret_click_key",
                    "payme_merchant_id": "payme_mrc_1",
                    "payme_secret_key": "super_secret_payme_key",
                    "payme_test_mode": True,
                }
            ],
            "admins": [],
        }

    def table(self, name: str):
        return _FakeQuery(self, name)

    def rpc(self, fn_name: str, params: dict):
        self.rpc_calls.append((fn_name, dict(params)))
        if fn_name == "generate_daily_order_id":
            seq = len(self.tables["orders"]) + 1
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=f"{params['p_day_key']}-{seq:03d}"))

        if fn_name == "create_order_atomic":
            user = next((u for u in self.tables["users"] if u["id"] == params["p_user_id"]), None)
            if not user:
                user = {
                    "id": params["p_user_id"],
                    "loyalty_points": 0,
                    "total_orders": 0,
                    "total_spent": 0,
                    "is_blocked": False,
                    "bot_blocked": False,
                    "cash_payment_restricted": False,
                    "cash_cancelled_count": 0,
                    "cash_blocked_until": None,
                    "cash_restricted_reason": None,
                }
                self.tables["users"].append(user)

            pay_method = params.get("p_payment_method", "cash")
            if pay_method == "cash" and user.get("cash_payment_restricted"):
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                    "success": False,
                    "error": "Naqd to'lov vaqtincha cheklangan",
                    "code": "CASH_PAYMENT_RESTRICTED",
                }))

            point_value = max(1, int(params.get("p_point_value") or 10))
            pts_used_uzs = int(params.get("p_points_used") or 0)
            pts_deducted = pts_used_uzs // point_value
            if pts_deducted > 0:
                if (user.get("loyalty_points") or 0) < pts_deducted:
                    return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "Insufficient loyalty points"}))
                user["loyalty_points"] -= pts_deducted

            coupon_code = (params.get("p_coupon_code") or "").strip().upper()
            if coupon_code:
                coupon = next((c for c in self.tables["coupons"] if c["code"].upper() == coupon_code and c.get("is_active")), None)
                if not coupon:
                    if pts_deducted > 0:
                        user["loyalty_points"] += pts_deducted
                    return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "Kupon topilmadi"}))
                if (coupon.get("used_count") or 0) >= (coupon.get("max_uses") or 0):
                    if pts_deducted > 0:
                        user["loyalty_points"] += pts_deducted
                    return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "Kupon limiti tugagan"}))
                used_already = any(
                    cu["coupon_id"] == coupon["id"] and cu["user_id"] == params["p_user_id"]
                    for cu in self.tables["coupon_usage"]
                )
                if used_already:
                    if pts_deducted > 0:
                        user["loyalty_points"] += pts_deducted
                    return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "Siz ushbu kupondan allaqachon foydalangansiz"}))
                coupon["used_count"] = (coupon.get("used_count") or 0) + 1
                self.tables["coupon_usage"].append({"coupon_id": coupon["id"], "user_id": params["p_user_id"], "order_id": params["p_order_id"]})

            seq = len(self.tables["orders"]) + 1
            oid = params["p_order_id"]
            if oid.startswith("AUTO:"):
                oid = f"{oid[5:]}-{seq:03d}"
            token = f"11111111-1111-4111-8111-{seq:012d}"
            order_row = {
                "id": oid,
                "user_id": params["p_user_id"],
                "items": params["p_items"],
                "subtotal": params["p_subtotal"],
                "delivery_fee": params["p_delivery_fee"],
                "discount": params["p_discount"],
                "total": params["p_total"],
                "status": "new",
                "delivery_address": params["p_delivery_address"],
                "location": params["p_location"],
                "note": params["p_note"],
                "coupon_code": coupon_code or None,
                "loyalty_points_used": pts_deducted,
                "loyalty_points_earned": params["p_points_earned"],
                "loyalty_points_awarded": 0,
                "stats_awarded": False,
                "loyalty_points_refunded": False,
                "payment_method": pay_method,
                "payment_status": "pending",
                "order_source": params.get("p_order_source", "telegram"),
                "customer_name": params.get("p_customer_name"),
                "customer_phone": params.get("p_customer_phone"),
                "tracking_token": token,
                "courier_id": None,
                "created_at": "2026-12-01T12:00:00+00:00",
                "updated_at": "2026-12-01T12:00:00+00:00",
            }
            self.tables["orders"].append(order_row)
            return SimpleNamespace(
                execute=lambda: SimpleNamespace(
                    data={"success": True, "order_id": oid, "tracking_token": token}
                )
            )

        if fn_name in ("_cancel_order_locked", "cancel_customer_order", "cancel_order_admin"):
            is_customer = fn_name == "cancel_customer_order"
            order = next((o for o in self.tables["orders"] if o["id"] == params["p_order_id"]), None)
            if not order or (is_customer and order["user_id"] != params["p_user_id"]):
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "not_found"}))
            if order["status"] == "cancelled":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True, "order_id": order["id"], "status": "cancelled", "already_cancelled": True}))
            if order["status"] == "delivered":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "already_delivered"}))
            if is_customer:
                if order.get("payment_status") == "paid" and order.get("payment_method") != "cash":
                    return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "paid_online_not_self_cancellable"}))
                if order["status"] != "new":
                    return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "not_cancellable"}))

            order["status"] = "cancelled"
            user = next((u for u in self.tables["users"] if u["id"] == order["user_id"]), None)
            if user and not order.get("loyalty_points_refunded"):
                pts_used = int(order.get("loyalty_points_used") or 0)
                if pts_used > 0:
                    user["loyalty_points"] = (user.get("loyalty_points") or 0) + pts_used
                pts_awarded = int(order.get("loyalty_points_awarded") or 0)
                if pts_awarded > 0:
                    user["loyalty_points"] = max(0, (user.get("loyalty_points") or 0) - pts_awarded)
                    order["loyalty_points_awarded"] = 0
                if order.get("stats_awarded"):
                    user["total_orders"] = max(0, (user.get("total_orders") or 0) - 1)
                    user["total_spent"] = max(0, (user.get("total_spent") or 0) - int(order.get("total") or 0))
                    order["stats_awarded"] = False
                order["loyalty_points_refunded"] = True

            if order.get("coupon_code"):
                coupon = next((c for c in self.tables["coupons"] if c["code"].upper() == order["coupon_code"].upper()), None)
                if coupon:
                    prev_len = len(self.tables["coupon_usage"])
                    self.tables["coupon_usage"] = [
                        cu for cu in self.tables["coupon_usage"]
                        if not (cu["coupon_id"] == coupon["id"] and cu["user_id"] == order["user_id"])
                    ]
                    if len(self.tables["coupon_usage"]) < prev_len and (coupon.get("used_count") or 0) > 0:
                        coupon["used_count"] -= 1

            cash_restricted = False
            cash_count = int(user.get("cash_cancelled_count") or 0) if user else 0
            apply_penalty = params.get("p_apply_cash_penalty", True) if not is_customer else True
            threshold = int(params.get("p_cash_cancel_threshold", 1) or 0)
            if apply_penalty and order.get("payment_method") == "cash" and user:
                cash_count += 1
                user["cash_cancelled_count"] = cash_count
                if threshold > 0 and cash_count >= threshold:
                    user["cash_payment_restricted"] = True
                    user["cash_restricted_reason"] = "Naqd to'lovli buyurtma bekor qilingani uchun cheklangan"
                    cash_restricted = True

            return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                "success": True,
                "order_id": order["id"],
                "status": "cancelled",
                "cash_restricted": cash_restricted,
                "cash_cancelled_count": cash_count,
            }))

        if fn_name == "settle_paid_order_benefits":
            order = next((o for o in self.tables["orders"] if o["id"] == params["p_order_id"]), None)
            if not order:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "not_found"}))
            user = next((u for u in self.tables["users"] if u["id"] == order["user_id"]), None)
            if order.get("payment_status") == "paid" and user:
                if int(order.get("loyalty_points_awarded") or 0) == 0 and int(order.get("loyalty_points_earned") or 0) > 0:
                    earned = int(order["loyalty_points_earned"])
                    user["loyalty_points"] = (user.get("loyalty_points") or 0) + earned
                    order["loyalty_points_awarded"] = earned
                if not order.get("stats_awarded"):
                    user["total_orders"] = (user.get("total_orders") or 0) + 1
                    user["total_spent"] = (user.get("total_spent") or 0) + int(order.get("total") or 0)
                    order["stats_awarded"] = True
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True}))

        if fn_name == "transition_order_status_atomic":
            rank = {"new": 1, "confirmed": 2, "cooking": 3, "delivering": 4, "delivered": 5, "cancelled": 6}
            order = next((o for o in self.tables["orders"] if o["id"] == params["p_order_id"]), None)
            if not order:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "not_found"}))
            new_st = params["p_new_status"]
            if new_st not in rank:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "invalid_status"}))
            if params.get("p_actor_role") == "courier" and order.get("courier_id") != params.get("p_actor_id"):
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "not_assigned_courier"}))
            cur_st = order["status"]
            if cur_st == new_st:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True, "id": order["id"], "status": cur_st, "no_op": True}))
            if cur_st in ("delivered", "cancelled"):
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "terminal_status"}))
            if new_st == "cancelled":
                return self.rpc("_cancel_order_locked", {"p_order_id": order["id"], "p_apply_cash_penalty": False})
            if rank[new_st] < rank[cur_st]:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "backward_transition_not_allowed"}))
            order["status"] = new_st
            if new_st == "delivered" and order.get("payment_method") == "cash" and order.get("payment_status") == "pending":
                order["payment_status"] = "paid"
            if order.get("payment_status") == "paid":
                self.rpc("settle_paid_order_benefits", {"p_order_id": order["id"]})
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True, "id": order["id"], "status": new_st}))

        if fn_name == "set_cash_payment_status_atomic":
            order = next((o for o in self.tables["orders"] if o["id"] == params["p_order_id"]), None)
            if not order:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "not_found"}))
            if order.get("status") == "cancelled":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "order_cancelled"}))
            if str(order.get("payment_method") or "cash") != "cash":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "online_payment_managed_by_gateway"}))
            if order.get("payment_status") == "paid" and params["p_payment_status"] == "rejected":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "already_paid"}))
            order["payment_status"] = params["p_payment_status"]
            if params["p_payment_status"] == "paid":
                self.rpc("settle_paid_order_benefits", {"p_order_id": order["id"]})
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True, "order_id": order["id"], "payment_status": order["payment_status"]}))

        if fn_name == "prepare_click_transaction_atomic":
            order = next((o for o in self.tables["orders"] if o["id"] == params["p_order_id"]), None)
            if not order:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ORDER_NOT_FOUND"}))
            if order["status"] == "cancelled":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ORDER_CANCELLED"}))
            if order.get("payment_status") == "paid":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ALREADY_PAID"}))
            if str(order.get("payment_method")) != "click":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "PROVIDER_MISMATCH"}))
            if int(order["total"]) != int(params["p_amount"]):
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "INVALID_AMOUNT"}))
            other_active = next(
                (tx for tx in self.tables["payment_transactions"] if tx["order_id"] == order["id"] and tx["provider"] != "click" and tx["status"] in ("created", "prepared", "paid")),
                None,
            )
            if other_active:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "OTHER_PROVIDER_ACTIVE"}))
            existing = next(
                (tx for tx in self.tables["payment_transactions"] if tx["provider"] == "click" and tx["transaction_id"] == params["p_click_trans_id"]),
                None,
            )
            if existing:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True, "idempotent": True, "merchant_prepare_id": str(existing["id"])}))
            tx_id = len(self.tables["payment_transactions"]) + 100
            self.tables["payment_transactions"].append({
                "id": tx_id,
                "order_id": order["id"],
                "provider": "click",
                "transaction_id": params["p_click_trans_id"],
                "amount": int(params["p_amount"]),
                "status": "prepared",
                "create_time_ms": int(time.time() * 1000),
                "perform_time_ms": 0,
                "cancel_time_ms": 0,
                "cancel_reason": None,
                "raw_payload": params.get("p_raw_payload", {}),
            })
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True, "idempotent": False, "merchant_prepare_id": str(tx_id)}))

        if fn_name == "cancel_click_transaction_atomic":
            tx = next(
                (t for t in self.tables["payment_transactions"] if t["provider"] == "click" and t["transaction_id"] == params["p_click_trans_id"]),
                None,
            )
            if not tx:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "TX_NOT_FOUND"}))
            if tx["status"] == "paid":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ALREADY_PAID"}))
            tx["status"] = "cancelled"
            tx["cancel_reason"] = params.get("p_cancel_reason")
            tx["cancel_time_ms"] = int(time.time() * 1000)
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True, "order_id": tx["order_id"], "merchant_prepare_id": str(tx["id"])}))

        if fn_name == "create_payme_transaction_atomic":
            existing = next(
                (t for t in self.tables["payment_transactions"] if t["provider"] == "payme" and t["transaction_id"] == params["p_trans_id"]),
                None,
            )
            if existing:
                if existing["order_id"] != params["p_order_id"]:
                    return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ORDER_NOT_FOUND"}))
                if existing["status"] == "created":
                    return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                        "success": True, "idempotent": True, "transaction": str(existing["id"]),
                        "create_time": existing["create_time_ms"], "state": 1,
                    }))
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "CANNOT_PERFORM"}))
            order = next((o for o in self.tables["orders"] if o["id"] == params["p_order_id"]), None)
            if not order:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ORDER_NOT_FOUND"}))
            if order["status"] == "cancelled":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ORDER_CANCELLED"}))
            if order.get("payment_status") == "paid":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "CANNOT_PERFORM"}))
            if str(order.get("payment_method")) != "payme":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "PROVIDER_MISMATCH"}))
            if int(order["total"]) * 100 != int(params["p_amount_tiyin"]):
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "INVALID_AMOUNT"}))
            other_active = next(
                (t for t in self.tables["payment_transactions"] if t["order_id"] == order["id"] and t["status"] in ("created", "prepared", "paid")),
                None,
            )
            if other_active:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "TX_PENDING"}))
            tx_id = len(self.tables["payment_transactions"]) + 100
            c_ms = int(params.get("p_time_ms") or int(time.time() * 1000))
            self.tables["payment_transactions"].append({
                "id": tx_id,
                "order_id": order["id"],
                "provider": "payme",
                "transaction_id": params["p_trans_id"],
                "amount": int(order["total"]),
                "status": "created",
                "create_time_ms": c_ms,
                "perform_time_ms": 0,
                "cancel_time_ms": 0,
                "cancel_reason": None,
                "raw_payload": params.get("p_raw_payload", {}),
            })
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                "success": True, "idempotent": False, "transaction": str(tx_id), "create_time": c_ms, "state": 1,
            }))

        if fn_name == "complete_payment_atomic":
            tx = next(
                (t for t in self.tables["payment_transactions"] if t["provider"] == params["p_provider"] and t["transaction_id"] == params["p_transaction_id"]),
                None,
            )
            if not tx:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "TX_NOT_FOUND"}))
            if params.get("p_expected_order_id") and tx["order_id"] != params["p_expected_order_id"]:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ORDER_NOT_FOUND"}))
            order = next((o for o in self.tables["orders"] if o["id"] == tx["order_id"]), None)
            if not order:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ORDER_NOT_FOUND"}))
            if tx["status"] == "paid":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                    "success": True, "already_paid": True, "order_id": order["id"],
                    "transaction": str(tx["id"]), "merchant_prepare_id": str(tx["id"]), "perform_time": tx["perform_time_ms"],
                }))
            if tx["status"] == "cancelled":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "TX_CANCELLED"}))
            if order["status"] == "cancelled":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ORDER_CANCELLED"}))
            if params.get("p_merchant_prepare_id") and str(tx["id"]) != str(params["p_merchant_prepare_id"]):
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "PREPARE_MISMATCH"}))
            if params.get("p_expected_amount") is not None and int(order["total"]) != int(params["p_expected_amount"]):
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "INCORRECT_AMOUNT"}))
            if order.get("payment_status") == "paid":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "ALREADY_PAID"}))
            p_ms = int(params.get("p_now_ms") or int(time.time() * 1000))
            tx["status"] = "paid"
            tx["perform_time_ms"] = p_ms
            order["payment_status"] = "paid"
            order["payment_method"] = params["p_provider"]
            self.rpc("settle_paid_order_benefits", {"p_order_id": order["id"]})
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                "success": True, "already_paid": False, "order_id": order["id"],
                "transaction": str(tx["id"]), "merchant_prepare_id": str(tx["id"]), "perform_time": p_ms,
                "user_id": order["user_id"], "total": order["total"],
            }))

        if fn_name == "cancel_payme_transaction_atomic":
            tx = next(
                (t for t in self.tables["payment_transactions"] if t["provider"] == "payme" and t["transaction_id"] == params["p_trans_id"]),
                None,
            )
            if not tx:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "TX_NOT_FOUND"}))
            order = next((o for o in self.tables["orders"] if o["id"] == tx["order_id"]), None)
            if tx["status"] == "cancelled":
                state = -2 if (tx.get("perform_time_ms") or 0) > 0 else -1
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                    "success": True, "already_cancelled": True, "transaction": str(tx["id"]),
                    "cancel_time": tx["cancel_time_ms"], "state": state, "order_id": tx["order_id"], "was_paid": False,
                }))
            was_paid = tx["status"] == "paid"
            if was_paid and order and order["status"] == "delivered":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "code": "COULD_NOT_CANCEL"}))
            cn_ms = int(params.get("p_now_ms") or int(time.time() * 1000))
            tx["status"] = "cancelled"
            tx["cancel_reason"] = params.get("p_reason")
            tx["cancel_time_ms"] = cn_ms
            if was_paid and order:
                order["payment_status"] = "cancelled"
                if order["status"] != "cancelled":
                    self.rpc("_cancel_order_locked", {"p_order_id": order["id"], "p_apply_cash_penalty": False})
            state = -2 if was_paid else -1
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                "success": True, "already_cancelled": False, "was_paid": was_paid, "transaction": str(tx["id"]),
                "cancel_time": cn_ms, "state": state, "order_id": tx["order_id"],
            }))

        if fn_name == "set_user_cash_restriction_atomic":
            user = next((u for u in self.tables["users"] if u["id"] == params["p_user_id"]), None)
            if not user:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "user_not_found"}))
            restricted = bool(params["p_restricted"])
            user["cash_payment_restricted"] = restricted
            user["cash_restricted_reason"] = params.get("p_reason") if restricted else None
            if not restricted:
                user["cash_cancelled_count"] = 0
                user["cash_blocked_until"] = None
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True, "user_id": user["id"], "cash_payment_restricted": restricted}))

        return SimpleNamespace(execute=lambda: SimpleNamespace(data=None))

    def query(self, statement, params=()):
        text = " ".join(str(statement).lower().split())
        values = [value.obj if isinstance(value, Jsonb) else value for value in params]

        if "select create_order_atomic(" in text:
            keys = (
                "p_order_id", "p_user_id", "p_items", "p_subtotal", "p_delivery_fee",
                "p_discount", "p_total", "p_delivery_address", "p_location", "p_note",
                "p_coupon_code", "p_points_used", "p_points_earned", "p_language",
                "p_payment_method", "p_order_source", "p_customer_name", "p_customer_phone",
                "p_point_value", "p_cash_cancel_threshold",
            )
            result = self.rpc("create_order_atomic", dict(zip(keys, values))).execute().data
            return [{"result": result}]
        if "select generate_daily_order_id(" in text:
            result = self.rpc("generate_daily_order_id", {"p_day_key": values[0]}).execute().data
            return [{"order_id": result}]
        if "select cancel_customer_order(" in text:
            keys = ("p_order_id", "p_user_id", "p_cash_cancel_threshold", "p_cash_block_hours")
            result = self.rpc("cancel_customer_order", dict(zip(keys, values))).execute().data
            return [{"result": result}]
        if "select cancel_order_admin(" in text:
            keys = ("p_order_id", "p_apply_cash_penalty", "p_cash_cancel_threshold", "p_cash_block_hours")
            result = self.rpc("cancel_order_admin", dict(zip(keys, values))).execute().data
            return [{"result": result}]
        if "select transition_order_status_atomic(" in text:
            if "'admin'" in text:
                rpc_params = {"p_order_id": values[0], "p_new_status": values[1], "p_actor_role": "admin", "p_actor_id": 0}
            else:
                rpc_params = {"p_order_id": values[0], "p_new_status": values[1], "p_actor_role": "courier", "p_actor_id": values[2]}
            return [{"result": self.rpc("transition_order_status_atomic", rpc_params).execute().data}]
        if "select set_cash_payment_status_atomic(" in text:
            keys = ("p_order_id", "p_admin_id", "p_payment_status")
            return [{"result": self.rpc("set_cash_payment_status_atomic", dict(zip(keys, values))).execute().data}]
        if "select prepare_click_transaction_atomic(" in text:
            keys = ("p_order_id", "p_click_trans_id", "p_amount", "p_merchant_prepare_id", "p_raw_payload")
            return [{"result": self.rpc("prepare_click_transaction_atomic", dict(zip(keys, values))).execute().data}]
        if "select cancel_click_transaction_atomic(" in text:
            keys = ("p_click_trans_id", "p_cancel_reason", "p_raw_payload")
            return [{"result": self.rpc("cancel_click_transaction_atomic", dict(zip(keys, values))).execute().data}]
        if "select create_payme_transaction_atomic(" in text:
            keys = ("p_order_id", "p_trans_id", "p_amount_tiyin", "p_time_ms", "p_raw_payload")
            return [{"result": self.rpc("create_payme_transaction_atomic", dict(zip(keys, values))).execute().data}]
        if "select complete_payment_atomic(" in text:
            keys = ("p_provider", "p_transaction_id", "p_expected_order_id", "p_merchant_prepare_id", "p_expected_amount", "p_now_ms", "p_raw_payload")
            return [{"result": self.rpc("complete_payment_atomic", dict(zip(keys, values))).execute().data}]
        if "select cancel_payme_transaction_atomic(" in text:
            keys = ("p_trans_id", "p_reason", "p_now_ms")
            return [{"result": self.rpc("cancel_payme_transaction_atomic", dict(zip(keys, values))).execute().data}]
        if "select set_user_cash_restriction_atomic(" in text:
            keys = ("p_user_id", "p_restricted", "p_admin_id", "p_admin_role", "p_reason", "p_block_hours")
            return [{"result": self.rpc("set_user_cash_restriction_atomic", dict(zip(keys, values))).execute().data}]
        if text.startswith("insert into admin_audit_logs"):
            return self.table("admin_audit_logs").insert({"actor_id": values[0]}).execute().data
        if text.startswith("insert into payment_transactions"):
            return self.table("payment_transactions").insert({"id": len(self.tables["payment_transactions"]) + 100}).execute().data
        if text.startswith("insert into users"):
            result = self.table("users").upsert(
                {"id": values[0], "username": values[1], "full_name": values[2], "last_active": values[3]},
                on_conflict="id",
            ).execute()
            return result.data
        if text.startswith("update web_auth_nonces"):
            if "set telegram_user_id = %s" in text:
                data = {"telegram_user_id": values[0], "status": "bot_started"}
                query = self.table("web_auth_nonces").update(data).eq("nonce", values[1]).in_("status", values[2]).gt("expires_at", values[3])
            elif "verified_phone = %s" in text:
                data = {"status": "verified", "verified_phone": values[0], "verified_at": values[1]}
                query = self.table("web_auth_nonces").update(data).eq("nonce", values[2]).eq("telegram_user_id", values[3]).eq("status", "bot_started").gt("expires_at", values[4])
            else:
                data = {"status": "claimed", "claimed_at": values[0]}
                query = self.table("web_auth_nonces").update(data).eq("nonce", values[1]).eq("status", "verified").gt("expires_at", values[2])
            return query.execute().data
        if text.startswith("update users set phone = %s"):
            if "phone_verified_at is null" in text:
                updated = []
                for u in self.tables["users"]:
                    if u.get("id") == values[1] and (not u.get("phone") or u.get("phone_verified_at") is None):
                        u["phone"] = values[0]
                        updated.append({"id": u["id"]})
                return updated
            return self.table("users").update({
                "phone": values[0],
                "phone_verified_at": values[1],
            }).eq("id", values[2]).execute().data
        if text.startswith("update orders set rating = %s"):
            new_rating, updated_at, candidates, uid = values[0], values[1], list(values[2]), values[3]
            for row in self.tables["orders"]:
                if (
                    row.get("id") in candidates
                    and row.get("user_id") == uid
                    and row.get("status") == "delivered"
                    and row.get("rating") is None
                ):
                    row["rating"] = new_rating
                    row["updated_at"] = updated_at
                    return [{"id": row["id"]}]
            return []
        if "select id, status, rating from orders where id = any(%s) and user_id = %s" in text:
            candidates, uid = list(values[0]), values[1]
            for row in self.tables["orders"]:
                if row.get("id") in candidates and row.get("user_id") == uid:
                    return [{"id": row["id"], "status": row.get("status"), "rating": row.get("rating")}]
            return []
        if "count(*)::integer as count from orders where user_id = %s" in text and "payment_method" in text:
            uid = values[0]
            cnt = sum(
                1 for o in self.tables["orders"]
                if o.get("user_id") == uid
                and str(o.get("payment_method") or "cash").lower() == "cash"
                and o.get("status") in ("new", "confirmed", "cooking", "delivering")
            )
            return [{"count": cnt}]
        if "count(*)::integer as total_orders" in text:
            s_from, s_to = values[0], values[1]
            prior_excl = "created_at < %s" in text
            rows = [
                o for o in self.tables["orders"]
                if (o.get("created_at") or "") >= s_from
                and ((o.get("created_at") or "") < s_to if prior_excl else (o.get("created_at") or "") <= s_to)
            ]
            paid = [o for o in rows if o.get("status") != "cancelled" and o.get("payment_status") == "paid"]
            pend = [o for o in rows if o.get("status") != "cancelled" and o.get("payment_status") != "paid"]
            return [{
                "total_orders": len(rows),
                "active_orders": sum(1 for o in rows if o.get("status") in ("new", "confirmed", "cooking", "delivering")),
                "delivered_orders": sum(1 for o in rows if o.get("status") == "delivered"),
                "cancelled_orders": sum(1 for o in rows if o.get("status") == "cancelled"),
                "paid_orders": len(paid),
                "revenue": sum(int(o.get("total") or 0) for o in paid),
                "pending_payment_orders": len(pend),
                "pending_payment_amount": sum(int(o.get("total") or 0) for o in pend),
                "unique_customers": len({o.get("user_id") for o in rows if o.get("status") != "cancelled" and o.get("user_id") is not None}),
            }]
        if "select o.status, count(*)::integer as count from orders" in text:
            counts_map: dict[str, int] = {}
            for o in self.tables["orders"]:
                if values:
                    pat = str(values[0]).strip("%").lower()
                    u = next((usr for usr in self.tables["users"] if usr.get("id") == o.get("user_id")), None)
                    hay = " ".join([
                        str(o.get("id") or ""),
                        str((u or {}).get("full_name") or ""),
                        str((u or {}).get("username") or ""),
                        str((u or {}).get("phone") or ""),
                    ]).lower()
                    if pat and pat not in hay:
                        continue
                st = o.get("status") or ""
                counts_map[st] = counts_map.get(st, 0) + 1
            return [{"status": st, "count": cnt} for st, cnt in counts_map.items()]
        if "date_trunc('hour'" in text and "from orders" in text:
            s_from, s_to = values[0], values[1]
            buckets: dict[str, int] = {}
            for o in self.tables["orders"]:
                ca = o.get("created_at") or ""
                if s_from <= ca <= s_to and o.get("status") != "cancelled" and o.get("payment_status") == "paid":
                    hour_key = ca[:13] + ":00:00+00:00"
                    buckets[hour_key] = buckets.get(hour_key, 0) + int(o.get("total") or 0)
            return [{"bucket": b, "revenue": rev} for b, rev in sorted(buckets.items())]
        if "to_char(created_at at time zone 'asia/tashkent'" in text:
            s_from, s_to = values[0], values[1]
            days: dict[str, int] = {}
            for o in self.tables["orders"]:
                ca = o.get("created_at") or ""
                if s_from <= ca <= s_to and o.get("status") != "cancelled" and o.get("payment_status") == "paid":
                    dk = ca[:10]
                    days[dk] = days.get(dk, 0) + int(o.get("total") or 0)
            return [{"day_key": d, "revenue": rev} for d, rev in sorted(days.items())]
        if "jsonb_array_elements" in text:
            s_from, s_to = values[0], values[1]
            qty_map: dict[str, int] = {}
            for o in self.tables["orders"]:
                ca = o.get("created_at") or ""
                if s_from <= ca <= s_to and o.get("status") != "cancelled":
                    for elem in o.get("items") or []:
                        name = elem.get("name_uz") or elem.get("name_ru") or elem.get("name_en") or elem.get("id") or "Taom"
                        qty_map[name] = qty_map.get(name, 0) + max(1, int(elem.get("qty") or 1))
            top = sorted(qty_map.items(), key=lambda x: x[1], reverse=True)[:5]
            return [{"item_name": k, "qty_sum": v} for k, v in top]
        if text.startswith("delete from coupons where id = %s returning id"):
            cid = values[0]
            if any(cu.get("coupon_id") == cid for cu in self.tables["coupon_usage"]):
                raise RuntimeError('update or delete on table "coupons" violates foreign key constraint "23503" on "coupon_usage"')
            before = len(self.tables["coupons"])
            self.tables["coupons"] = [c for c in self.tables["coupons"] if c.get("id") != cid]
            return [{"id": cid}] if len(self.tables["coupons"]) < before else []
        if "select generate_product_code(" in text:
            cat_code = str(values[0] or "GEN").upper()
            n = len(self.tables["menu_items"]) + 1
            return [{"product_code": f"{cat_code}-{n:03d}"}]
        if text.startswith("insert into aiogram_fsm_states"):
            s_key = values[0]
            existing = next((r for r in self.tables["aiogram_fsm_states"] if r["storage_key"] == s_key), None)
            if "data = excluded.data" in text:
                if existing:
                    existing["data"] = values[1]
                else:
                    self.tables["aiogram_fsm_states"].append({"storage_key": s_key, "state": None, "data": values[1]})
            else:
                if existing:
                    existing["state"] = values[1]
                else:
                    self.tables["aiogram_fsm_states"].append({"storage_key": s_key, "state": values[1], "data": {}})
            return []
        if "select 1 as ok" in text:
            return [{"ok": 1}]
        if text.startswith("delete from menu_item_images where id = %s"):
            img_id = values[0]
            self.tables["menu_item_images"] = [r for r in self.tables["menu_item_images"] if r.get("id") != img_id]
            return []
        if text.startswith("update menu_item_images set"):
            mid = values[-1]
            for r in self.tables["menu_item_images"]:
                if r.get("menu_item_id") == mid and not r.get("is_deleted"):
                    r["is_active"] = False
                    r["is_deleted"] = True
                    r["is_archived"] = True
            return []
        if "count(*) as count" in text:
            table = text.split(" from ", 1)[1].split()[0]
            rows = self.tables.setdefault(table, [])
            if "where total_orders > 1" in text:
                rows = [row for row in rows if row.get("total_orders", 0) > 1]
            elif "where id > 0 and is_blocked = false" in text:
                rows = [row for row in rows if row.get("id", 0) > 0 and not row.get("is_blocked")]
            elif "from web_auth_nonces" in text:
                filters = [("gte", "created_at", values[0])]
                index = 1
                if "expected_phone = %s" in text:
                    filters.append(("eq", "expected_phone", values[index]))
                    index += 1
                if "client_ip = %s" in text:
                    filters.append(("eq", "client_ip", values[index]))
                query = self.table("web_auth_nonces").select("nonce")
                for op, col, value in filters:
                    query = getattr(query, op)(col, value)
                return [{"count": query.execute().count}]
            return [{"count": len(rows)}]

        table = None
        for candidate in (
            "web_auth_nonces", "system_settings", "coupon_usage", "coupons",
            "menu_item_images", "menu_items", "promotional_content", "categories",
            "payment_transactions", "broadcast_jobs", "aiogram_fsm_states",
            "orders", "admins", "users",
        ):
            if f"from {candidate}" in text:
                table = candidate
                break
        if table is None:
            raise AssertionError(f"Unhandled test SQL: {text}")

        query = self.table(table).select("*")
        if "where" in text:
            where = text.split(" where ", 1)[1].split(" order by ", 1)[0].split(" limit ", 1)[0]
            if table == "menu_items" and "id = any(" in where:
                query = query.in_("id", values[0])
                if "is_deleted = false" in where:
                    query = query.eq("is_deleted", False)
                if "is_available = true" in where:
                    query = query.eq("is_available", True)
            elif table == "menu_items" and "id = %s" in where and "category_id" not in where:
                query = query.eq("id", values[0])
                if "is_deleted = false" in where:
                    query = query.eq("is_deleted", False)
            elif table == "menu_item_images" and "menu_item_id = %s" in where:
                query = query.eq("menu_item_id", values[0])
                if "is_active = true" in where:
                    query = query.eq("is_active", True)
                if "is_deleted = false" in where:
                    query = query.eq("is_deleted", False)
            elif table == "users" and "id = %s" in where:
                query = query.eq("id", values[0])
            elif table == "orders" and "user_id = %s" in where:
                query = query.eq("user_id", values[0])
            elif table == "orders" and "sla_alerted_at is null" in where:
                rows = [
                    o for o in self.tables["orders"]
                    if o.get("status") == "new" and o.get("sla_alerted_at") is None and (o.get("created_at") or "") <= values[0]
                ]
                return rows
            elif table == "orders" and "id = %s" in where:
                query = query.eq("id", values[0])
            elif table == "categories" and "id = %s" in where:
                query = query.eq("id", values[0]).eq("is_deleted", False)
            elif table == "aiogram_fsm_states" and "storage_key = %s" in where:
                query = query.eq("storage_key", values[0])
            elif table == "system_settings":
                query = query.eq("id", values[0])
            elif table == "web_auth_nonces" and "nonce = %s" in where:
                query = query.eq("nonce", values[0])
            elif table == "web_auth_nonces" and "telegram_user_id = %s" in where:
                query = (
                    query.eq("telegram_user_id", values[0])
                    .eq("status", "bot_started")
                    .gt("expires_at", values[1])
                    .order("created_at", desc=True)
                    .limit(1)
                )
            elif table == "coupons" and "code = %s" in where:
                query = query.eq("code", values[0])
                if "is_active = true" in where:
                    query = query.eq("is_active", True)
            elif table == "coupon_usage":
                query = query.eq("coupon_id", values[0]).eq("user_id", values[1])
            elif table == "menu_items" and "product_code = %s" in where:
                query = query.eq("product_code", values[0]).eq("is_deleted", False)
            elif table == "orders" and "courier_id = %s" in where:
                query = query.eq("courier_id", values[0]).in_("status", values[1])
            elif table == "orders" and "created_at >= %s" in where:
                query = query.gte("created_at", values[0])
                if "created_at <= %s" in where:
                    query = query.lte("created_at", values[1])
            elif table == "users" and "id > 0" in where:
                query = query.gt("id", 0).eq("is_blocked", False)
                if "bot_blocked" in where:
                    query = query.eq("bot_blocked", False)
            elif table == "menu_items" and "is_deleted = false" in where:
                query = query.eq("is_deleted", False)
                if "is_available = true" in where:
                    query = query.eq("is_available", True)
            elif table == "coupons" and "is_active = true" in where:
                query = query.eq("is_active", True)
            elif table == "orders" and "status = %s" in where:
                query = query.eq("status", values[0])
            elif table == "admins" and "user_id = %s" in where:
                query = query.eq("user_id", values[0])
            elif table == "payment_transactions" and "provider = %s and transaction_id = %s" in where:
                query = query.eq("provider", values[0]).eq("transaction_id", values[1])
            elif table == "payment_transactions" and "order_id = %s and provider = %s" in where:
                query = query.eq("order_id", values[0]).eq("provider", values[1]).in_("status", values[2])
            elif table == "payment_transactions" and "order_id = %s and provider <> %s" in where:
                query = query.eq("order_id", values[0]).neq("provider", values[1]).in_("status", values[2])
            elif table == "payment_transactions" and "order_id = %s and status = any" in where:
                query = query.eq("order_id", values[0]).in_("status", values[1])
            elif table == "payment_transactions" and "provider = %s" in where and "create_time_ms" in where:
                query = query.eq("provider", values[0]).gte("create_time_ms", values[1]).lte("create_time_ms", values[2])
            elif table == "couriers":
                if "user_id = %s" in where:
                    query = query.eq("user_id", values[0])

        if "order by created_at desc" in text:
            query = query.order("created_at", desc=True)
        elif "order by sort_order" in text:
            query = query.order("sort_order")
        elif "order by total_ordered desc" in text:
            query = query.order("total_ordered", desc=True)
        if "limit %s offset %s" in text:
            query = query.range(values[-1], values[-1] + values[-2] - 1)
        elif "limit 1" in text:
            query = query.limit(1)
        elif "limit 3" in text:
            query = query.limit(3)

        rows = query.execute().data or []
        if "left join users" in text:
            for row in rows:
                user = next((u for u in self.tables["users"] if u.get("id") == row.get("user_id")), None)
                row["users"] = (
                    {"full_name": user.get("full_name"), "username": user.get("username"), "phone": user.get("phone")}
                    if user else None
                )
        return rows

    async def insert_row(self, table_name: str, data: dict):
        result = self.table(table_name).insert(data).execute()
        return result.data[0] if result.data else None

    async def update_rows(self, table_name: str, data: dict, where: dict):
        query = self.table(table_name).update(data)
        for column, value in where.items():
            query = query.eq(column, value)
        return query.execute().data or []


class PhaseB1Tests(AioHTTPTestCase):
    async def get_application(self) -> web.Application:
        self.fake_db = FakePostgres()
        self._orig_query = db._query
        self._orig_insert_row = db._insert_row
        self._orig_update_rows = db._update_rows
        self._orig_pool = db._pool
        async def fake_query(statement, params=()):
            return self.fake_db.query(statement, params)

        db._query = fake_query
        db._insert_row = self.fake_db.insert_row
        db._update_rows = self.fake_db.update_rows
        db._pool = self.fake_db
        db._has_order_seq_function = True
        db.invalidate_menu_cache()
        db.invalidate_promo_cache()
        db.invalidate_settings_cache()

        router._ORDER_IDEMPOTENCY_CACHE.clear()
        web_api._WEB_ORDER_IDEMPOTENCY_CACHE.clear()
        rate_limiter._hits.clear()
        otp_service._QUOTA_TRACKER._buckets.clear()

        self._orig_cfg = {
            "BOT_TOKEN": config.BOT_TOKEN,
            "BOT_USERNAME": config.BOT_USERNAME,
            "WEB_JWT_SECRET": config.WEB_JWT_SECRET,
            "WEB_APP_URL": config.WEB_APP_URL,
            "MINI_APP_URL": config.MINI_APP_URL,
            "ADMIN_PANEL_URL": config.ADMIN_PANEL_URL,
            "ADMIN_PIN": config.ADMIN_PIN,
            "ADMIN_CHAT_ID": config.ADMIN_CHAT_ID,
            "TURNSTILE_REQUIRED": config.TURNSTILE_REQUIRED,
            "TURNSTILE_SECRET_KEY": config.TURNSTILE_SECRET_KEY,
            "WEB_AUTH_PHONE_LIMIT_MAX": config.WEB_AUTH_PHONE_LIMIT_MAX,
        }
        config.BOT_TOKEN = "123456:TEST_BOT_TOKEN_FOR_UNIT_TESTS"
        config.BOT_USERNAME = "foood_city_official_bot"
        config.WEB_JWT_SECRET = "test-web-jwt-secret-key-32bytes!"
        config.WEB_APP_URL = "https://web.fooodcity.test"
        config.MINI_APP_URL = "https://mini.fooodcity.test/index.html"
        config.ADMIN_PANEL_URL = "https://mini.fooodcity.test/admin.html"
        config.ADMIN_PIN = "987654"
        config.ADMIN_CHAT_ID = 0
        config.TURNSTILE_REQUIRED = False
        config.TURNSTILE_SECRET_KEY = ""
        config.WEB_AUTH_PHONE_LIMIT_MAX = 3

        self.fake_bot = MagicMock()
        self.fake_bot.send_message = AsyncMock()
        self.fake_bot.get_me = AsyncMock(return_value=SimpleNamespace(username="foood_city_official_bot"))

        app = web.Application()
        app.middlewares.append(security_middleware)
        app.middlewares.append(rate_limiter.rate_limit_middleware)
        app.add_routes(routes)
        setup_cors(app)
        app["bot"] = self.fake_bot
        return app

    async def tearDownAsync(self) -> None:
        for k, v in self._orig_cfg.items():
            setattr(config, k, v)
        db._query = self._orig_query
        db._insert_row = self._orig_insert_row
        db._update_rows = self._orig_update_rows
        db._pool = self._orig_pool
        await super().tearDownAsync()

    async def _complete_web_auth(self, phone: str = "+998901234567", tg_user_id: int = 777001) -> tuple[str, dict]:
        resp = await self.client.post(
            "/api/web/auth/start",
            json={"phone": phone, "customer_name": "Ali Valiyev", "lang": "uz"},
        )
        self.assertEqual(resp.status, 200)
        start_data = await resp.json()
        nonce = start_data["nonce"]
        poll_secret = start_data["poll_secret"]

        # Simulate bot /start web_<nonce>
        start_msg = MagicMock()
        start_msg.text = f"/start web_{nonce}"
        start_msg.chat = SimpleNamespace(type="private", id=tg_user_id)
        start_msg.from_user = SimpleNamespace(id=tg_user_id, username="ali_tg", full_name="Ali Valiyev")
        start_msg.answer = AsyncMock()
        await cmd_start(start_msg)

        # Simulate contact share with contact.user_id == sender.id
        contact_msg = MagicMock()
        contact_msg.chat = SimpleNamespace(type="private", id=tg_user_id)
        contact_msg.from_user = SimpleNamespace(id=tg_user_id, username="ali_tg", full_name="Ali Valiyev")
        contact_msg.contact = SimpleNamespace(user_id=tg_user_id, phone_number=phone)
        contact_msg.answer = AsyncMock()
        await handle_contact(contact_msg)

        status_resp = await self.client.get(
            f"/api/web/auth/status?nonce={nonce}",
            headers={"X-Poll-Secret": poll_secret},
        )
        self.assertEqual(status_resp.status, 200)
        status_data = await status_resp.json()
        self.assertEqual(status_data["status"], "verified")
        return status_data["token"], status_data["user"]

    async def test_public_config_no_secret_leak(self):
        resp = await self.client.get("/api/public/config")
        self.assertEqual(resp.status, 200)
        body = await resp.json()
        raw = json.dumps(body)
        self.assertNotIn("super_secret_click_key", raw)
        self.assertNotIn("super_secret_payme_key", raw)
        self.assertEqual(body["delivery"]["fee"], 15000)
        self.assertEqual(body["loyalty"]["max_discount_percent"], 30)
        self.assertTrue(body["payment_methods"]["click"])
        self.assertTrue(body["payment_methods"]["payme"])
        self.assertTrue(body["payment_methods"]["cash"])

    async def test_web_auth_security_and_handle_contact_checks(self):
        resp = await self.client.post("/api/web/auth/start", json={"phone": "+998901234567"})
        self.assertEqual(resp.status, 200)
        start_data = await resp.json()
        nonce = start_data["nonce"]
        poll_secret = start_data["poll_secret"]
        self.assertIn(f"https://t.me/foood_city_official_bot?start=web_{nonce}", start_data["bot_url"])

        # Wrong poll secret blocked
        bad_poll = await self.client.get(
            f"/api/web/auth/status?nonce={nonce}",
            headers={"X-Poll-Secret": "wrong-secret"},
        )
        self.assertEqual(bad_poll.status, 403)

        # Simulate /start web_<nonce>
        start_msg = MagicMock()
        start_msg.text = f"/start web_{nonce}"
        start_msg.chat = SimpleNamespace(type="private", id=777001)
        start_msg.from_user = SimpleNamespace(id=777001, username="ali_tg", full_name="Ali")
        start_msg.answer = AsyncMock()
        await cmd_start(start_msg)

        # Forged contact (different user_id or None) must be rejected
        for forged_uid in (None, 999999):
            forged_msg = MagicMock()
            forged_msg.chat = SimpleNamespace(type="private", id=777001)
            forged_msg.from_user = SimpleNamespace(id=777001, username="ali_tg", full_name="Ali")
            forged_msg.contact = SimpleNamespace(user_id=forged_uid, phone_number="+998901234567")
            forged_msg.answer = AsyncMock()
            await handle_contact(forged_msg)
            self.assertEqual(self.fake_db.tables["web_auth_nonces"][0]["status"], "bot_started")

        # Mismatched phone must be rejected
        mismatch_msg = MagicMock()
        mismatch_msg.chat = SimpleNamespace(type="private", id=777001)
        mismatch_msg.from_user = SimpleNamespace(id=777001, username="ali_tg", full_name="Ali")
        mismatch_msg.contact = SimpleNamespace(user_id=777001, phone_number="+998991112233")
        mismatch_msg.answer = AsyncMock()
        await handle_contact(mismatch_msg)
        self.assertEqual(self.fake_db.tables["web_auth_nonces"][0]["status"], "bot_started")

        # Legitimate contact verifies
        ok_msg = MagicMock()
        ok_msg.chat = SimpleNamespace(type="private", id=777001)
        ok_msg.from_user = SimpleNamespace(id=777001, username="ali_tg", full_name="Ali")
        ok_msg.contact = SimpleNamespace(user_id=777001, phone_number="998901234567")
        ok_msg.answer = AsyncMock()
        await handle_contact(ok_msg)
        self.assertEqual(self.fake_db.tables["web_auth_nonces"][0]["status"], "verified")

        # Claim JWT once
        claim1 = await self.client.get(
            f"/api/web/auth/status?nonce={nonce}",
            headers={"X-Poll-Secret": poll_secret},
        )
        self.assertEqual(claim1.status, 200)
        data1 = await claim1.json()
        self.assertEqual(data1["status"], "verified")
        self.assertTrue(data1["token"])

        # Re-claim must fail (single-use)
        claim2 = await self.client.get(
            f"/api/web/auth/status?nonce={nonce}",
            headers={"X-Poll-Secret": poll_secret},
        )
        self.assertEqual(claim2.status, 410)

    async def test_otp_abuse_limits_and_turnstile_hook(self):
        # 3 allowed, 4th blocked per-phone within short window
        for _ in range(3):
            r = await self.client.post("/api/web/auth/start", json={"phone": "+998901112233"})
            self.assertEqual(r.status, 200)
        blocked = await self.client.post("/api/web/auth/start", json={"phone": "+998901112233"})
        self.assertEqual(blocked.status, 429)

        # Turnstile enforcement when required
        config.TURNSTILE_REQUIRED = True
        config.TURNSTILE_SECRET_KEY = "turnstile-secret"
        cap_fail = await self.client.post("/api/web/auth/start", json={"phone": "+998904445566"})
        self.assertEqual(cap_fail.status, 403)

    async def test_web_jwt_cannot_access_admin_or_courier_and_cors(self):
        token, _ = await self._complete_web_auth()
        for path in ("/api/admin/stats", "/api/admin/orders", "/api/courier/orders"):
            r = await self.client.get(path, headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(r.status, 401, f"Expected 401 on {path} with web JWT")

        # CORS preflight allows configured WEB_APP_URL and excludes evil origin
        pre_ok = await self.client.options(
            "/api/web/quote",
            headers={
                "Origin": "https://web.fooodcity.test",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type,Authorization,X-Web-Token,Idempotency-Key",
            },
        )
        self.assertEqual(pre_ok.headers.get("Access-Control-Allow-Origin"), "https://web.fooodcity.test")

        pre_bad = await self.client.options(
            "/api/web/quote",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertNotEqual(pre_bad.headers.get("Access-Control-Allow-Origin"), "https://evil.example")

    async def test_web_quote_loyalty_cap_and_coupon_math(self):
        token, _ = await self._complete_web_auth()
        # Subtotal 25,000, user has 1000 pts (10,000 UZS), 30% cap = 7,500 UZS = 750 pts
        q1 = await self.client.post(
            "/api/web/quote",
            headers={"Authorization": f"Bearer {token}"},
            json={"items": [{"id": "item-1", "qty": 1}], "fulfillment_mode": "delivery", "use_points": True},
        )
        self.assertEqual(q1.status, 200)
        d1 = await q1.json()
        self.assertEqual(d1["subtotal"], 25000)
        self.assertEqual(d1["delivery_fee"], 15000)
        self.assertEqual(d1["points_used"], 750)
        self.assertEqual(d1["points_used_uzs"], 7500)
        self.assertEqual(d1["points_earned"], 25)
        self.assertEqual(d1["total"], 32500)

        # Pickup + FOOD10 (10% = 2,500) + points (max 30% = 7,500)
        q2 = await self.client.post(
            "/api/web/quote",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "coupon_code": "food10",
                "use_points": True,
            },
        )
        self.assertEqual(q2.status, 200)
        d2 = await q2.json()
        self.assertEqual(d2["delivery_fee"], 0)
        self.assertTrue(d2["coupon_valid"])
        self.assertEqual(d2["coupon_discount"], 2500)
        self.assertEqual(d2["total"], 15000)

    async def test_web_order_idempotency_return_url_and_token_pii_stripping(self):
        # Unauthenticated order must fail
        unauth = await self.client.post("/api/web/orders", json={"items": [{"id": "item-1", "qty": 1}]})
        self.assertEqual(unauth.status, 401)

        token, _ = await self._complete_web_auth()
        payload = {
            "items": [{"id": "item-1", "qty": 2}],
            "subtotal": 1,  # tampered client price should be ignored
            "fulfillment_mode": "delivery",
            "delivery_address": "Toshkent, Amir Temur shoh ko'chasi 15",
            "customer_name": "Ali Web",
            "payment_method": "click",
            "language": "uz",
            "note": "Qo'ng'iroq qiling",
        }
        headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "web-idem-1"}
        r1 = await self.client.post("/api/web/orders", headers=headers, json=payload)
        self.assertEqual(r1.status, 200)
        b1 = await r1.json()
        self.assertTrue(b1["success"])
        self.assertEqual(b1["order"]["subtotal"], 50000)
        self.assertEqual(b1["order"]["total"], 65000)
        self.assertEqual(b1["order"]["order_source"], "web")
        tracking_token = b1["order"]["tracking_token"]
        order_id = b1["order"]["id"]

        # Return URL must point to WEB_APP_URL, never MINI_APP_URL
        parsed_pay = urlparse(b1["payment_url"])
        ret_url = unquote(parse_qs(parsed_pay.query)["return_url"][0])
        self.assertTrue(ret_url.startswith(f"https://web.fooodcity.test/uz/orders/{order_id}?token={tracking_token}"))

        # Idempotent replay does not duplicate order
        r2 = await self.client.post("/api/web/orders", headers=headers, json=payload)
        self.assertEqual(r2.status, 200)
        self.assertEqual(len(self.fake_db.tables["orders"]), 1)

        # Sequential order ID alone without token or JWT is rejected
        no_auth_track = await self.client.get(f"/api/web/orders/{order_id}/status")
        self.assertEqual(no_auth_track.status, 401)

        # Token-only tracking succeeds, sets no-referrer/noindex, and strips PII
        tok_track = await self.client.get(f"/api/web/orders/{order_id}/status?token={tracking_token}")
        self.assertEqual(tok_track.status, 200)
        self.assertEqual(tok_track.headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(tok_track.headers.get("X-Robots-Tag"), "noindex, nofollow")
        tok_body = await tok_track.json()
        self.assertEqual(tok_body["status"], "new")
        self.assertNotIn("customer_phone", tok_body)
        self.assertNotIn("customer_name", tok_body)
        self.assertNotIn("delivery_address", tok_body)
        self.assertNotIn("note", tok_body)

        # Different user's JWT cannot view order
        other_token, _ = await self._complete_web_auth(phone="+998909998877", tg_user_id=777002)
        other_resp = await self.client.get(
            f"/api/web/orders/{order_id}/status",
            headers={"Authorization": f"Bearer {other_token}"},
        )
        self.assertEqual(other_resp.status, 403)

        # Owner JWT gets full details
        owner_resp = await self.client.get(
            f"/api/web/orders/{order_id}/status",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(owner_resp.status, 200)
        owner_body = await owner_resp.json()
        self.assertEqual(owner_body["customer_phone"], "+998901234567")
        self.assertEqual(owner_body["delivery_address"], "Toshkent, Amir Temur shoh ko'chasi 15")

        # Cancelled orders cannot be rated (enforces P1-7 delivered & unrated check)
        cancel_resp = await self.client.post(f"/api/web/orders/{order_id}/cancel?token={tracking_token}")
        self.assertEqual(cancel_resp.status, 200)
        rate_cancelled = await self.client.post(
            f"/api/web/orders/{order_id}/rate?token={tracking_token}",
            json={"rating": 5},
        )
        self.assertEqual(rate_cancelled.status, 409)

        # Delivered orders can be rated once, and duplicate ratings return 409
        order_row = next(o for o in self.fake_db.tables["orders"] if o["id"] == order_id)
        order_row["status"] = "delivered"
        rate_ok = await self.client.post(
            f"/api/web/orders/{order_id}/rate?token={tracking_token}",
            json={"rating": 5},
        )
        self.assertEqual(rate_ok.status, 200)
        rate_dup = await self.client.post(
            f"/api/web/orders/{order_id}/rate?token={tracking_token}",
            json={"rating": 4},
        )
        self.assertEqual(rate_dup.status, 409)

    async def test_payment_return_url_open_redirect_protection_and_phone_snapshot(self):
        token, _ = await self._complete_web_auth()
        # Attempt to inject malicious return_url in payload (must be ignored)
        r = await self.client.post(
            "/api/web/orders",
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "web-payme-1"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "payment_method": "payme",
                "return_url": "https://evil.phish/steal",
                "language": "en",
            },
        )
        self.assertEqual(r.status, 200)
        body = await r.json()
        order_id = body["order"]["id"]
        tracking_token = body["order"]["tracking_token"]

        # Payme link for web includes validated WEB_APP_URL callback while Mini App keeps legacy format
        pay_link = await self.client.get(
            f"/api/web/orders/{order_id}/payment-link?provider=payme&token={tracking_token}&return_url=https://evil.phish",
        )
        self.assertEqual(pay_link.status, 200)
        link_body = await pay_link.json()
        self.assertIn("test.paycom.uz/", link_body["payment_url"])

        pay_status = await self.client.get(
            f"/api/web/orders/{order_id}/payment-status?token={tracking_token}",
        )
        self.assertEqual(pay_status.status, 200)
        self.assertEqual((await pay_status.json())["payment_method"], "payme")

        miniapp_payme = await PaymentService.generate_payment_url(order_id, "payme", 25000, return_url=config.MINI_APP_URL)
        self.assertIn("test.paycom.uz/", miniapp_payme)
        self.assertNotEqual(miniapp_payme, link_body["payment_url"])

        # Admin & courier notification formatting prefer orders.customer_phone / customer_name
        sample_order = {
            "id": order_id,
            "order_source": "web",
            "customer_name": "Web Guest Snapshot",
            "customer_phone": "+998907776655",
            "users": {"full_name": "Ali Valiyev", "phone": "+998901234567"},
            "items": [{"name_uz": "Klassik Burger", "qty": 1, "price": 25000}],
            "subtotal": 25000,
            "delivery_fee": 0,
            "discount": 0,
            "total": 25000,
            "delivery_address": "Olib ketish",
            "payment_method": "payme",
            "payment_status": "pending",
        }
        admin_txt = format_admin_order_notification(sample_order, "🔔 Test")
        courier_txt = build_courier_message_text(sample_order, stage="assigned")
        self.assertIn("+998907776655", admin_txt)
        self.assertIn("[WEB]", admin_txt)
        self.assertIn("+998907776655", courier_txt)
        self.assertIn("Web Guest Snapshot", courier_txt)

    async def test_user_id_notification_guards_and_broadcast_filter(self):
        self.fake_db.tables["orders"].append({"id": "261201-999", "user_id": -55, "status": "confirmed"})
        await _notify_customer_order_status(self.fake_bot, "261201-999", "confirmed")
        await _notify_payment_success(self.app, {"id": "261201-999", "user_id": -55}, "click", 25000)
        self.fake_bot.send_message.assert_not_called()

        active_ids = await db.get_all_active_user_ids()
        self.assertEqual(active_ids, [777001, 777002])

    async def test_regression_miniapp_initdata_postgres_order_admin_and_legacy_410(self):
        init_data = build_tg_init_data(777001, config.BOT_TOKEN)
        prof = await self.client.get("/api/user/profile", headers={"X-TG-Init-Data": init_data})
        self.assertEqual(prof.status, 200)
        prof_data = await prof.json()
        self.assertEqual(prof_data["loyalty_points"], 1000)

        # Mini App order calls the PostgreSQL function with the updated 20-argument signature.
        tg_order = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "tg-idem-1"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "delivery",
                "delivery_address": "Chilonzor 5-kvartal",
                "payment_method": "click",
            },
        )
        self.assertEqual(tg_order.status, 200)
        tg_body = await tg_order.json()
        self.assertTrue(tg_body["success"])
        parsed_pay = urlparse(tg_body["payment_url"])
        ret_url = unquote(parse_qs(parsed_pay.query)["return_url"][0])
        self.assertTrue(ret_url.startswith(config.MINI_APP_URL))

        create_calls = [args for fn, args in self.fake_db.rpc_calls if fn == "create_order_atomic"]
        self.assertEqual(len(create_calls), 1)
        self.assertEqual(len(create_calls[0]), 20)
        self.assertEqual(create_calls[0]["p_order_source"], "telegram")
        self.assertIn("p_point_value", create_calls[0])
        self.assertIn("p_cash_cancel_threshold", create_calls[0])

        # Legacy receipt route stays 410 Gone
        legacy = await self.client.post("/api/order/261201-001/payment-receipt")
        self.assertEqual(legacy.status, 410)

        # Admin PIN login & stats/orders continue working
        pin_resp = await self.client.post("/api/auth/pin", json={"pin": "987654"})
        self.assertEqual(pin_resp.status, 200)
        adm_token = (await pin_resp.json())["token"]
        adm_stats = await self.client.get("/api/admin/stats", headers={"Authorization": f"Bearer {adm_token}"})
        self.assertEqual(adm_stats.status, 200)
        adm_orders = await self.client.get("/api/admin/orders", headers={"Authorization": f"Bearer {adm_token}"})
        self.assertEqual(adm_orders.status, 200)

    def test_migration_010_and_rollback_contract(self):
        mig = Path("supabase/migrations/010_web_ordering.sql").read_text(encoding="utf-8")
        rb = Path("supabase/migrations/010_web_ordering_rollback.sql").read_text(encoding="utf-8")
        self.assertIn("tracking_token UUID NOT NULL DEFAULT gen_random_uuid()", mig)
        self.assertIn("CREATE TABLE IF NOT EXISTS web_auth_nonces", mig)
        self.assertIn("p_order_source     TEXT DEFAULT 'telegram'", mig)
        self.assertIn("p_customer_name    TEXT DEFAULT NULL", mig)
        self.assertIn("p_customer_phone   TEXT DEFAULT NULL", mig)
        self.assertIn("web_auth_nonces_service_role", mig)
        self.assertIn("DROP FUNCTION IF EXISTS create_order_atomic(", mig)
        self.assertIn("DROP TABLE IF EXISTS web_auth_nonces;", rb)
        self.assertIn("DROP COLUMN IF EXISTS tracking_token;", rb)

    async def test_web_jwt_secret_fail_closed_when_missing_or_short(self):
        # Issue a valid 32-byte token first, then verify fail-closed behavior when secret is removed or <32 bytes
        valid_token = generate_web_customer_token(777001, "+998901234567")
        self.assertIsNotNone(verify_web_customer_token(valid_token))

        for bad_secret in ("", "   ", " " * 40, "short-secret-only-31-characters"):
            self.assertLess(len(bad_secret.strip().encode("utf-8")), 32)
            config.WEB_JWT_SECRET = bad_secret
            self.assertFalse(is_web_jwt_secret_valid())

            with self.assertRaises(RuntimeError):
                generate_web_customer_token(777001, "+998901234567")

            self.assertIsNone(verify_web_customer_token(valid_token))

            r_start = await self.client.post(
                "/api/web/auth/start",
                json={"phone": "+998901234567"},
            )
            self.assertEqual(r_start.status, 503)

            r_status = await self.client.get(
                "/api/web/auth/status?nonce=dummy",
                headers={"X-Poll-Secret": "dummy"},
            )
            self.assertEqual(r_status.status, 503)

            r_profile = await self.client.get(
                "/api/web/user/profile",
                headers={"Authorization": f"Bearer {valid_token}"},
            )
            self.assertEqual(r_profile.status, 401)


if __name__ == "__main__":
    unittest.main()
