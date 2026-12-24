import asyncio
import hashlib
import hmac
from html import escape
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import quote, urlparse

from aiohttp import web
from cachetools import TTLCache

from bot.api.security import (
    extract_token,
    generate_admin_token,
    get_app_bot,
    verify_admin_token_logic,
    verify_tg_init_data_user,
)
from bot.config import config, get_public_branches
from bot.database import VALID_ORDER_STATUSES, db, is_user_cash_restricted
from bot.services.otp_service import normalize_uz_phone
from bot.services.payment_service import PaymentService
from bot.utils.broadcast import send_telegram_broadcast_detailed
from bot.utils.geo import validate_delivery_location_and_min_order
from bot.utils.orders import clean_order_id

logger = logging.getLogger(__name__)

routes = web.RouteTableDef()

# initData / Login widget maximal yoshi
INIT_DATA_MAX_AGE = 86400  # 24 soat

# Idempotency cache (2 daqiqa) + per-user in-flight lock (ikki marta bosishdan himoya)
_ORDER_IDEMPOTENCY_CACHE: TTLCache = TTLCache(maxsize=5000, ttl=120)
_USER_CHECKOUT_LOCKS: TTLCache = TTLCache(maxsize=5000, ttl=120)


def _get_user_checkout_lock(user_id: int) -> asyncio.Lock:
    lock = _USER_CHECKOUT_LOCKS.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _USER_CHECKOUT_LOCKS[user_id] = lock
    return lock


_clean_order_id = clean_order_id


def format_admin_order_notification(order: dict, title: str) -> str:
    customer = order.get("users") or {}
    raw_name = order.get("customer_name") or customer.get("full_name") or "Mijoz"
    customer_name = escape(str(raw_name))
    username = str(customer.get("username") or "").strip()
    phone = str(order.get("customer_phone") or order.get("phone") or customer.get("phone") or "").strip()
    phone_text = (
        f'<a href="tel:{quote(phone, safe="+")}">{escape(phone)}</a>'
        if phone
        else "Ulanmagan"
    )
    if username:
        customer_name += f" (@{escape(username.lstrip('@'))})"
    source_tag = " 🌐 [WEB]" if order.get("order_source") == "web" else ""

    address = str(order.get("delivery_address") or "").strip()
    location = order.get("location")
    map_url = ""
    if isinstance(location, dict):
        latitude = location.get("lat", location.get("latitude"))
        longitude = location.get("lon", location.get("longitude"))
        if latitude is not None and longitude is not None:
            try:
                map_url = f"https://maps.google.com/?q={float(latitude)},{float(longitude)}"
            except (TypeError, ValueError):
                map_url = ""
    is_pickup = address.lower() in {"olib ketish", "pickup"}
    if not map_url and address and not is_pickup:
        map_url = f"https://www.google.com/maps/search/?api=1&query={quote(address, safe='')}"
    map_href = escape(map_url, quote=True)
    if address and not is_pickup:
        address_text = f'<a href="{map_href}">{escape(address)}</a>' if map_url else escape(address)
    elif map_url:
        address_text = f'<a href="{map_href}">Joylashuv xaritada</a>'
    else:
        address_text = escape(address or "Ko'rsatilmagan")
    if address and is_pickup:
        address_text = escape(address)

    items = order.get("items") or []
    item_lines = []
    for item in items[:20]:
        name = str(item.get("name_uz") or item.get("name") or "Taom")[:90]
        quantity = max(1, int(item.get("qty") or 1))
        price = int(float(item.get("price") or 0))
        item_lines.append(f"• {escape(name)} × {quantity} — {price * quantity:,} so'm")
    if len(items) > 20:
        item_lines.append(f"… yana {len(items) - 20} ta mahsulot")

    payment_method = order.get("payment_method") or "cash"
    if payment_method == "click":
        payment_status = order.get("payment_status") or "pending"
        payment_label = "Click — to'langan" if payment_status == "paid" else "Click — to'lov kutilmoqda"
    elif payment_method == "payme":
        payment_status = order.get("payment_status") or "pending"
        payment_label = "Payme — to'langan" if payment_status == "paid" else "Payme — to'lov kutilmoqda"
    else:
        payment_label = "Naqd pul"

    subtotal = int(float(order.get("subtotal") or 0))
    delivery_fee = int(float(order.get("delivery_fee") or 0))
    discount = int(float(order.get("discount") or 0))
    total = int(float(order.get("total") or 0))
    note = str(order.get("note") or "").strip()

    return (
        f"{title}{source_tag}\n\n"
        f"🔖 Buyurtma: <b>#{escape(str(order.get('id') or ''))}</b>\n"
        f"👤 Mijoz: {customer_name}\n"
        f"☎️ Aloqa: {phone_text}\n"
        f"📍 Manzil: {address_text}\n\n"
        "<b>🧺 Buyurtma tarkibi:</b>\n"
        + ("\n".join(item_lines) if item_lines else "• Tarkib topilmadi")
        + "\n\n"
        f"Mahsulotlar: {subtotal:,} so'm\n"
        f"Yetkazib berish: {delivery_fee:,} so'm\n"
        + (f"Chegirma: −{discount:,} so'm\n" if discount else "")
        + f"💰 <b>Jami: {total:,} so'm</b>\n"
        + f"💳 To'lov: {escape(payment_label)}"
        + (f"\n📝 Izoh: {escape(note[:500])}" if note else "")
    )


async def _notify_new_order_admin(bot, order_id: str) -> None:
    try:
        if not bot or not config.ADMIN_CHAT_ID:
            return
        order_details = await db.get_order_for_courier_notification(order_id)
        if not order_details:
            logger.warning("New order %s could not be loaded for admin notification", order_id)
            return
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"adm_status_{order_id}_confirmed"),
            InlineKeyboardButton(text="❌ Bekor qilish", callback_data=f"adm_status_{order_id}_cancelled"),
        ]])
        await bot.send_message(
            config.ADMIN_CHAT_ID,
            format_admin_order_notification(order_details, "🔔 <b>Yangi buyurtma!</b>"),
            reply_markup=kb,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception:
        logger.exception("New-order admin notification failed for order %s", order_id)


async def _notify_customer_order_status(bot, order_id: str, new_status: str) -> None:
    try:
        if not bot:
            return
        order = await db.get_order_by_id(order_id)
        if not order or not order.get("user_id"):
            return
        u_id = int(order["user_id"])
        if u_id <= 0:
            return
        clean_id = _clean_order_id(order_id)
        msgs = {
            "confirmed": f"✅ <b>Buyurtmangiz tasdiqlandi!</b>\n\n🔖 <code>#{escape(clean_id)}</code>\n⏱ Taxminan 30-45 daqiqada yetkazamiz",
            "cooking": f"👨‍🍳 <b>Buyurtmangiz tayyorlanmoqda!</b>\n\n🔖 <code>#{escape(clean_id)}</code>\n🍳 Oshpazimiz ishlayapti...",
            "delivering": f"🛵 <b>Kuryer yo'lga chiqdi!</b>\n\n🔖 <code>#{escape(clean_id)}</code>\n📍 Tez orada yetib keladi",
            "delivered": f"✅ <b>Buyurtma yetkazildi!</b>\n\n🔖 <code>#{escape(clean_id)}</code>\n\n⭐ Xizmatimizdan mamnunmisiz?\nBaholang:",
            "cancelled": f"❌ <b>Buyurtma bekor qilindi</b>\n\n🔖 <code>#{escape(clean_id)}</code>\n\nUzr so'raymiz. Qayta buyurtma berish uchun:",
        }
        if new_status not in msgs:
            return

        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
        reply_markup = None
        if new_status == "delivered":
            reply_markup = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⭐⭐⭐⭐⭐ Ajoyib!", callback_data=f"rate_{clean_id}_5")],
                [InlineKeyboardButton(text="👍 Yaxshi", callback_data=f"rate_{clean_id}_4")],
                [InlineKeyboardButton(text="👎 Yomon", callback_data=f"rate_{clean_id}_1")],
            ])
        elif new_status == "cancelled" and config.MINI_APP_URL:
            btn = (
                InlineKeyboardButton(text="🍔 Yangi buyurtma", web_app=WebAppInfo(url=config.MINI_APP_URL))
                if config.MINI_APP_URL.startswith("https://")
                else InlineKeyboardButton(text="🍔 Yangi buyurtma", url=config.MINI_APP_URL)
            )
            reply_markup = InlineKeyboardMarkup(inline_keyboard=[[btn]])

        await bot.send_message(u_id, msgs[new_status], reply_markup=reply_markup, parse_mode="HTML")
    except Exception as e:
        logger.debug("Customer status notification failed for order %s: %s", order_id, e)


