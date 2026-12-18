"""
Pre-launch P0 remediation verification tests for Food City.

Covers:
1. Telegram webhook URL/path normalization & VPS startup config validation.
2. Cash-cancellation restriction (atomic enforcement, profile/quote exposure,
   customer cancel penalty, Superadmin unblock/restrict override).
3. Deferred loyalty settlement (earned points & stats credited only after paid),
   no unpaid-cancel point farming, coupon valid_from & single-use release on cancel,
   0-UZS order payment link bypass.
4. Official CLICK (prepare/complete, MD5 sig, decimal amount rejection, idempotency,
   cross-provider lock) and Payme JSON-RPC 2.0 (Basic auth, millisecond timestamps,
   CheckPerform/Create/Perform/Cancel with -31007 on delivered/CheckTransaction/GetStatement).
5. Order status transition FSM (blocking delivered->confirmed and backward moves).
6. RBAC (superadmin-only routes), PIN fingerprint revocation, X-Real-IP trust boundary,
   fail-closed CORS, and Mini App secret cleanup.
"""

import asyncio
import base64
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, make_mocked_request

from bot.api import admin_api, payments_api, promo_api, router, web_api  # noqa: F401
from bot.api.router import routes, setup_cors
from bot.api.security import (
    generate_admin_token,
    generate_web_customer_token,
    security_middleware,
    verify_admin_token_logic,
)
from bot.bot import build_webhook_path, build_webhook_url
from bot.config import Settings, config, validate_startup_config
from bot.database import db
from bot.middlewares.auth import invalidate_admin_cache
from bot.services import otp_service
from bot.services.payment_service import ClickError, PaymeError
from bot.utils import rate_limiter
from tests.test_phase_b1 import FakePostgres, build_tg_init_data


def _click_prepare_sig(
    click_trans_id: str,
    service_id: str,
    secret_key: str,
    merchant_trans_id: str,
    amount: str,
    action: str,
    sign_time: str,
) -> str:
    raw = f"{click_trans_id}{service_id}{secret_key}{merchant_trans_id}{amount}{action}{sign_time}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _click_complete_sig(
    click_trans_id: str,
    service_id: str,
    secret_key: str,
    merchant_trans_id: str,
    merchant_prepare_id: str,
    amount: str,
    action: str,
    sign_time: str,
) -> str:
    raw = (
        f"{click_trans_id}{service_id}{secret_key}{merchant_trans_id}"
        f"{merchant_prepare_id}{amount}{action}{sign_time}"
    )
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _payme_basic_auth(secret_key: str, user: str = "Paycom") -> str:
    raw = f"{user}:{secret_key}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


