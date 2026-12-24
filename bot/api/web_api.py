"""
Public & customer web-ordering REST endpoints (Phase B1 — additive).

Routes:
  - GET  /api/public/config
  - POST /api/web/auth/start
  - GET  /api/web/auth/status
  - GET  /api/web/user/profile
  - GET  /api/web/user/orders
  - POST /api/web/quote
  - POST /api/web/orders
  - GET  /api/web/orders/{order_id}/status
  - GET  /api/web/orders/{order_id}/payment-link
  - GET  /api/web/orders/{order_id}/payment-status
  - POST /api/web/orders/{order_id}/cancel
  - POST /api/web/orders/{order_id}/rate
"""

import asyncio
import hmac
import logging
from urllib.parse import urlparse

from aiohttp import web
from cachetools import TTLCache

from bot.api.router import (
    _clean_order_id,
    _notify_new_order_admin,
    _read_json_dict,
    routes,
)
from bot.api.security import generate_web_customer_token, get_app_bot, is_web_jwt_secret_valid
from bot.config import config, get_public_branches, get_public_site_facts
from bot.database import db, is_user_cash_restricted
from bot.services.order_pricing import calculate_order_quote
from bot.services.otp_service import TurnstileVerifier, get_otp_provider, normalize_uz_phone
from bot.services.payment_service import PaymentService
from bot.utils.geo import validate_delivery_location_and_min_order
from bot.utils.rate_limiter import _client_ip

logger = logging.getLogger(__name__)

_WEB_ORDER_IDEMPOTENCY_CACHE: TTLCache = TTLCache(maxsize=5000, ttl=120)
_WEB_CHECKOUT_LOCKS: TTLCache = TTLCache(maxsize=5000, ttl=120)


def _get_web_checkout_lock(user_id: int) -> asyncio.Lock:
    lock = _WEB_CHECKOUT_LOCKS.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _WEB_CHECKOUT_LOCKS[user_id] = lock
    return lock


def get_verified_web_user_id(request: web.Request) -> int | None:
    uid = request.get("web_user_id")
    if isinstance(uid, int) and uid > 0:
        return uid
    return None


def _no_index_headers() -> dict[str, str]:
    return {
        "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex, nofollow",
        "Cache-Control": "no-store",
    }


def _build_safe_web_return_url(order_id: str, tracking_token: str, lang: str = "uz") -> str:
    """
    Constructs Click/Payme return URL strictly anchored to configured WEB_APP_URL
    so external redirect injection is impossible.
    """
    base = (config.WEB_APP_URL or "").strip().rstrip("/")
    if not base:
        return ""
    parsed = urlparse(base)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        return ""
    clean_lang = lang if lang in ("uz", "ru", "en") else "uz"
    clean_id = _clean_order_id(order_id)
    if tracking_token:
        return f"{parsed.scheme}://{parsed.netloc}/{clean_lang}/orders/{clean_id}?token={tracking_token}"
    return f"{parsed.scheme}://{parsed.netloc}/{clean_lang}/orders/{clean_id}"


async def _resolve_bot_username(request: web.Request) -> str:
    configured = (config.BOT_USERNAME or config.PUBLIC_TELEGRAM_BOT_HANDLE or "").lstrip("@").strip()
    if configured:
        return configured
    cached = request.app.get("bot_username")
    if cached:
        return str(cached).lstrip("@").strip()
    bot = get_app_bot(request.app)
    if bot:
        try:
            me = await bot.get_me()
            if me and me.username:
                request.app["bot_username"] = me.username
                return me.username
        except Exception as exc:
            logger.debug("bot.get_me() failed while resolving username: %s", exc)
    return ""