def get_verified_user_id(request: web.Request) -> int | None:
    if "tg_user_id" in request:
        return request["tg_user_id"]
    init_data = request.headers.get("X-TG-Init-Data", "")
    if not init_data:
        return None
    return verify_tg_init_data_user(init_data, config.BOT_TOKEN)


async def _read_json_dict(request: web.Request) -> dict | None:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else None
    except Exception:
        return None


@routes.get("/api/menu")
async def get_public_menu(request: web.Request):
    if not db.is_configured:
        raise web.HTTPServiceUnavailable(text="Menu database is not configured")
    try:
        items = await db.get_public_menu()
    except Exception as exc:
        logger.exception("Public menu lookup failed")
        raise web.HTTPServiceUnavailable(text="Menu data is temporarily unavailable") from exc
    return web.json_response(items, headers={"Cache-Control": "public, max-age=30"})


@routes.get("/api/menu/categories")
async def get_categories(request: web.Request):
    if not db.is_configured:
        raise web.HTTPServiceUnavailable(text="Menu database is not configured")
    try:
        cats = await db.get_categories(active_only=True)
    except Exception as exc:
        logger.exception("Public menu category lookup failed")
        raise web.HTTPServiceUnavailable(text="Menu categories are temporarily unavailable") from exc
    public_cats = [
        {k: v for k, v in c.items() if k not in ("created_by", "updated_by", "deleted_at", "is_deleted")}
        for c in cats
    ]
    return web.json_response(public_cats, headers={"Cache-Control": "public, max-age=60"})


@routes.get("/api/payments/methods")
async def get_public_payment_methods(request: web.Request):
    """Returns which payment providers are configured and active."""
    s = await db.get_click_and_payme_settings()
    return web.json_response(
        PaymentService.get_provider_availability(s),
        headers={"Cache-Control": "public, max-age=30"},
    )


@routes.get("/api/user/orders")
async def get_user_orders(request: web.Request):
    user_id = get_verified_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        orders = await db.get_user_orders(user_id, raise_on_error=True)
        return web.json_response(orders)
    except Exception:
        logger.exception("Legacy user orders lookup failed for user %s", user_id)
        return web.json_response({"error": "Buyurtmalarni yuklab bo'lmadi"}, status=503)


@routes.post("/api/user/orders/{order_id}/cancel")
async def cancel_user_order(request: web.Request):
    user_id = get_verified_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)

    order_id = _clean_order_id(request.match_info.get("order_id", ""))
    if not order_id:
        return web.json_response({"error": "Order ID is required"}, status=400)

    try:
        outcome = await db.cancel_customer_order(order_id, user_id)
        if outcome.get("success"):
            return web.json_response(outcome)
        if outcome.get("error") == "not_found":
            return web.json_response({"error": "Buyurtma topilmadi"}, status=404)
        if outcome.get("error") == "paid_online_not_self_cancellable":
            return web.json_response(
                {"error": "To'langan onlayn buyurtmani bekor qilish uchun operator bilan bog'laning."},
                status=409,
            )
        if outcome.get("error") == "not_cancellable":
            return web.json_response(
                {"error": "Faqat yangi buyurtmani bekor qilish mumkin."},
                status=409,
            )
        logger.error("Unexpected customer order cancellation response for order %s: %r", order_id, outcome)
        return web.json_response({"error": "Buyurtmani bekor qilib bo'lmadi"}, status=500)
    except Exception:
        logger.exception("Customer order cancellation failed for order %s", order_id)
        return web.json_response(
            {"error": "Bekor qilish xizmati ishlamadi. Migratsiyalar qo'llanganini tekshiring."},
            status=503,
        )


@routes.get("/api/user/profile")
async def get_user_profile(request: web.Request):
    user_id = get_verified_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        user_row = await db.get_user(int(user_id))
        if user_row:
            cash_restricted, cash_cancelled_count, cash_blocked_until, cash_restricted_reason = is_user_cash_restricted(user_row)
            return web.json_response({
                "loyalty_points": user_row.get("loyalty_points", 0),
                "total_orders": user_row.get("total_orders", 0),
                "total_spent": user_row.get("total_spent", 0),
                "phone_verified": bool(user_row.get("phone") and user_row.get("phone_verified_at")),
                "phone_number": (
                    user_row.get("phone")
                    if user_row.get("phone") and user_row.get("phone_verified_at")
                    else None
                ),
                "cash_restricted": cash_restricted,
                "cash_cancelled_count": cash_cancelled_count,
                "cash_blocked_until": cash_blocked_until,
                "cash_restricted_reason": cash_restricted_reason,
            })
        return web.json_response({
            "loyalty_points": 0,
            "total_orders": 0,
            "total_spent": 0,
            "phone_verified": False,
            "phone_number": None,
            "cash_restricted": False,
            "cash_cancelled_count": 0,
            "cash_blocked_until": None,
            "cash_restricted_reason": None,
        })
    except Exception:
        logger.exception("User profile lookup failed for Telegram user %s", user_id)
        return web.json_response(
            {"error": "Profil ma'lumotlarini hozir yuklab bo'lmadi. Qayta urinib ko'ring."},
            status=503,
        )


@routes.get("/api/order/{order_id}/status")
async def get_order_status(request: web.Request):
    user_id = get_verified_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)

    clean_id = _clean_order_id(request.match_info.get("order_id", ""))
    order = await db.get_order_by_id(clean_id)
    if not order or int(order.get("user_id") or 0) != int(user_id):
        return web.json_response({"error": "Order not found"}, status=404)

    raw_addr = str(order.get("delivery_address") or "").strip().lower()
    fulfillment_mode = order.get("delivery_type") or ("pickup" if raw_addr in {"olib ketish", "pickup"} else "delivery")
    points_used = int(float(order.get("loyalty_points_used") or 0))
    point_value_uzs = max(1, int(getattr(config, "LOYALTY_POINTS_VALUE", 10) or 10))
    payload = {
        field: order.get(field)
        for field in (
            "id",
            "status",
            "created_at",
            "updated_at",
            "payment_method",
            "payment_status",
            "payment_receipt_url",
            "total",
            "rating",
        )
    }
    payload["fulfillment_mode"] = fulfillment_mode
    payload["loyalty_points_used"] = points_used
    payload["loyalty_points_used_uzs"] = points_used * point_value_uzs
    return web.json_response(payload)


@routes.post("/api/order/{order_id}/rate")
async def rate_order_api(request: web.Request):
    user_id = get_verified_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)

    clean_id = _clean_order_id(request.match_info.get("order_id", ""))
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Invalid payload"}, status=400)
    try:
        rating = int(data.get("rating", 0))
    except Exception:
        return web.json_response({"error": "Invalid payload"}, status=400)

    if rating < 1 or rating > 5:
        return web.json_response({"error": "Rating must be 1-5"}, status=400)

    ok, reason = await db.update_order_rating_detailed(clean_id, user_id, rating)
    if ok:
        return web.json_response({"success": True, "rating": rating})
    if reason == "already_rated":
        return web.json_response({"error": "Bu buyurtma allaqachon baholangan"}, status=409)
    if reason == "not_delivered":
        return web.json_response({"error": "Faqat yetkazilgan buyurtmani baholash mumkin"}, status=409)
    return web.json_response({"error": "Order not found"}, status=404)


