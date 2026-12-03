"""Last-resort error handler (§9): log it and tell the user something friendly."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import ErrorEvent

from bot.handlers.common import user_language
from bot.i18n import t

log = logging.getLogger(__name__)
router = Router(name="errors")


@router.errors()
async def on_error(event: ErrorEvent) -> bool:
    log.exception("unhandled error in update %s", event.update.update_id, exc_info=event.exception)
    update = event.update
    try:
        if update.callback_query:
            lang = await user_language(update.callback_query.from_user.id)
            await update.callback_query.answer(t(lang, "error"), show_alert=True)
        elif update.message and update.message.from_user:
            lang = await user_language(update.message.from_user.id)
            await update.message.answer(t(lang, "error"))
    except Exception:  # the error message itself failed (e.g. callback already answered)
        log.warning("could not send the error message", exc_info=True)
    return True