async def _authorize_web_order_access(
    request: web.Request,
    raw_order_id: str,
) -> tuple[dict | None, bool, web.Response | None]:
    """
    Authorizes access via either verified web customer JWT (owner) OR valid tracking_token.
    Returns `(order, is_owner, error_response)`.
    """
    clean_id = _clean_order_id(raw_order_id)
    if not clean_id:
        return None, False, web.json_response({"error": "Order ID is required"}, status=400, headers=_no_index_headers())

    order = await db.get_order_by_id(clean_id)
    if not order:
        return None, False, web.json_response({"error": "Buyurtma topilmadi"}, status=404, headers=_no_index_headers())

    web_uid = get_verified_web_user_id(request)
    if web_uid and int(order.get("user_id") or 0) == int(web_uid):
        return order, True, None

    provided_token = (
        request.headers.get("X-Tracking-Token")
        or request.query.get("token")
        or ""
    ).strip()
    expected_token = str(order.get("tracking_token") or "").strip()
    if provided_token and expected_token and hmac.compare_digest(provided_token, expected_token):
        return order, False, None

    if not web_uid and not provided_token:
        return None, False, web.json_response({"error": "Unauthorized"}, status=401, headers=_no_index_headers())
    return None, False, web.json_response({"error": "Bu buyurtmaga ruxsat yo'q"}, status=403, headers=_no_index_headers())


@routes.get("/api/public/config")
async def get_public_config_api(request: web.Request):
    facts = get_public_site_facts(config)

    is_active = True
    disabled_message = ""
    click_enabled = False
    payme_enabled = False

    if db.is_configured:
        try:
            sys_settings, cp_settings = await asyncio.gather(
                db.get_system_settings(),
                db.get_click_and_payme_settings(),
            )
            if sys_settings:
                is_active = bool(sys_settings.get("is_active", True))
                disabled_message = str(sys_settings.get("bot_disabled_message") or "")
            availability = PaymentService.get_provider_availability(cp_settings)
            click_enabled = availability["click"]
            payme_enabled = availability["payme"]
        except Exception as exc:
            logger.warning("Public config settings lookup failed: %s", exc)

    payload = {
        **facts,
        "is_active": is_active,
        "disabled_message": disabled_message if not is_active else "",
        "payment_methods": {
            "cash": True,
            "click": click_enabled,
            "payme": payme_enabled,
        },
        "auth": {
            "mode": "telegram_bot_link",
            "turnstile_enabled": TurnstileVerifier.is_enforced(),
            "turnstile_site_key": (config.TURNSTILE_SITE_KEY or "").strip(),
        },
    }
    return web.json_response(payload, headers={"Cache-Control": "public, max-age=30"})


@routes.post("/api/web/auth/start")
async def web_auth_start_api(request: web.Request):
    if not is_web_jwt_secret_valid():
        return web.json_response({"error": "Web authentication is not configured"}, status=503)

    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)

    client_ip = _client_ip(request)
    captcha_ok, captcha_err = await TurnstileVerifier.verify(
        str(data.get("captcha_token") or ""),
        remote_ip=client_ip,
    )
    if not captcha_ok:
        return web.json_response({"error": captcha_err}, status=403)

    bot_username = await _resolve_bot_username(request)
    if not bot_username:
        return web.json_response({"error": "Telegram bot username sozlanmagan"}, status=503)
    provider = get_otp_provider()
    result = await provider.start_verification(
        phone=str(data.get("phone") or ""),
        client_ip=client_ip,
        lang=str(data.get("lang") or "uz"),
        customer_name=str(data.get("customer_name") or ""),
        bot_username=bot_username,
    )
    if not result.ok:
        return web.json_response({"error": result.error}, status=result.status_code)
    if not result.bot_url:
        return web.json_response({"error": "Telegram tasdiqlash havolasi yaratilmadi"}, status=503)

    return web.json_response(
        {
            "nonce": result.nonce,
            "poll_secret": result.poll_secret,
            "bot_url": result.bot_url,
            "expires_in": result.expires_in,
        },
        headers=_no_index_headers(),
    )