async def validate_coupon_for_order(coupon_code, user_id, subtotal):
    if not coupon_code:
        return 0, None

    try:
        coupon = await db._query(
            "SELECT * FROM coupons WHERE code = %s AND is_active = TRUE",
            (str(coupon_code).strip().upper(),),
        )
        if not coupon:
            return 0, "Kupon topilmadi"

        c = coupon[0]

        if c.get("valid_from"):
            start_at = datetime.fromisoformat(str(c["valid_from"]).replace("Z", "+00:00"))
            if start_at.tzinfo is None:
                start_at = start_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) < start_at:
                return 0, "Kupon hali faollashmagan"

        if c.get("valid_until"):
            expiry = datetime.fromisoformat(str(c["valid_until"]).replace("Z", "+00:00"))
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > expiry:
                return 0, "Kupon muddati tugagan"

        if (c.get("used_count") or 0) >= (c.get("max_uses") or 0):
            return 0, "Kupon limiti tugagan"

        if subtotal < (c.get("min_order_amount") or 0):
            return 0, f"Minimum buyurtma: {c['min_order_amount']:,} so'm"

        if user_id is not None:
            try:
                used = await db._query(
                    "SELECT id FROM coupon_usage WHERE coupon_id = %s AND user_id = %s",
                    (c["id"], user_id),
                )
                if used:
                    return 0, "Siz bu kuponni allaqachon ishlatgansiz"
            except Exception as e:
                logger.error("coupon_usage check failed for coupon=%r: %s", coupon_code, e)
                return 0, "Kupon holatini tekshirib bo'lmadi, qayta urinib ko'ring"

        if c["discount_type"] == "percent":
            pct = max(0, min(100, int(c["discount_value"])))
            discount = int(subtotal * pct / 100)
        else:
            discount = max(0, int(c["discount_value"]))

        discount = min(discount, int(subtotal))
        return discount, None
    except Exception as e:
        return 0, f"Kupon tekshirishda xatolik: {str(e)}"


@routes.post("/api/coupon/validate")
async def validate_coupon_api(request: web.Request):
    try:
        user_id = get_verified_user_id(request)
        if not user_id:
            return web.json_response({"valid": False, "error": "Unauthorized"}, status=401)

        data = await _read_json_dict(request)
        if data is None:
            return web.json_response({"valid": False, "error": "Noto'g'ri JSON"}, status=400)
        coupon_code = str(data.get("code") or "").strip().upper()
        if not coupon_code:
            return web.json_response({"valid": False, "error": "Kod xato"}, status=400)
        try:
            import math
            raw_sub = float(data.get("subtotal", 0) or 0)
            if not math.isfinite(raw_sub) or raw_sub < 0:
                return web.json_response({"valid": False, "error": "Subtotal noto'g'ri"}, status=400)
            subtotal = raw_sub
        except (TypeError, ValueError):
            return web.json_response({"valid": False, "error": "Subtotal noto'g'ri"}, status=400)

        discount, error = await validate_coupon_for_order(coupon_code, int(user_id), subtotal)
        if error:
            return web.json_response({"valid": False, "error": error})

        coupon = await db._query(
            "SELECT discount_type, discount_value, min_order_amount, valid_from, valid_until FROM coupons WHERE code = %s LIMIT 1",
            (coupon_code,),
        )
        c_data = coupon[0] if coupon else {}

        return web.json_response({
            "valid": True,
            "discount": discount,
            "coupon": {
                "code": coupon_code,
                "discount_type": c_data.get("discount_type"),
                "discount_value": c_data.get("discount_value"),
                "min_order_amount": c_data.get("min_order_amount") or 0,
                "valid_from": c_data.get("valid_from"),
                "valid_until": c_data.get("valid_until"),
            },
        })
    except Exception:
        logger.exception("Coupon validation failed")
        return web.json_response({"valid": False, "error": "Kuponni tekshirib bo'lmadi"}, status=500)


@routes.post("/api/orders")
async def create_order_api(request: web.Request):
    # 0. Cached Kill-Switch check
    try:
        sys_data = await db.get_system_settings()
        if sys_data and not sys_data.get("is_active", True):
            msg = sys_data.get("bot_disabled_message") or "Xizmat ko'rsatish vaqtincha to'xtatilgan."
            return web.json_response({"error": msg}, status=403)
    except Exception as e:
        logger.warning("Kill-switch check failed (allowing): %s", e)

    # 1. Verify Telegram initData
    user_id = get_verified_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized: Invalid Telegram initData"}, status=401)

    idem_key = str(request.headers.get("Idempotency-Key") or "").strip()[:128]
    if idem_key:
        cached_resp = _ORDER_IDEMPOTENCY_CACHE.get((user_id, idem_key))
        if cached_resp is not None:
            return web.json_response(cached_resp)

    user_lock = _get_user_checkout_lock(user_id)
    async with user_lock:
        if idem_key:
            cached_resp = _ORDER_IDEMPOTENCY_CACHE.get((user_id, idem_key))
            if cached_resp is not None:
                return web.json_response(cached_resp)

        try:
            payload = await _read_json_dict(request)
            if payload is None:
                return web.json_response({"error": "So'rov JSON formati noto'g'ri"}, status=400)

            # Run user lookup and batch menu validation concurrently to reduce checkout latency
            user_data, (validated_items, calculated_subtotal, items_error) = await asyncio.gather(
                db.get_user(user_id),
                db.validate_and_prepare_items(payload.get("items", [])),
            )
            if user_data and user_data.get("is_blocked"):
                return web.json_response({"error": "Sizning akkauntingiz bloklangan."}, status=403)
            if items_error:
                return web.json_response({"error": items_error}, status=400)

            # Phone validation (never stamp phone_verified_at from arbitrary Mini App text input)
            clean_phone = normalize_uz_phone(str(payload.get("phone") or ""))

            if clean_phone:
                payload["phone"] = clean_phone
                if not (user_data and user_data.get("phone_verified_at")):
                    await db.save_unverified_user_phone(user_id, clean_phone)
            else:
                existing_clean_phone = normalize_uz_phone((user_data.get("phone") or "") if user_data else "")
                if existing_clean_phone:
                    payload["phone"] = existing_clean_phone
                else:
                    return web.json_response(
                        {"error": "Yetkazib berish uchun O'zbekiston telefon raqamingizni kiriting (+998 XX XXX XX XX)"},
                        status=400,
                    )

            fulfillment_mode = payload.get("fulfillment_mode", "delivery")
            if fulfillment_mode not in ("delivery", "pickup"):
                return web.json_response({"error": "Noto'g'ri buyurtma turi"}, status=400)
            if fulfillment_mode == "pickup":
                payload["delivery_fee"] = 0
                payload["delivery_address"] = "Olib ketish"
                payload["location"] = {}
            else:
                address = str(payload.get("delivery_address", "")).strip()
                if len(address) < 6:
                    return web.json_response({"error": "Yetkazib berish manzilini kiriting"}, status=400)
                clean_loc, zone_err = validate_delivery_location_and_min_order(
                    get_public_branches(config),
                    payload.get("location"),
                    int(calculated_subtotal),
                    default_radius_km=float(config.DELIVERY_MAX_RADIUS_KM or 15.0),
                )
                if zone_err:
                    return web.json_response({"error": zone_err}, status=400)
                payload["location"] = clean_loc
                payload["delivery_fee"] = config.DELIVERY_FEE

            try:
                frontend_subtotal = Decimal(str(payload.get("subtotal", 0) or 0))
                if calculated_subtotal != frontend_subtotal:
                    logger.warning(
                        "Price mismatch adjusted: frontend=%s != server=%s (user %s)",
                        frontend_subtotal,
                        calculated_subtotal,
                        user_id,
                    )
            except Exception:
                pass

            # Payment method availability & cash-cancellation restriction check
            p_method = str(payload.get("payment_method") or "cash").lower().strip()
            if p_method not in ("cash", "click", "payme"):
                return web.json_response({"error": "Noto'g'ri to'lov usuli"}, status=400)
            if p_method == "cash":
                cash_restricted, _, _, _ = is_user_cash_restricted(user_data)
                if cash_restricted:
                    return web.json_response(
                        {
                            "error": "Avvalgi naqd buyurtmani bekor qilganingiz sababli naqd to'lov cheklangan. Iltimos, Click yoki Payme orqali to'lang.",
                            "code": "CASH_PAYMENT_RESTRICTED",
                        },
                        status=403,
                    )
                if not (user_data and user_data.get("phone_verified_at")):
                    max_unverified_cash = max(1, int(getattr(config, "UNVERIFIED_MAX_ACTIVE_CASH_ORDERS", 2) or 2))
                    active_cash = await db.count_active_cash_orders(user_id)
                    if active_cash >= max_unverified_cash:
                        return web.json_response(
                            {
                                "error": "Telefon raqamingiz tasdiqlanmagani sababli bir vaqtda faol naqd buyurtmalar limiti to'ldi. Telegram orqali telefonni tasdiqlang yoki Click/Payme tanlang.",
                                "code": "PHONE_VERIFICATION_REQUIRED",
                            },
                            status=403,
                        )
            if p_method in ("click", "payme"):
                cp_settings = await db.get_click_and_payme_settings()
                method_error = PaymentService.validate_method_enabled(p_method, cp_settings)
                if method_error:
                    return web.json_response({"error": method_error}, status=400)

            coupon_code = payload.get("coupon_code")
            discount, coupon_error = await validate_coupon_for_order(coupon_code, user_id, float(calculated_subtotal))
            if coupon_error:
                return web.json_response({"error": coupon_error}, status=400)

            payload["discount"] = discount
            order = await db.create_order(
                user_id,
                payload,
                prevalidated_items=validated_items,
                prevalidated_subtotal=calculated_subtotal,
            )

            if not order or "_error" in order:
                err_msg = (order or {}).get("_error") if isinstance(order, dict) else None
                err_code = (order or {}).get("_code") if isinstance(order, dict) else None
                resp_body = {"error": err_msg or "Buyurtmani yaratib bo'lmadi"}
                if err_code:
                    resp_body["code"] = err_code
                return web.json_response(
                    resp_body,
                    status=403 if err_code in ("CASH_PAYMENT_RESTRICTED", "USER_BLOCKED") else 400,
                )

            # Dispatch Telegram notification asynchronously so checkout returns without delay
            bot = get_app_bot(request.app)
            if bot and config.ADMIN_CHAT_ID:
                asyncio.create_task(_notify_new_order_admin(bot, order["id"]))

            payment_url = ""
            if p_method in ("click", "payme") and int(float(order.get("total") or 0)) > 0:
                try:
                    order_total = int(float(order.get("total") or 0))
                    return_url = f"{config.MINI_APP_URL}?order_id={order['id']}"
                    payment_url = await PaymentService.generate_payment_url(order["id"], p_method, order_total, return_url)
                except Exception as pe:
                    logger.warning(f"Payment URL generation failed for order {order['id']}: {pe}")

            response_body = {"success": True, "order": order, "payment_url": payment_url}
            if idem_key:
                _ORDER_IDEMPOTENCY_CACHE[(user_id, idem_key)] = response_body
            return web.json_response(response_body)
        except Exception as e:
            logger.exception("Exception during order creation: %s", e)
            return web.json_response({"error": "Buyurtma yaratishda server xatosi"}, status=500)


