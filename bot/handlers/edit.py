"""Edit total (F8): the bot asks for a number, updates the total and re-runs validation."""

from __future__ import annotations

import re

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from bot.card import render_card
from bot.handlers.common import send_crosscheck, user_language
from bot.i18n import t
from bot.keyboards import receipt_keyboard
from core.dataset import mark_edited
from core.db import DatabaseError, get_repository
from core.fiscal import parse_amount
from core.pipeline import apply_total_edit
from core.purchases import recheck_purchase

router = Router(name="edit")

MAX_TOTAL = 10_000_000_000  # 10 bn so'm: anything above is a typo


class EditTotal(StatesGroup):
    waiting = State()


def parse_total_input(text: str) -> int | None:
    """'125000', '125 000', '125.000', '125 000,00 so'm' -> 125000."""
    match = re.search(r"\d[\d\s .,]*", text)
    if not match:
        return None
    value = parse_amount(match.group().strip(" .,"))
    if value is None or not 0 < value <= MAX_TOTAL:
        return None
    return value


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(t(await user_language(message.from_user.id), "cancelled"))


@router.message(StateFilter(EditTotal.waiting), F.text & ~F.text.startswith("/"))
async def on_new_total(message: Message, state: FSMContext) -> None:
    lang = await user_language(message.from_user.id)
    total = parse_total_input(message.text)
    if total is None:
        await message.answer(t(lang, "edit_total_invalid"))
        return
    receipt_id = (await state.get_data()).get("receipt_id")
    await state.clear()

    repo = get_repository()
    try:
        user = await repo.get_user(message.from_user.id)
        current = await repo.get_receipt(user["id"], receipt_id) if user and receipt_id else None
        if current is None:
            await message.answer(t(lang, "not_found"))
            return
        updated = apply_total_edit(current, total)
        await repo.update_receipt(user["id"], receipt_id, updated)
        await mark_edited(repo, receipt_id, updated.receipt)
        check = await recheck_purchase(repo, current.purchase_id) if current.purchase_id else None
    except DatabaseError:
        await message.answer(t(lang, "error"))
        return

    await message.answer(t(lang, "edit_total_done"))
    await message.answer(render_card(updated, lang), reply_markup=receipt_keyboard(updated, lang))
    if check:
        await send_crosscheck(message, check, lang)
