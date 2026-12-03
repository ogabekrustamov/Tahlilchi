"""F2 + F8 + F13: receive receipt photos, process them, reply with cards.

- A single photo gets a card. If the user pressed "Add another receipt" in the
  last 10 minutes, it joins that purchase; otherwise the bot may ask whether it
  is the same purchase as a recent receipt (never links silently).
- Photos sent as one album (media group) form one purchase automatically.
"""

from __future__ import annotations

import asyncio
import io
from html import escape
import logging

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot.card import money, render_card
from bot.handlers.common import db_user_id, send_crosscheck, user_language
from bot.i18n import t
from bot.keyboards import link_keyboard, receipt_keyboard
from bot.linking import albums, pending_links
from bot.menu import main_menu
from core.config import get_settings
from core.db import DatabaseError, get_repository
from core.fiscal import portal_expired
from core.fiscal_browser import check_portal
from core.models import FiscalStatus, ReceiptResult, ResultStatus
from core.pipeline import apply_portal_check, apply_portal_total, process_receipt
from core.purchases import link_receipts, suggest_link

log = logging.getLogger(__name__)
router = Router(name="photo")

IMAGE_MIME_TYPES = {"image/jpeg", "image/png", "image/heic", "image/heif"}
MAX_FILE_BYTES = 20 * 1024 * 1024  # Bot API download limit
DOWNLOAD_TIMEOUT_S = 30
PROCESS_TIMEOUT_S = 120  # whole pipeline; each external call has its own shorter timeout

_STATUS_TEXT = {
    ResultStatus.NOT_RECEIPT: "not_receipt",
    ResultStatus.REFUSED: "refused",
}


async def _download(bot: Bot, file_id: str) -> bytes:
    buf = io.BytesIO()
    await bot.download(file_id, destination=buf, timeout=DOWNLOAD_TIMEOUT_S)
    return buf.getvalue()


async def _process_one(message: Message, bot: Bot, file_id: str, lang: str) -> ReceiptResult | None:
    """Process one photo and show its card. Returns the result if it was saved."""
    status_msg = await message.answer(t(lang, "processing"))
    try:
        image_bytes = await _download(bot, file_id)
        result = await asyncio.wait_for(process_receipt(image_bytes, message.from_user.id), PROCESS_TIMEOUT_S)
    except TimeoutError:
        log.warning("receipt processing timed out")
        await status_msg.edit_text(t(lang, "timeout"))
        return None
    except Exception:  # never leave the user staring at "processing"
        log.exception("receipt processing failed")
        await status_msg.edit_text(t(lang, "error"))
        return None

    if result.status is ResultStatus.OK:
        await status_msg.edit_text(render_card(result, lang), reply_markup=receipt_keyboard(result, lang))
        schedule_fiscal_check(status_msg, result, message.from_user.id, lang)
        return result if result.receipt_id is not None else None

    key = _STATUS_TEXT.get(result.status)
    if key is None:
        key = "invalid_image" if result.error == "invalid_image" else "error"
    await status_msg.edit_text(t(lang, key))
    return None


_background: set[asyncio.Task] = set()


def schedule_fiscal_check(card_msg: Message, result: ReceiptResult, telegram_id: int, lang: str) -> None:
    """After the card is sent, read the total from the soliq.uz page and update the card (F6)."""
    mode = get_settings().fiscal_check
    # A re-sent photo (cached) that is still unverified is checked too.
    if portal_expired(result.purchased_at):
        log.info("soliq.uz check skipped: purchase %s is older than 48 h, the portal no longer shows it",
                 result.purchased_at)
        return
    if mode != "browser" or result.receipt_id is None \
            or result.fiscal.status is not FiscalStatus.QR_UNVERIFIED or not result.fiscal.url:
        log.info("soliq.uz check skipped: mode=%s saved=%s cached=%s status=%s url=%s qr=%s",
                 mode, result.receipt_id is not None, result.cached, result.fiscal.status.value,
                 bool(result.fiscal.url), (result.qr_raw or "")[:60])
        return
    log.info("soliq.uz check started for receipt %s", result.receipt_id)
    task = asyncio.create_task(_fiscal_check(card_msg, result, telegram_id, lang))
    _background.add(task)
    task.add_done_callback(_background.discard)


