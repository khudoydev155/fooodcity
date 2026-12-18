import base64
import hashlib
import hmac
import json
import logging
import time
from typing import Any
from urllib.parse import parse_qsl
import jwt
from aiohttp import web
from bot.config import config

logger = logging.getLogger(__name__)

TOKEN_LIFETIME = 86400  # 24 soat
INIT_DATA_MAX_AGE = 86400  # 24 soat
WEB_CUSTOMER_TOKEN_TYP = "web_customer"
MIN_WEB_JWT_SECRET_LENGTH = 32
BOT_APP_KEY: web.AppKey[Any] = web.AppKey("bot", object)


def get_app_bot(app: web.Application | None) -> Any:
    if app is None:
        return None
    if BOT_APP_KEY in app:
        return app[BOT_APP_KEY]
    return app.get("bot")


def is_web_jwt_secret_valid(secret: str | None = None) -> bool:
    """Fail-closed check: WEB_JWT_SECRET must be set and >= 32 bytes."""
    raw = config.WEB_JWT_SECRET if secret is None else secret
    clean = (raw or "").strip()
    return len(clean.encode("utf-8")) >= MIN_WEB_JWT_SECRET_LENGTH


def _is_strong_admin_pin() -> bool:
    pin = (config.ADMIN_PIN or "").strip()
    return bool(pin and pin not in ("111111", "123456", "000000") and len(pin) >= 6)


def admin_pin_fingerprint() -> str:
    pin = (config.ADMIN_PIN or "").strip()
    if not pin or not config.BOT_TOKEN:
        return ""
    return hmac.new(config.BOT_TOKEN.encode(), f"pin:{pin}".encode(), hashlib.sha256).hexdigest()[:16]


def generate_admin_token(user_id: int, role: str) -> str:
    """Adminga HMAC yordamida vaqtinchalik xavfsiz token generatsiya qiladi."""
    payload = {
        "id": user_id,
        "role": role,
        "exp": int(time.time()) + TOKEN_LIFETIME,
    }
    if int(user_id) == 0:
        payload["pin_fp"] = admin_pin_fingerprint()
    payload_bytes = json.dumps(payload).encode()
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode().rstrip("=")

    signature = hmac.new(
        config.BOT_TOKEN.encode(),
        payload_b64.encode(),
        hashlib.sha256,
    ).hexdigest()

    return f"{payload_b64}.{signature}"


def verify_admin_token_logic(token: str) -> dict | None:
    """Token imzosi va muddatini tekshiradi."""
    if not token or not config.BOT_TOKEN:
        return None
    parts = token.split(".")
    if len(parts) != 2:
        return None

    payload_b64, signature = parts

    expected_signature = hmac.new(
        config.BOT_TOKEN.encode(),
        payload_b64.encode(),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_signature, signature):
        return None

    try:
        padding = "=" * ((4 - len(payload_b64) % 4) % 4)
        payload_bytes = base64.urlsafe_b64decode(payload_b64 + padding)
        payload = json.loads(payload_bytes)
        if payload.get("typ") == WEB_CUSTOMER_TOKEN_TYP:
            return None
        if payload.get("exp", 0) < time.time():
            return None
        if int(payload.get("id", -1)) == 0:
            expected_fp = admin_pin_fingerprint()
            token_fp = str(payload.get("pin_fp") or "")
            if not _is_strong_admin_pin() or not expected_fp or not hmac.compare_digest(token_fp, expected_fp):
                return None
        return payload
    except Exception as e:
        logger.error(f"Token decode xatoligi: {e}")
        return None


