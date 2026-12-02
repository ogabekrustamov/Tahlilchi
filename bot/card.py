"""Reply card (F8, minimal): store, date, total, fiscal badge, items, flags.

Pure formatting so it can be unit-tested without Telegram. Output is HTML.
"""

from __future__ import annotations

from html import escape

from bot.i18n import t
from core.models import FiscalStatus, FlagType, ReceiptResult

MAX_ITEM_LINES = 15

_FISCAL_KEYS = {
    FiscalStatus.VERIFIED: "fiscal_verified",
    FiscalStatus.MISMATCH: "fiscal_mismatch",
    FiscalStatus.QR_UNVERIFIED: "fiscal_qr_unverified",
    FiscalStatus.NO_QR: "fiscal_no_qr",
}


def money(amount: int | None, lang: str) -> str:
    if amount is None:
        return t(lang, "card_unknown")
    return f"{amount:,}".replace(",", " ") + " " + t(lang, "currency")


def _qty(qty: float) -> str:
    return str(int(qty)) if float(qty).is_integer() else f"{qty:g}"


def _flagged_item_indexes(result: ReceiptResult) -> set[int]:
    return {
        f.detail["item_index"]
        for f in result.flags
        if isinstance(f.detail.get("item_index"), int)
    }


def render_card(result: ReceiptResult, lang: str) -> str:
    receipt = result.receipt
    assert receipt is not None
    unknown = t(lang, "card_unknown")

    store = receipt.store_name_latin or receipt.store_name or unknown
    date = result.purchased_at.strftime("%d.%m.%Y %H:%M") if result.purchased_at else (receipt.datetime or unknown)

    lines = [
        f"🏪 <b>{escape(store)}</b>",
        f"📅 {t(lang, 'card_date')}: {escape(date)}",
        f"💰 <b>{t(lang, 'card_total')}: {money(receipt.total, lang)}</b>",
    ]
    if receipt.vat is not None:
        lines.append(f"{t(lang, 'card_vat')}: {money(receipt.vat, lang)}")
    if receipt.payment_method:
        lines.append(f"{t(lang, 'card_payment')}: {escape(receipt.payment_method)}")
    lines.append(t(lang, _FISCAL_KEYS[result.fiscal.status]))

    if receipt.items:
        flagged = _flagged_item_indexes(result)
        lines.append("")
        lines.append(f"<b>{t(lang, 'card_items')}:</b>")
        for i, item in enumerate(receipt.items[:MAX_ITEM_LINES]):
            mark = "⚠️ " if i in flagged else ""
            lines.append(
                f"{mark}{escape(item.name)}: {_qty(item.qty)} × {money(item.unit_price, lang)} = {money(item.line_total, lang)}"
            )
        hidden = len(receipt.items) - MAX_ITEM_LINES
        if hidden > 0:
            lines.append(t(lang, "card_more_items", n=hidden))

    lines.append("")
    if receipt.low_confidence_fields:
        lines.append(t(lang, "card_low_confidence", fields=escape(", ".join(receipt.low_confidence_fields))))
    real_flags = [f for f in result.flags if f.type is not FlagType.LOW_CONFIDENCE]
    lines.append(t(lang, "card_flags", n=len(real_flags)) if real_flags else t(lang, "card_no_flags"))

    if result.cached:
        lines.append("")
        lines.append(f"<i>{t(lang, 'card_cached')}</i>")
    return "\n".join(lines)
