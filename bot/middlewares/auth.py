import asyncio
import logging
import time
from cachetools import TTLCache
from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, Update
from bot.database import db
from bot.config import config
from bot.locales.i18n import get_i18n

logger = logging.getLogger(__name__)

# Bounded TTL caches prevent unbounded RAM growth over long uptimes
CACHE_TTL = 300  # 5 minutes
ADMIN_CACHE: TTLCache = TTLCache(maxsize=10000, ttl=CACHE_TTL)
BLOCKED_CACHE: TTLCache = TTLCache(maxsize=20000, ttl=CACHE_TTL)
ROLE_CACHE: TTLCache = TTLCache(maxsize=10000, ttl=60)  # shorter TTL for fast demotion revocation


def invalidate_admin_cache(user_id: int) -> None:
    ADMIN_CACHE.pop(user_id, None)
    ROLE_CACHE.pop(user_id, None)


def invalidate_user_cache(user_id: int) -> None:
    BLOCKED_CACHE.pop(user_id, None)


async def is_admin(user_id: int) -> bool:
    if user_id in config.SUPERADMIN_IDS:
        return True

    cached = ADMIN_CACHE.get(user_id)
    if cached is not None:
        return cached

    try:
        role = await db.get_admin_role(user_id)
        is_adm = role is not None and role != "courier"
        ADMIN_CACHE[user_id] = is_adm
        if role is not None:
            ROLE_CACHE[user_id] = role
        return is_adm
    except Exception as e:
        logger.error(f"admin check for user_id={user_id} failed: {e}")
        return False


async def get_cached_role(user_id: int) -> str | None:
    if user_id in config.SUPERADMIN_IDS:
        return "superadmin"
    cached = ROLE_CACHE.get(user_id)
    if cached is not None:
        return cached or None
    role = await db.get_admin_role(user_id)
    ROLE_CACHE[user_id] = role or ""
    return role


class AuthMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Update, data: dict):
        user = data.get("event_from_user")
        if not user:
            return await handler(event, data)

        user_id = user.id
        is_blocked = BLOCKED_CACHE.get(user_id)

        if is_blocked is None:
            db_user = await db.get_user(user_id)
            data["db_user"] = db_user
            is_blocked = bool(db_user.get("is_blocked", False)) if db_user else False
            BLOCKED_CACHE[user_id] = is_blocked

        if is_blocked:
            if isinstance(event, CallbackQuery):
                try:
                    await event.answer("Siz bloklangansiz.", show_alert=True)
                except Exception:
                    pass
            return

        return await handler(event, data)


def admin_required(func):
    async def wrapper(event, *args, **kwargs):
        user = getattr(event, "from_user", None)
        if not user or not await is_admin(user.id):
            if isinstance(event, Message):
                i18n = get_i18n(user.id if user else 0)
                await event.answer(i18n.get("not_admin", "Siz admin emassiz!"))
            elif isinstance(event, CallbackQuery):
                try:
                    await event.answer("Ruxsat yo'q!", show_alert=True)
                except Exception:
                    pass
            return
        return await func(event, *args, **kwargs)
    return wrapper


def role_required(role: str):
    def decorator(func):
        async def wrapper(event, *args, **kwargs):
            user = getattr(event, "from_user", None)
            if not user:
                return
            user_id = user.id
            if user_id in config.SUPERADMIN_IDS:
                return await func(event, *args, **kwargs)

            user_role = await get_cached_role(user_id)
            if user_role != role:
                return
            return await func(event, *args, **kwargs)
        return wrapper
    return decorator
