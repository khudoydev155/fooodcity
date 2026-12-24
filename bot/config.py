import json
import logging
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    # ── Core ──────────────────────────────────────────────────
    BOT_TOKEN: str = ""
    BOT_USERNAME: str = ""
    DATABASE_URL: str = ""
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_KEY: str = ""
    SUPABASE_ANON_KEY: str = ""

    # ── App URLs ───────────────────────────────────────────────
    MINI_APP_URL: str = ""
    ADMIN_PANEL_URL: str = ""
    WEB_APP_URL: str = ""
    WEBHOOK_URL: str = ""
    WEBHOOK_SECRET: str = "default_secret"
    LOCAL_API_ONLY: bool = False
    LOCAL_POLLING: bool = False
    FORCE_SUPABASE_IPV6: bool = False
    ALLOWED_CORS_ORIGINS: List[str] = []

    # ── Web Ordering & Auth (Stage 1) ──────────────────────────
    WEB_JWT_SECRET: str = ""
    WEB_JWT_TTL_SECONDS: int = 604800        # 7 days
    WEB_NONCE_TTL_SECONDS: int = 300         # 5 minutes
    WEB_AUTH_PHONE_LIMIT_WINDOW_SEC: int = 600
    WEB_AUTH_PHONE_LIMIT_MAX: int = 3
    WEB_AUTH_PHONE_DAILY_MAX: int = 10
    WEB_AUTH_IP_DAILY_MAX: int = 40

    # ── Cloudflare Turnstile CAPTCHA hook ──────────────────────
    TURNSTILE_SITE_KEY: str = ""
    TURNSTILE_SECRET_KEY: str = ""
    TURNSTILE_REQUIRED: bool = False

    # ── Single Public Site Config Source (Project Facts) ───────
    PUBLIC_SITE_NAME: str = "GUSTO"
    PUBLIC_DELIVERY_MODE: str = "fixed"
    DELIVERY_MAX_RADIUS_KM: float = 15.0
    PUBLIC_OPENING_HOURS: str = ""
    PUBLIC_PHONES: List[str] = []
    PUBLIC_INSTAGRAM_HANDLE: str = "@fooodcity_official"
    PUBLIC_INSTAGRAM_URL: str = "https://www.instagram.com/fooodcity_official/"
    PUBLIC_TELEGRAM_BOT_HANDLE: str = "@foood_city_official_bot"
    PUBLIC_BRANCHES_JSON: str = ""
    REDIS_URL: str = ""
    ORDER_SLA_ALERT_MINUTES: int = 10
    UNVERIFIED_MAX_ACTIVE_CASH_ORDERS: int = 2

    # ── Admin ──────────────────────────────────────────────────
    ADMIN_CHAT_ID: int = 0
    SUPERADMIN_IDS: List[int] = []
    ADMIN_PIN: str = "111111"

    # ── Business Rules ─────────────────────────────────────────
    LOYALTY_POINTS_VALUE: int = 10
    DELIVERY_FEE: int = 15000
    CASH_CANCEL_BLOCK_THRESHOLD: int = 1   # restrict cash payment after >=N customer cash cancellations (0=disabled)
    CASH_BLOCK_DURATION_HOURS: int = 0     # 0=stays restricted until admin resets; >0=auto-unblock after N hours
    PENDING_ONLINE_ORDER_TTL_MINUTES: int = 30
    TRUSTED_PROXIES: List[str] = [
        "127.0.0.1/32",
        "::1/128",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
    ]
    PORT: int = 8000
    DB_THREAD_WORKERS: int = 64
    SENTRY_DSN: str = ""

    # ── Click & Payme Payment Settings ─────────────────────────
    CLICK_SERVICE_ID: str = ""
    CLICK_MERCHANT_ID: str = ""
    CLICK_SECRET_KEY: str = ""
    CLICK_MERCHANT_USER_ID: str = ""

    PAYME_MERCHANT_ID: str = ""
    PAYME_SECRET_KEY: str = ""
    PAYME_TEST_MODE: bool = True

    # ── Storage (Phase 2) ──────────────────────────────────────
    # Supabase Storage bucket name — must be created manually in dashboard
    STORAGE_BUCKET: str = "menu-images"

    # ── Image Pipeline (Phase 2) ───────────────────────────────
    IMAGE_MAX_SIZE_MB: int = 10
    IMAGE_MAIN_MAX_PX: int = 800       # max dimension for main image
    IMAGE_THUMB_PX: int = 300          # exact size for square thumbnail
    IMAGE_WEBP_QUALITY: int = 82       # WebP quality (82 = best size/quality tradeoff)
    IMAGE_ARCHIVE_RETENTION_DAYS: int = 30   # days before archived images are purged

    # ── Upload Rate Limiting (Phase 2) ─────────────────────────
    UPLOAD_RATE_LIMIT: int = 10        # uploads per admin per minute
    UPLOAD_LOCK_TTL_SECONDS: int = 120 # max seconds an upload lock is held

    def __init__(self, **values):
        super().__init__(**values)
        import os
        if not self.SUPABASE_URL:
            self.SUPABASE_URL = os.getenv("PROJECT_URL", "")
        if not self.SUPABASE_SERVICE_KEY:
            self.SUPABASE_SERVICE_KEY = os.getenv("SERVICE_ROLE", "")
        if not self.SUPABASE_ANON_KEY:
            self.SUPABASE_ANON_KEY = os.getenv("ANON_PUBLIC", "")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


config = Settings()


def get_public_branches(cfg: "Settings" = config) -> List[Dict[str, Any]]:
    raw = (cfg.PUBLIC_BRANCHES_JSON or "").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("PUBLIC_BRANCHES_JSON must contain a valid JSON array") from exc
    if not isinstance(parsed, list) or not all(isinstance(branch, dict) for branch in parsed):
        raise ValueError("PUBLIC_BRANCHES_JSON must contain an array of branch objects")
    return parsed