@routes.get("/api/web/auth/status")
async def web_auth_status_api(request: web.Request):
    if not is_web_jwt_secret_valid():
        return web.json_response({"error": "Web authentication is not configured"}, status=503)

    nonce = str(request.query.get("nonce") or "").strip()
    poll_secret = str(request.headers.get("X-Poll-Secret") or "").strip()
    provider = get_otp_provider()
    outcome = await provider.check_verification(nonce, poll_secret)

    if outcome.status in ("pending", "bot_started"):
        return web.json_response({"status": outcome.status}, headers=_no_index_headers())

    if outcome.status != "verified" or not outcome.user_id or not outcome.phone:
        return web.json_response(
            {"status": outcome.status, "error": outcome.error},
            status=outcome.status_code,
            headers=_no_index_headers(),
        )

    token = generate_web_customer_token(outcome.user_id, outcome.phone)
    user_row = await db.get_user(outcome.user_id)
    cash_restricted, cash_cancelled_count, cash_blocked_until, cash_restricted_reason = is_user_cash_restricted(user_row)
    return web.json_response(
        {
            "status": "verified",
            "token": token,
            "user": {
                "id": outcome.user_id,
                "full_name": outcome.full_name or (user_row.get("full_name") if user_row else "Mijoz"),
                "phone": outcome.phone,
                "loyalty_points": int((user_row or {}).get("loyalty_points") or 0),
                "cash_restricted": cash_restricted,
                "cash_cancelled_count": cash_cancelled_count,
                "cash_blocked_until": cash_blocked_until,
                "cash_restricted_reason": cash_restricted_reason,
            },
        },
        headers=_no_index_headers(),
    )


@routes.get("/api/web/user/profile")
async def web_user_profile_api(request: web.Request):
    user_id = get_verified_web_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        user_row = await db.get_user(user_id)
        if user_row and user_row.get("is_blocked"):
            return web.json_response({"error": "Sizning akkauntingiz bloklangan."}, status=403)
        if not user_row:
            return web.json_response({
                "id": user_id,
                "full_name": "Mijoz",
                "phone": request.get("web_user_phone"),
                "phone_verified": True,
                "loyalty_points": 0,
                "total_orders": 0,
                "total_spent": 0,
                "cash_restricted": False,
                "cash_cancelled_count": 0,
                "cash_blocked_until": None,
                "cash_restricted_reason": None,
            })
        cash_restricted, cash_cancelled_count, cash_blocked_until, cash_restricted_reason = is_user_cash_restricted(user_row)
        return web.json_response({
            "id": user_id,
            "full_name": user_row.get("full_name") or "Mijoz",
            "phone": user_row.get("phone") or request.get("web_user_phone"),
            "phone_verified": bool(user_row.get("phone") and user_row.get("phone_verified_at")),
            "loyalty_points": int(user_row.get("loyalty_points") or 0),
            "total_orders": int(user_row.get("total_orders") or 0),
            "total_spent": int(user_row.get("total_spent") or 0),
            "cash_restricted": cash_restricted,
            "cash_cancelled_count": cash_cancelled_count,
            "cash_blocked_until": cash_blocked_until,
            "cash_restricted_reason": cash_restricted_reason,
        })
    except Exception:
        logger.exception("Web user profile lookup failed for user %s", user_id)
        return web.json_response({"error": "Profilni yuklab bo'lmadi"}, status=503)


@routes.get("/api/web/user/orders")
async def web_user_orders_api(request: web.Request):
    user_id = get_verified_web_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        limit = max(1, min(50, int(request.query.get("limit", 20) or 20)))
    except (TypeError, ValueError):
        limit = 20
    try:
        user_row = await db.get_user(user_id)
        if user_row and user_row.get("is_blocked"):
            return web.json_response({"error": "Hisobingiz bloklangan"}, status=403, headers=_no_index_headers())
        orders = await db.get_user_orders(user_id, limit=limit, raise_on_error=True)
        return web.json_response(orders, headers=_no_index_headers())
    except Exception:
        logger.exception("Web user orders lookup failed for user %s", user_id)
        return web.json_response({"error": "Buyurtmalar tarixini yuklab bo'lmadi"}, status=503, headers=_no_index_headers())


