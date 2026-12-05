import asyncio
import logging
from html import escape

from aiogram.exceptions import TelegramRetryAfter

from bot.database import db

logger = logging.getLogger(__name__)


async def send_telegram_broadcast(bot, msg: str) -> tuple[int, int]:
    """Send an HTML broadcast message to all non-blocked users with rate pacing."""
    user_ids = await db.get_all_active_user_ids()
    safe_msg = escape(str(msg))
    html_text = f"📢 <b>FOOD CITY</b>\n\n{safe_msg}"
    sent = 0

    for uid in user_ids:
        try:
            await bot.send_message(uid, html_text, parse_mode="HTML")
            sent += 1
            if sent % 25 == 0:
                await asyncio.sleep(1)
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 0.5)
            try:
                await bot.send_message(uid, html_text, parse_mode="HTML")
                sent += 1
            except Exception:
                pass
        except Exception:
            pass

    return sent, len(user_ids)
