"""Validation (F5): math, VAT and date checks on the extracted receipt.

Never changes numbers; only reports flags with both values in `detail`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core.models import Flag, FlagType, Receipt

TASHKENT = timezone(timedelta(hours=5))

SUM_TOLERANCE_PCT = 0.01    # flag if sum(line_total) differs from total by more than 1% ...
SUM_TOLERANCE_ABS = 500     # ... or by more than 500 so'm
LINE_TOLERANCE_PCT = 0.01   # qty * unit_price vs line_total
VAT_RATE = 12               # VAT is included in prices: vat ~= total * 12 / 112
OTHER_VAT_RATES = (6,)      # seen on real service receipts ("QQS (6%)")
VAT_TOLERANCE_PCT = 0.02
MAX_AGE = timedelta(days=365)
FUTURE_SLACK = timedelta(hours=1)  # clocks on cash registers drift


def _over(diff: int | float, base: int | float, pct: float) -> bool:
    return abs(diff) > abs(base) * pct


def check_sum(receipt: Receipt) -> list[Flag]:
    if receipt.total is None or not receipt.items:
        return []
    items_sum = sum(i.line_total for i in receipt.items)
    diff = items_sum - receipt.total
    if _over(diff, receipt.total, SUM_TOLERANCE_PCT) or abs(diff) > SUM_TOLERANCE_ABS:
        return [Flag(type=FlagType.MATH, detail={
            "check": "sum", "items_sum": items_sum, "total": receipt.total, "diff": diff,
        })]
    return []


def check_lines(receipt: Receipt) -> list[Flag]:
    flags = []
    for idx, item in enumerate(receipt.items):
        expected = round(item.qty * item.unit_price)
        diff = item.line_total - expected
        if _over(diff, expected, LINE_TOLERANCE_PCT) and abs(diff) > 1:
            flags.append(Flag(type=FlagType.MATH, detail={
                "check": "line", "item_index": idx, "name": item.name, "qty": item.qty,
                "unit_price": item.unit_price, "expected": expected, "line_total": item.line_total,
            }))
    return flags


def expected_vat(total: int) -> int:
    return round(total * VAT_RATE / (100 + VAT_RATE))


def check_vat(receipt: Receipt) -> list[Flag]:
    # vat == 0: VAT-exempt sale ("QQS siz" / "QQSsiz 0%"), common for services and small sellers.
    if not receipt.vat or not receipt.total:
        return []
    expected = expected_vat(receipt.total)
    for rate in OTHER_VAT_RATES:
        other = round(receipt.total * rate / (100 + rate))
        if not _over(receipt.vat - other, other, VAT_TOLERANCE_PCT):
            return []
    if _over(receipt.vat - expected, expected, VAT_TOLERANCE_PCT):
        return [Flag(type=FlagType.VAT, detail={
            "vat": receipt.vat, "expected": expected, "total": receipt.total, "rate_pct": VAT_RATE,
        })]
    return []


def check_date(receipt: Receipt, now: datetime | None = None) -> list[Flag]:
    if not receipt.datetime:
        return []
    now = now or datetime.now(TASHKENT)
    try:
        when = datetime.fromisoformat(receipt.datetime)
    except ValueError:
        return [Flag(type=FlagType.LOW_CONFIDENCE, detail={"field": "datetime", "reason": "unparseable",
                                                           "value": receipt.datetime})]
    if when.tzinfo is None:
        when = when.replace(tzinfo=TASHKENT)
    if when > now + FUTURE_SLACK:
        reason = "future"
    elif when < now - MAX_AGE:
        reason = "older_than_1_year"
    else:
        return []
    return [Flag(type=FlagType.LOW_CONFIDENCE, detail={"field": "datetime", "reason": reason,
                                                       "value": receipt.datetime})]


def check_low_confidence(receipt: Receipt) -> list[Flag]:
    return [
        Flag(type=FlagType.LOW_CONFIDENCE, detail={"field": field, "reason": "unreadable"})
        for field in receipt.low_confidence_fields
    ]


def validate(receipt: Receipt, now: datetime | None = None) -> list[Flag]:
    return [
        *check_sum(receipt),
        *check_lines(receipt),
        *check_vat(receipt),
        *check_date(receipt, now),
        *check_low_confidence(receipt),
    ]
