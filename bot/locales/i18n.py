from bot.middlewares.i18n import get_i18n as _get_cached_i18n


def get_i18n(user_id=None, lang="uz"):
    return _get_cached_i18n(user_id or 0, override_lang=lang if user_id is None else None)
