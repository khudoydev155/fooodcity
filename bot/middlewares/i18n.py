import json
from pathlib import Path
from aiogram import BaseMiddleware
from aiogram.types import Update
from cachetools import TTLCache
from bot.database import db

# Cache language for 5 mins (bounded)
lang_cache: TTLCache = TTLCache(maxsize=10000, ttl=300)

locales: dict[str, dict] = {}
locales_dir = Path(__file__).parent.parent / "locales"

for lang in ["uz", "ru", "en"]:
    try:
        with open(locales_dir / f"{lang}.json", "r", encoding="utf-8") as f:
            locales[lang] = json.load(f)
    except FileNotFoundError:
        locales[lang] = {}


def set_cached_lang(user_id: int, lang: str) -> None:
    if lang in locales:
        lang_cache[user_id] = lang


def get_i18n(user_id: int, override_lang: str | None = None) -> dict:
    lang = override_lang or lang_cache.get(user_id) or "uz"
    return locales.get(lang, locales.get("uz", {}))


class I18nMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Update, data: dict):
        user = data.get("event_from_user")
        if user:
            lang = lang_cache.get(user.id)
            if not lang:
                # Reuse db_user already loaded by AuthMiddleware to avoid a duplicate DB round-trip
                db_user = data.get("db_user")
                if db_user is None and "db_user" not in data:
                    db_user = await db.get_user(user.id)
                    data["db_user"] = db_user
                lang = (db_user.get("language") if db_user else None) or "uz"
                if lang not in locales:
                    lang = "uz"
                lang_cache[user.id] = lang
            data["i18n"] = locales.get(lang, locales.get("uz", {}))
            data["lang"] = lang
        else:
            data["i18n"] = locales.get("uz", {})
            data["lang"] = "uz"

        return await handler(event, data)