@routes.post("/api/web/quote")
async def web_quote_api(request: web.Request):
    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Noto'g'ri JSON"}, status=400)

    user_id = get_verified_web_user_id(request)
    raw_coupon = str(data.get("coupon_code") or "").strip()
    coupon_gated = bool(raw_coupon and user_id is None)
    quote, err = await calculate_order_quote(
        raw_items=data.get("items", []),
        fulfillment_mode=str(data.get("fulfillment_mode") or "delivery"),
        coupon_code=None if coupon_gated else raw_coupon,
        use_points=bool(data.get("use_points", False)),
        requested_points=data.get("requested_points"),
        user_id=user_id,
    )
    if err or not quote:
        return web.json_response({"error": err or "Hisob-kitob xatosi"}, status=400)

    cash_restricted = False
    cash_cancelled_count = 0
    cash_blocked_until = None
    cash_restricted_reason = None
    if user_id:
        user_row = await db.get_user(user_id)
        cash_restricted, cash_cancelled_count, cash_blocked_until, cash_restricted_reason = is_user_cash_restricted(user_row)

    coupon_valid = False if coupon_gated else quote.coupon_valid
    coupon_error = "Promokodni qo'llash uchun telefonni tasdiqlang" if coupon_gated else quote.coupon_error

    return web.json_response({
        "items": quote.items,
        "subtotal": quote.subtotal,
        "delivery_fee": quote.delivery_fee,
        "fulfillment_mode": quote.fulfillment_mode,
        "coupon_code": quote.coupon_code,
        "coupon_discount": quote.coupon_discount,
        "coupon_valid": coupon_valid,
        "coupon_error": coupon_error,
        "points_available": quote.points_available,
        "points_max_redeemable": quote.points_max_redeemable,
        "points_used": quote.points_to_deduct,
        "points_used_uzs": quote.points_used_uzs,
        "points_earned": quote.points_earned,
        "total": quote.total,
        "cash_restricted": cash_restricted,
        "cash_cancelled_count": cash_cancelled_count,
        "cash_blocked_until": cash_blocked_until,
        "cash_restricted_reason": cash_restricted_reason,
    })


