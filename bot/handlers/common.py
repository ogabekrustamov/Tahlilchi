from __future__ import annotations

from bot.i18n import DEFAULT_LANGUAGE
from core.db import DatabaseError, get_repository


async def user_language(telegram_id: int) -> str:
    try:
        user = await get_repository().get_user(telegram_id)
    except DatabaseError:
        return DEFAULT_LANGUAGE
    return user["language"] if user else DEFAULT_LANGUAGE
