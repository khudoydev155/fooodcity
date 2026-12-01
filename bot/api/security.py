import base64
import hashlib
import hmac
import json
import logging
import time
from urllib.parse import parse_qsl
from aiohttp import web
from bot.config import config

logger = logging.getLogger(__name__)

TOKEN_LIFETIME = 86400  # 24 soat
INIT_DATA_MAX_AGE = 86400  # 24 soat


def generate_admin_token(user_id: int, role: str) -> str:
    """Adminga HMAC yordamida vaqtinchalik xavfsiz token generatsiya qiladi."""
    payload = {
        "id": user_id,
        "role": role,
        "exp": int(time.time()) + TOKEN_LIFETIME,
    }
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
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception as e:
        logger.error(f"Token decode xatoligi: {e}")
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


@web.middleware
async def security_middleware(request: web.Request, handler):
    """
    Validates Bearer admin/courier tokens and Telegram initData once per request,
    revokes demoted roles via cached DB lookup, and applies defensive HTTP headers.
    """
    token = extract_token(request)
    if token:
        payload = verify_admin_token_logic(token)
        if payload:
            uid = payload.get("id")
            if isinstance(uid, int) and uid > 0:
                from bot.database import db
                if db.client is not None:
                    from bot.middlewares.auth import get_cached_role
                    live_role = await get_cached_role(uid)
                    if not live_role or live_role != payload.get("role"):
                        payload = None
            if payload:
                request["admin_payload"] = payload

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