async def _fiscal_check(card_msg: Message, result: ReceiptResult, telegram_id: int, lang: str) -> None:
    try:
        check = await check_portal(result.fiscal.url)
        if check.portal is None and check.total is None:
            log.info("soliq.uz check for receipt %s found nothing (%s)", result.receipt_id, check.reason)
            return  # the card keeps the soliq.uz link and the Yes/No buttons
        repo = get_repository()
        user_id = await db_user_id(telegram_id)
        current = await repo.get_receipt(user_id, result.receipt_id) if user_id else None
        if current is None or current.receipt is None or current.fiscal.status is not FiscalStatus.QR_UNVERIFIED:
            return  # deleted, or the user already answered
        if check.portal is not None:
            updated = apply_portal_check(current, check.portal)   # every field and item
        else:
            updated = apply_portal_total(current, check.total)    # total only
        await repo.update_receipt(user_id, result.receipt_id, updated)
        await card_msg.edit_text(render_card(updated, lang), reply_markup=receipt_keyboard(updated, lang))
        log.info("soliq.uz check for receipt %s: %s", result.receipt_id, updated.fiscal.status.value)
    except Exception:
        log.warning("background fiscal check failed", exc_info=True)


async def _after_single(message: Message, result: ReceiptResult, lang: str) -> None:
    """Manual link ("Add another receipt") or auto-suggest, for one new receipt."""
    telegram_id = message.from_user.id
    pending = pending_links.pop(telegram_id)
    try:
        user_id = await db_user_id(telegram_id)
        if user_id is None:
            return
        if pending is not None and pending != result.receipt_id:
            check = await link_receipts(get_repository(), user_id, [pending, result.receipt_id], "manual")
            if check:
                await send_crosscheck(message, check, lang)
            return
        if result.cached or result.purchase_id is not None:
            return
        candidate = await suggest_link(get_repository(), user_id, result.receipt_id)
    except (DatabaseError, LookupError):
        log.warning("linking skipped", exc_info=True)
        return
    if candidate is None:
        return
    when = candidate["purchased_at"].strftime("%d.%m %H:%M") if candidate["purchased_at"] else "?"
    await message.answer(
        t(lang, "link_suggest", store=escape(candidate["store_name"] or "?"), time=when, total=money(candidate["total"], lang)),
        reply_markup=link_keyboard(candidate["id"], result.receipt_id, lang),
    )


async def _handle_single(message: Message, bot: Bot, file_id: str) -> None:
    lang = await user_language(message.from_user.id)
    result = await _process_one(message, bot, file_id, lang)
    if result is not None:
        await _after_single(message, result, lang)


async def _handle_album(entries: list[tuple[Message, Bot, str]]) -> None:
    first, bot, _ = entries[0]
    telegram_id = first.from_user.id
    lang = await user_language(telegram_id)
    await first.answer(t(lang, "album_received", n=len(entries)))

    ids: list[int] = []
    pending = pending_links.pop(telegram_id)
    if pending is not None:
        ids.append(pending)
    for message, _, file_id in entries:  # one at a time: keeps API use and rate limits predictable
        result = await _process_one(message, bot, file_id, lang)
        if result is not None and result.receipt_id not in ids:
            ids.append(result.receipt_id)
    if len(ids) < 2:
        return
    try:
        user_id = await db_user_id(telegram_id)
        check = await link_receipts(get_repository(), user_id, ids, "album") if user_id else None
    except (DatabaseError, LookupError):
        log.warning("album linking failed", exc_info=True)
        await first.answer(t(lang, "error"))
        return
    if check:
        await send_crosscheck(first, check, lang)


async def _handle_image(message: Message, bot: Bot, file_id: str) -> None:
    if message.media_group_id:
        key = f"{message.chat.id}:{message.media_group_id}"
        albums.add(key, (message, bot, file_id), _handle_album)
        return
    await _handle_single(message, bot, file_id)


@router.message(F.photo)
async def on_photo(message: Message, bot: Bot) -> None:
    largest = message.photo[-1]
    await _handle_image(message, bot, largest.file_id)


@router.message(F.document)
async def on_document(message: Message, bot: Bot) -> None:
    doc = message.document
    if doc.mime_type not in IMAGE_MIME_TYPES or (doc.file_size or 0) > MAX_FILE_BYTES:
        lang = await user_language(message.from_user.id)
        await message.answer(t(lang, "unsupported_file"))
        return
    await _handle_image(message, bot, doc.file_id)


@router.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message) -> None:
    lang = await user_language(message.from_user.id)
    await message.answer(t(lang, "send_photo"), reply_markup=main_menu(lang))
