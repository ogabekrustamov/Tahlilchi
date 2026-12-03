"""Inline keyboards and callback data."""

from __future__ import annotations

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.i18n import t
from core.fiscal import portal_expired
from core.models import FiscalStatus, FlagType, ReceiptResult

LANGUAGE_LABELS = {"uz": "🇺🇿 O'zbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}


class LanguageCb(CallbackData, prefix="lang"):
    code: str


class ReceiptCb(CallbackData, prefix="rc"):
    action: str  # confirm | edit | complaint | delete | add | unlink | fiscal_ok | fiscal_bad
    receipt_id: int


class LinkCb(CallbackData, prefix="ln"):
    answer: str  # yes | no
    existing_id: int
    new_id: int


class PurchaseCb(CallbackData, prefix="pu"):
    action: str  # complaint
    purchase_id: int
    receipt_id: int  # any receipt of the purchase (for the complaint facts)


class ConsentCb(CallbackData, prefix="cs"):
    answer: str  # yes | no


class DeleteMeCb(CallbackData, prefix="del"):
    answer: str  # yes | no


def language_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for code, label in LANGUAGE_LABELS.items():
        kb.button(text=label, callback_data=LanguageCb(code=code))
    kb.adjust(3)
    return kb.as_markup()


def has_complaint_flags(result: ReceiptResult) -> bool:
    return any(f.type is not FlagType.LOW_CONFIDENCE for f in result.flags)


def receipt_keyboard(result: ReceiptResult, lang: str) -> InlineKeyboardMarkup | None:
    """Confirm, Edit total, Complaint (only with flags), Delete, soliq.uz link, Add another receipt."""
    rid = result.receipt_id
    if rid is None:
        return None
    kb = InlineKeyboardBuilder()
    sizes: list[int] = []
    kb.button(text=t(lang, "btn_confirm"), callback_data=ReceiptCb(action="confirm", receipt_id=rid))
    kb.button(text=t(lang, "btn_edit_total"), callback_data=ReceiptCb(action="edit", receipt_id=rid))
    sizes.append(2)
    if has_complaint_flags(result):
        kb.button(text=t(lang, "btn_complaint"), callback_data=ReceiptCb(action="complaint", receipt_id=rid))
        kb.button(text=t(lang, "btn_delete"), callback_data=ReceiptCb(action="delete", receipt_id=rid))
        sizes.append(2)
    else:
        kb.button(text=t(lang, "btn_delete"), callback_data=ReceiptCb(action="delete", receipt_id=rid))
        sizes.append(1)
    if result.fiscal.url and not portal_expired(result.purchased_at):   # soliq.uz keeps receipts 48 h
        kb.button(text=t(lang, "btn_soliq"), url=result.fiscal.url)
        sizes.append(1)
        if result.fiscal.status is FiscalStatus.QR_UNVERIFIED:
            # soliq.uz can't be read by a bot; the user compares the totals (F6).
            kb.button(text=t(lang, "btn_fiscal_ok"), callback_data=ReceiptCb(action="fiscal_ok", receipt_id=rid))
            kb.button(text=t(lang, "btn_fiscal_bad"), callback_data=ReceiptCb(action="fiscal_bad", receipt_id=rid))
            sizes.append(2)
    kb.button(text=t(lang, "btn_add_receipt"), callback_data=ReceiptCb(action="add", receipt_id=rid))
    sizes.append(1)
    kb.adjust(*sizes)
    return kb.as_markup()


def link_keyboard(existing_id: int, new_id: int, lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_yes"), callback_data=LinkCb(answer="yes", existing_id=existing_id, new_id=new_id))
    kb.button(text=t(lang, "btn_no"), callback_data=LinkCb(answer="no", existing_id=existing_id, new_id=new_id))
    kb.adjust(2)
    return kb.as_markup()


def crosscheck_keyboard(purchase_id: int, receipt_ids: list[int], mismatch: bool, lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    sizes: list[int] = []
    if mismatch and receipt_ids:
        kb.button(text=t(lang, "btn_complaint"),
                  callback_data=PurchaseCb(action="complaint", purchase_id=purchase_id, receipt_id=receipt_ids[0]))
        sizes.append(1)
    for rid in receipt_ids:
        kb.button(text=t(lang, "btn_unlink", id=rid), callback_data=ReceiptCb(action="unlink", receipt_id=rid))
    if receipt_ids:
        sizes.append(min(len(receipt_ids), 3))
    kb.adjust(*sizes)
    return kb.as_markup()


def consent_keyboard(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "consent_yes"), callback_data=ConsentCb(answer="yes"))
    kb.button(text=t(lang, "consent_no"), callback_data=ConsentCb(answer="no"))
    kb.adjust(1)
    return kb.as_markup()


def delete_me_keyboard(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_delete_all"), callback_data=DeleteMeCb(answer="yes"))
    kb.button(text=t(lang, "btn_cancel"), callback_data=DeleteMeCb(answer="no"))
    kb.adjust(1)
    return kb.as_markup()
