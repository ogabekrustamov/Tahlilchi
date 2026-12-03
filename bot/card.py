"""Reply card (F8): store, date, total, fiscal badge, items, cheaper stores, flags.
Also the cross-check card (F13).

Pure formatting so it can be unit-tested without Telegram. Output is HTML.
"""

from __future__ import annotations

from html import escape

from bot.i18n import t
from core.crosscheck import CrossCheckStatus
from core.fiscal import portal_expired
from core.models import FiscalStatus, Flag, FlagType, ReceiptResult
from core.purchases import PurchaseCheck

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
    indexes = {f.detail["item_index"] for f in result.flags if isinstance(f.detail.get("item_index"), int)}
    for f in result.flags:
        for d in f.detail.get("differences") or []:
            if isinstance(d, dict) and isinstance(d.get("item_index"), int):
                indexes.add(d["item_index"])
    return indexes


_MONEY_FIELDS = {"total", "vat", "item_total", "item_missing", "item_extra"}


def describe_differences(differences: list[dict], lang: str) -> str:
    """soliq.uz vs photo, one line per difference (HTML-escaped)."""
    lines = [t(lang, "fd_title")]
    for d in differences:
        field = d.get("field")
        fmt = (lambda v: money(v, lang)) if field in _MONEY_FIELDS else (lambda v: escape(_qty(v) if isinstance(v, float) else str(v)))
        try:
            lines.append("   – " + t(lang, f"fd_{field}", name=escape(str(d.get("name", ""))),
                                      receipt=fmt(d.get("receipt")), portal=fmt(d.get("portal"))))
        except KeyError:
            continue
    return "\n".join(lines)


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
    if result.fiscal.status is FiscalStatus.QR_UNVERIFIED and portal_expired(result.purchased_at):
        lines.append(t(lang, "fiscal_expired"))
    else:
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

    if result.cheaper:
        lines.append("")
        lines.append(t(lang, "card_cheaper_title"))
        for option in result.cheaper:
            name = receipt.items[option.item_index].name if option.item_index < len(receipt.items) else "?"
            lines.append("• " + t(lang, "card_cheaper_line", name=escape(name), price=money(option.unit_price, lang),
                                  store=escape(option.store_name), saving=money(option.saving, lang)))

    lines.append("")
    if receipt.low_confidence_fields:
        lines.append(t(lang, "card_low_confidence", fields=escape(", ".join(receipt.low_confidence_fields))))
    real_flags = [f for f in result.flags if f.type is not FlagType.LOW_CONFIDENCE]
    lines.append(t(lang, "card_flags", n=len(real_flags)) if real_flags else t(lang, "card_no_flags"))
    for flag in real_flags:
        text = describe_flag(flag, lang)
        if text:
            lines.append("• " + text)

    if result.cached:
        lines.append("")
        lines.append(f"<i>{t(lang, 'card_cached')}</i>")
    return "\n".join(lines)


def describe_flag(flag: Flag, lang: str) -> str | None:
    """One plain sentence for a receipt flag (HTML-escaped), or None if there is nothing to say."""
    d = flag.detail
    m = lambda key: money(d.get(key), lang)  # noqa: E731
    name = escape(str(d.get("name", "")))
    try:
        if flag.type is FlagType.MATH and d.get("check") == "sum":
            return t(lang, "flag_math_sum", items_sum=m("items_sum"), total=m("total"))
        if flag.type is FlagType.MATH and d.get("check") == "line":
            return t(lang, "flag_math_line", name=name, qty=_qty(d["qty"]), unit_price=m("unit_price"),
                     expected=m("expected"), line_total=m("line_total"))
        if flag.type is FlagType.VAT:
            return t(lang, "flag_vat", vat=m("vat"), expected=m("expected"))
        if flag.type is FlagType.FISCAL and d.get("reason") == "no_qr":
            return t(lang, "flag_fiscal_no_qr")
        if flag.type is FlagType.FISCAL and d.get("differences"):
            return describe_differences(d["differences"], lang)
        if flag.type is FlagType.FISCAL and d.get("reason") == "mismatch" and d.get("user_reported"):
            return t(lang, "flag_fiscal_user_mismatch", receipt_total=m("receipt_total"))
        if flag.type is FlagType.FISCAL and d.get("reason") == "mismatch":
            return t(lang, "flag_fiscal_mismatch", fiscal_total=m("fiscal_total"), receipt_total=m("receipt_total"))
        if flag.type is FlagType.OVERCHARGE:
            return t(lang, "flag_overcharge", name=name, price=m("price"), percent=d.get("percent_above"),
                     median=m("median"))
        if flag.type is FlagType.CROSS_CHECK:
            return describe_crosscheck_flag(flag, lang)
    except (KeyError, TypeError, ValueError):
        return None
    return None


def describe_crosscheck_flag(flag: Flag, lang: str) -> str | None:
    d = dict(flag.detail)
    check = d.get("check")
    if not check:
        return None
    args = {k: escape(str(v)) if isinstance(v, str) else v for k, v in d.items()}
    for key in ("price_a", "price_b", "total_a", "total_b", "line_total"):
        if key in d:
            args[key] = money(d[key], lang)
    if "diff" in d:
        args["diff"] = money(abs(d["diff"]), lang)
    for key in ("qty_a", "qty_b"):
        if key in d:
            args[key] = _qty(d[key])
    try:
        return t(lang, f"cc_{check}", **args)
    except (KeyError, IndexError):
        return None


def render_crosscheck_card(check: PurchaseCheck, lang: str) -> str:
    """Cross-check card: what matched and what differs between the receipts of one purchase."""
    result = check.result
    lines = [f"<b>{t(lang, 'cc_title', n=result.compared_receipts)}</b>"]
    receipts = ", ".join(
        f"#{r['id']} {t(lang, 'kind_' + r['receipt_kind'])}{' ★' if r['is_primary'] else ''}"
        for r in check.receipts
    )
    lines.append(t(lang, "cc_receipts", list=escape(receipts)))
    lines.append("")
    if result.status is CrossCheckStatus.MATCH:
        lines.append(t(lang, "cc_match", matched=result.matched_items))
    else:
        if result.status is CrossCheckStatus.MISMATCH:
            lines.append(t(lang, "cc_mismatch"))
        elif result.status is CrossCheckStatus.PARTIAL:
            lines.append(t(lang, "cc_partial"))
        if result.matched_items:
            lines.append(t(lang, "cc_matched_items", n=result.matched_items))
        for flag in result.flags:
            text = describe_crosscheck_flag(flag, lang)
            if text:
                lines.append("• " + text)
    return "\n".join(lines)
