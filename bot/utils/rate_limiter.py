"""
In-memory sliding-window rate limiter with Telegram user keying for CGNAT safety,
proxy-safe IP extraction, and bounded memory.
"""
import ipaddress
import logging
import time
from collections import OrderedDict, deque
from aiohttp import web

from bot.config import config

logger = logging.getLogger(__name__)

_EXEMPT_PREFIXES = (
    "/health",
    "/live",
    "/ready",
    "/webhook/",
    "/api/payments/click/",
    "/api/payments/payme",
)

# Specific prefix -> (window_seconds, max_requests)
_RULES = [
    ("/api/auth/pin", 60, 5),           # strict PIN brute-force protection (always IP-keyed)
    ("/api/auth/verify", 60, 15),
    ("/api/web/auth/start", 60, 10),    # strict IP-keyed nonce issuance limit
    ("/api/web/auth/status", 60, 60),
    ("/api/web/auth/telegram", 60, 15),
    ("/api/web/quote", 60, 60),
    ("/api/web/orders", 60, 20),
    ("/api/web/user/", 60, 60),
    ("/api/public/", 60, 1000),
    ("/api/orders", 60, 20),            # 20 orders/min per verified Telegram user (or IP if unauth)
    ("/api/coupon/validate", 60, 25),
    ("/api/order/", 60, 60),
    ("/api/admin/", 60, 180),
    ("/api/courier/", 60, 120),
    ("/api/menu", 60, 1000),            # cached endpoint; safe for high CGNAT bursts
    ("/api/promotions", 60, 1000),      # cached endpoint
    ("/api/payments/methods", 60, 1000),
]
_DEFAULT_WINDOW_SECONDS = 60
_DEFAULT_MAX_REQUESTS = 180

_MAX_TRACKED_KEYS = 25000
_hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
_last_cleanup = 0.0
_CLEANUP_INTERVAL = 180


def _trusted_networks():
    nets = []
    for raw in (getattr(config, "TRUSTED_PROXIES", None) or []):
        try:
            nets.append(ipaddress.ip_network(str(raw).strip(), strict=False))
        except ValueError:
            continue
    return nets


def _is_trusted_proxy(ip_str: str | None) -> bool:
    if not ip_str:
        return False
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False
    return any(addr in net for net in _trusted_networks())


def _is_valid_ip(ip_str: str | None) -> bool:
    if not ip_str:
        return False
    try:
        ipaddress.ip_address(ip_str.strip())
        return True
    except ValueError:
        return False


def _client_ip(request: web.Request) -> str:
    remote_ip = (request.remote or "").strip()
    if not _is_trusted_proxy(remote_ip):
        return remote_ip or "unknown"

    xff = request.headers.get("X-Forwarded-For")
    if xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        for candidate in reversed(parts):
            if _is_valid_ip(candidate) and not _is_trusted_proxy(candidate):
                return candidate
        for candidate in reversed(parts):
            if _is_valid_ip(candidate):
                return candidate

    real_ip = (request.headers.get("X-Real-IP") or "").strip()
    if _is_valid_ip(real_ip):
        return real_ip

    return remote_ip or "unknown"


def _rate_subject(request: web.Request, rule_key: str) -> str:
    # Auth endpoints must always remain IP-rate-limited
    if rule_key not in (
        "/api/auth/pin",
        "/api/auth/verify",
        "/api/web/auth/start",
        "/api/web/auth/status",
        "/api/web/auth/telegram",
    ):
        admin_payload = request.get("admin_payload")
        if isinstance(admin_payload, dict) and admin_payload.get("id") is not None:
            return f"adm:{admin_payload['id']}:{admin_payload.get('role', '')}"
        tg_uid = request.get("tg_user_id")
        if tg_uid:
            return f"tg:{tg_uid}"
        web_uid = request.get("web_user_id")
        if web_uid:
            return f"web:{web_uid}"
    return _client_ip(request)


def _rule_for(path: str):
    for prefix, window, limit in _RULES:
        if path.startswith(prefix):
            return prefix, window, limit
    return "__default__", _DEFAULT_WINDOW_SECONDS, _DEFAULT_MAX_REQUESTS


def _cleanup(now: float) -> None:
    global _last_cleanup
    if now - _last_cleanup < _CLEANUP_INTERVAL and len(_hits) < _MAX_TRACKED_KEYS:
        return
    _last_cleanup = now
    stale_keys = []
    for key, hits in _hits.items():
        while hits and now - hits[0] > 3600:
            hits.popleft()
        if not hits:
            stale_keys.append(key)
    for key in stale_keys:
        _hits.pop(key, None)

    while len(_hits) >= _MAX_TRACKED_KEYS:
        _hits.popitem(last=False)


@web.middleware
async def rate_limit_middleware(request: web.Request, handler):
    if request.method == "OPTIONS":
        return await handler(request)

    path = request.path
    if any(path.startswith(prefix) for prefix in _EXEMPT_PREFIXES):
        return await handler(request)

    rule_key, window, limit = _rule_for(path)
    subject = _rate_subject(request, rule_key)
    now = time.monotonic()
    _cleanup(now)

    key = (subject, rule_key)
    hits = _hits.get(key)
    if hits is None:
        hits = deque()
        _hits[key] = hits
    else:
        _hits.move_to_end(key)

    while hits and now - hits[0] > window:
        hits.popleft()

    if len(hits) >= limit:
        logger.warning(
            "rate_limit.blocked subject=%s path=%s rule=%s hits=%d limit=%d",
            subject, path, rule_key, len(hits), limit,
        )
        return web.json_response(
            {"error": "Juda ko'p so'rov. Birozdan so'ng qayta urinib ko'ring."},
            status=429,
        )

    hits.append(now)
    return await handler(request)
