"""
Web customer phone verification service with pluggable OtpProvider abstraction.

Stage 1 implements `TelegramBotOtpProvider`:
  - Issues a single-use short-TTL nonce bound to an expected +998 phone number
    and a browser-side `poll_secret` (stored only as a SHA-256 hash).
  - Enforces per-phone short-window, per-phone daily, and per-IP daily limits
    plus optional Cloudflare Turnstile verification.
  - Completed when the user opens `t.me/<bot>?start=web_<nonce>` and shares
    their own Telegram contact (`contact.user_id == from_user.id`).

Stage 2 can drop in `SmsOtpProvider` (Eskiz.uz / PlayMobile) behind the exact
same `OtpProvider` interface without refactoring web auth routes.
"""

from abc import ABC, abstractmethod
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import re
import secrets
import time
from typing import Optional

import aiohttp

from bot.config import config
from bot.database import db

logger = logging.getLogger(__name__)


def normalize_uz_phone(raw_phone: str) -> Optional[str]:
    """Normalizes Uzbekistan phone input to +998XXXXXXXXX, returning None if invalid."""
    digits = re.sub(r"[^\d]", "", str(raw_phone or "").strip())
    if digits.startswith("998") and len(digits) == 12:
        return f"+{digits}"
    if len(digits) == 9:
        return f"+998{digits}"
    return None