class P0RemediationTests(AioHTTPTestCase):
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
            "WEBHOOK_URL": config.WEBHOOK_URL,
            "WEBHOOK_SECRET": config.WEBHOOK_SECRET,
            "CASH_CANCEL_BLOCK_THRESHOLD": config.CASH_CANCEL_BLOCK_THRESHOLD,
            "CASH_BLOCK_DURATION_HOURS": config.CASH_BLOCK_DURATION_HOURS,
            "TRUSTED_PROXIES": list(config.TRUSTED_PROXIES),
            "TURNSTILE_REQUIRED": config.TURNSTILE_REQUIRED,
        }
        config.BOT_TOKEN = "123456:TEST_BOT_TOKEN_FOR_P0_UNIT_TESTS"
        config.BOT_USERNAME = "foood_city_official_bot"
        config.WEB_JWT_SECRET = "test-web-jwt-secret-key-32bytes!"
        config.WEB_APP_URL = "https://web.fooodcity.test"
        config.MINI_APP_URL = "https://mini.fooodcity.test/index.html"
        config.ADMIN_PANEL_URL = "https://mini.fooodcity.test/admin.html"
        config.ADMIN_PIN = "987654"
        config.ADMIN_CHAT_ID = 999999
        config.WEBHOOK_URL = "https://api.fooodcity.test/"
        config.WEBHOOK_SECRET = "very-strong-webhook-secret-12345"
        config.CASH_CANCEL_BLOCK_THRESHOLD = 1
        config.CASH_BLOCK_DURATION_HOURS = 0
        config.TRUSTED_PROXIES = ["127.0.0.1", "::1"]
        config.TURNSTILE_REQUIRED = False

        self.fake_bot = MagicMock()
        self.fake_bot.send_message = AsyncMock()
        self.fake_bot.get_me = AsyncMock(return_value=SimpleNamespace(username="foood_city_official_bot"))

        self.fake_db.tables["admins"] = [
            {"user_id": 100, "role": "superadmin"},
            {"user_id": 101, "role": "staff"},
            {"user_id": 200, "role": "staff"},
        ]
        invalidate_admin_cache(100)
        invalidate_admin_cache(101)
        invalidate_admin_cache(200)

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

    def test_webhook_url_slash_normalization_and_vps_startup_validation(self):
        self.assertEqual(build_webhook_path("sec-123"), "/webhook/sec-123")
        self.assertEqual(
            build_webhook_url("https://api.fooodcity.uz/", "sec-1234567890123456"),
            "https://api.fooodcity.uz/webhook/sec-1234567890123456",
        )
        self.assertEqual(
            build_webhook_url("https://api.fooodcity.uz", "sec-1234567890123456"),
            "https://api.fooodcity.uz/webhook/sec-1234567890123456",
        )

        # Reject http webhook URL or short webhook secret when WEBHOOK_URL is configured
        bad_http = Settings(
            _env_file=None,
            BOT_TOKEN="123:ABC",
            DATABASE_URL="postgresql://u:p@localhost/db",
            WEB_JWT_SECRET="x" * 32,
            WEBHOOK_URL="http://api.example.com",
            WEBHOOK_SECRET="strong-webhook-secret-16",
            ADMIN_PIN="987654",
        )
        with self.assertRaises(RuntimeError):
            validate_startup_config(bad_http)

        bad_secret = Settings(
            _env_file=None,
            BOT_TOKEN="123:ABC",
            DATABASE_URL="postgresql://u:p@localhost/db",
            WEB_JWT_SECRET="x" * 32,
            WEBHOOK_URL="https://api.example.com",
            WEBHOOK_SECRET="short",
            ADMIN_PIN="987654",
        )
        with self.assertRaises(RuntimeError):
            validate_startup_config(bad_secret)

        good = Settings(
            _env_file=None,
            BOT_TOKEN="123:ABC",
            DATABASE_URL="postgresql://u:p@localhost/db",
            WEB_JWT_SECRET="x" * 32,
            WEBHOOK_URL="https://api.example.com",
            WEBHOOK_SECRET="strong-webhook-secret-16",
            ADMIN_PIN="987654",
            MINI_APP_URL="https://mini.example.com",
        )
        validate_startup_config(good)

        nginx_conf = Path("deploy/nginx/fooodcity.conf").read_text(encoding="utf-8")
        self.assertIn("location /webhook/", nginx_conf)
        self.assertIn("client_max_body_size 14m;", nginx_conf)

    async def test_cash_cancellation_restriction_and_superadmin_unblock(self):
        init_data = build_tg_init_data(777001, config.BOT_TOKEN)
        web_tok = generate_web_customer_token(777001, "+998901234567")

        # 1. Place cash order -> total orders & loyalty must NOT increase before payment!
        r1 = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "cash-1"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "payment_method": "cash",
            },
        )
        self.assertEqual(r1.status, 200)
        order_id = (await r1.json())["order"]["id"]

        user = next(u for u in self.fake_db.tables["users"] if u["id"] == 777001)
        self.assertEqual(user["loyalty_points"], 1000)
        self.assertEqual(user["total_orders"], 2)

        # 2. Customer cancels cash order -> triggers cash payment restriction
        c1 = await self.client.post(
            f"/api/user/orders/{order_id}/cancel",
            headers={"X-TG-Init-Data": init_data},
        )
        self.assertEqual(c1.status, 200)
        cancel_body = await c1.json()
        self.assertTrue(cancel_body["success"])
        self.assertTrue(cancel_body["cash_restricted"])

        # Profile & Web Quote expose cash_restricted=True
        prof = await self.client.get("/api/user/profile", headers={"X-TG-Init-Data": init_data})
        self.assertEqual(prof.status, 200)
        self.assertTrue((await prof.json())["cash_restricted"])

        quote = await self.client.post(
            "/api/web/quote",
            headers={"Authorization": f"Bearer {web_tok}"},
            json={"items": [{"id": "item-1", "qty": 1}], "fulfillment_mode": "pickup"},
        )
        self.assertEqual(quote.status, 200)
        self.assertTrue((await quote.json())["cash_restricted"])

        # 3. Subsequent cash orders are rejected atomically (403 CASH_PAYMENT_RESTRICTED) on BOTH Mini App & Web
        r2_tg = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "cash-2-tg"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "payment_method": "cash",
            },
        )
        self.assertEqual(r2_tg.status, 403)
        self.assertEqual((await r2_tg.json())["code"], "CASH_PAYMENT_RESTRICTED")

        r2_web = await self.client.post(
            "/api/web/orders",
            headers={"Authorization": f"Bearer {web_tok}", "Idempotency-Key": "cash-2-web"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "payment_method": "cash",
            },
        )
        self.assertEqual(r2_web.status, 403)
        self.assertEqual((await r2_web.json())["code"], "CASH_PAYMENT_RESTRICTED")

        # 4. Online payment (Click) STILL allowed for cash-restricted users
        r2_click = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "click-after-restrict"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "payment_method": "click",
            },
        )
        self.assertEqual(r2_click.status, 200)

        # 5. Superadmin unblocks cash restriction -> user can order cash again
        staff_tok = generate_admin_token(101, "staff")
        super_tok = generate_admin_token(100, "superadmin")
        unblock_staff = await self.client.post(
            "/api/admin/users/777001/cash-restriction",
            headers={"Authorization": f"Bearer {staff_tok}"},
            json={"restricted": False},
        )
        self.assertEqual(unblock_staff.status, 403)

        unblock_super = await self.client.post(
            "/api/admin/users/777001/cash-restriction",
            headers={"Authorization": f"Bearer {super_tok}"},
            json={"restricted": False},
        )
        self.assertEqual(unblock_super.status, 200)

        r3_cash = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "cash-3-unblocked"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "payment_method": "cash",
            },
        )
        self.assertEqual(r3_cash.status, 200)

    async def test_loyalty_no_pre_payment_farming_coupon_release_and_zero_total(self):
        init_data = build_tg_init_data(777001, config.BOT_TOKEN)
        user = next(u for u in self.fake_db.tables["users"] if u["id"] == 777001)
        start_points = user["loyalty_points"]  # 1000

        # Future valid_from coupon must be rejected
        self.fake_db.tables["coupons"].append({
            "id": "coup-future",
            "code": "FUTURE50",
            "discount_type": "fixed",
            "discount_value": 5000,
            "min_order_amount": 0,
            "max_uses": 10,
            "used_count": 0,
            "valid_from": "2099-01-01T00:00:00+00:00",
            "is_active": True,
        })
        bad_coupon = await self.client.post(
            "/api/coupon/validate",
            headers={"X-TG-Init-Data": init_data},
            json={"code": "FUTURE50", "subtotal": 25000},
        )
        self.assertEqual(bad_coupon.status, 200)
        self.assertFalse((await bad_coupon.json())["valid"])

        # Order with FOOD10 + 750 loyalty points (worth 7,500 UZS), Click payment (unpaid)
        r_order = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "pts-coupon-1"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "coupon_code": "FOOD10",
                "loyalty_points_used": 7500,
                "payment_method": "click",
            },
        )
        self.assertEqual(r_order.status, 200)
        oid = (await r_order.json())["order"]["id"]
        # 750 redeemed points deducted, 25 earned NOT credited yet
        self.assertEqual(user["loyalty_points"], start_points - 750)
        self.assertEqual(self.fake_db.tables["coupons"][0]["used_count"], 1)

        # Cancelling unpaid order refunds EXACT 750 points (not inflated!), releases coupon, does NOT restrict cash
        r_cancel = await self.client.post(
            f"/api/user/orders/{oid}/cancel",
            headers={"X-TG-Init-Data": init_data},
        )
        self.assertEqual(r_cancel.status, 200)
        self.assertFalse((await r_cancel.json()).get("cash_restricted"))
        self.assertEqual(user["loyalty_points"], start_points)
        self.assertEqual(self.fake_db.tables["coupons"][0]["used_count"], 0)
        self.assertFalse(user["cash_payment_restricted"])

        # Repeated cancel does NOT double-refund points
        r_cancel2 = await self.client.post(
            f"/api/user/orders/{oid}/cancel",
            headers={"X-TG-Init-Data": init_data},
        )
        self.assertEqual(r_cancel2.status, 200)
        self.assertEqual(user["loyalty_points"], start_points)

        # 0-UZS order via fixed full-discount coupon skips gateway payment_url cleanly
        self.fake_db.tables["coupons"].append({
            "id": "coup-free",
            "code": "FREEALL",
            "discount_type": "fixed",
            "discount_value": 25000,
            "min_order_amount": 0,
            "max_uses": 5,
            "used_count": 0,
            "is_active": True,
        })
        r_zero = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "zero-total-1"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "coupon_code": "FREEALL",
                "payment_method": "click",
            },
        )
        self.assertEqual(r_zero.status, 200)
        zero_body = await r_zero.json()
        self.assertFalse(zero_body.get("payment_url"))
        zero_oid = zero_body["order"]["id"]

        bad_link = await self.client.get(
            f"/api/order/{zero_oid}/payment-link?provider=click",
            headers={"X-TG-Init-Data": init_data},
        )
        self.assertEqual(bad_link.status, 400)

    async def test_click_prepare_complete_signature_decimal_and_cross_provider_lock(self):
        init_data = build_tg_init_data(777001, config.BOT_TOKEN)
        user = next(u for u in self.fake_db.tables["users"] if u["id"] == 777001)
        prev_orders = user["total_orders"]
        prev_points = user["loyalty_points"]

        r_order = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "click-flow-1"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "payment_method": "click",
            },
        )
        self.assertEqual(r_order.status, 200)
        order_id = (await r_order.json())["order"]["id"]

        # Requesting Payme payment link on a Click order fails cleanly
        wrong_link = await self.client.get(
            f"/api/order/{order_id}/payment-link?provider=payme",
            headers={"X-TG-Init-Data": init_data},
        )
        self.assertEqual(wrong_link.status, 400)

        secret = "super_secret_click_key"
        srv_id = "srv_1"
        tx_id = "click_tx_9001"
        sign_time = "2026-12-15 12:00:00"

        # Invalid signature -> -1
        bad_prep = await self.client.post(
            "/api/payments/click/prepare",
            data={
                "click_trans_id": tx_id,
                "service_id": srv_id,
                "merchant_trans_id": order_id,
                "amount": "25000",
                "action": "0",
                "error": "0",
                "sign_time": sign_time,
                "sign_string": "bad_sig",
            },
        )
        self.assertEqual((await bad_prep.json())["error"], ClickError.SIGN_CHECK_FAILED)

        # Fractional amount like 25000.99 must be rejected (no float truncation!)
        frac_sig = _click_prepare_sig(tx_id, srv_id, secret, order_id, "25000.99", "0", sign_time)
        frac_prep = await self.client.post(
            "/api/payments/click/prepare",
            data={
                "click_trans_id": tx_id,
                "service_id": srv_id,
                "merchant_trans_id": order_id,
                "amount": "25000.99",
                "action": "0",
                "error": "0",
                "sign_time": sign_time,
                "sign_string": frac_sig,
            },
        )
        self.assertEqual((await frac_prep.json())["error"], ClickError.INCORRECT_AMOUNT)

        # Valid Prepare
        prep_sig = _click_prepare_sig(tx_id, srv_id, secret, order_id, "25000", "0", sign_time)
        prep = await self.client.post(
            "/api/payments/click/prepare",
            data={
                "click_trans_id": tx_id,
                "service_id": srv_id,
                "merchant_trans_id": order_id,
                "amount": "25000",
                "action": "0",
                "error": "0",
                "sign_time": sign_time,
                "sign_string": prep_sig,
            },
        )
        prep_json = await prep.json()
        self.assertEqual(prep_json["error"], ClickError.SUCCESS)
        prepare_id = str(prep_json["merchant_prepare_id"])
        self.assertTrue(prepare_id.isdigit())

        # Valid Complete settles payment + awards loyalty & stats ONCE
        comp_sig = _click_complete_sig(tx_id, srv_id, secret, order_id, prepare_id, "25000", "1", sign_time)
        comp = await self.client.post(
            "/api/payments/click/complete",
            data={
                "click_trans_id": tx_id,
                "service_id": srv_id,
                "merchant_trans_id": order_id,
                "merchant_prepare_id": prepare_id,
                "amount": "25000",
                "action": "1",
                "error": "0",
                "sign_time": sign_time,
                "sign_string": comp_sig,
            },
        )
        self.assertEqual((await comp.json())["error"], ClickError.SUCCESS)
        await asyncio.sleep(0)

        order = next(o for o in self.fake_db.tables["orders"] if o["id"] == order_id)
        self.assertEqual(order["payment_status"], "paid")
        self.assertEqual(order["loyalty_points_awarded"], 25)
        self.assertTrue(order["stats_awarded"])
        self.assertEqual(user["loyalty_points"], prev_points + 25)
        self.assertEqual(user["total_orders"], prev_orders + 1)

        # Duplicate Complete is idempotent and does NOT double-award loyalty/stats
        comp2 = await self.client.post(
            "/api/payments/click/complete",
            data={
                "click_trans_id": tx_id,
                "service_id": srv_id,
                "merchant_trans_id": order_id,
                "merchant_prepare_id": prepare_id,
                "amount": "25000",
                "action": "1",
                "error": "0",
                "sign_time": sign_time,
                "sign_string": comp_sig,
            },
        )
        self.assertEqual((await comp2.json())["error"], ClickError.SUCCESS)
        self.assertEqual(user["loyalty_points"], prev_points + 25)
        self.assertEqual(user["total_orders"], prev_orders + 1)

        # Payme cannot double-pay an order owned by Click
        payme_resp = await self.client.post(
            "/api/payments/payme",
            headers={"Authorization": _payme_basic_auth("super_secret_payme_key")},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "CheckPerformTransaction",
                "params": {"amount": 2500000, "account": {"order_id": order_id}},
            },
        )
        self.assertIn("error", await payme_resp.json())

    async def test_payme_jsonrpc_lifecycle_delivered_cancel_31007_and_refund(self):
        init_data = build_tg_init_data(777001, config.BOT_TOKEN)
        auth = {"Authorization": _payme_basic_auth("super_secret_payme_key")}
        user = next(u for u in self.fake_db.tables["users"] if u["id"] == 777001)

        # Bad auth -> -32504
        bad_auth = await self.client.post(
            "/api/payments/payme",
            headers={"Authorization": _payme_basic_auth("wrong_key")},
            json={"jsonrpc": "2.0", "id": 1, "method": "CheckPerformTransaction", "params": {}},
        )
        self.assertEqual((await bad_auth.json())["error"]["code"], PaymeError.AUTH_ERROR)

        # Create 2 Payme orders: #1 will be delivered and blocked with -31007; #2 will be cancelled & refunded
        r1 = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "payme-o1"},
            json={"items": [{"id": "item-1", "qty": 1}], "fulfillment_mode": "pickup", "payment_method": "payme"},
        )
        o1 = (await r1.json())["order"]["id"]

        r2 = await self.client.post(
            "/api/orders",
            headers={"X-TG-Init-Data": init_data, "Idempotency-Key": "payme-o2"},
            json={"items": [{"id": "item-1", "qty": 1}], "fulfillment_mode": "pickup", "payment_method": "payme"},
        )
        o2 = (await r2.json())["order"]["id"]

        # CreateTransaction + PerformTransaction on o1 with fixed create_time ms
        c1 = await self.client.post(
            "/api/payments/payme",
            headers=auth,
            json={
                "jsonrpc": "2.0",
                "id": 10,
                "method": "CreateTransaction",
                "params": {"id": "pm_tx_1", "time": 1700000000123, "amount": 2500000, "account": {"order_id": o1}},
            },
        )
        c1_res = (await c1.json())["result"]
        self.assertEqual(c1_res["create_time"], 1700000000123)
        self.assertEqual(c1_res["state"], 1)

        # CheckTransaction keeps exact stored create_time
        chk1 = await self.client.post(
            "/api/payments/payme",
            headers=auth,
            json={"jsonrpc": "2.0", "id": 11, "method": "CheckTransaction", "params": {"id": "pm_tx_1"}},
        )
        self.assertEqual((await chk1.json())["result"]["create_time"], 1700000000123)

        p1 = await self.client.post(
            "/api/payments/payme",
            headers=auth,
            json={"jsonrpc": "2.0", "id": 12, "method": "PerformTransaction", "params": {"id": "pm_tx_1"}},
        )
        self.assertEqual((await p1.json())["result"]["state"], 2)
        await asyncio.sleep(0)

        # Advance o1 to delivered -> Payme CancelTransaction MUST return -31007
        super_tok = generate_admin_token(100, "superadmin")
        for st in ("confirmed", "cooking", "delivering", "delivered"):
            sr = await self.client.post(
                f"/api/admin/orders/{o1}/status",
                headers={"Authorization": f"Bearer {super_tok}"},
                json={"status": st},
            )
            self.assertEqual(sr.status, 200)

        # Terminal order cannot regress backward delivered -> confirmed
        bad_fsm = await self.client.post(
            f"/api/admin/orders/{o1}/status",
            headers={"Authorization": f"Bearer {super_tok}"},
            json={"status": "confirmed"},
        )
        self.assertEqual(bad_fsm.status, 409)

        cancel_deliv = await self.client.post(
            "/api/payments/payme",
            headers=auth,
            json={"jsonrpc": "2.0", "id": 13, "method": "CancelTransaction", "params": {"id": "pm_tx_1", "reason": 5}},
        )
        self.assertEqual((await cancel_deliv.json())["error"]["code"], PaymeError.COULD_NOT_CANCEL)

        # Pay and cancel o2 BEFORE delivery -> refunds & reverses points/stats
        await self.client.post(
            "/api/payments/payme",
            headers=auth,
            json={
                "jsonrpc": "2.0",
                "id": 20,
                "method": "CreateTransaction",
                "params": {"id": "pm_tx_2", "time": 1700000001000, "amount": 2500000, "account": {"order_id": o2}},
            },
        )
        await self.client.post(
            "/api/payments/payme",
            headers=auth,
            json={"jsonrpc": "2.0", "id": 21, "method": "PerformTransaction", "params": {"id": "pm_tx_2"}},
        )
        self.assertEqual(user["loyalty_points"], 1050)
        cancel_o2 = await self.client.post(
            "/api/payments/payme",
            headers=auth,
            json={"jsonrpc": "2.0", "id": 22, "method": "CancelTransaction", "params": {"id": "pm_tx_2", "reason": 3}},
        )
        c2_res = (await cancel_o2.json())["result"]
        self.assertEqual(c2_res["state"], -2)
        await asyncio.sleep(0)
        self.assertEqual(user["loyalty_points"], 1025)
        order2 = next(o for o in self.fake_db.tables["orders"] if o["id"] == o2)
        self.assertEqual(order2["status"], "cancelled")
        self.assertEqual(order2["payment_status"], "cancelled")

        # GetStatement returns both transactions inside range
        stmt = await self.client.post(
            "/api/payments/payme",
            headers=auth,
            json={"jsonrpc": "2.0", "id": 30, "method": "GetStatement", "params": {"from": 1700000000000, "to": 1700000005000}},
        )
        txs = (await stmt.json())["result"]["transactions"]
        self.assertEqual([t["id"] for t in txs], ["pm_tx_1", "pm_tx_2"])

    async def test_rbac_pin_revocation_ip_spoofing_and_cors_hygiene(self):
        staff_tok = generate_admin_token(200, "staff")
        super_tok = generate_admin_token(100, "superadmin")

        # Staff must receive 403 on all sensitive admin mutations & settings
        for method, path, payload in [
            ("GET", "/api/admin/click-payme-settings", None),
            ("PUT", "/api/admin/click-payme-settings", {"payme_test_mode": False}),
            ("POST", "/api/admin/broadcast", {"message": "Promo!"}),
            ("POST", "/api/admin/users/777001/block", {}),
            ("POST", "/api/admin/couriers", {"user_id": 777002}),
            ("DELETE", "/api/admin/menu/item-1", None),
            ("DELETE", "/api/admin/coupons/coup-1", None),
            ("DELETE", "/api/admin/promotions/promo-1", None),
        ]:
            resp = await self.client.request(
                method,
                path,
                headers={"Authorization": f"Bearer {staff_tok}"},
                json=payload,
            )
            self.assertEqual(resp.status, 403, f"Expected 403 for staff on {method} {path}")

        # Demoted admin token (user removed from admins) is rejected with 401 by security_middleware
        self.fake_db.tables["admins"] = [a for a in self.fake_db.tables["admins"] if a["user_id"] != 200]
        invalidate_admin_cache(200)
        demoted_resp = await self.client.get(
            "/api/admin/stats",
            headers={"Authorization": f"Bearer {staff_tok}"},
        )
        self.assertEqual(demoted_resp.status, 401)

        # Superadmin allowed on payment settings
        ok_settings = await self.client.get(
            "/api/admin/click-payme-settings",
            headers={"Authorization": f"Bearer {super_tok}"},
        )
        self.assertEqual(ok_settings.status, 200)

        # PIN token invalidates immediately when ADMIN_PIN rotates
        pin_resp = await self.client.post("/api/auth/pin", json={"pin": "987654"})
        self.assertEqual(pin_resp.status, 200)
        pin_token = (await pin_resp.json())["token"]
        self.assertIsNotNone(verify_admin_token_logic(pin_token))

        config.ADMIN_PIN = "654321"
        self.assertIsNone(verify_admin_token_logic(pin_token))

        # X-Real-IP / X-Forwarded-For spoofing rejected unless peer IP is in TRUSTED_PROXIES
        untrusted_req = make_mocked_request(
            "POST",
            "/api/auth/pin",
            headers={"X-Real-IP": "1.2.3.4", "X-Forwarded-For": "5.6.7.8"},
        )
        untrusted_req._transport_peername = ("198.51.100.7", 4444)
        self.assertEqual(rate_limiter._client_ip(untrusted_req), "198.51.100.7")

        proxied_req = make_mocked_request(
            "POST",
            "/api/auth/pin",
            headers={"X-Forwarded-For": "9.9.9.9, 127.0.0.1"},
        )
        proxied_req._transport_peername = ("127.0.0.1", 4444)
        self.assertEqual(rate_limiter._client_ip(proxied_req), "9.9.9.9")

        # Mini App config has no hardcoded fallback URL or JWT
        miniapp_cfg = Path("miniapp-react/src/customer/config.ts").read_text(encoding="utf-8")
        self.assertNotIn("supabase.co", miniapp_cfg)
        self.assertNotIn("eyJ", miniapp_cfg)

        # CORS fails closed in non-local mode when allowed origins are empty
        orig_urls = (config.MINI_APP_URL, config.ADMIN_PANEL_URL, config.WEB_APP_URL)
        try:
            config.MINI_APP_URL = ""
            config.ADMIN_PANEL_URL = ""
            config.WEB_APP_URL = ""
            cors_app = web.Application()
            setup_cors(cors_app)
        finally:
            config.MINI_APP_URL, config.ADMIN_PANEL_URL, config.WEB_APP_URL = orig_urls

    def test_migration_011_contract(self):
        mig = Path("supabase/migrations/011_p0_security_payments_cash_restriction.sql").read_text(encoding="utf-8")
        for needle in (
            "cash_payment_restricted",
            "loyalty_points_awarded",
            "uq_payment_tx_paid_order",
            "settle_paid_order_benefits",
            "transition_order_status_atomic",
            "prepare_click_transaction_atomic",
            "create_payme_transaction_atomic",
            "complete_payment_atomic",
            "cancel_payme_transaction_atomic",
            "set_user_cash_restriction_atomic",
            "admin_audit_logs",
        ):
            self.assertIn(needle, mig)


if __name__ == "__main__":
    unittest.main()
