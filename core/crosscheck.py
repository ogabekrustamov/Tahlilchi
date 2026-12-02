"""Cross-check receipts of one purchase (F13), pure logic.

The bot groups receipts into a purchase (album, button, or confirmed
auto-suggest). This module picks the primary receipt, matches items
across receipts and runs the seven checks from SPEC F13.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from core.models import Flag, FlagType

NAME_MATCH_MIN = 85            # rapidfuzz token_set_ratio
MONEY_TOLERANCE = 1            # so'm
QTY_TOLERANCE = 1e-6
TIME_WARN = timedelta(minutes=30)
SUGGEST_WINDOW = timedelta(minutes=15)
SUGGEST_TOTAL_PCT = 0.01

KIND_PRIORITY = {"fiscal": 0, "cashier": 1, "other": 2, "card_slip": 3}
MISMATCH_CHECKS = {"missing_item", "extra_item", "qty_diff", "price_diff", "total_diff"}


class CrossCheckStatus(StrEnum):
    SINGLE = "single"
    MATCH = "match"
    MISMATCH = "mismatch"
    PARTIAL = "partial"


class CCItem(BaseModel):
    name: str
    qty: float
    unit_price: int | None = None
    line_total: int | None = None
    product_id: int | None = None
    low_confidence: bool = False


class CCReceipt(BaseModel):
    id: int
    kind: str = "cashier"  # cashier | fiscal | card_slip | other
    items: list[CCItem] = Field(default_factory=list)
    total: int | None = None
    tax_id: str | None = None
    store_name: str | None = None
    purchased_at: datetime | None = None
    qr_raw: str | None = None
    low_confidence: bool = False


class ItemPair(BaseModel):
    a: int  # index in primary receipt
    b: int  # index in other receipt
    method: str  # product_id | name | line_total
    score: float


class CrossCheckResult(BaseModel):
    status: CrossCheckStatus
    primary_id: int | None
    flags: list[Flag] = Field(default_factory=list)
    matched_items: int = 0
    compared_receipts: int = 0


# --- transliteration and names ---------------------------------------------

_CYR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "",
    "э": "e", "ю": "yu", "я": "ya", "ў": "o'", "қ": "q", "ғ": "g'", "ҳ": "h",
}


def latinize(name: str) -> str:
    """Lowercase Uzbek Latin-ish form for fuzzy matching ("Сут 1л" -> "sut 1 l")."""
    text = "".join(_CYR.get(ch, ch) for ch in name.lower())
    text = text.replace("ʻ", "'").replace("‘", "'").replace("’", "'").replace("`", "'")
    text = re.sub(r"(\d)([a-z])", r"\1 \2", text)   # 1l -> 1 l
    text = re.sub(r"([a-z])(\d)", r"\1 \2", text)
    text = re.sub(r"[^\w' ]+", " ", text)
    return " ".join(text.split())


def name_similarity(a: str, b: str) -> float:
    return fuzz.token_set_ratio(latinize(a), latinize(b))


# --- primary receipt and auto-suggest --------------------------------------

def pick_primary(receipts: list[CCReceipt]) -> int | None:
    """Receipt with the most items; prefer fiscal on ties, then the lowest id."""
    if not receipts:
        return None
    best = min(receipts, key=lambda r: (-len(r.items), KIND_PRIORITY.get(r.kind, 9), r.id))
    return best.id


def same_store(a: CCReceipt, b: CCReceipt) -> bool:
    if a.tax_id and b.tax_id:
        return a.tax_id.strip() == b.tax_id.strip()
    if a.store_name and b.store_name:
        return name_similarity(a.store_name, b.store_name) >= NAME_MATCH_MIN
    return False


def should_suggest_link(new: CCReceipt, existing: CCReceipt) -> bool:
    """Auto-suggest rule: same store, within 15 min, and same QR or totals within 1%.

    Only a suggestion: the bot asks the user and links on Yes.
    """
    if not same_store(new, existing):
        return False
    if not new.purchased_at or not existing.purchased_at:
        return False
    if abs(new.purchased_at - existing.purchased_at) > SUGGEST_WINDOW:
        return False
    if new.qr_raw and existing.qr_raw and new.qr_raw == existing.qr_raw:
        return True
    if new.total and existing.total:
        return abs(new.total - existing.total) <= existing.total * SUGGEST_TOTAL_PCT
    return False


# --- item matching ----------------------------------------------------------

def match_items(a: list[CCItem], b: list[CCItem]) -> list[ItemPair]:
    """One-to-one matching: product_id, then fuzzy name, then identical line_total.

    Within each stage the highest-similarity pairs are taken first.
    """
    pairs: list[ItemPair] = []
    used_a: set[int] = set()
    used_b: set[int] = set()

    def take(candidates: list[tuple[float, int, int]], method: str) -> None:
        for score, i, j in sorted(candidates, key=lambda c: (-c[0], c[1], c[2])):
            if i not in used_a and j not in used_b:
                used_a.add(i)
                used_b.add(j)
                pairs.append(ItemPair(a=i, b=j, method=method, score=score))

    # 1. product id (tie-break by name similarity)
    take([
        (name_similarity(x.name, y.name), i, j)
        for i, x in enumerate(a) for j, y in enumerate(b)
        if x.product_id is not None and x.product_id == y.product_id
    ], "product_id")
    # 2. fuzzy name
    take([
        (s, i, j)
        for i, x in enumerate(a) if i not in used_a
        for j, y in enumerate(b) if j not in used_b
        if (s := name_similarity(x.name, y.name)) >= NAME_MATCH_MIN
    ], "name")
    # 3. identical line total
    take([
        (0.0, i, j)
        for i, x in enumerate(a) if i not in used_a
        for j, y in enumerate(b) if j not in used_b
        if x.line_total is not None and x.line_total == y.line_total
    ], "line_total")
    return sorted(pairs, key=lambda p: p.a)


# --- checks -------------------------------------------------------------------

def _flag(check: str, **detail) -> Flag:
    return Flag(type=FlagType.CROSS_CHECK, detail={"check": check, **detail})


def _compare_pair(primary: CCReceipt, other: CCReceipt) -> tuple[list[Flag], int, bool]:
    """Flags for one primary/other pair, matched item count, and whether it was partial."""
    flags: list[Flag] = []
    matched = 0
    partial = False
    ids = {"receipt_a": primary.id, "receipt_b": other.id}

    if primary.items and other.items:
        pairs = match_items(primary.items, other.items)
        matched = len(pairs)
        matched_a = {p.a for p in pairs}
        matched_b = {p.b for p in pairs}
        for p in pairs:
            x, y = primary.items[p.a], other.items[p.b]
            if x.low_confidence or y.low_confidence:
                partial = True
            if abs(x.qty - y.qty) > QTY_TOLERANCE:
                flags.append(_flag("qty_diff", name=x.name, qty_a=x.qty, qty_b=y.qty, **ids))
            if x.unit_price is not None and y.unit_price is not None and \
                    abs(x.unit_price - y.unit_price) > MONEY_TOLERANCE:
                flags.append(_flag("price_diff", name=x.name, price_a=x.unit_price, price_b=y.unit_price, **ids))
        for i, x in enumerate(primary.items):
            if i not in matched_a:
                # On the primary receipt but missing from the other one.
                flags.append(_flag("missing_item", name=x.name, line_total=x.line_total,
                                   present_on=primary.id, missing_on=other.id, **ids))
        for j, y in enumerate(other.items):
            if j not in matched_b:
                # On the other receipt but not on the primary one.
                flags.append(_flag("extra_item", name=y.name, line_total=y.line_total,
                                   present_on=other.id, missing_on=primary.id, **ids))
    else:
        partial = True  # card slip or a receipt without items: totals only

    if primary.total is not None and other.total is not None and \
            abs(primary.total - other.total) > MONEY_TOLERANCE:
        flags.append(_flag("total_diff", total_a=primary.total, total_b=other.total,
                           diff=other.total - primary.total, **ids))

    if primary.tax_id and other.tax_id and primary.tax_id.strip() != other.tax_id.strip():
        flags.append(_flag("store_diff", tax_id_a=primary.tax_id, tax_id_b=other.tax_id, warn=True, **ids))

    if primary.purchased_at and other.purchased_at and \
            abs(primary.purchased_at - other.purchased_at) > TIME_WARN:
        minutes = round(abs(primary.purchased_at - other.purchased_at).total_seconds() / 60)
        flags.append(_flag("time_diff", minutes=minutes, warn=True, **ids))

    if primary.low_confidence or other.low_confidence:
        partial = True
    return flags, matched, partial


def run_crosscheck(receipts: list[CCReceipt]) -> CrossCheckResult:
    """Compare every receipt of a purchase with the primary one."""
    primary_id = pick_primary(receipts)
    if len(receipts) < 2:
        return CrossCheckResult(status=CrossCheckStatus.SINGLE, primary_id=primary_id,
                                compared_receipts=len(receipts))

    primary = next(r for r in receipts if r.id == primary_id)
    flags: list[Flag] = []
    matched = 0
    partial = False
    for other in receipts:
        if other.id == primary_id:
            continue
        f, m, p = _compare_pair(primary, other)
        flags += f
        matched += m
        partial = partial or p

    if any(f.detail["check"] in MISMATCH_CHECKS for f in flags):
        status = CrossCheckStatus.MISMATCH
    elif partial:
        status = CrossCheckStatus.PARTIAL
    else:
        status = CrossCheckStatus.MATCH
    return CrossCheckResult(status=status, primary_id=primary_id, flags=flags,
                            matched_items=matched, compared_receipts=len(receipts))