def hash_poll_secret(secret_value: str) -> str:
    return hashlib.sha256(secret_value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class OtpChallengeResult:
    ok: bool
    nonce: str = ""
    poll_secret: str = ""
    bot_url: str = ""
    expires_in: int = 300
    error: str = ""
    status_code: int = 200


@dataclass(frozen=True)
class OtpVerifyResult:
    status: str  # "pending" | "bot_started" | "verified" | "claimed" | "expired" | "invalid"
    user_id: Optional[int] = None
    phone: Optional[str] = None
    full_name: Optional[str] = None
    error: str = ""
    status_code: int = 200


class TurnstileVerifier:
    """Config-driven Cloudflare Turnstile CAPTCHA verification hook."""

    SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

    @classmethod
    def is_enforced(cls) -> bool:
        return bool(config.TURNSTILE_REQUIRED or (config.TURNSTILE_SECRET_KEY or "").strip())

    @classmethod
    async def verify(cls, token: str, remote_ip: str = "") -> tuple[bool, str]:
        secret = (config.TURNSTILE_SECRET_KEY or "").strip()
        if not secret:
            if config.TURNSTILE_REQUIRED:
                return False, "CAPTCHA xizmati sozlanmagan"
            return True, ""

        clean_token = str(token or "").strip()
        if not clean_token:
            return False, "Xavfsizlik tekshiruvi (CAPTCHA) talab qilinadi"

        payload = {"secret": secret, "response": clean_token}
        if remote_ip and remote_ip != "unknown":
            payload["remoteip"] = remote_ip

        timeout = aiohttp.ClientTimeout(total=5)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(cls.SITEVERIFY_URL, data=payload) as resp:
                    if resp.status != 200:
                        return False, "CAPTCHA tekshirib bo'lmadi"
                    body = await resp.json()
                    if bool(body.get("success")):
                        return True, ""
                    return False, "CAPTCHA tekshiruvi muvaffaqiyatsiz tugadi"
        except Exception as exc:
            logger.warning("Turnstile verification request failed: %s", exc)
            return False, "CAPTCHA serveriga ulanib bo'lmadi"


class _SlidingQuotaTracker:
    """In-memory bounded fallback tracker paired with DB counts for nonce/OTP issuance."""

    def __init__(self, max_keys: int = 10000):
        self._max_keys = max_keys
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def _prune(self, key: str, now: float, window_sec: int) -> deque[float]:
        dq = self._buckets.get(key)
        if dq is None:
            dq = deque()
            self._buckets[key] = dq
            while len(self._buckets) > self._max_keys:
                self._buckets.popitem(last=False)
        else:
            self._buckets.move_to_end(key)
        while dq and now - dq[0] > window_sec:
            dq.popleft()
        return dq

    def is_allowed(self, key: str, max_hits: int, window_sec: int) -> bool:
        now = time.monotonic()
        dq = self._prune(key, now, window_sec)
        return len(dq) < max_hits

    def record(self, key: str, window_sec: int) -> None:
        now = time.monotonic()
        dq = self._prune(key, now, window_sec)
        dq.append(now)


_QUOTA_TRACKER = _SlidingQuotaTracker()


class OtpProvider(ABC):
    """Abstract interface allowing Stage 2 SMS OTP without changing auth routes."""

    @abstractmethod
    async def start_verification(
        self,
        phone: str,
        client_ip: str,
        lang: str = "uz",
        customer_name: str = "",
        bot_username: str = "",
    ) -> OtpChallengeResult:
        raise NotImplementedError

    @abstractmethod
    async def check_verification(self, challenge_id: str, proof: str) -> OtpVerifyResult:
        raise NotImplementedError


class TelegramBotOtpProvider(OtpProvider):
    """Stage 1 provider: t.me/<bot>?start=web_<nonce> single-use deep link."""

    async def _check_abuse_limits(self, phone: str, client_ip: str) -> Optional[str]:
        short_win = max(60, int(config.WEB_AUTH_PHONE_LIMIT_WINDOW_SEC or 600))
        short_max = max(1, int(config.WEB_AUTH_PHONE_LIMIT_MAX or 3))
        daily_phone_max = max(1, int(config.WEB_AUTH_PHONE_DAILY_MAX or 10))
        daily_ip_max = max(1, int(config.WEB_AUTH_IP_DAILY_MAX or 40))

        # 1. Fast in-memory sliding limits (works in tests & prevents bursts)
        if not _QUOTA_TRACKER.is_allowed(f"phone_short:{phone}", short_max, short_win):
            return "Ushbu raqam uchun so'rovlar juda ko'p. Biroz kuting."
        if not _QUOTA_TRACKER.is_allowed(f"phone_day:{phone}", daily_phone_max, 86400):
            return "Ushbu raqam uchun kunlik tasdiqlash limiti tugadi."
        if client_ip and not _QUOTA_TRACKER.is_allowed(f"ip_day:{client_ip}", daily_ip_max, 86400):
            return "Kunlik so'rovlar limiti tugadi. Ertaga qayta urinib ko'ring."

        # 2. Durable DB checks when Supabase client is active
        if db.client is not None:
            now_utc = datetime.now(timezone.utc)
            short_since = (now_utc - timedelta(seconds=short_win)).isoformat()
            day_since = (now_utc - timedelta(hours=24)).isoformat()

            phone_day_cnt = await db.count_web_nonces_since(phone=phone, since_iso=day_since)
            if phone_day_cnt >= daily_phone_max:
                return "Ushbu raqam uchun kunlik tasdiqlash limiti tugadi."

            phone_short_cnt = await db.count_web_nonces_since(phone=phone, since_iso=short_since)
            if phone_short_cnt >= short_max:
                return "Ushbu raqam uchun so'rovlar juda ko'p. Biroz kuting."

            if client_ip and client_ip != "unknown":
                ip_day_cnt = await db.count_web_nonces_since(client_ip=client_ip, since_iso=day_since)
                if ip_day_cnt >= daily_ip_max:
                    return "Kunlik so'rovlar limiti tugadi. Ertaga qayta urinib ko'ring."

        return None

    def _record_quota(self, phone: str, client_ip: str) -> None:
        short_win = max(60, int(config.WEB_AUTH_PHONE_LIMIT_WINDOW_SEC or 600))
        _QUOTA_TRACKER.record(f"phone_short:{phone}", short_win)
        _QUOTA_TRACKER.record(f"phone_day:{phone}", 86400)
        if client_ip:
            _QUOTA_TRACKER.record(f"ip_day:{client_ip}", 86400)

    async def start_verification(
        self,
        phone: str,
        client_ip: str,
        lang: str = "uz",
        customer_name: str = "",
        bot_username: str = "",
    ) -> OtpChallengeResult:
        normalized_phone = normalize_uz_phone(phone)
        if not normalized_phone:
            return OtpChallengeResult(
                ok=False,
                error="O'zbekiston telefon raqamini kiriting (+998 XX XXX XX XX)",
                status_code=400,
            )

        limit_err = await self._check_abuse_limits(normalized_phone, client_ip)
        if limit_err:
            return OtpChallengeResult(ok=False, error=limit_err, status_code=429)

        ttl = max(60, min(900, int(config.WEB_NONCE_TTL_SECONDS or 300)))
        nonce = secrets.token_urlsafe(16)
        poll_secret = secrets.token_urlsafe(24)
        expires_at = (datetime.now(timezone.utc) + timedelta(seconds=ttl)).isoformat()
        clean_lang = lang if lang in ("uz", "ru", "en") else "uz"

        row = {
            "nonce": nonce,
            "poll_secret_hash": hash_poll_secret(poll_secret),
            "expected_phone": normalized_phone,
            "customer_name": str(customer_name or "").strip()[:120],
            "lang": clean_lang,
            "client_ip": str(client_ip or "")[:128],
            "status": "pending",
            "expires_at": expires_at,
        }
        created = await db.create_web_auth_nonce(row)
        if not created:
            return OtpChallengeResult(
                ok=False,
                error="Tasdiqlash sessiyasini yaratib bo'lmadi",
                status_code=503,
            )

        self._record_quota(normalized_phone, client_ip)

        clean_bot = (
            bot_username
            or config.BOT_USERNAME
            or config.PUBLIC_TELEGRAM_BOT_HANDLE
            or ""
        ).lstrip("@").strip()
        bot_url = f"https://t.me/{clean_bot}?start=web_{nonce}" if clean_bot else ""

        return OtpChallengeResult(
            ok=True,
            nonce=nonce,
            poll_secret=poll_secret,
            bot_url=bot_url,
            expires_in=ttl,
            status_code=200,
        )

    async def check_verification(self, challenge_id: str, proof: str) -> OtpVerifyResult:
        nonce = str(challenge_id or "").strip()
        poll_secret = str(proof or "").strip()
        if not nonce or not poll_secret:
            return OtpVerifyResult(
                status="invalid",
                error="Tasdiqlash ma'lumotlari to'liq emas",
                status_code=400,
            )

        rec = await db.get_web_auth_nonce(nonce)
        if not rec:
            return OtpVerifyResult(status="invalid", error="Sessiya topilmadi", status_code=404)

        expected_hash = str(rec.get("poll_secret_hash") or "")
        if not expected_hash or not hmac.compare_digest(hash_poll_secret(poll_secret), expected_hash):
            return OtpVerifyResult(status="invalid", error="Ruxsat berilmadi", status_code=403)

        status = rec.get("status") or "pending"
        if status == "claimed":
            return OtpVerifyResult(
                status="claimed",
                error="Ushbu tasdiqlash kodi allaqachon ishlatilgan",
                status_code=410,
            )

        expires_raw = rec.get("expires_at")
        if expires_raw:
            try:
                exp_dt = datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
                if datetime.now(timezone.utc) > exp_dt:
                    return OtpVerifyResult(
                        status="expired",
                        error="Tasdiqlash muddati tugagan. Qayta boshlang.",
                        status_code=410,
                    )
            except Exception:
                pass

        if status in ("pending", "bot_started"):
            return OtpVerifyResult(status=status, status_code=200)

        if status == "verified":
            tg_user_id = rec.get("telegram_user_id")
            verified_phone = rec.get("verified_phone")
            if not tg_user_id or int(tg_user_id) <= 0 or not verified_phone:
                return OtpVerifyResult(status="invalid", error="Tasdiqlash to'liq emas", status_code=409)

            claimed = await db.claim_web_auth_nonce(nonce)
            if not claimed:
                return OtpVerifyResult(
                    status="claimed",
                    error="Ushbu tasdiqlash kodi allaqachon ishlatilgan",
                    status_code=410,
                )

            user_row = await db.get_user(int(tg_user_id))
            if user_row and user_row.get("is_blocked"):
                return OtpVerifyResult(
                    status="invalid",
                    error="Sizning akkauntingiz bloklangan.",
                    status_code=403,
                )

            full_name = (
                (user_row.get("full_name") if user_row else None)
                or rec.get("customer_name")
                or "Mijoz"
            )
            return OtpVerifyResult(
                status="verified",
                user_id=int(tg_user_id),
                phone=str(verified_phone),
                full_name=str(full_name),
                status_code=200,
            )

        return OtpVerifyResult(status="expired", error="Sessiya muddati tugagan", status_code=410)


class SmsOtpProvider(OtpProvider):
    """Stage 2 placeholder for Uzbek SMS gateways (Eskiz.uz / PlayMobile)."""

    async def start_verification(
        self,
        phone: str,
        client_ip: str,
        lang: str = "uz",
        customer_name: str = "",
        bot_username: str = "",
    ) -> OtpChallengeResult:
        raise NotImplementedError("SMS OTP provider is planned for Stage 2.")

    async def check_verification(self, challenge_id: str, proof: str) -> OtpVerifyResult:
        raise NotImplementedError("SMS OTP provider is planned for Stage 2.")


def get_otp_provider() -> OtpProvider:
    return TelegramBotOtpProvider()
