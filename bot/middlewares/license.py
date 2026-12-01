import asyncio
import logging
import time
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from bot.database import db

logger = logging.getLogger(__name__)


class LicenseCheckMiddleware(BaseMiddleware):
    """
    Botni masofadan o'chirish/yoqish (Kill-Switch) uchun Outer Middleware.
    Lock yordamida kesh tugaganda bir vaqtda yuzlab DB so'rov (cache stampede)
    ketishining oldini oladi.
    """

    def __init__(self, cache_timeout: int = 120):
        super().__init__()
        self.cache_timeout = cache_timeout
        self._is_active: bool = True
        self._disabled_message: str = "Kechirasiz, bot vaqtincha faol emas."
        self._last_check_time: float = 0.0
        self._lock = asyncio.Lock()

    async def _update_cache_if_needed(self) -> None:
        current_time = time.time()
        if current_time - self._last_check_time < self.cache_timeout:
            return

        async with self._lock:
            # Double-check after acquiring lock so concurrent requests reuse the refreshed value
            current_time = time.time()
            if current_time - self._last_check_time < self.cache_timeout:
                return

            try:
                settings = await db.get_system_settings()
                if settings:
                    self._is_active = bool(settings.get("is_active", True))
                    self._disabled_message = settings.get("bot_disabled_message") or self._disabled_message
                else:
                    self._is_active = True
            except Exception as e:
                logger.error("Supabase'dan litsenziya holatini tekshirishda xatolik: %s", e)
                self._is_active = True
            finally:
                self._last_check_time = time.time()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        if not isinstance(event, (Message, CallbackQuery)):
            return await handler(event, data)

        await self._update_cache_if_needed()

        if not self._is_active:
            if isinstance(event, Message):
                await event.answer(self._disabled_message)
            elif isinstance(event, CallbackQuery):
                await event.answer(self._disabled_message, show_alert=True)
            return

        return await handler(event, data)
