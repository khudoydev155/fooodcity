import logging
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, Update
from cachetools import TTLCache

logger = logging.getLogger(__name__)

# Max 30 messages/minute and 45 callbacks/minute per user (bounded caches)
msg_cache: TTLCache = TTLCache(maxsize=20000, ttl=60)
cb_cache: TTLCache = TTLCache(maxsize=20000, ttl=60)


class ThrottleMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Update, data: dict):
        user = data.get("event_from_user")
        if not user:
            return await handler(event, data)

        if isinstance(event, Message):
            count = msg_cache.get(user.id, 0)
            if count >= 30:
                return
            msg_cache[user.id] = count + 1
        elif isinstance(event, CallbackQuery):
            count = cb_cache.get(user.id, 0)
            if count >= 45:
                try:
                    await event.answer("Biroz sekinroq bosing.", show_alert=False)
                except Exception:
                    pass
                return
            cb_cache[user.id] = count + 1

        return await handler(event, data)