@routes.post("/api/web/orders")
async def create_web_order_api(request: web.Request):
    try:
        sys_data = await db.get_system_settings()
        if sys_data and not sys_data.get("is_active", True):
            msg = sys_data.get("bot_disabled_message") or "Xizmat ko'rsatish vaqtincha to'xtatilgan."
            return web.json_response({"error": msg}, status=403)
    except Exception as exc:
        logger.warning("Kill-switch check failed on web order (allowing): %s", exc)

    user_id = get_verified_web_user_id(request)
    if not user_id:
        return web.json_response({"error": "Unauthorized"}, status=401)

    idem_key = str(request.headers.get("Idempotency-Key") or "").strip()[:128]
    if idem_key:
        cached = _WEB_ORDER_IDEMPOTENCY_CACHE.get((user_id, idem_key))
        if cached is not None:
            return web.json_response(cached, headers=_no_index_headers())

    user_lock = _get_web_checkout_lock(user_id)
    async with user_lock:
        if idem_key:
            cached = _WEB_ORDER_IDEMPOTENCY_CACHE.get((user_id, idem_key))
            if cached is not None:
                return web.json_response(cached, headers=_no_index_headers())

        try:
            payload = await _read_json_dict(request)
            if payload is None:
                return web.json_response({"error": "So'rov JSON formati noto'g'ri"}, status=400)

            user_data = await db.get_user(user_id)
            if user_data and user_data.get("is_blocked"):
                return web.json_response({"error": "Sizning akkauntingiz bloklangan."}, status=403)

            clean_coupon_code = str(payload.get("coupon_code") or "").strip() or None
            quote, quote_err = await calculate_order_quote(
                raw_items=payload.get("items", []),
                fulfillment_mode=str(payload.get("fulfillment_mode") or "delivery"),
                coupon_code=clean_coupon_code,
                use_points=bool(payload.get("use_points", False)),
                requested_points=payload.get("requested_points"),
                user_id=user_id,
            )
            if quote_err or not quote:
                return web.json_response({"error": quote_err or "Buyurtma tarkibi noto'g'ri"}, status=400)

            if clean_coupon_code and not quote.coupon_valid:
                return web.json_response({"error": quote.coupon_error or "Kupon yaroqsiz"}, status=400)

            session_phone = normalize_uz_phone(str(request.get("web_user_phone") or ""))
            payload_phone = normalize_uz_phone(str(payload.get("phone") or ""))
            verified_db_phone = normalize_uz_phone(str((user_data or {}).get("phone") or ""))
            clean_phone = session_phone or verified_db_phone or payload_phone
            if not clean_phone:
                return web.json_response(
                    {"error": "Tasdiqlangan telefon raqami talab qilinadi (+998 XX XXX XX XX)"},
                    status=400,
                )

            customer_name = str(
                payload.get("customer_name")
                or (user_data or {}).get("full_name")
                or "Mijoz"
            ).strip()[:120]

            if quote.fulfillment_mode == "pickup":
                delivery_address = "Olib ketish"
                location_payload = {}
            else:
                delivery_address = str(payload.get("delivery_address") or "").strip()
                if len(delivery_address) < 6:
                    return web.json_response({"error": "Yetkazib berish manzilini kiriting"}, status=400)
                location_payload, zone_err = validate_delivery_location_and_min_order(
                    get_public_branches(config),
                    payload.get("location"),
                    int(quote.subtotal),
                    default_radius_km=float(config.DELIVERY_MAX_RADIUS_KM or 15.0),
                )
                if zone_err:
                    return web.json_response({"error": zone_err}, status=400)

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
            if p_method in ("click", "payme"):
                cp_settings = await db.get_click_and_payme_settings()
                method_error = PaymentService.validate_method_enabled(p_method, cp_settings)
                if method_error:
                    return web.json_response({"error": method_error}, status=400)

            lang = str(payload.get("language") or "uz").lower().strip()
            if lang not in ("uz", "ru", "en"):
                lang = "uz"

            order_payload = {
                "delivery_fee": quote.delivery_fee,
                "discount": quote.coupon_discount,
                "loyalty_points_used": quote.points_used_uzs,
                "delivery_address": delivery_address,
                "location": location_payload,
                "note": str(payload.get("note") or "")[:500],
                "coupon_code": quote.coupon_code,
                "language": lang,
                "payment_method": p_method,
            }

            order = await db.create_order(
                user_id,
                order_payload,
                prevalidated_items=quote.items,
                prevalidated_subtotal=quote.subtotal,
                order_source="web",
                customer_name=customer_name,
                customer_phone=clean_phone,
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

            tracking_token = str(order.get("tracking_token") or "")
            if not tracking_token:
                saved_order = await db.get_order_by_id(order["id"])
                if saved_order and saved_order.get("tracking_token"):
                    tracking_token = str(saved_order["tracking_token"])
                    order["tracking_token"] = tracking_token

            bot = get_app_bot(request.app)
            if bot and config.ADMIN_CHAT_ID:
                asyncio.create_task(_notify_new_order_admin(bot, order["id"]))

            payment_url = ""
            if p_method in ("click", "payme") and int(float(order.get("total") or 0)) > 0:
                try:
                    order_total = int(float(order.get("total") or 0))
                    return_url = _build_safe_web_return_url(order["id"], tracking_token, lang)
                    payment_url = await PaymentService.generate_payment_url(
                        order["id"],
                        p_method,
                        order_total,
                        return_url=return_url,
                        include_payme_callback=bool(return_url),
                        lang=lang,
                    )
                except Exception as pe:
                    logger.warning("Web payment URL generation failed for order %s: %s", order["id"], pe)

            response_body = {
                "success": True,
                "order": {
                    **order,
                    "tracking_token": tracking_token,
                    "order_source": "web",
                },
                "payment_url": payment_url,
            }
            if idem_key:
                _WEB_ORDER_IDEMPOTENCY_CACHE[(user_id, idem_key)] = response_body
            return web.json_response(response_body, headers=_no_index_headers())
        except Exception as exc:
            logger.exception("Exception during web order creation: %s", exc)
            return web.json_response({"error": "Buyurtma yaratishda server xatosi"}, status=500)


@routes.get("/api/web/orders/{order_id}/status")
async def web_order_status_api(request: web.Request):
    order, is_owner, err_resp = await _authorize_web_order_access(request, request.match_info.get("order_id", ""))
    if err_resp or not order:
        return err_resp

    raw_addr = str(order.get("delivery_address") or "").strip().lower()
    fulfillment_mode = "pickup" if raw_addr in {"olib ketish", "pickup"} else "delivery"

    points_used = int(float(order.get("loyalty_points_used") or 0))
    point_value_uzs = max(1, int(getattr(config, "LOYALTY_POINTS_VALUE", 10) or 10))
    body = {
        "id": order.get("id"),
        "status": order.get("status"),
        "fulfillment_mode": fulfillment_mode,
        "items": order.get("items") or [],
        "subtotal": int(float(order.get("subtotal") or 0)),
        "delivery_fee": int(float(order.get("delivery_fee") or 0)),
        "discount": int(float(order.get("discount") or 0)),
        "coupon_code": order.get("coupon_code"),
        "loyalty_points_used": points_used,
        "loyalty_points_used_uzs": points_used * point_value_uzs,
        "total": int(float(order.get("total") or 0)),
        "payment_method": order.get("payment_method") or "cash",
        "payment_status": order.get("payment_status") or "pending",
        "rating": order.get("rating"),
        "order_source": order.get("order_source") or "telegram",
        "created_at": order.get("created_at"),
        "updated_at": order.get("updated_at"),
    }
    # Never expose PII (address, phone, name, note, coordinates) to token-only requests
    if is_owner:
        body.update({
            "delivery_address": order.get("delivery_address"),
            "location": order.get("location"),
            "customer_name": order.get("customer_name"),
            "customer_phone": order.get("customer_phone"),
            "note": order.get("note"),
        })

    return web.json_response(body, headers=_no_index_headers())


@routes.get("/api/web/orders/{order_id}/payment-status")
async def web_order_payment_status_api(request: web.Request):
    order, _, err_resp = await _authorize_web_order_access(request, request.match_info.get("order_id", ""))
    if err_resp or not order:
        return err_resp

    return web.json_response(
        {
            "order_id": order.get("id"),
            "payment_method": order.get("payment_method") or "cash",
            "payment_status": order.get("payment_status") or "pending",
            "payment_confirmed_at": order.get("payment_confirmed_at"),
            "total": int(float(order.get("total") or 0)),
        },
        headers=_no_index_headers(),
    )


@routes.get("/api/web/orders/{order_id}/payment-link")
async def web_order_payment_link_api(request: web.Request):
    order, _, err_resp = await _authorize_web_order_access(request, request.match_info.get("order_id", ""))
    if err_resp or not order:
        return err_resp

    provider = str(request.query.get("provider") or order.get("payment_method") or "click").lower().strip()
    if provider not in ("click", "payme"):
        return web.json_response(
            {"error": "Noto'g'ri to'lov provayderi (click yoki payme bo'lishi kerak)"},
            status=400,
            headers=_no_index_headers(),
        )
    if order.get("status") == "cancelled":
        return web.json_response({"error": "Buyurtma bekor qilingan"}, status=400, headers=_no_index_headers())
    if order.get("payment_status") == "paid":
        return web.json_response(
            {"error": "Buyurtma uchun to'lov allaqachon to'langan", "status": "paid"},
            status=400,
            headers=_no_index_headers(),
        )

    order_method = str(order.get("payment_method") or "cash").lower().strip()
    if provider != order_method:
        return web.json_response(
            {"error": f"Bu buyurtma uchun faqat tanlangan to'lov usuli ({order_method}) ishlatiladi"},
            status=400,
            headers=_no_index_headers(),
        )

    total = int(float(order.get("total") or 0))
    if total <= 0:
        return web.json_response(
            {"error": "Buyurtma summasi 0 so'm — onlayn to'lov talab etilmaydi"},
            status=400,
            headers=_no_index_headers(),
        )

    lang = str(request.query.get("lang") or order.get("language") or "uz").lower().strip()
    if lang not in ("uz", "ru", "en"):
        lang = "uz"
    tracking_token = str(order.get("tracking_token") or "")
    return_url = _build_safe_web_return_url(order["id"], tracking_token, lang)
    payment_url = await PaymentService.generate_payment_url(
        order["id"],
        provider,
        total,
        return_url=return_url,
        include_payme_callback=bool(return_url),
        lang=lang,
    )
    if not payment_url:
        return web.json_response(
            {"error": f"{provider.title()} to'lov tizimi hali sozlanmagan"},
            status=503,
            headers=_no_index_headers(),
        )

    return web.json_response(
        {
            "order_id": order["id"],
            "provider": provider,
            "amount": total,
            "payment_url": payment_url,
        },
        headers=_no_index_headers(),
    )


@routes.post("/api/web/orders/{order_id}/cancel")
async def web_order_cancel_api(request: web.Request):
    order, _, err_resp = await _authorize_web_order_access(request, request.match_info.get("order_id", ""))
    if err_resp or not order:
        return err_resp

    order_id = str(order.get("id") or "")
    owner_user_id = order.get("user_id")
    if not owner_user_id:
        return web.json_response({"error": "Buyurtma egasi topilmadi"}, status=400, headers=_no_index_headers())

    try:
        outcome = await db.cancel_customer_order(order_id, int(owner_user_id))
        if outcome.get("success"):
            return web.json_response(outcome, headers=_no_index_headers())
        if outcome.get("error") == "not_found":
            return web.json_response({"error": "Buyurtma topilmadi"}, status=404, headers=_no_index_headers())
        if outcome.get("error") == "paid_online_not_self_cancellable":
            return web.json_response(
                {"error": "To'langan onlayn buyurtmani bekor qilish uchun operator bilan bog'laning."},
                status=409,
                headers=_no_index_headers(),
            )
        if outcome.get("error") == "not_cancellable":
            return web.json_response(
                {"error": "Faqat yangi buyurtmani bekor qilish mumkin."},
                status=409,
                headers=_no_index_headers(),
            )
        return web.json_response({"error": "Buyurtmani bekor qilib bo'lmadi"}, status=500, headers=_no_index_headers())
    except Exception:
        logger.exception("Web order cancellation failed for order %s", order_id)
        return web.json_response(
            {"error": "Bekor qilish xizmati ishlamadi."},
            status=503,
            headers=_no_index_headers(),
        )


@routes.post("/api/web/orders/{order_id}/rate")
async def web_order_rate_api(request: web.Request):
    order, _, err_resp = await _authorize_web_order_access(request, request.match_info.get("order_id", ""))
    if err_resp or not order:
        return err_resp

    data = await _read_json_dict(request)
    if data is None:
        return web.json_response({"error": "Invalid payload"}, status=400, headers=_no_index_headers())
    try:
        rating = int(data.get("rating", 0))
    except Exception:
        return web.json_response({"error": "Invalid payload"}, status=400, headers=_no_index_headers())

    if rating < 1 or rating > 5:
        return web.json_response({"error": "Rating must be 1-5"}, status=400, headers=_no_index_headers())

    owner_user_id = int(order.get("user_id") or 0)
    ok, reason = await db.update_order_rating_detailed(str(order["id"]), owner_user_id, rating)
    if ok:
        return web.json_response({"success": True, "rating": rating}, headers=_no_index_headers())
    if reason == "already_rated":
        return web.json_response({"error": "Bu buyurtma allaqachon baholangan"}, status=409, headers=_no_index_headers())
    if reason == "not_delivered":
        return web.json_response({"error": "Faqat yetkazilgan buyurtmani baholash mumkin"}, status=409, headers=_no_index_headers())
    return web.json_response({"error": "Order not found"}, status=404, headers=_no_index_headers())
