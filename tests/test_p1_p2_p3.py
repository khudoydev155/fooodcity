"""
P1 / P2 / P3 remediation verification tests for GUSTO / Food City.

Covers:
1. Broadcast HTML sanitization, per-attempt rate pacing across 403s, 403 bot_blocked cleanup,
   and broadcast_jobs checkpointing + admin endpoints.
2. Mini App unverified phone persistence without stamping phone_verified_at & active cash cap.
3. Unauthenticated web quote promo gating & Haversine delivery zone / branch min-order enforcement.
4. Delivery-only rating integrity, rating presence in order status, and duplicate rating 409.
5. Admin menu category 400/404 handling & pickup order courier-assignment rejection.
6. ImageService upload-before-archive ordering, upload rollback, DB rollback, and item deletion cleanup.
7. Coupon toggle/edit via PUT/PATCH & FK 409 on used coupon delete.
8. SQL-aggregated admin stats, analytics, and /api/admin/orders/counts.
9. Blocked web user profile 403, PostgresFSMStorage state/data persistence, /health & /ready & /live,
   SLA stale-order watchdog query, and GUSTO config naming.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.fsm.storage.base import StorageKey
from aiogram.methods import SendMessage
from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from bot.api import promo_api, router, web_api  # noqa: F401
from bot.api.router import routes
from bot.api.security import (
    BOT_APP_KEY,
    generate_admin_token,
    generate_web_customer_token,
    security_middleware,
)
from bot.bot import health, live_health
from bot.config import config
from bot.database import db
from bot.fsm_storage import PostgresFSMStorage
from bot.middlewares.auth import invalidate_admin_cache
from bot.services.image_service import ImageService, ImageServiceError
from bot.utils.broadcast import sanitize_telegram_html, send_telegram_broadcast_detailed
from bot.utils.geo import validate_delivery_location_and_min_order
from bot.utils.image_processor import ProcessedImage
from tests.test_phase_b1 import FakePostgres, build_tg_init_data


class P1P2P3RemediationTests(AioHTTPTestCase):
    async def get_application(self) -> web.Application:
        self.fake_db = FakePostgres()
        self._orig_query = db._query
        self._orig_insert_row = db._insert_row
        self._orig_update_rows = db._update_rows
        self._orig_pool = db._pool
        self._orig_storage = db.storage_client

        async def fake_query(statement, params=()):
            return self.fake_db.query(statement, params)

        db._query = fake_query
        db._insert_row = self.fake_db.insert_row
        db._update_rows = self.fake_db.update_rows
        db._pool = self.fake_db
        db._has_order_seq_function = True
        db.invalidate_menu_cache()
        db._categories_cache.clear()
        db.invalidate_settings_cache()
        router._ORDER_IDEMPOTENCY_CACHE.clear()
        web_api._WEB_ORDER_IDEMPOTENCY_CACHE.clear()

        self._orig_cfg = {
            "BOT_TOKEN": config.BOT_TOKEN,
            "WEB_JWT_SECRET": config.WEB_JWT_SECRET,
            "ADMIN_PIN": config.ADMIN_PIN,
            "WEB_APP_URL": config.WEB_APP_URL,
            "MINI_APP_URL": config.MINI_APP_URL,
            "PUBLIC_BRANCHES_JSON": config.PUBLIC_BRANCHES_JSON,
        }
        config.BOT_TOKEN = "123456:TEST_BOT_TOKEN_FOR_P1_TESTS"
        config.WEB_JWT_SECRET = "test-web-jwt-secret-key-32bytes!"
        config.ADMIN_PIN = "987654"
        config.WEB_APP_URL = "https://web.fooodcity.test"
        config.MINI_APP_URL = "https://mini.fooodcity.test/index.html"

        self.fake_db.tables["admins"] = [
            {"user_id": 100, "role": "superadmin"},
            {"user_id": 200, "role": "staff"},
        ]
        invalidate_admin_cache(100)
        invalidate_admin_cache(200)

        app = web.Application(middlewares=[security_middleware])
        app[BOT_APP_KEY] = AsyncMock()
        app.add_routes(routes)
        app.router.add_get("/health", health)
        app.router.add_get("/ready", health)
        app.router.add_get("/live", live_health)
        return app

    async def tearDownAsync(self) -> None:
        for k, v in self._orig_cfg.items():
            setattr(config, k, v)
        db._query = self._orig_query
        db._insert_row = self._orig_insert_row
        db._update_rows = self._orig_update_rows
        db._pool = self._orig_pool
        db.storage_client = self._orig_storage
        await super().tearDownAsync()

    async def test_broadcast_sanitizer_pacing_403_cleanup_and_job_status(self):
        # Sanitizes script/unsafe attributes while keeping supported Telegram HTML tags
        raw = '<b>Aksiya!</b> <script>alert(1)</script> <a href="javascript:evil()">bad</a> <a href="https://t.me/gusto">link</a>'
        clean = sanitize_telegram_html(raw)
        self.assertIn("<b>Aksiya!</b>", clean)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", clean)
        self.assertIn("&lt;a href=", clean)
        self.assertIn('<a href="https://t.me/gusto">link</a>', clean)

        # Seed 3 active TG users: 1 blocked (403), 1 rate-limited once (RetryAfter), 1 clean
        self.fake_db.tables["users"].append(
            {"id": 777003, "username": "u3", "full_name": "U3", "is_blocked": False, "bot_blocked": False}
        )
        fake_bot = AsyncMock()
        method = SendMessage(chat_id=777001, text="hi")
        retry_calls: dict[int, int] = {}

        async def send_side_effect(uid, text, parse_mode=None):
            if uid == 777001:
                raise TelegramForbiddenError(method=method, message="Forbidden: bot was blocked by the user")
            if uid == 777002 and retry_calls.get(uid, 0) == 0:
                retry_calls[uid] = 1
                raise TelegramRetryAfter(method=method, message="Too Many Requests", retry_after=0)
            return None

        fake_bot.send_message.side_effect = send_side_effect

        with patch("bot.utils.broadcast.asyncio.sleep", new=AsyncMock()) as sleep_mock:
            result = await send_telegram_broadcast_detailed(fake_bot, "<b>Salom</b>", created_by=100, batch_size=2)

        self.assertEqual(result["total"], 3)
        self.assertEqual(result["blocked"], 1)
        self.assertEqual(result["sent"], 2)
        self.assertEqual(result["failed"], 0)
        # Batch sleep happened after 2 attempts even though 1 was a 403 blocked user
        self.assertGreaterEqual(sleep_mock.await_count, 2)

        u1 = next(u for u in self.fake_db.tables["users"] if u["id"] == 777001)
        self.assertTrue(u1["bot_blocked"])
        # Subsequent fetch excludes bot_blocked user
        remaining_ids = await db.get_all_active_user_ids()
        self.assertNotIn(777001, remaining_ids)

        # Broadcast job record & admin endpoints
        self.assertEqual(len(self.fake_db.tables["broadcast_jobs"]), 1)
        self.assertEqual(self.fake_db.tables["broadcast_jobs"][0]["status"], "completed")
        staff_tok = generate_admin_token(200, "staff")
        super_tok = generate_admin_token(100, "superadmin")
        s_resp = await self.client.get("/api/admin/broadcast/status", headers={"Authorization": f"Bearer {staff_tok}"})
        self.assertEqual(s_resp.status, 403)
        ok_resp = await self.client.get("/api/admin/broadcast/status", headers={"Authorization": f"Bearer {super_tok}"})
        self.assertEqual(ok_resp.status, 200)
        jobs = await ok_resp.json()
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["sent_count"], 2)

    async def test_unverified_miniapp_phone_stays_unverified_and_caps_active_cash_orders(self):
        # Insert unverified Telegram user 888001
        self.fake_db.tables["users"].append(
            {
                "id": 888001,
                "username": "unver",
                "full_name": "Unverified",
                "phone": None,
                "phone_verified_at": None,
                "loyalty_points": 0,
                "is_blocked": False,
                "bot_blocked": False,
                "cash_payment_restricted": False,
            }
        )
        headers = {"X-TG-Init-Data": build_tg_init_data(888001, config.BOT_TOKEN, first_name="Unverified")}

        # Order 1 & Order 2 succeed, phone stored WITHOUT setting phone_verified_at
        for idx in (1, 2):
            resp = await self.client.post(
                "/api/orders",
                headers={**headers, "Idempotency-Key": f"unv-cash-{idx}"},
                json={
                    "items": [{"id": "item-1", "qty": 1}],
                    "fulfillment_mode": "pickup",
                    "phone": "+998901112233",
                    "payment_method": "cash",
                },
            )
            self.assertEqual(resp.status, 200)

        user_row = next(u for u in self.fake_db.tables["users"] if u["id"] == 888001)
        self.assertEqual(user_row["phone"], "+998901112233")
        self.assertIsNone(user_row["phone_verified_at"])

        # Third simultaneous active cash order is blocked with PHONE_VERIFICATION_REQUIRED (default cap=2)
        blocked = await self.client.post(
            "/api/orders",
            headers={**headers, "Idempotency-Key": "unv-cash-3"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "phone": "+998901112233",
                "payment_method": "cash",
            },
        )
        self.assertEqual(blocked.status, 403)
        blocked_body = await blocked.json()
        self.assertEqual(blocked_body.get("code"), "PHONE_VERIFICATION_REQUIRED")

    async def test_web_quote_coupon_gating_and_delivery_zone_min_order_enforcement(self):
        # 1. Unauthenticated /api/web/quote gates promo code enumeration
        unauth_q = await self.client.post(
            "/api/web/quote",
            json={"items": [{"id": "item-1", "qty": 2}], "fulfillment_mode": "pickup", "coupon_code": "FOOD10"},
        )
        self.assertEqual(unauth_q.status, 200)
        unauth_data = await unauth_q.json()
        self.assertFalse(unauth_data["coupon_valid"])
        self.assertEqual(unauth_data["coupon_discount"], 0)
        self.assertIsNotNone(unauth_data["coupon_error"])

        # Authenticated web user applies FOOD10 cleanly
        tok = generate_web_customer_token(777001, "+998901234567")
        auth_q = await self.client.post(
            "/api/web/quote",
            headers={"Authorization": f"Bearer {tok}"},
            json={"items": [{"id": "item-1", "qty": 2}], "fulfillment_mode": "pickup", "coupon_code": "FOOD10"},
        )
        self.assertEqual(auth_q.status, 200)
        auth_data = await auth_q.json()
        self.assertTrue(auth_data["coupon_valid"])
        self.assertEqual(auth_data["coupon_discount"], 5000)

        # 2. Geofence & min_order_amount unit and API checks
        branches = [
            {
                "id": "br-1",
                "name_uz": "Chorsu",
                "latitude": 41.3267,
                "longitude": 69.2345,
                "radius_km": 5,
                "min_order_amount": 40000,
                "delivery_available": True,
            }
        ]
        # Inside zone & above min order
        loc_ok, err_ok = validate_delivery_location_and_min_order(branches, {"lat": 41.327, "lon": 69.24}, 50000)
        self.assertIsNone(err_ok)
        self.assertIn("lat", loc_ok)
        # Outside radius (Samarkand)
        _, err_far = validate_delivery_location_and_min_order(branches, {"lat": 39.6542, "lon": 66.9597}, 50000)
        self.assertIsNotNone(err_far)
        # Below min order
        _, err_min = validate_delivery_location_and_min_order(branches, {"lat": 41.327, "lon": 69.24}, 25000)
        self.assertIsNotNone(err_min)

        # Verify /api/orders and /api/web/orders enforce PUBLIC_BRANCHES_JSON
        branches_json = '[{"id":"br-1","name_uz":"Chorsu","latitude":41.3267,"longitude":69.2345,"radius_km":5,"min_order_amount":40000,"delivery_available":true}]'
        with patch.object(config, "PUBLIC_BRANCHES_JSON", branches_json):
            far_resp = await self.client.post(
                "/api/web/orders",
                headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": "geo-far-1"},
                json={
                    "items": [{"id": "item-1", "qty": 2}],
                    "fulfillment_mode": "delivery",
                    "delivery_address": "Samarqand Registon maydoni 1",
                    "location": {"lat": 39.6542, "lon": 66.9597},
                    "payment_method": "cash",
                },
            )
            self.assertEqual(far_resp.status, 400)

            min_resp = await self.client.post(
                "/api/orders",
                headers={"X-TG-Init-Data": build_tg_init_data(777001, config.BOT_TOKEN), "Idempotency-Key": "geo-min-1"},
                json={
                    "items": [{"id": "item-1", "qty": 1}],
                    "fulfillment_mode": "delivery",
                    "delivery_address": "Chorsu ko'chasi 12",
                    "location": {"lat": 41.327, "lon": 69.24},
                    "phone": "+998901234567",
                    "payment_method": "cash",
                },
            )
            self.assertEqual(min_resp.status, 400)

    async def test_miniapp_rating_status_presence_and_delivered_gate(self):
        headers = {"X-TG-Init-Data": build_tg_init_data(777001, config.BOT_TOKEN)}
        create_resp = await self.client.post(
            "/api/orders",
            headers={**headers, "Idempotency-Key": "rate-ord-1"},
            json={
                "items": [{"id": "item-1", "qty": 1}],
                "fulfillment_mode": "pickup",
                "phone": "+998901234567",
                "payment_method": "cash",
            },
        )
        self.assertEqual(create_resp.status, 200)
        oid = (await create_resp.json())["order"]["id"]

        # Uncompleted order -> 409
        r_new = await self.client.post(f"/api/order/{oid}/rate", headers=headers, json={"rating": 5})
        self.assertEqual(r_new.status, 409)

        # Mark delivered -> 200 & returned in /status, duplicate -> 409
        order_row = next(o for o in self.fake_db.tables["orders"] if o["id"] == oid)
        order_row["status"] = "delivered"
        r_ok = await self.client.post(f"/api/order/{oid}/rate", headers=headers, json={"rating": 5})
        self.assertEqual(r_ok.status, 200)
        st_resp = await self.client.get(f"/api/order/{oid}/status", headers=headers)
        self.assertEqual(st_resp.status, 200)
        self.assertEqual((await st_resp.json()).get("rating"), 5)
        r_dup = await self.client.post(f"/api/order/{oid}/rate", headers=headers, json={"rating": 4})
        self.assertEqual(r_dup.status, 409)

    async def test_admin_menu_400_404_pickup_courier_guard_coupon_toggle_and_sql_stats(self):
        super_tok = generate_admin_token(100, "superadmin")
        auth = {"Authorization": f"Bearer {super_tok}"}

        # 1. Invalid UUID category -> 400, Missing valid UUID category -> 404
        bad_uuid = await self.client.post(
            "/api/admin/menu",
            headers=auth,
            json={"category_id": "bad-cat", "name_uz": "Lavash", "price": 30000},
        )
        self.assertEqual(bad_uuid.status, 400)
        missing_uuid = await self.client.post(
            "/api/admin/menu",
            headers=auth,
            json={"category_id": "11111111-1111-4111-8111-000000000099", "name_uz": "Lavash", "price": 30000},
        )
        self.assertEqual(missing_uuid.status, 404)

        # 2. Pickup order cannot have courier assigned -> 400
        tg_headers = {"X-TG-Init-Data": build_tg_init_data(777001, config.BOT_TOKEN)}
        o_pickup = await self.client.post(
            "/api/orders",
            headers={**tg_headers, "Idempotency-Key": "pickup-1"},
            json={"items": [{"id": "item-1", "qty": 1}], "fulfillment_mode": "pickup", "phone": "+998901234567"},
        )
        pickup_id = (await o_pickup.json())["order"]["id"]
        courier_resp = await self.client.post(
            f"/api/admin/orders/{pickup_id}/assign-courier",
            headers=auth,
            json={"courier_id": 777002},
        )
        self.assertEqual(courier_resp.status, 400)

        # 3. Coupon FK 409 on delete when used, plus PUT/PATCH toggle active
        self.fake_db.tables["coupon_usage"].append({"coupon_id": "coup-1", "user_id": 777001, "order_id": pickup_id})
        del_used = await self.client.delete("/api/admin/coupons/coup-1", headers=auth)
        self.assertEqual(del_used.status, 409)
        put_off = await self.client.put("/api/admin/coupons/coup-1", headers=auth, json={"is_active": False})
        self.assertEqual(put_off.status, 200)
        put_body = await put_off.json()
        self.assertFalse(put_body.get("coupon", put_body)["is_active"])
        patch_on = await self.client.patch("/api/admin/coupons/coup-1", headers=auth, json={"is_active": True, "max_uses": 250})
        self.assertEqual(patch_on.status, 200)
        patch_body = await patch_on.json()
        patched_c = patch_body.get("coupon", patch_body)
        self.assertTrue(patched_c["is_active"])
        self.assertEqual(patched_c["max_uses"], 250)

        # 4. SQL stats, analytics & server-side /api/admin/orders/counts
        now_iso = datetime.now(timezone.utc).isoformat()
        self.fake_db.tables["orders"].extend([
            {"id": "261215-701", "user_id": 777001, "status": "delivered", "payment_status": "paid", "total": 50000, "items": [{"name_uz": "Lavash", "qty": 2}], "created_at": now_iso},
            {"id": "261215-702", "user_id": 777002, "status": "cancelled", "payment_status": "paid", "total": 99000, "items": [{"name_uz": "Lavash", "qty": 1}], "created_at": now_iso},
        ])
        stats_resp = await self.client.get("/api/admin/stats", headers=auth)
        self.assertEqual(stats_resp.status, 200)
        stats = await stats_resp.json()
        # Cancelled 99000 is excluded; only paid non-cancelled 50000 counts as revenue
        self.assertEqual(stats["today"]["revenue"], 50000)

        counts_resp = await self.client.get("/api/admin/orders/counts", headers=auth)
        self.assertEqual(counts_resp.status, 200)
        counts_data = await counts_resp.json()
        self.assertEqual(counts_data["by_status"]["delivered"], 1)
        self.assertEqual(counts_data["by_status"]["cancelled"], 1)

        analytics = await db.get_admin_analytics()
        self.assertIn("revenue_chart", analytics)
        self.assertIn("top_items_chart", analytics)
        self.assertEqual(analytics["top_items_chart"]["labels"][0], "Lavash")

    async def test_image_service_upload_before_archive_and_rollback_safety(self):
        db.storage_client = object()
        self.fake_db.tables["menu_items"][0]["product_code"] = "BRG-001"
        prev_row = {
            "id": "img-old",
            "menu_item_id": "item-1",
            "image_url": "https://cdn.example/storage/v1/object/public/menu-images/products/BRG-001/old_main.webp",
            "thumb_url": "https://cdn.example/storage/v1/object/public/menu-images/products/BRG-001/old_thumb.webp",
            "storage_path": "products/BRG-001/old_main.webp",
            "thumb_path": "products/BRG-001/old_thumb.webp",
            "is_active": True,
            "is_deleted": False,
        }
        self.fake_db.tables["menu_item_images"].append(dict(prev_row))

        from types import SimpleNamespace
        processed = ProcessedImage(
            main_bytes=b"main-webp",
            thumb_bytes=b"thumb-webp",
            mime="image/webp",
            dimensions=(800, 600),
            raw_hash="new_raw_hash",
            processed_hash="new_proc_hash",
            main_size=9,
            thumb_size=10,
        )
        valid_res = SimpleNamespace(mime="image/jpeg")

        # Case 1: upload fails on thumb -> new main deleted, old archive_file NOT called
        events: list[str] = []
        del_calls: list[str] = []
        arch_calls: list[str] = []

        async def fail_on_thumb(product_code, data, kind="main", version=""):
            events.append(f"upload:{kind}")
            if kind == "thumb":
                from bot.utils.storage_helper import UploadError
                raise UploadError("storage timeout")
            return f"https://cdn.example/storage/v1/object/public/menu-images/products/{product_code}/{version}_main.webp"

        async def mock_delete(path):
            del_calls.append(path)
            return True

        async def mock_archive(product_code, path):
            events.append(f"archive:{path}")
            arch_calls.append(path)
            return path

        with (
            patch("bot.services.image_service.validate_image", return_value=valid_res),
            patch("bot.services.image_service.process_image", return_value=processed),
            patch("bot.services.image_service.upload_file", side_effect=fail_on_thumb),
            patch("bot.services.image_service.delete_file", side_effect=mock_delete),
            patch("bot.services.image_service.archive_file", side_effect=mock_archive),
        ):
            with self.assertRaises(ImageServiceError):
                await ImageService.upload_product_image("BRG-001", b"raw")

        self.assertEqual(arch_calls, [])
        self.assertEqual(len(del_calls), 2)
        self.assertTrue(self.fake_db.tables["menu_item_images"][0]["is_active"])

        # Case 2: success -> upload completes BEFORE archive_file is invoked
        events.clear()
        del_calls.clear()
        arch_calls.clear()

        async def ok_upload(product_code, data, kind="main", version=""):
            events.append(f"upload:{kind}")
            return f"https://cdn.example/storage/v1/object/public/menu-images/products/{product_code}/{version}_{kind}.webp"

        with (
            patch("bot.services.image_service.validate_image", return_value=valid_res),
            patch("bot.services.image_service.process_image", return_value=processed),
            patch("bot.services.image_service.upload_file", side_effect=ok_upload),
            patch("bot.services.image_service.delete_file", side_effect=mock_delete),
            patch("bot.services.image_service.archive_file", side_effect=mock_archive),
        ):
            res = await ImageService.upload_product_image("BRG-001", b"raw2")

        self.assertIn("old_main.webp", " ".join(arch_calls))
        first_archive_idx = next(i for i, e in enumerate(events) if e.startswith("archive:"))
        last_upload_idx = max(i for i, e in enumerate(events) if e.startswith("upload:"))
        self.assertGreater(first_archive_idx, last_upload_idx)
        self.assertIn("_main.webp", res.main_url)

    async def test_web_blocked_profile_postgres_fsm_sla_and_readiness(self):
        # Blocked web user gets 403 on /api/web/user/profile
        self.fake_db.tables["users"][0]["is_blocked"] = True
        tok = generate_web_customer_token(777001, "+998901234567")
        prof_resp = await self.client.get("/api/web/user/profile", headers={"Authorization": f"Bearer {tok}"})
        self.assertEqual(prof_resp.status, 403)

        # PostgresFSMStorage round-trips state & JSON data
        fsm = PostgresFSMStorage()
        key = StorageKey(bot_id=1, chat_id=777002, user_id=777002)
        await fsm.set_state(key, "MenuWizard:price")
        await fsm.set_data(key, {"name_uz": "Pide", "price": 45000})
        self.assertEqual(await fsm.get_state(key), "MenuWizard:price")
        self.assertEqual((await fsm.get_data(key))["price"], 45000)

        # SLA stale new orders query & alert marking
        old_ts = (datetime.now(timezone.utc) - timedelta(minutes=25)).isoformat()
        self.fake_db.tables["orders"].append(
            {"id": "261215-999", "user_id": 777002, "status": "new", "sla_alerted_at": None, "total": 25000, "created_at": old_ts}
        )
        stale = await db.get_stale_new_orders(threshold_minutes=10)
        self.assertEqual([o["id"] for o in stale], ["261215-999"])
        await db.mark_order_sla_alerted("261215-999")
        self.assertEqual(await db.get_stale_new_orders(threshold_minutes=10), [])

        # /ready & /health report checks JSON & /live stays alive
        live_r = await self.client.get("/live")
        self.assertEqual(live_r.status, 200)
        ready_r = await self.client.get("/ready")
        self.assertEqual(ready_r.status, 200)
        ready_body = await ready_r.json()
        self.assertEqual(ready_body["status"], "ok")
        self.assertTrue(ready_body["checks"]["database"])

        # Standardized GUSTO brand default
        self.assertEqual(config.PUBLIC_SITE_NAME, "GUSTO")
