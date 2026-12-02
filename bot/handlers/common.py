from __future__ import annotations

import logging

from aiogram.types import Message

from bot.card import render_crosscheck_card
from bot.i18n import DEFAULT_LANGUAGE
from bot.keyboards import crosscheck_keyboard
from core.crosscheck import CrossCheckStatus
from core.db import DatabaseError, get_repository
from core.purchases import PurchaseCheck

log = logging.getLogger(__name__)


async def user_language(telegram_id: int) -> str:
    try:
        user = await get_repository().get_user(telegram_id)
    except DatabaseError:
        return DEFAULT_LANGUAGE
    return user["language"] if user else DEFAULT_LANGUAGE


async def db_user_id(telegram_id: int) -> int | None:
    user = await get_repository().get_user(telegram_id)
    return user["id"] if user else None


async def send_crosscheck(message: Message, check: PurchaseCheck, lang: str) -> None:
    await message.answer(
        render_crosscheck_card(check, lang),
        reply_markup=crosscheck_keyboard(
            check.purchase_id,
            [r["id"] for r in check.receipts],
            check.result.status is CrossCheckStatus.MISMATCH,
            lang,
        ),
    )