def generate_web_customer_token(user_id: int, phone: str) -> str:
    """Issues an HS256 JWT scoped exclusively to web customer routes."""
    secret = (config.WEB_JWT_SECRET or "").strip()
    if not is_web_jwt_secret_valid(secret):
        raise RuntimeError(
            f"WEB_JWT_SECRET must be configured with at least {MIN_WEB_JWT_SECRET_LENGTH} bytes"
        )
    if int(user_id) <= 0:
        raise ValueError("Stage 1 web customer token requires positive telegram user_id")
    now = int(time.time())
    ttl = max(300, int(config.WEB_JWT_TTL_SECONDS or 604800))
    payload = {
        "sub": str(int(user_id)),
        "uid": int(user_id),
        "phone": str(phone),
        "typ": WEB_CUSTOMER_TOKEN_TYP,
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def verify_web_customer_token(token: str) -> dict | None:
    """Validates a web customer JWT signed with WEB_JWT_SECRET. Rejects admin/other tokens."""
    secret = (config.WEB_JWT_SECRET or "").strip()
    if not token or not is_web_jwt_secret_valid(secret):
        return None
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            options={"require": ["exp", "sub", "typ"]},
        )
        if payload.get("typ") != WEB_CUSTOMER_TOKEN_TYP:
            return None
        uid = payload.get("uid") or payload.get("sub")
        uid_int = int(uid)
        if uid_int <= 0:
            return None
        phone = str(payload.get("phone") or "").strip()
        if not phone:
            return None
        return {"id": uid_int, "phone": phone, "typ": WEB_CUSTOMER_TOKEN_TYP}
    except Exception:
        return None


def verify_tg_init_data_user(init_data: str, bot_token: str) -> int | None:
    """Validates Telegram Mini App initData once and extracts verified user_id."""
    try:
        if not init_data or not bot_token:
            return None

        vals = dict(parse_qsl(init_data))
        if "hash" not in vals:
            return None

        hash_str = vals.pop("hash")
        data_check_str = "\n".join(f"{k}={v}" for k, v in sorted(vals.items()))

        secret_key = hmac.new(b"WebAppData", bot_token.strip().encode(), hashlib.sha256).digest()
        calc_hash = hmac.new(secret_key, data_check_str.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc_hash, hash_str):
            return None

        auth_date = int(vals.get("auth_date", 0))
        now = time.time()
        if not auth_date or (now - auth_date) > INIT_DATA_MAX_AGE or (auth_date - now) > 300:
            return None

        user_info = json.loads(vals.get("user", "{}"))
        uid = user_info.get("id")
        return int(uid) if uid else None
    except Exception:
        return None


def extract_token(request: web.Request) -> str | None:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header.split(" ", 1)[1].strip()
    return None


def extract_web_token(request: web.Request) -> str | None:
    explicit = request.headers.get("X-Web-Token", "").strip()
    if explicit:
        return explicit
    return extract_token(request)


@web.middleware
async def security_middleware(request: web.Request, handler):
    """
    Validates Bearer admin/courier tokens, web customer JWTs (with separate secret),
    and Telegram initData once per request, revokes demoted admin roles via cached DB
    lookup, and applies defensive HTTP headers.
    """
    token = extract_token(request)
    if token:
        payload = verify_admin_token_logic(token)
        if payload:
            uid = payload.get("id")
            if isinstance(uid, int) and uid > 0:
                from bot.database import db
                if db.is_configured:
                    from bot.middlewares.auth import get_cached_role
                    live_role = await get_cached_role(uid)
                    if not live_role or live_role != payload.get("role"):
                        payload = None
        request["admin_payload"] = payload

    web_token = extract_web_token(request)
    if web_token:
        web_payload = verify_web_customer_token(web_token)
        if web_payload:
            request["web_user_id"] = web_payload["id"]
            request["web_user_phone"] = web_payload["phone"]

    init_data = request.headers.get("X-TG-Init-Data")
    if init_data:
        tg_uid = verify_tg_init_data_user(init_data, config.BOT_TOKEN)
        if tg_uid:
            request["tg_user_id"] = tg_uid

    try:
        resp = await handler(request)
    except web.HTTPException as exc:
        resp = exc
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers["Server"] = "FoodCity"
    if request.path.startswith("/api/"):
        resp.headers.setdefault("X-Frame-Options", "DENY")
        if "Cache-Control" not in resp.headers:
            resp.headers["Cache-Control"] = "no-store"
    return resp
