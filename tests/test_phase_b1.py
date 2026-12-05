"""
Phase B1 backend compatibility, security, and Mini App regression tests.

Runs offline using aiohttp.test_utils + in-memory fake Supabase client/RPCs
and unittest.mock (no real Supabase or Telegram network calls).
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
    def __init__(self, store: "FakeSupabase", table_name: str):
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


class FakeSupabase:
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
                },
                {
                    "id": -55,
                    "username": None,
                    "full_name": "Future Stage 2 Web User",
                    "phone": "+998911112233",
                    "is_blocked": False,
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
            "web_auth_nonces": [],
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
                "coupon_code": params["p_coupon_code"],
                "loyalty_points_used": params["p_points_used"] // 10,
                "loyalty_points_earned": params["p_points_earned"],
                "payment_method": params.get("p_payment_method", "cash"),
                "payment_status": "pending",
                "order_source": params.get("p_order_source", "telegram"),
                "customer_name": params.get("p_customer_name"),
                "customer_phone": params.get("p_customer_phone"),
                "tracking_token": token,
                "created_at": "2026-12-01T12:00:00+00:00",
                "updated_at": "2026-12-01T12:00:00+00:00",
            }
            self.tables["orders"].append(order_row)
            return SimpleNamespace(
                execute=lambda: SimpleNamespace(
                    data={"success": True, "order_id": oid, "tracking_token": token}
                )
            )

        if fn_name == "cancel_customer_order":
            order = next(
                (o for o in self.tables["orders"] if o["id"] == params["p_order_id"] and o["user_id"] == params["p_user_id"]),
                None,
            )
            if not order:
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "not_found"}))
            if order["status"] != "new":
                return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": False, "error": "not_cancellable"}))
            order["status"] = "cancelled"
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={"success": True, "order_id": order["id"], "status": "cancelled"}))

        return SimpleNamespace(execute=lambda: SimpleNamespace(data=None))


class PhaseB1Tests(AioHTTPTestCase):
    async def get_application(self) -> web.Application:
        self.fake_db = FakeSupabase()
        db.client = self.fake_db
        db._has_order_seq_rpc = True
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

        # Cancel & rate via tracking token
        cancel_resp = await self.client.post(f"/api/web/orders/{order_id}/cancel?token={tracking_token}")
        self.assertEqual(cancel_resp.status, 200)
        rate_resp = await self.client.post(
            f"/api/web/orders/{order_id}/rate?token={tracking_token}",
            json={"rating": 5},
        )
        self.assertEqual(rate_resp.status, 200)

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

    async def test_regression_miniapp_initdata_15arg_rpc_admin_and_legacy_410(self):
        init_data = build_tg_init_data(777001, config.BOT_TOKEN)
        prof = await self.client.get("/api/user/profile", headers={"X-TG-Init-Data": init_data})
        self.assertEqual(prof.status, 200)
        prof_data = await prof.json()
        self.assertEqual(prof_data["loyalty_points"], 1000)

        # Mini App order still calls create_order_atomic with exact 15 legacy args & MINI_APP_URL return_url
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
        self.assertEqual(len(create_calls[0]), 15)
        self.assertNotIn("p_order_source", create_calls[0])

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
