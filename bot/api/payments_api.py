import asyncio
import html
import logging
from aiohttp import web
from bot.api.router import get_verified_user_id, require_admin_role, routes
from bot.api.security import get_app_bot
from bot.config import config
from bot.database import db
from bot.services.payment_service import ClickError, PaymentService
from bot.utils.orders import clean_order_id as _clean_order_id

logger = logging.getLogger(__name__)


async def _parse_request_data(request: web.Request) -> dict:
    content_type = request.content_type or ""
    if "application/json" in content_type:
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    elif "form" in content_type:
        try:
            post_data = await request.post()
            return dict(post_data)
        except Exception:
            return {}
    else:
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except Exception:
            try:
                post_data = await request.post()
                return dict(post_data)
            except Exception:
                return {}


async def _notify_payment_success(app: web.Application, order: dict, provider: str, amount: int):
    bot = get_app_bot(app)
    if not bot or not order:
        return

    order_id = order.get("id")
    user_id = order.get("user_id")
    provider_name = "Click" if provider == "click" else "Payme"

    if config.ADMIN_CHAT_ID:
        admin_text = (
            f"💰 <b>To'lov qabul qilindi ({provider_name})!</b>\n\n"
            f"🔖 Buyurtma: <b>#{html.escape(str(order_id))}</b>\n"
            f"💵 Summa: <b>{amount:,} so'm</b>\n"
            f"✅ Holat: <b>To'langan</b>\n\n"
            f"Oshxona buyurtmani tayyorlashni boshlashi mumkin."
        )
        try:
            await bot.send_message(config.ADMIN_CHAT_ID, admin_text, parse_mode="HTML")
        except Exception as e:
            logger.error(f"Adminga to'lov xabarini yuborishda xato: {e}")

    if user_id and int(user_id) > 0:
        customer_text = (
            f"🎉 <b>To'lovingiz muvaffaqiyatli qabul qilindi!</b>\n\n"
            f"🔖 Buyurtma: <b>#{html.escape(str(order_id))}</b>\n"
            f"💳 To'lov usuli: <b>{provider_name}</b>\n"
            f"💵 To'langan summa: <b>{amount:,} so'm</b>\n\n"
            f"Buyurtmangiz tayyorlanishga yuborildi. Rahmat!"
        )
        try:
            await bot.send_message(user_id, customer_text, parse_mode="HTML")
        except Exception as e:
            logger.warning(f"Mijozga ({user_id}) to'lov xabarini yuborishda xato: {e}")


async def _notify_payment_refunded(app: web.Application, order: dict, provider: str, amount: int):
    bot = get_app_bot(app)
    if not bot or not order:
        return

    order_id = order.get("id")
    user_id = order.get("user_id")
    provider_name = "Click" if provider == "click" else "Payme"

    if config.ADMIN_CHAT_ID:
        admin_text = (
            f"⚠️ <b>To'lov bekor qilindi / qaytarildi ({provider_name})!</b>\n\n"
            f"🔖 Buyurtma: <b>#{html.escape(str(order_id))}</b>\n"
            f"💵 Summa: <b>{amount:,} so'm</b>\n"
            f"🛑 Buyurtma avtomatik ravishda <b>bekor qilindi</b>. Oshxonaga tayyorlashni to'xtating!"
        )
        try:
            await bot.send_message(config.ADMIN_CHAT_ID, admin_text, parse_mode="HTML")
        except Exception as e:
            logger.error("Adminga refund xabarini yuborishda xato: %s", e)

    if user_id and int(user_id) > 0:
        customer_text = (
            f"↩️ <b>To'lovingiz bekor qilindi ({provider_name})</b>\n\n"
            f"🔖 Buyurtma: <b>#{html.escape(str(order_id))}</b>\n"
            f"💵 Summa: <b>{amount:,} so'm</b>\n\n"
            f"Mablag' qaytarilishi munosabati bilan buyurtma bekor qilindi."
        )
        try:
            await bot.send_message(user_id, customer_text, parse_mode="HTML")
        except Exception as e:
            logger.warning("Mijozga (%s) refund xabarini yuborishda xato: %s", user_id, e)


# ─── CLICK WEBHOOKS ─────────────────────────────────────────────────────────

