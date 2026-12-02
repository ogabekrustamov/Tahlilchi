"""F2 + F8: receive a receipt photo, process it, reply with the card."""

from __future__ import annotations

import io
import logging

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot.card import render_card
from bot.handlers.common import user_language
from bot.i18n import t
from bot.keyboards import receipt_keyboard
from core.models import ResultStatus
from core.pipeline import process_receipt

log = logging.getLogger(__name__)
router = Router(name="photo")

IMAGE_MIME_TYPES = {"image/jpeg", "image/png", "image/heic", "image/heif"}
MAX_FILE_BYTES = 20 * 1024 * 1024  # Bot API download limit

_STATUS_TEXT = {
    ResultStatus.NOT_RECEIPT: "not_receipt",
    ResultStatus.REFUSED: "refused",
}


async def _download(bot: Bot, file_id: str) -> bytes:
    buf = io.BytesIO()
    await bot.download(file_id, destination=buf, timeout=30)
    return buf.getvalue()


async def _handle_image(message: Message, bot: Bot, file_id: str) -> None:
    lang = await user_language(message.from_user.id)
    status_msg = await message.answer(t(lang, "processing"))

    try:
        image_bytes = await _download(bot, file_id)
        result = await process_receipt(image_bytes, message.from_user.id)
    except Exception:  # never leave the user staring at "processing"
        log.exception("receipt processing failed")
        await status_msg.edit_text(t(lang, "error"))
        return

    if result.status is ResultStatus.OK:
        markup = receipt_keyboard(result.receipt_id, lang) if result.receipt_id else None
        await status_msg.edit_text(render_card(result, lang), reply_markup=markup)
        return

    key = _STATUS_TEXT.get(result.status)
    if key is None:
        key = "invalid_image" if result.error == "invalid_image" else "error"
    await status_msg.edit_text(t(lang, key))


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
    await message.answer(t(lang, "send_photo"))