def validate_login_data(data: dict, bot_token: str) -> bool:
    """Validates data received from the Telegram Login Widget including auth_date expiry."""
    try:
        if not isinstance(data, dict) or not bot_token or "hash" not in data:
            return False
        check_hash = str(data.pop("hash"))
        auth_date = int(data.get("auth_date", 0))
        if not auth_date or (time.time() - auth_date) > INIT_DATA_MAX_AGE or (auth_date - time.time()) > 300:
            return False
        data_check_str = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret_key = hashlib.sha256(bot_token.strip().encode()).digest()
        calc_hash = hmac.new(secret_key, data_check_str.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(calc_hash, check_hash)
    except Exception as e:
        logger.warning(f"Telegram login-widget hash verification error: {e}")
        return False


@routes.post("/api/auth/verify")
async def verify_auth(request: web.Request):
    data = await _read_json_dict(request)
    if data is None or not validate_login_data(data.copy(), config.BOT_TOKEN):
        return web.json_response({"valid": False, "reason": "Invalid or expired hash"}, status=401)

    user_id = int(data.get("id"))
    role = await db.get_admin_role(user_id)
    if not role:
        return web.json_response({"valid": True, "is_admin": False}, status=403)

    token = generate_admin_token(user_id, role)
    return web.json_response({
        "valid": True,
        "is_admin": True,
        "role": role,
        "token": token,
    })


@routes.post("/api/auth/pin")
async def verify_pin(request: web.Request):
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"valid": False, "reason": "Noto'g'ri so'rov formati"}, status=400)
    pin = str(data.get("pin", ""))

    if (
        not config.ADMIN_PIN
        or config.ADMIN_PIN in ("111111", "123456", "000000")
        or len(config.ADMIN_PIN.strip()) < 6
    ):
        logger.warning("PIN login bloklandi: ADMIN_PIN xavfsiz qiymatga o'rnatilmagan")
        return web.json_response(
            {"valid": False, "reason": "PIN login o'chirilgan. Administrator bilan bog'laning."},
            status=403,
        )

    if hmac.compare_digest(pin, config.ADMIN_PIN):
        token = generate_admin_token(0, "superadmin")
        return web.json_response({
            "valid": True,
            "is_admin": True,
            "role": "superadmin",
            "token": token,
        })
    return web.json_response({"valid": False, "reason": "Noto'g'ri PIN kod"}, status=401)


def get_admin_payload(request: web.Request) -> dict | None:
    if "admin_payload" in request:
        return request["admin_payload"]
    token = extract_token(request)
    if not token:
        return None
    return verify_admin_token_logic(token)


def verify_admin_token(request: web.Request) -> bool:
    payload = get_admin_payload(request)
    if not payload:
        return False
    return payload.get("role") in ("staff", "admin", "superadmin")


def verify_superadmin_token(request: web.Request) -> bool:
    payload = get_admin_payload(request)
    if not payload:
        return False
    return payload.get("role") == "superadmin"


def require_admin_role(
    request: web.Request,
    allowed_roles: tuple[str, ...] = ("staff", "admin", "superadmin"),
) -> tuple[dict | None, web.Response | None]:
    payload = get_admin_payload(request)
    if not payload or payload.get("role") == "courier":
        return None, web.json_response({"error": "Unauthorized"}, status=401)
    if payload.get("role") not in allowed_roles:
        return None, web.json_response(
            {"error": "Forbidden: bu amal uchun superadmin huquqi talab qilinadi"},
            status=403,
        )
    return payload, None


def check_auth(request: web.Request) -> bool:
    return verify_admin_token(request)


@routes.get("/api/admin/stats")
async def get_admin_stats_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    start_date = request.query.get("start_date")
    end_date = request.query.get("end_date")
    try:
        stats = await db.get_admin_stats(start_date=start_date, end_date=end_date)
    except Exception:
        logger.exception("Admin stats query failed")
        return web.json_response({"error": "Statistikani yuklab bo'lmadi"}, status=503)
    return web.json_response(stats)


@routes.get("/api/admin/orders")
async def get_admin_orders_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    status_param = request.query.get("status")
    status = status_param.split(",") if status_param else None
    search = request.query.get("search")
    start_date = request.query.get("start_date")
    end_date = request.query.get("end_date")
    try:
        limit = int(request.query.get("limit", 20))
    except (TypeError, ValueError):
        limit = 20
    try:
        offset = int(request.query.get("offset", 0))
    except (TypeError, ValueError):
        offset = 0
    try:
        orders = await db.get_admin_orders(
            status=status, search=search, limit=limit, offset=offset,
            start_date=start_date, end_date=end_date,
        )
        point_value_uzs = max(1, int(getattr(config, "LOYALTY_POINTS_VALUE", 10) or 10))
        for row in orders:
            pts = int(float(row.get("loyalty_points_used") or 0))
            row["loyalty_points_used"] = pts
            row["loyalty_points_used_uzs"] = pts * point_value_uzs
    except Exception:
        logger.exception("Admin orders query failed")
        return web.json_response({"error": "Buyurtmalarni yuklab bo'lmadi"}, status=503)
    return web.json_response(orders)


