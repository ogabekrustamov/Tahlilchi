"""Compare a receipt photo with the official receipt on soliq.uz (F6).

The portal page (opened in a headless browser, see fiscal_browser.py) loads the
registered receipt as JSON. We read that JSON from the page's own response and
compare it field by field with what Claude read from the photo:

total, VAT, store tax ID (STIR), date and time, receipt number, and every item
(matched by name, then compared on quantity and line total).

Money on the portal is in so'm with tiyin decimals; we round to whole so'm and
allow 1 so'm of rounding difference.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from core.crosscheck import NAME_MATCH_MIN, name_similarity
from core.models import Receipt
from core.validate import TASHKENT

MONEY_TOLERANCE = 1                 # so'm
QTY_TOLERANCE = 0.001
TIME_TOLERANCE = timedelta(minutes=2)


@dataclass
class PortalItem:
    name: str
    qty: float | None
    line_total: int | None


@dataclass
class PortalReceipt:
    total: int | None
    vat: int | None = None
    tin: str | None = None
    number: str | None = None
    paid_at: datetime | None = None
    company: str | None = None
    items: list[PortalItem] = field(default_factory=list)


def _money(value: Any) -> int | None:
    try:
        return round(float(value))
    except (TypeError, ValueError):
        return None


def _when(text: Any) -> datetime | None:
    try:
        return datetime.strptime(str(text), "%d.%m.%Y %H:%M:%S").replace(tzinfo=TASHKENT)
    except ValueError:
        return None


def parse_portal_json(loaded: list[Any]) -> PortalReceipt | None:
    """The receipt from the JSON the soliq.uz page loaded, or None."""
    for payload in loaded:
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict) or "paymentDetails" not in data:
            continue
        cash, card = _money(data.get("cashTotal")), _money(data.get("cardTotal"))
        total = (cash or 0) + (card or 0) if cash is not None or card is not None else None
        items = [
            PortalItem(name=str(d.get("name") or d.get("productName") or ""),
                       qty=float(d["amount"]) if d.get("amount") is not None else None,
                       line_total=_money(d.get("price")))
            for d in data.get("paymentDetails") or [] if isinstance(d, dict)
        ]
        extra = data.get("extraInfo") or {}
        return PortalReceipt(
            total=total,
            vat=_money(data.get("vatTotal")),
            tin=str(data["tin"]) if data.get("tin") else None,
            number=str(data["paymentNo"]) if data.get("paymentNo") else None,
            paid_at=_when(data.get("paymentDate")),
            company=extra.get("companyName") if isinstance(extra, dict) else None,
            items=items,
        )
    return None


def _diff(field_name: str, receipt_value: Any, portal_value: Any, **extra: Any) -> dict[str, Any]:
    return {"field": field_name, "receipt": receipt_value, "portal": portal_value, **extra}


def _digits(value: str | None) -> str:
    return "".join(ch for ch in value or "" if ch.isdigit())


def compare(receipt: Receipt, portal: PortalReceipt) -> list[dict[str, Any]]:
    """Differences between the photo and the portal. Empty list = everything matches.

    A field missing on either side is not a difference (we only compare what both show).
    """
    diffs: list[dict[str, Any]] = []
    if receipt.total is not None and portal.total is not None \
            and abs(receipt.total - portal.total) > MONEY_TOLERANCE:
        diffs.append(_diff("total", receipt.total, portal.total))
    if receipt.vat and portal.vat is not None and abs(receipt.vat - portal.vat) > MONEY_TOLERANCE:
        diffs.append(_diff("vat", receipt.vat, portal.vat))
    if receipt.tax_id and portal.tin and _digits(receipt.tax_id) != _digits(portal.tin):
        diffs.append(_diff("tax_id", receipt.tax_id, portal.tin))
    if receipt.fiscal_receipt_number and portal.number \
            and _digits(receipt.fiscal_receipt_number).lstrip("0") != _digits(portal.number).lstrip("0"):
        diffs.append(_diff("receipt_number", receipt.fiscal_receipt_number, portal.number))
    if receipt.datetime and portal.paid_at:
        try:
            printed = datetime.fromisoformat(receipt.datetime)
            printed = printed if printed.tzinfo else printed.replace(tzinfo=TASHKENT)
            if abs(printed - portal.paid_at) > TIME_TOLERANCE:
                diffs.append(_diff("datetime", printed.strftime("%d.%m.%Y %H:%M"),
                                   portal.paid_at.strftime("%d.%m.%Y %H:%M")))
        except ValueError:
            pass
    diffs += _compare_items(receipt, portal)
    return diffs


def _compare_items(receipt: Receipt, portal: PortalReceipt) -> list[dict[str, Any]]:
    if not receipt.items or not portal.items:
        return []
    pairs = sorted(
        ((name_similarity(r.name, p.name), i, j)
         for i, r in enumerate(receipt.items) for j, p in enumerate(portal.items)),
        reverse=True,
    )
    used_r: set[int] = set()
    used_p: set[int] = set()
    matched: list[tuple[int, int]] = []
    for score, i, j in pairs:
        if score < NAME_MATCH_MIN or i in used_r or j in used_p:
            continue
        used_r.add(i), used_p.add(j)
        matched.append((i, j))
    # Leftovers with the same line total are the same item under a different name.
    for i, r in enumerate(receipt.items):
        if i in used_r or r.line_total is None:
            continue
        for j, p in enumerate(portal.items):
            if j not in used_p and p.line_total is not None and abs(p.line_total - r.line_total) <= MONEY_TOLERANCE:
                used_r.add(i), used_p.add(j)
                matched.append((i, j))
                break

    diffs: list[dict[str, Any]] = []
    for i, j in sorted(matched):
        r, p = receipt.items[i], portal.items[j]
        if r.qty is not None and p.qty is not None and abs(float(r.qty) - p.qty) > QTY_TOLERANCE:
            diffs.append(_diff("item_qty", r.qty, p.qty, name=r.name, item_index=i))
        if r.line_total is not None and p.line_total is not None \
                and abs(r.line_total - p.line_total) > MONEY_TOLERANCE:
            diffs.append(_diff("item_total", r.line_total, p.line_total, name=r.name, item_index=i))
    for i, r in enumerate(receipt.items):
        if i not in used_r:
            diffs.append(_diff("item_missing", r.line_total, None, name=r.name, item_index=i))
    for j, p in enumerate(portal.items):
        if j not in used_p:
            diffs.append(_diff("item_extra", None, p.line_total, name=p.name))
    return diffs
