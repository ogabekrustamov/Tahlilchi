"""Card buttons: Confirm, Edit total, Complaint, Delete, Add another receipt,
Unlink, auto-suggest Yes/No, purchase complaint (F8, F9, F13)."""

from __future__ import annotations

import asyncio
import logging
from html import escape

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.card import render_card
from bot.handlers.common import send_crosscheck, user_language
from bot.handlers.edit import EditTotal
from bot.i18n import t
from bot.keyboards import LinkCb, PurchaseCb, ReceiptCb, receipt_keyboard
from bot.linking import pending_links
from core.complaint import draft_complaint
from core.dataset import mark_confirmed
from core.db import DatabaseError, get_repository
from core.models import Flag, FlagType
from core.pipeline import apply_fiscal_answer
from core.purchases import link_receipts, recheck_purchase, unlink_receipt

log = logging.getLogger(__name__)
router = Router(name="callbacks")

COMPLAINT_TIMEOUT_S = 60


async def _user_id(callback: CallbackQuery, lang: str) -> int | None:
    user = await get_repository().get_user(callback.from_user.id)
    if user is None:
        await callback.answer(t(lang, "not_found"), show_alert=True)
        return None
    return user["id"]


async def send_complaint(message: Message, user_id: int, receipt_id: int, lang: str,
                         purchase_id: int | None = None) -> None:
    """Draft a complaint from the receipt flags (and the purchase's cross-check flags)."""
    repo = get_repository()
    result = await repo.get_receipt(user_id, receipt_id)
    if result is None or result.receipt is None:
        await message.answer(t(lang, "not_found"))
        return
    flags: list[Flag] = list(result.flags)
    purchase_id = purchase_id or result.purchase_id
    if purchase_id is not None:
        flags += await repo.purchase_flags(purchase_id)
    if not any(f.type is not FlagType.LOW_CONFIDENCE for f in flags):
        await message.answer(t(lang, "complaint_no_flags"))
        return

    working = await message.answer(t(lang, "complaint_working"))
    try:
        outcome = await asyncio.wait_for(
            draft_complaint(result.receipt, flags, lang, result.fiscal), COMPLAINT_TIMEOUT_S)
    except TimeoutError:
        outcome = None
    if outcome is None or not outcome.text:
        await working.edit_text(t(lang, "complaint_failed"))
        return
    await working.edit_text(t(lang, "complaint_header"))
    # <pre> gives a one-tap copy button in Telegram clients.
    await message.answer(f"<pre>{escape(outcome.text)}</pre>")
    await message.answer(t(lang, "complaint_where"))


@router.callback_query(ReceiptCb.filter())
async def on_receipt_action(callback: CallbackQuery, callback_data: ReceiptCb, state: FSMContext) -> None:
    lang = await user_language(callback.from_user.id)
    repo = get_repository()
    action, rid = callback_data.action, callback_data.receipt_id
    try:
        user_id = await _user_id(callback, lang)
        if user_id is None:
            return

        if action == "confirm":
            if not await repo.set_confirmed(user_id, rid):
                await callback.answer(t(lang, "not_found"), show_alert=True)
                return
            current = await repo.get_receipt(user_id, rid)
            if current is not None and current.receipt is not None:
                await mark_confirmed(repo, rid, current.receipt)
            await callback.answer(t(lang, "confirmed"))
            return

        if action == "delete":
            current = await repo.get_receipt(user_id, rid)
            if current is None or not await repo.delete_receipt(user_id, rid):
                await callback.answer(t(lang, "not_found"), show_alert=True)
                return
            if current.purchase_id is not None:
                await recheck_purchase(repo, current.purchase_id)
            await callback.answer()
            if callback.message:
                await callback.message.edit_text(t(lang, "deleted"))
            return

        if action == "edit":
            await state.set_state(EditTotal.waiting)
            await state.update_data(receipt_id=rid)
            await callback.answer()
            if callback.message:
                await callback.message.answer(t(lang, "edit_total_prompt"))
            return

        if action == "complaint":
            await callback.answer()
            if callback.message:
                await send_complaint(callback.message, user_id, rid, lang)
            return

        if action == "add":
            pending_links.set(callback.from_user.id, rid)
            await callback.answer()
            if callback.message:
                await callback.message.answer(t(lang, "add_receipt_prompt"))
            return

        if action in ("fiscal_ok", "fiscal_bad"):
            current = await repo.get_receipt(user_id, rid)
            if current is None or current.receipt is None:
                await callback.answer(t(lang, "not_found"), show_alert=True)
                return
            updated = apply_fiscal_answer(current, matches=action == "fiscal_ok")
            await repo.update_receipt(user_id, rid, updated)
            await callback.answer(t(lang, "fiscal_answer_saved"))
            if callback.message:
                await callback.message.edit_text(render_card(updated, lang),
                                                 reply_markup=receipt_keyboard(updated, lang))
            return

        if action == "unlink":
            done, left = await unlink_receipt(repo, user_id, rid)
            if not done:
                await callback.answer(t(lang, "not_found"), show_alert=True)
                return
            await callback.answer(t(lang, "unlinked", id=rid))
            if callback.message:
                await callback.message.edit_reply_markup(reply_markup=None)
                await callback.message.answer(t(lang, "unlinked", id=rid))
                if left is not None:
                    await send_crosscheck(callback.message, left, lang)
            return
    except DatabaseError:
        await callback.answer(t(lang, "error"), show_alert=True)
        return
    await callback.answer()


@router.callback_query(LinkCb.filter())
async def on_link_answer(callback: CallbackQuery, callback_data: LinkCb) -> None:
    lang = await user_language(callback.from_user.id)
    if callback_data.answer != "yes":
        await callback.answer()
        if callback.message:
            await callback.message.edit_text(t(lang, "link_declined"))
        return
    try:
        user_id = await _user_id(callback, lang)
        if user_id is None:
            return
        check = await link_receipts(get_repository(), user_id,
                                    [callback_data.existing_id, callback_data.new_id], "auto")
    except (DatabaseError, LookupError):
        await callback.answer(t(lang, "error"), show_alert=True)
        return
    await callback.answer()
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        if check:
            await send_crosscheck(callback.message, check, lang)


@router.callback_query(PurchaseCb.filter())
async def on_purchase_action(callback: CallbackQuery, callback_data: PurchaseCb) -> None:
    lang = await user_language(callback.from_user.id)
    try:
        user_id = await _user_id(callback, lang)
        if user_id is None:
            return
        await callback.answer()
        if callback.message and callback_data.action == "complaint":
            await send_complaint(callback.message, user_id, callback_data.receipt_id, lang,
                                 purchase_id=callback_data.purchase_id)
    except DatabaseError:
        await callback.answer(t(lang, "error"), show_alert=True)