@routes.get("/api/admin/orders/counts")
async def get_admin_order_counts_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    search = request.query.get("search")
    start_date = request.query.get("start_date")
    end_date = request.query.get("end_date")
    try:
        counts = await db.get_admin_order_counts(
            search=search,
            start_date=start_date,
            end_date=end_date,
        )
        return web.json_response(counts)
    except Exception:
        logger.exception("Admin order counts query failed")
        return web.json_response({"error": "Buyurtma sonlarini yuklab bo'lmadi"}, status=503)


@routes.post("/api/admin/orders/{id}/status")
async def update_order_status_api(request: web.Request):
    payload, err = require_admin_role(request, ("staff", "admin", "superadmin"))
    if err is not None:
        return err
    order_id = _clean_order_id(request.match_info["id"])
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    new_status = str(data.get("status") or "").strip()
    if new_status not in VALID_ORDER_STATUSES:
        return web.json_response({"error": "Noto'g'ri status"}, status=400)
    penalize_cash = bool(data.get("penalize_cash", False)) and payload.get("role") in ("admin", "superadmin")
    success = await db.update_order_status(order_id, new_status, penalize_cash=penalize_cash)
    if not success:
        return web.json_response({"error": "Buyurtma topilmadi yoki holatni o'zgartirib bo'lmaydi"}, status=409)
    await db.log_admin_audit(
        int(payload.get("id") or 0),
        str(payload.get("role") or ""),
        "order_status_update",
        "order",
        order_id,
        {"status": new_status, "penalize_cash": penalize_cash},
    )
    bot = get_app_bot(request.app)
    if bot:
        asyncio.create_task(_notify_customer_order_status(bot, order_id, new_status))
    return web.json_response({"success": True})


@routes.post("/api/admin/orders/{id}/assign-courier")
async def assign_courier_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    order_id = _clean_order_id(request.match_info["id"])
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    courier_id = data.get("courier_id")
    if not courier_id:
        return web.json_response({"error": "courier_id kerak"}, status=400)
    try:
        courier_id = int(courier_id)
    except (TypeError, ValueError):
        return web.json_response({"error": "Noto'g'ri kuryer ID"}, status=400)
    try:
        existing_order = await db.get_order_by_id(order_id)
        if not existing_order:
            return web.json_response({"error": "Buyurtma topilmadi"}, status=404)
        addr_low = str(existing_order.get("delivery_address") or "").strip().lower()
        if addr_low in ("olib ketish", "pickup") or existing_order.get("delivery_type") == "pickup":
            return web.json_response({"error": "Olib ketish buyurtmasiga kuryer biriktirib bo'lmaydi"}, status=400)
        couriers = await db.get_couriers()
        if not any(int(courier.get("user_id", 0)) == courier_id for courier in couriers):
            return web.json_response({"error": "Kuryer ro'yxatdan topilmadi"}, status=404)
        success = await db.assign_courier(order_id, courier_id)
    except Exception:
        logger.exception("Admin courier assignment failed")
        return web.json_response({
            "error": "Kuryer biriktirilmadi. Supabase'da 003_courier_assignment.sql migratsiyasi qo'llanganini tekshiring."
        }, status=503)
    if not success:
        return web.json_response({"error": "Buyurtma topilmadi yoki yakunlangan"}, status=404)

    notification_sent = False
    try:
        order = await db.get_order_for_courier_notification(order_id)
        if not order:
            raise LookupError(f"Assigned order {order_id} could not be reloaded")

        bot = get_app_bot(request.app)
        if not bot:
            raise RuntimeError("Telegram bot is unavailable")

        from bot.handlers.courier import build_courier_keyboard, build_courier_message_text
        message = build_courier_message_text(order, stage="assigned")
        reply_markup = build_courier_keyboard(order, stage="assigned")
        await bot.send_message(
            courier_id,
            message,
            reply_markup=reply_markup,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
        notification_sent = True
    except Exception:
        logger.exception("Courier assignment notification failed for order %s", order_id)

    return web.json_response({"success": True, "notification_sent": notification_sent})


# ─── COURIERS (Yetkazib berish) ──────────────────────────────────────────────

@routes.get("/api/admin/couriers")
async def get_couriers_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        couriers = await db.get_couriers()
    except Exception:
        logger.exception("Admin couriers query failed")
        return web.json_response({"error": "Kuryerlar ro'yxatini yuklab bo'lmadi"}, status=503)
    return web.json_response(couriers)


@routes.post("/api/admin/couriers")
async def add_courier_api(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    user_id = data.get("user_id")
    if not user_id:
        return web.json_response({"error": "user_id kerak"}, status=400)
    try:
        user_id = int(user_id)
    except (TypeError, ValueError):
        return web.json_response({"error": "user_id raqam bo'lishi kerak"}, status=400)
    ok, error = await db.add_courier(user_id, payload.get("id", 0))
    if not ok:
        return web.json_response({"error": error or "Kuryer qo'shilmadi"}, status=400)
    from bot.middlewares.auth import invalidate_admin_cache
    invalidate_admin_cache(user_id)
    await db.log_admin_audit(int(payload.get("id") or 0), str(payload.get("role") or ""), "add_courier", "user", str(user_id))
    return web.json_response({"success": True})


@routes.get("/api/admin/orders/{id}")
async def get_admin_order_detail_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    order_id = _clean_order_id(request.match_info["id"])
    try:
        matches = await db.get_admin_orders(search=order_id, limit=5)
        order = next((o for o in matches if _clean_order_id(str(o.get("id") or "")) == order_id), None)
        if not order:
            return web.json_response({"error": "Buyurtma topilmadi"}, status=404)
        point_value_uzs = max(1, int(getattr(config, "LOYALTY_POINTS_VALUE", 10) or 10))
        pts = int(float(order.get("loyalty_points_used") or 0))
        order["loyalty_points_used"] = pts
        order["loyalty_points_used_uzs"] = pts * point_value_uzs
        return web.json_response(order)
    except Exception:
        logger.exception("Admin order detail lookup failed for %s", order_id)
        return web.json_response({"error": "Buyurtmani yuklab bo'lmadi"}, status=503)


@routes.delete("/api/admin/couriers/{id}")
async def remove_courier_api(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    try:
        courier_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "Noto'g'ri ID"}, status=400)
    success = await db.remove_courier(courier_id)
    if not success:
        return web.json_response({"error": "Kuryer topilmadi"}, status=404)
    from bot.middlewares.auth import invalidate_admin_cache
    invalidate_admin_cache(courier_id)
    await db.log_admin_audit(int(payload.get("id") or 0), str(payload.get("role") or ""), "remove_courier", "user", str(courier_id))
    return web.json_response({"success": True})


@routes.get("/api/courier/orders")
async def get_courier_orders_api(request: web.Request):
    payload = get_admin_payload(request)
    if not payload:
        return web.json_response({"error": "Unauthorized"}, status=401)
    role = payload.get("role")
    if role == "courier":
        courier_id = payload["id"]
    elif role in ("admin", "superadmin"):
        q = request.query.get("courier_id")
        try:
            courier_id = int(q) if q else payload["id"]
        except ValueError:
            return web.json_response({"error": "Noto'g'ri kuryer ID"}, status=400)
    else:
        return web.json_response({"error": "Forbidden"}, status=403)
    try:
        orders = await db.get_courier_orders(courier_id)
    except Exception:
        logger.exception("Courier orders query failed")
        return web.json_response({"error": "Kuryer buyurtmalarini yuklab bo'lmadi"}, status=503)
    return web.json_response(orders)


@routes.post("/api/courier/orders/{id}/status")
async def update_courier_order_status_api(request: web.Request):
    payload = get_admin_payload(request)
    if not payload:
        return web.json_response({"error": "Unauthorized"}, status=401)
    role = payload.get("role")
    if role not in ("courier", "admin", "superadmin"):
        return web.json_response({"error": "Forbidden"}, status=403)

    order_id = _clean_order_id(request.match_info["id"])
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    new_status = data.get("status")
    if new_status not in ("delivering", "delivered"):
        return web.json_response({"error": "Ruxsat etilmagan holat"}, status=400)

    if role == "courier":
        success = await db.update_order_status_as_courier(order_id, payload["id"], new_status)
    else:
        success = await db.update_order_status(order_id, new_status)

    if not success:
        return web.json_response({"error": "Buyurtma topilmadi yoki sizga biriktirilmagan"}, status=404)

    bot = get_app_bot(request.app)
    if bot:
        asyncio.create_task(_notify_customer_order_status(bot, order_id, new_status))

    return web.json_response({"success": True})


@routes.get("/api/admin/menu")
async def get_admin_menu_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        menu = await db.get_all_menu(raise_on_error=True)
    except Exception:
        logger.exception("Admin menu query failed")
        return web.json_response({"error": "Menyuni yuklab bo'lmadi"}, status=503)
    return web.json_response(menu)


@routes.post("/api/admin/menu")
async def add_menu_item_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)

    name_uz = data.get("name_uz") or data.get("name", "")
    if not name_uz:
        return web.json_response({"error": "Name is required"}, status=400)
    try:
        price = int(data.get("price", 0))
    except (TypeError, ValueError):
        return web.json_response({"error": "Valid price is required"}, status=400)
    if price <= 0:
        return web.json_response({"error": "Valid price is required"}, status=400)
    if not data.get("category_id"):
        return web.json_response({"error": "Category is required"}, status=400)
    raw_img = data.get("image_url")
    if isinstance(raw_img, str) and raw_img.strip():
        clean_img = raw_img.strip()
        if not (clean_img.startswith(("https://", "http://")) or (clean_img.startswith("/") and not clean_img.startswith("//"))):
            return web.json_response({"error": "Rasm URL faqat http(s) yoki nisbiy yo'l bo'lishi kerak"}, status=400)
        data["image_url"] = clean_img

    item, err_msg, err_status = await db.add_menu_item_detailed(data)
    if item:
        return web.json_response(item)
    return web.json_response({"error": err_msg or "Failed to create item"}, status=err_status)