@routes.post("/api/payments/click/prepare")
async def click_prepare_endpoint(request: web.Request):
    try:
        data = await _parse_request_data(request)
        logger.info(f"Click Prepare so'rovi olindi: {data.get('click_trans_id')}, order: {data.get('merchant_trans_id')}")
        resp = await PaymentService.process_click_prepare(data)
        return web.json_response(resp)
    except Exception as e:
        logger.exception(f"Click Prepare xatolik: {e}")
        return web.json_response({
            "error": ClickError.UPDATE_FAILED,
            "error_note": "Internal server error",
        })


@routes.post("/api/payments/click/complete")
async def click_complete_endpoint(request: web.Request):
    try:
        data = await _parse_request_data(request)
        logger.info(f"Click Complete so'rovi olindi: {data.get('click_trans_id')}, order: {data.get('merchant_trans_id')}")
        resp, paid_order = await PaymentService.process_click_complete(data)

        if paid_order and resp.get("error") == ClickError.SUCCESS:
            amount = int(float(paid_order.get("total", 0)))
            asyncio.create_task(_notify_payment_success(request.app, paid_order, "click", amount))

        return web.json_response(resp)
    except Exception as e:
        logger.exception(f"Click Complete xatolik: {e}")
        return web.json_response({
            "error": ClickError.UPDATE_FAILED,
            "error_note": "Internal server error",
        })


# ─── PAYME WEBHOOK (JSON-RPC 2.0) ───────────────────────────────────────────

@routes.post("/api/payments/payme")
async def payme_endpoint(request: web.Request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "Parse error"},
        })

    if not isinstance(payload, dict):
        return web.json_response({
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request"},
        })

    auth_header = request.headers.get("Authorization", "")
    try:
        resp, paid_order, refunded_order = await PaymentService.process_payme_rpc_detailed(payload, auth_header)

        if paid_order and "result" in resp:
            amount = int(float(paid_order.get("total", 0)))
            asyncio.create_task(_notify_payment_success(request.app, paid_order, "payme", amount))
        if refunded_order and "result" in resp:
            amount = int(float(refunded_order.get("total", 0)))
            asyncio.create_task(_notify_payment_refunded(request.app, refunded_order, "payme", amount))

        return web.json_response(resp)
    except Exception as e:
        logger.exception(f"Payme endpoint xatolik: {e}")
        return web.json_response({
            "jsonrpc": "2.0",
            "id": payload.get("id"),
            "error": {"code": -32400, "message": "Could not perform operation"},
        })


# ─── CUSTOMER TO'LOV HAVOLASI & STATUS ENDPOINTS ─────────────────────────────

@routes.get("/api/order/{id}/payment-link")
async def get_payment_link_endpoint(request: web.Request):
    user_id = get_verified_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)

    order_id = _clean_order_id(request.match_info.get("id", ""))
    provider = request.query.get("provider", "click").lower().strip()
    if provider not in ("click", "payme"):
        return web.json_response({"error": "Noto'g'ri to'lov provayderi (click yoki payme bo'lishi kerak)"}, status=400)

    order = await db.get_order_by_id(order_id)
    if not order:
        return web.json_response({"error": "Buyurtma topilmadi"}, status=404)

    if int(order.get("user_id", 0)) != int(user_id):
        return web.json_response({"error": "Bu buyurtma sizga tegishli emas"}, status=403)

    if order.get("status") == "cancelled":
        return web.json_response({"error": "Buyurtma bekor qilingan"}, status=400)

    if order.get("payment_status") == "paid":
        return web.json_response({"error": "Buyurtma uchun to'lov allaqachon to'langan", "status": "paid"}, status=400)

    order_method = str(order.get("payment_method") or "cash").lower().strip()
    if provider != order_method:
        return web.json_response(
            {"error": f"Bu buyurtma uchun faqat tanlangan to'lov usuli ({order_method}) ishlatiladi"},
            status=400,
        )

    total = int(float(order.get("total", 0)))
    if total <= 0:
        return web.json_response({"error": "Buyurtma summasi 0 so'm — onlayn to'lov talab etilmaydi"}, status=400)

    return_url = f"{config.MINI_APP_URL}?order_id={order['id']}"
    payment_url = await PaymentService.generate_payment_url(order["id"], provider, total, return_url)
    if not payment_url:
        return web.json_response({"error": f"{provider.title()} to'lov tizimi hali sozlanmagan"}, status=503)

    return web.json_response({
        "order_id": order["id"],
        "provider": provider,
        "amount": total,
        "payment_url": payment_url,
    })