def get_public_site_facts(cfg: "Settings" = config) -> Dict[str, Any]:
    """Single source of truth for public storefront metadata & delivery/contact config."""
    bot_handle = (cfg.PUBLIC_TELEGRAM_BOT_HANDLE or "").strip()
    if not bot_handle and cfg.BOT_USERNAME:
        bot_handle = f"@{cfg.BOT_USERNAME.lstrip('@')}"
    bot_username = bot_handle.lstrip("@")
    return {
        "site_name": cfg.PUBLIC_SITE_NAME,
        "delivery": {
            "mode": cfg.PUBLIC_DELIVERY_MODE,
            "fee": int(cfg.DELIVERY_FEE),
            "max_radius_km": float(cfg.DELIVERY_MAX_RADIUS_KM or 15.0),
            "currency": "UZS",
        },
        "loyalty": {
            # Live create_order_atomic + database.py awards 1 pt per 1,000 UZS, 1 pt = 10 UZS, max 30%
            "earn_per_uzs": 1000,
            "point_value_uzs": max(1, int(cfg.LOYALTY_POINTS_VALUE or 10)),
            "max_discount_percent": 30,
        },
        "contacts": {
            "phones": list(cfg.PUBLIC_PHONES),
            "instagram_handle": cfg.PUBLIC_INSTAGRAM_HANDLE,
            "instagram_url": cfg.PUBLIC_INSTAGRAM_URL,
            "telegram_bot_handle": bot_handle,
            "telegram_bot_url": f"https://t.me/{bot_username}" if bot_username else "",
            "opening_hours": cfg.PUBLIC_OPENING_HOURS,
        },
        "branches": get_public_branches(cfg),
    }


def validate_startup_config(cfg: "Settings") -> None:
    """
    Bot ishga tushishidan OLDIN kritik sozlamalarni tekshiradi.

    MUHIM: bu funksiya bo'lmasa, noto'g'ri/bo'sh konfiguratsiya bilan ham
    process "muvaffaqiyatli" ishga tushadi — masalan DATABASE_URL bo'sh
    bo'lsa, ``DatabaseManager`` DB pool'siz holatda davom etadi. Natijada health-check "OK" ko'rsatadi,
    lekin HAR BIR so'rov aslida ishlamaydi — muammo faqat foydalanuvchi
    shikoyat qilgandan keyin bilinadi. Fail-fast (darhol to'xtash) bunday
    "yarim ishlaydigan" holatning oldini oladi.
    """
    errors = []

    if not cfg.BOT_TOKEN:
        errors.append("BOT_TOKEN bo'sh — .env faylida BOT_TOKEN ni to'ldiring")
    if not cfg.DATABASE_URL:
        errors.append("DATABASE_URL bo'sh — PostgreSQL ulanish manzilini .env orqali to'ldiring")
    if not (cfg.LOCAL_API_ONLY or cfg.LOCAL_POLLING):
        webhook_base = (cfg.WEBHOOK_URL or "").strip()
        if not webhook_base:
            errors.append("WEBHOOK_URL bo'sh — Telegram webhook o'rnatib bo'lmaydi")
        elif not webhook_base.lower().startswith("https://"):
            errors.append("WEBHOOK_URL HTTPS bilan boshlanishi shart (https://...)")

    # Standart qiymatlar — ular xavfsizlik uchun ATAYLAB zaif, faqat
    # local/dev muhitda ishlatish uchun. Production'da qoldirilsa, bu
    # butun himoyani (webhook imzosi / admin panel) bekor qiladi.
    if (cfg.WEBHOOK_SECRET or "").strip() == "default_secret" or len((cfg.WEBHOOK_SECRET or "").strip()) < 16:
        errors.append(
            "WEBHOOK_SECRET standart yoki juda qisqa (<16 belgi) — "
            "buni maxfiy, tasodifiy qatorga almashtiring, aks holda "
            "webhook xavfsizlik tekshiruvi ishlamaydi"
        )
    if cfg.ADMIN_PIN in ("111111", "123456", "000000") or len(cfg.ADMIN_PIN.strip()) < 6:
        errors.append(
            "ADMIN_PIN hali standart yoki zaif qiymatda ('111111'/'123456'/'000000' yoki <6 belgi) — "
            "bu admin panelni himoyasiz qoldiradi, .env orqali kuchli 6+ belgili PIN o'rnating"
        )

    if errors:
        details = "\n".join(f"  • {e}" for e in errors)
        raise RuntimeError(
            f"❌ Konfiguratsiya xatosi — bot ISHGA TUSHMAYDI, avval tuzating:\n{details}"
        )

    is_prod = not (cfg.LOCAL_API_ONLY or cfg.LOCAL_POLLING)
    if is_prod and cfg.WEB_APP_URL and len((cfg.WEB_JWT_SECRET or "").strip().encode("utf-8")) < 32:
        logger.warning(
            "WEB_APP_URL is set in production mode, but WEB_JWT_SECRET is missing or shorter than 32 bytes; web auth endpoints will return 503."
        )
    if is_prod and not cfg.ADMIN_CHAT_ID and not cfg.SUPERADMIN_IDS:
        logger.warning("ADMIN_CHAT_ID and SUPERADMIN_IDS are unset; Telegram admin alerts/commands will have no recipients.")
    if is_prod and cfg.PAYME_MERCHANT_ID and cfg.PAYME_SECRET_KEY and cfg.PAYME_TEST_MODE:
        logger.warning("PAYME_TEST_MODE is true in production while Payme credentials are configured; switch to false for live payments.")