@routes.put("/api/admin/menu/{id}")
async def update_menu_item_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    item_id = request.match_info["id"]
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    if "price" in data:
        try:
            if int(data["price"]) <= 0:
                return web.json_response({"error": "Narx 0 dan katta bo'lishi kerak"}, status=400)
        except (TypeError, ValueError):
            return web.json_response({"error": "Noto'g'ri narx"}, status=400)
    if "image_url" in data and isinstance(data.get("image_url"), str) and data["image_url"].strip():
        clean_img = data["image_url"].strip()
        if not (clean_img.startswith(("https://", "http://")) or (clean_img.startswith("/") and not clean_img.startswith("//"))):
            return web.json_response({"error": "Rasm URL faqat http(s) yoki nisbiy yo'l bo'lishi kerak"}, status=400)
        data["image_url"] = clean_img
    item = await db.update_menu_item(item_id, data)
    if not item:
        return web.json_response({"error": "Mahsulot topilmadi yoki yangilab bo'lmadi"}, status=404)
    return web.json_response(item)


@routes.delete("/api/admin/menu/{id}")
async def delete_menu_item_api(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    item_id = request.match_info["id"]
    success = await db.delete_menu_item(item_id)
    if not success:
        return web.json_response({"error": "Mahsulot topilmadi"}, status=404)
    await db.log_admin_audit(int(payload.get("id") or 0), str(payload.get("role") or ""), "delete_menu_item", "menu_item", item_id)
    return web.json_response({"success": True})


# ---------------------------------------------------------------------------
# IMAGE UPLOAD — POST /api/admin/menu/{id}/image
# ---------------------------------------------------------------------------
MAX_IMAGE_UPLOAD_BYTES = 10 * 1024 * 1024
_UPLOAD_RATE_TRACKER: TTLCache = TTLCache(maxsize=2000, ttl=60)


@routes.post("/api/admin/menu/{id}/image")
async def upload_menu_image_api(request: web.Request):
    import logging as _logging
    _logger = _logging.getLogger("bot.api.image_upload")

    payload, err = require_admin_role(request, ("staff", "admin", "superadmin"))
    if err is not None:
        return err
    admin_id = int(payload.get("id") or 0)
    upload_limit = max(1, int(getattr(config, "UPLOAD_RATE_LIMIT", 10) or 10))
    cur_uploads = int(_UPLOAD_RATE_TRACKER.get(admin_id) or 0)
    if cur_uploads >= upload_limit:
        return web.json_response({"error": "Juda ko'p rasm yuklandi. Bir daqiqadan so'ng urinib ko'ring."}, status=429)
    _UPLOAD_RATE_TRACKER[admin_id] = cur_uploads + 1

    item_id = request.match_info.get("id", "")
    _logger.info("image_upload.started item_id=%s", item_id)

    if not request.content_type or not request.content_type.startswith("multipart/"):
        return web.json_response({"error": "Content-Type must be multipart/form-data"}, status=415)

    try:
        reader = await request.multipart()
        field = None
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "image":
                field = part
                break
            await part.read()

        if field is None:
            return web.json_response({"error": "Missing 'image' field in form data"}, status=400)

        raw_buf = bytearray()
        while True:
            chunk = await field.read_chunk(size=64 * 1024)
            if not chunk:
                break
            if len(raw_buf) + len(chunk) > MAX_IMAGE_UPLOAD_BYTES:
                return web.json_response(
                    {"error": f"Image too large. Maximum is {MAX_IMAGE_UPLOAD_BYTES // (1024 * 1024)} MiB."},
                    status=413,
                )
            raw_buf.extend(chunk)
        raw_bytes = bytes(raw_buf)
    except Exception as exc:
        return web.json_response({"error": "Failed to read multipart data", "detail": str(exc)}, status=400)

    if len(raw_bytes) == 0:
        return web.json_response({"error": "Empty file uploaded"}, status=400)

    menu_item = await db.get_menu_item(item_id)
    if not menu_item:
        return web.json_response({"error": "Menu item not found"}, status=404)

    product_code = menu_item.get("product_code")
    if not product_code:
        return web.json_response({"error": "Menu item has no product_code. Cannot upload."}, status=422)

    from bot.services.image_service import ImageService, ImageServiceError

    try:
        result = await ImageService.upload_product_image(
            product_code=product_code,
            raw_bytes=raw_bytes,
            uploaded_by=admin_id,
        )
    except ImageServiceError as exc:
        return web.json_response({"error": "Image processing failed", "detail": str(exc)}, status=422)
    except Exception as exc:
        _logger.exception("image_upload.unexpected_error item_id=%s", item_id)
        return web.json_response({"error": "Internal server error", "detail": str(exc)}, status=500)

    bucket_marker = f"/{config.STORAGE_BUCKET}/"
    actual_storage_path = (
        result.main_url.split(bucket_marker, 1)[1].split("?", 1)[0]
        if bucket_marker in (result.main_url or "")
        else f"products/{product_code}/main.webp"
    )

    return web.json_response({
        "success": True,
        "image_url": result.main_url,
        "image_thumb_url": result.thumb_url,
        "storage_path": actual_storage_path,
        "was_duplicate": result.was_duplicate,
        "dimensions": list(result.dimensions),
        "size_main": result.size_main,
        "size_thumb": result.size_thumb,
    })


@routes.get("/api/admin/users")
async def get_admin_users_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    search = request.query.get("search")
    try:
        limit = int(request.query.get("limit", 50))
        offset = int(request.query.get("offset", 0))
    except (TypeError, ValueError):
        limit, offset = 50, 0
    try:
        users = await db.get_all_users(search=search, limit=limit, offset=offset, raise_on_error=True)
    except Exception:
        logger.exception("Admin users query failed")
        return web.json_response({"error": "Foydalanuvchilarni yuklab bo'lmadi"}, status=503)
    return web.json_response(users)


@routes.post("/api/admin/users/{id}/block")
async def block_user_api(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    try:
        user_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "Noto'g'ri user ID"}, status=400)
    success, reason = await db.update_user_block_detailed(user_id, True)
    if not success:
        if reason == "not_found":
            return web.json_response({"error": "Foydalanuvchi topilmadi"}, status=404)
        return web.json_response({"error": "Foydalanuvchini bloklab bo'lmadi"}, status=503)
    from bot.middlewares.auth import invalidate_user_cache
    invalidate_user_cache(user_id)
    await db.log_admin_audit(int(payload.get("id") or 0), str(payload.get("role") or ""), "block_user", "user", str(user_id))
    return web.json_response({"success": True})


