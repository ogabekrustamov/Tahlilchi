"""Receipt card buttons: Confirm, Delete."""

from __future__ import annotations

from aiogram import Router
from aiogram.types import CallbackQuery

from bot.handlers.common import user_language
from bot.i18n import t
from bot.keyboards import ReceiptCb
from core.db import DatabaseError, get_repository

router = Router(name="callbacks")


@router.callback_query(ReceiptCb.filter())
async def on_receipt_action(callback: CallbackQuery, callback_data: ReceiptCb) -> None:
    lang = await user_language(callback.from_user.id)
    repo = get_repository()
    try:
        user = await repo.get_user(callback.from_user.id)
        if user is None:
            await callback.answer(t(lang, "not_found"), show_alert=True)
            return
        if callback_data.action == "confirm":
            ok = await repo.set_confirmed(user["id"], callback_data.receipt_id)
        elif callback_data.action == "delete":
            ok = await repo.delete_receipt(user["id"], callback_data.receipt_id)
        else:
            ok = False
    except DatabaseError:
        await callback.answer(t(lang, "error"), show_alert=True)
        return

    if not ok:
        await callback.answer(t(lang, "not_found"), show_alert=True)
        return

    if callback_data.action == "confirm":
        await callback.answer(t(lang, "confirmed"))
        if callback.message:
            await callback.message.edit_reply_markup(reply_markup=None)
    else:
        await callback.answer()
        if callback.message:
            await callback.message.edit_text(t(lang, "deleted"))
