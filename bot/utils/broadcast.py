import asyncio
from datetime import datetime, timezone
from html import escape
from html.parser import HTMLParser
import logging
from urllib.parse import urlparse

from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from bot.config import config
from bot.database import db

logger = logging.getLogger(__name__)

_ALLOWED_SIMPLE_TAGS = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "code", "pre", "tg-spoiler"}
_SAFE_LINK_SCHEMES = {"https", "http", "tg"}


class _TelegramHTMLSanitizer(HTMLParser):
    """Sanitizes admin broadcast input so safe Telegram HTML renders while unsafe tags are escaped."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._parts: list[str] = []
        self._open_tags: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l in _ALLOWED_SIMPLE_TAGS:
            self._open_tags.append(tag_l)
            self._parts.append(f"<{tag_l}>")
            return
        if tag_l == "a":
            href = next((val for key, val in attrs if key.lower() == "href" and val), "")
            if href:
                parsed = urlparse(href.strip())
                if parsed.scheme.lower() in _SAFE_LINK_SCHEMES:
                    safe_href = escape(href.strip(), quote=True)
                    self._open_tags.append("a")
                    self._parts.append(f'<a href="{safe_href}">')
                    return
        # Disallowed tag: escape literal characters
        self._parts.append(escape(self.get_starttag_text() or f"<{tag}>"))

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if (tag_l in _ALLOWED_SIMPLE_TAGS or tag_l == "a") and tag_l in self._open_tags:
            # Close back to the matching open tag cleanly to keep valid nesting
            while self._open_tags:
                top = self._open_tags.pop()
                self._parts.append(f"</{top}>")
                if top == tag_l:
                    return
        elif tag_l not in _ALLOWED_SIMPLE_TAGS and tag_l != "a":
            self._parts.append(escape(f"</{tag}>"))

    def handle_data(self, data: str) -> None:
        self._parts.append(escape(data))

    def handle_entityref(self, name: str) -> None:
        self._parts.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self._parts.append(f"&#{name};")

    def result(self) -> str:
        while self._open_tags:
            top = self._open_tags.pop()
            self._parts.append(f"</{top}>")
        return "".join(self._parts)


def sanitize_telegram_html(msg: str) -> str:
    parser = _TelegramHTMLSanitizer()
    parser.feed(str(msg or ""))
    parser.close()
    return parser.result()


async def send_telegram_broadcast_detailed(
    bot,
    msg: str,
    *,
    created_by: int = 0,
    batch_size: int = 20,
) -> dict:
    """
    Sends sanitized Telegram HTML broadcasts with per-attempt pacing, 403 bot_blocked cleanup,
    bounded 429 retry handling, and durable broadcast_jobs checkpointing.
    """
    user_ids = await db.get_all_active_user_ids()
    safe_body = sanitize_telegram_html(msg)
    site_name = escape(str(config.PUBLIC_SITE_NAME or "GUSTO").strip())
    html_text = f"📢 <b>{site_name}</b>\n\n{safe_body}"

    job = await db.create_broadcast_job(str(msg), created_by=created_by, total_users=len(user_ids))
    job_id = str(job["id"]) if job and job.get("id") else None

    sent = 0
    failed = 0
    blocked = 0
    attempts = 0
    step = max(1, int(batch_size or 20))

    try:
        for uid in user_ids:
            attempts += 1
            try:
                await bot.send_message(uid, html_text, parse_mode="HTML")
                sent += 1
            except TelegramForbiddenError:
                blocked += 1
                await db.mark_user_bot_blocked(uid, True)
            except TelegramRetryAfter as exc:
                await asyncio.sleep(float(exc.retry_after) + 0.5)
                try:
                    await bot.send_message(uid, html_text, parse_mode="HTML")
                    sent += 1
                except TelegramForbiddenError:
                    blocked += 1
                    await db.mark_user_bot_blocked(uid, True)
                except Exception as retry_exc:
                    failed += 1
                    logger.warning("Broadcast retry failed for uid=%s: %s", uid, retry_exc)
            except Exception as exc:
                failed += 1
                logger.warning("Broadcast send failed for uid=%s: %s", uid, exc)

            # Pace across ALL send attempts (including 403/failures) to prevent 429 bursts
            if attempts % step == 0:
                if job_id:
                    await db.update_broadcast_job(
                        job_id,
                        {
                            "sent_count": sent,
                            "failed_count": failed,
                            "blocked_count": blocked,
                            "last_user_id": int(uid),
                        },
                    )
                await asyncio.sleep(1.0)

        if job_id:
            await db.update_broadcast_job(
                job_id,
                {
                    "sent_count": sent,
                    "failed_count": failed,
                    "blocked_count": blocked,
                    "last_user_id": int(user_ids[-1]) if user_ids else 0,
                    "status": "completed",
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                },
            )
    except Exception as exc:
        logger.exception("Broadcast job %s aborted: %s", job_id, exc)
        if job_id:
            await db.update_broadcast_job(
                job_id,
                {
                    "sent_count": sent,
                    "failed_count": failed,
                    "blocked_count": blocked,
                    "status": "failed",
                    "error": str(exc)[:300],
                },
            )

    return {
        "job_id": job_id,
        "sent": sent,
        "failed": failed,
        "blocked": blocked,
        "total": len(user_ids),
    }


async def send_telegram_broadcast(bot, msg: str, *, created_by: int = 0) -> tuple[int, int]:
    res = await send_telegram_broadcast_detailed(bot, msg, created_by=created_by)
    return int(res["sent"]), int(res["total"])