@routes.post("/api/admin/users/{id}/unblock")
async def unblock_user_api(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    try:
        user_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "Noto'g'ri user ID"}, status=400)
    success, reason = await db.update_user_block_detailed(user_id, False)
    if not success:
        if reason == "not_found":
            return web.json_response({"error": "Foydalanuvchi topilmadi"}, status=404)
        return web.json_response({"error": "Foydalanuvchini blokdan chiqarib bo'lmadi"}, status=503)
    from bot.middlewares.auth import invalidate_user_cache
    invalidate_user_cache(user_id)
    await db.log_admin_audit(int(payload.get("id") or 0), str(payload.get("role") or ""), "unblock_user", "user", str(user_id))
    return web.json_response({"success": True})


@routes.post("/api/admin/users/{id}/cash-restriction")
async def set_user_cash_restriction_api(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    try:
        user_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "Noto'g'ri user ID"}, status=400)
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    restricted = bool(data.get("restricted", False))
    reason = str(data.get("reason") or ("admin_manual" if restricted else "admin_unblocked")).strip()[:200]
    try:
        block_hours = max(0, int(data.get("block_hours", 0) or 0))
    except (TypeError, ValueError):
        return web.json_response({"error": "block_hours noto'g'ri"}, status=400)

    outcome = await db.set_user_cash_restriction(
        user_id,
        restricted,
        admin_id=int(payload.get("id") or 0),
        admin_role=str(payload.get("role") or "superadmin"),
        reason=reason,
        block_hours=block_hours,
    )
    if not outcome or not outcome.get("success"):
        if (outcome or {}).get("error") == "not_found":
            return web.json_response({"error": "Foydalanuvchi topilmadi"}, status=404)
        return web.json_response({"error": "Holatni yangilab bo'lmadi"}, status=500)
    return web.json_response(outcome)


@routes.get("/api/admin/coupons")
async def get_admin_coupons_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        coupons = await db.get_all_coupons(raise_on_error=True)
    except Exception:
        logger.exception("Admin coupons query failed")
        return web.json_response({"error": "Kuponlarni yuklab bo'lmadi"}, status=503)
    return web.json_response(coupons)