@routes.get("/api/order/{id}/payment-status")
async def get_payment_status_endpoint(request: web.Request):
    user_id = get_verified_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)

    order_id = _clean_order_id(request.match_info.get("id", ""))
    order = await db.get_order_by_id(order_id)
    if not order:
        return web.json_response({"error": "Buyurtma topilmadi"}, status=404)

    if int(order.get("user_id", 0)) != int(user_id):
        return web.json_response({"error": "Bu buyurtma sizga tegishli emas"}, status=403)

    return web.json_response({
        "order_id": order["id"],
        "payment_method": order.get("payment_method") or "cash",
        "payment_status": order.get("payment_status") or "pending",
        "payment_confirmed_at": order.get("payment_confirmed_at"),
        "total": int(float(order.get("total", 0))),
    })


# ─── ADMIN SOZLAMALARI: CLICK & PAYME ──────────────────────────────────────

@routes.get("/api/admin/click-payme-settings")
async def get_admin_click_payme_settings(request: web.Request):
    _, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err

    settings = await db.get_click_and_payme_settings()

    def mask_key(k: str) -> str:
        if not k:
            return ""
        if len(k) <= 6:
            return "******"
        return f"{k[:3]}...{k[-3:]}"

    availability = PaymentService.get_provider_availability(settings)
    return web.json_response({
        "click_service_id": settings.get("click_service_id") or "",
        "click_merchant_id": settings.get("click_merchant_id") or "",
        "click_merchant_user_id": settings.get("click_merchant_user_id") or "",
        "click_secret_key_masked": mask_key(settings.get("click_secret_key") or ""),
        "click_is_configured": availability["click"],
        "payme_merchant_id": settings.get("payme_merchant_id") or "",
        "payme_secret_key_masked": mask_key(settings.get("payme_secret_key") or ""),
        "payme_test_mode": settings.get("payme_test_mode", True),
        "payme_is_configured": availability["payme"],
    })


@routes.put("/api/admin/click-payme-settings")
async def update_admin_click_payme_settings(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err

    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    if not isinstance(data, dict):
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    updates = {}

    if "click_service_id" in data:
        updates["click_service_id"] = str(data["click_service_id"] or "").strip()
    if "click_merchant_id" in data:
        updates["click_merchant_id"] = str(data["click_merchant_id"] or "").strip()
    if "click_secret_key" in data and data["click_secret_key"]:
        updates["click_secret_key"] = str(data["click_secret_key"] or "").strip()
    if "click_merchant_user_id" in data:
        updates["click_merchant_user_id"] = str(data["click_merchant_user_id"] or "").strip()

    if "payme_merchant_id" in data:
        updates["payme_merchant_id"] = str(data["payme_merchant_id"] or "").strip()
    if "payme_secret_key" in data and data["payme_secret_key"]:
        updates["payme_secret_key"] = str(data["payme_secret_key"] or "").strip()
    if "payme_test_mode" in data:
        updates["payme_test_mode"] = bool(data["payme_test_mode"])

    if updates:
        try:
            updated_rows = await db._update_rows(
                "system_settings",
                updates,
                {"id": "foodcity_bot"},
            )
            if not updated_rows:
                return web.json_response({"error": "Tizim sozlamalari qatori topilmadi"}, status=404)
            db.invalidate_settings_cache()
            await db.log_admin_audit(
                int((payload or {}).get("id") or 0),
                str((payload or {}).get("role") or "superadmin"),
                "update_click_payme_settings",
                "system_settings",
                "foodcity_bot",
                {"updated_fields": sorted(updates.keys())},
            )
            return web.json_response({"success": True, "message": "To'lov sozlamalari yangilandi"})
        except Exception as e:
            logger.error(f"update_admin_click_payme_settings failed: {e}")
            return web.json_response({"error": "Sozlamalarni saqlab bo'lmadi"}, status=500)

    return web.json_response({"success": True})
