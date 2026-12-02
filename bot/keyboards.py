"""Inline keyboards and callback data."""

from __future__ import annotations

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.i18n import t

LANGUAGE_LABELS = {"uz": "🇺🇿 O'zbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}


class LanguageCb(CallbackData, prefix="lang"):
    code: str


class ReceiptCb(CallbackData, prefix="rc"):
    action: str  # confirm | delete
    receipt_id: int


def language_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for code, label in LANGUAGE_LABELS.items():
        kb.button(text=label, callback_data=LanguageCb(code=code))
    kb.adjust(3)
    return kb.as_markup()


def receipt_keyboard(receipt_id: int, lang: str) -> InlineKeyboardMarkup:
    # Edit total and Complaint buttons arrive with M2/M4.
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_confirm"), callback_data=ReceiptCb(action="confirm", receipt_id=receipt_id))
    kb.button(text=t(lang, "btn_delete"), callback_data=ReceiptCb(action="delete", receipt_id=receipt_id))
    kb.adjust(2)
    return kb.as_markup()