@routes.post("/api/admin/coupons")
async def create_coupon_api(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    code = str(data.get("code") or "").strip().upper()
    discount_type = data.get("discount_type")
    if not code or discount_type not in ("percent", "fixed"):
        return web.json_response({"error": "Kupon kodi yoki turi noto'g'ri"}, status=400)
    try:
        discount_value = int(data.get("discount_value", 0))
        min_order_amount = max(0, int(data.get("min_order_amount", 0) or 0))
        max_uses = max(1, int(data.get("max_uses", 100) or 100))
    except (TypeError, ValueError):
        return web.json_response({"error": "Kupon son qiymatlari noto'g'ri"}, status=400)
    if discount_value <= 0 or (discount_type == "percent" and discount_value > 100):
        return web.json_response({"error": "Chegirma qiymati ruxsat etilgan oraliqda emas"}, status=400)

    def _parse_iso_opt(raw_val: object) -> tuple[str | None, bool]:
        if raw_val is None or raw_val == "":
            return None, True
        s = str(raw_val).strip()
        try:
            datetime.fromisoformat(s.replace("Z", "+00:00"))
            return s, True
        except ValueError:
            return None, False

    valid_from, vf_ok = _parse_iso_opt(data.get("valid_from"))
    valid_until, vu_ok = _parse_iso_opt(data.get("valid_until"))
    if not vf_ok or not vu_ok:
        return web.json_response({"error": "Sana formati noto'g'ri (ISO 8601)"}, status=400)
    if valid_from and valid_until:
        if datetime.fromisoformat(valid_until.replace("Z", "+00:00")) < datetime.fromisoformat(valid_from.replace("Z", "+00:00")):
            return web.json_response({"error": "valid_until valid_from dan oldin bo'lmasligi kerak"}, status=400)

    clean_row = {
        "id": str(uuid.uuid4()),
        "code": code,
        "discount_type": discount_type,
        "discount_value": discount_value,
        "min_order_amount": min_order_amount,
        "max_uses": max_uses,
        "used_count": 0,
        "is_active": bool(data.get("is_active", True)),
        "valid_from": valid_from,
        "valid_until": valid_until,
    }
    coupon = await db.create_coupon(clean_row)
    if not coupon:
        return web.json_response({"error": "Bu kupon kodi allaqachon mavjud yoki saqlanmadi"}, status=409)
    return web.json_response(coupon, status=201)


async def _update_coupon_api_impl(request: web.Request):
    payload, err = require_admin_role(request, ("staff", "admin", "superadmin"))
    if err is not None:
        return err
    coupon_id = request.match_info["id"]
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    updates: dict = {}
    if "is_active" in data:
        updates["is_active"] = bool(data["is_active"])
    if "max_uses" in data:
        try:
            updates["max_uses"] = max(1, int(data["max_uses"]))
        except (TypeError, ValueError):
            return web.json_response({"error": "max_uses noto'g'ri"}, status=400)
    if "min_order_amount" in data:
        try:
            updates["min_order_amount"] = max(0, int(data["min_order_amount"]))
        except (TypeError, ValueError):
            return web.json_response({"error": "min_order_amount noto'g'ri"}, status=400)
    if "discount_type" in data:
        if data["discount_type"] not in ("percent", "fixed"):
            return web.json_response({"error": "discount_type noto'g'ri"}, status=400)
        updates["discount_type"] = data["discount_type"]
    if "discount_value" in data or "discount_type" in updates:
        existing_rows = await db._query("SELECT discount_type, discount_value FROM coupons WHERE id = %s LIMIT 1", (coupon_id,))
        if not existing_rows:
            return web.json_response({"error": "Kupon topilmadi"}, status=404)
        eff_type = updates.get("discount_type") or existing_rows[0].get("discount_type")
        if "discount_value" in data:
            try:
                val = int(data["discount_value"])
            except (TypeError, ValueError):
                return web.json_response({"error": "discount_value noto'g'ri"}, status=400)
        else:
            val = int(existing_rows[0].get("discount_value") or 0)
        if val <= 0:
            return web.json_response({"error": "discount_value 0 dan katta bo'lishi kerak"}, status=400)
        if eff_type == "percent" and val > 100:
            return web.json_response({"error": "Foiz 100 dan oshmasligi kerak"}, status=400)
        if "discount_value" in data:
            updates["discount_value"] = val
    for dt_field in ("valid_from", "valid_until"):
        if dt_field in data:
            raw_dt = data[dt_field]
            if raw_dt is None or raw_dt == "":
                updates[dt_field] = None
            else:
                s = str(raw_dt).strip()
                try:
                    datetime.fromisoformat(s.replace("Z", "+00:00"))
                except ValueError:
                    return web.json_response({"error": f"{dt_field} sana formati noto'g'ri"}, status=400)
                updates[dt_field] = s
    if updates.get("valid_from") and updates.get("valid_until"):
        if datetime.fromisoformat(updates["valid_until"].replace("Z", "+00:00")) < datetime.fromisoformat(updates["valid_from"].replace("Z", "+00:00")):
            return web.json_response({"error": "valid_until valid_from dan oldin bo'lmasligi kerak"}, status=400)

    if not updates:
        return web.json_response({"error": "Yangilash uchun maydon kiritilmagan"}, status=400)
    updated = await db.update_coupon(coupon_id, updates)
    if not updated:
        return web.json_response({"error": "Kupon topilmadi"}, status=404)
    await db.log_admin_audit(
        int(payload.get("id") or 0),
        str(payload.get("role") or ""),
        "update_coupon",
        "coupon",
        coupon_id,
        {"updated_fields": sorted(updates.keys())},
    )
    return web.json_response(updated)


@routes.put("/api/admin/coupons/{id}")
async def update_coupon_put_api(request: web.Request):
    return await _update_coupon_api_impl(request)


@routes.patch("/api/admin/coupons/{id}")
async def update_coupon_patch_api(request: web.Request):
    return await _update_coupon_api_impl(request)


@routes.delete("/api/admin/coupons/{id}")
async def delete_coupon_api(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    coupon_id = request.match_info["id"]
    success, reason = await db.delete_coupon_detailed(coupon_id)
    if not success:
        if reason == "in_use":
            return web.json_response(
                {"error": "Bu kupon buyurtmalarda ishlatilgan. Uni o'chirish o'rniga nofaol (is_active=false) qilib qo'ying."},
                status=409,
            )
        return web.json_response({"error": "Kupon topilmadi"}, status=404)
    await db.log_admin_audit(int(payload.get("id") or 0), str(payload.get("role") or ""), "delete_coupon", "coupon", coupon_id)
    return web.json_response({"success": True})


async def _run_broadcast(bot, msg: str, created_by: int = 0) -> None:
    """Broadcast'ni barcha bloklanmagan foydalanuvchilarga yuboradi."""
    res = await send_telegram_broadcast_detailed(bot, msg, created_by=created_by)
    logger.info(
        "broadcast.finished job_id=%s sent=%s failed=%s blocked=%s total=%s",
        res.get("job_id"),
        res.get("sent"),
        res.get("failed"),
        res.get("blocked"),
        res.get("total"),
    )


@routes.get("/api/admin/broadcast/status")
async def admin_broadcast_status_api(request: web.Request):
    _, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    jobs = await db.get_recent_broadcast_jobs(limit=5)
    return web.json_response(jobs)


@routes.post("/api/admin/broadcast")
async def admin_broadcast_api(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    msg = str(data.get("message") or "").strip()
    if not msg:
        return web.json_response({"error": "No message"}, status=400)
    if len(msg) > 4000:
        return web.json_response({"error": "Xabar juda uzun (maksimum 4000 belgi)"}, status=400)

    recent_jobs = await db.get_recent_broadcast_jobs(limit=1)
    if recent_jobs and recent_jobs[0].get("status") == "running":
        return web.json_response({"error": "Oldingi xabarnoma hali yuborilmoqda. Tugashini kuting."}, status=409)

    bot = get_app_bot(request.app)
    if not bot:
        return web.json_response({"error": "Bot instance unavailable"}, status=503)
    actor_id = int(payload.get("id") or 0)
    await db.log_admin_audit(actor_id, str(payload.get("role") or ""), "broadcast", "all_users", None, {"length": len(msg)})
    asyncio.create_task(_run_broadcast(bot, msg, created_by=actor_id))
    return web.json_response({"success": True, "message": "Yuborish boshlandi"})


# ─── PAYMENTS (legacy compatibility endpoints) ──────────────────────────────

MAX_RECEIPT_UPLOAD_BYTES = 8 * 1024 * 1024


@routes.get("/api/payment-info")
async def get_payment_info_api(request: web.Request):
    user_id = get_verified_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)
    settings = await db.get_payment_settings()
    cp = await db.get_click_and_payme_settings()
    availability = PaymentService.get_provider_availability(cp)
    return web.json_response({
        "card_number": settings.get("payment_card_number") or "",
        "card_holder": settings.get("payment_card_holder") or "",
        "click_enabled": availability["click"],
        "payme_enabled": availability["payme"],
    })


@routes.post("/api/order/{id}/payment-receipt")
async def upload_payment_receipt_api(request: web.Request):
    return web.json_response(
        {"error": "Karta o'tkazmasi o'chirilgan. Click, Payme yoki Naqd to'lovdan foydalaning."},
        status=410,
    )


@routes.post("/api/admin/orders/{id}/confirm-payment")
async def confirm_payment_api(request: web.Request):
    payload, err = require_admin_role(request, ("staff", "admin", "superadmin"))
    if err is not None:
        return err
    order_id = _clean_order_id(request.match_info["id"])
    try:
        ok, reason = await db.confirm_payment_detailed(order_id, payload.get("id", 0) if payload else 0)
    except Exception:
        logger.exception("Admin payment confirmation failed for order %s", order_id)
        return web.json_response(
            {"error": "To'lovni bazaga yozib bo'lmadi."},
            status=503,
        )
    if not ok:
        if reason == "online_payment_managed_by_gateway":
            return web.json_response({"error": "Click/Payme to'lovi tizim orqali avtomatik tasdiqlanadi"}, status=409)
        if reason == "order_cancelled":
            return web.json_response({"error": "Bekor qilingan buyurtma to'lovini tasdiqlab bo'lmaydi"}, status=409)
        return web.json_response({"error": "Buyurtma topilmadi"}, status=404)
    return web.json_response({"success": True})


@routes.post("/api/admin/orders/{id}/reject-payment")
async def reject_payment_api(request: web.Request):
    payload, err = require_admin_role(request, ("staff", "admin", "superadmin"))
    if err is not None:
        return err
    order_id = _clean_order_id(request.match_info["id"])
    try:
        ok, reason = await db.reject_payment_detailed(order_id, payload.get("id", 0) if payload else 0)
    except Exception:
        logger.exception("Admin payment rejection failed for order %s", order_id)
        return web.json_response({"error": "To'lovni rad etib bo'lmadi."}, status=503)
    if not ok:
        if reason == "online_payment_managed_by_gateway":
            return web.json_response({"error": "Click/Payme to'lovi tizim orqali boshqariladi"}, status=409)
        if reason in ("order_cancelled", "already_paid"):
            return web.json_response({"error": "Bu buyurtma to'lovini rad etib bo'lmaydi"}, status=409)
        return web.json_response({"error": "Buyurtma topilmadi"}, status=404)
    return web.json_response({"success": True})


@routes.get("/api/admin/payment-settings")
async def get_admin_payment_settings_api(request: web.Request):
    _, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    settings = await db.get_payment_settings()
    return web.json_response(settings)


@routes.put("/api/admin/payment-settings")
async def update_admin_payment_settings_api(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)
    ok = await db.update_payment_settings(
        str(data.get("card_number", "") or ""), str(data.get("card_holder", "") or "")
    )
    if not ok:
        return web.json_response({"error": "To'lov sozlamalarini saqlab bo'lmadi"}, status=503)
    await db.log_admin_audit(int(payload.get("id") or 0), str(payload.get("role") or ""), "update_payment_settings", "system_settings", "foodcity_bot")
    return web.json_response({"success": True})


def _allowed_cors_origins() -> set[str]:
    origins: set[str] = set()
    for url in [config.MINI_APP_URL, config.ADMIN_PANEL_URL, config.WEB_APP_URL, *config.ALLOWED_CORS_ORIGINS]:
        if url:
            parsed = urlparse(url.strip())
            if parsed.scheme and parsed.netloc:
                origins.add(f"{parsed.scheme}://{parsed.netloc}")
    if config.LOCAL_POLLING or config.LOCAL_API_ONLY:
        origins.update({
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        })
    return origins


def setup_cors(app: web.Application) -> None:
    import aiohttp_cors
    opts = aiohttp_cors.ResourceOptions(
        allow_credentials=False,
        expose_headers="*",
        allow_headers=[
            "Content-Type",
            "Authorization",
            "X-TG-Init-Data",
            "X-Web-Token",
            "X-Tracking-Token",
            "Idempotency-Key",
        ],
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    )
    origins = _allowed_cors_origins()
    if origins:
        defaults = {origin: opts for origin in origins}
        cors = aiohttp_cors.setup(app, defaults=defaults)
        for route in list(app.router.routes()):
            cors.add(route)
    elif config.LOCAL_POLLING or config.LOCAL_API_ONLY:
        defaults = {"*": opts}
        cors = aiohttp_cors.setup(app, defaults=defaults)
        for route in list(app.router.routes()):
            cors.add(route)
    else:
        logger.error(
            "CORS allowlist is empty in production; failing closed (no cross-origin wildcard enabled). "
            "Set ALLOWED_CORS_ORIGINS / MINI_APP_URL / WEB_APP_URL."
        )
