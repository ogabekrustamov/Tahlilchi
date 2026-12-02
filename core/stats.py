"""Numbers for /stats and /narx (F10), no Telegram code."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from rapidfuzz import fuzz, process

from core.crosscheck import latinize
from core.db import ReceiptRow
from core.prices import Observation
from core.validate import TASHKENT

PRODUCT_MATCH_MIN = 70
NARX_LIMIT = 5


@dataclass
class MonthStats:
    total: int = 0
    receipts: int = 0
    flagged: int = 0
    by_category: dict[str, int] = field(default_factory=dict)


def _when(row: ReceiptRow) -> datetime | None:
    value = row["purchased_at"] or row["created_at"]
    if value is not None and value.tzinfo is None:
        value = value.replace(tzinfo=TASHKENT)
    return value.astimezone(TASHKENT) if value else None


def month_stats(rows: list[ReceiptRow], now: datetime | None = None) -> MonthStats:
    """This calendar month (Tashkent time). Each purchase counts once: primary receipts only."""
    now = (now or datetime.now(TASHKENT)).astimezone(TASHKENT)
    stats = MonthStats()
    for row in rows:
        when = _when(row)
        if when is None or (when.year, when.month) != (now.year, now.month):
            continue
        if any(t != "low_confidence" for t in row["flag_types"]):
            stats.flagged += 1
        if not row["is_primary"]:
            continue
        stats.receipts += 1
        items_sum = 0
        for item in row["items"]:
            amount = item["line_total"] or 0
            items_sum += amount
            category = item["category"] or "other"
            stats.by_category[category] = stats.by_category.get(category, 0) + amount
        total = row["total"] if row["total"] is not None else items_sum
        stats.total += total
        if total > items_sum:  # e.g. a card slip with no items, or unreadable lines
            stats.by_category["other"] = stats.by_category.get("other", 0) + total - items_sum
    stats.by_category = dict(sorted(stats.by_category.items(), key=lambda kv: -kv[1]))
    return stats


def match_products(products: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Products whose canonical_name best matches the query (all sizes of that name)."""
    query = latinize(query)
    if not query or not products:
        return []
    names = {p["canonical_name"] for p in products}
    best = process.extractOne(query, {n: latinize(n) for n in names}, scorer=fuzz.WRatio)
    if best is None or best[1] < PRODUCT_MATCH_MIN:
        return []
    name = best[2]
    return [p for p in products if p["canonical_name"] == name]


@dataclass
class StorePrice:
    store_id: int
    store_name: str
    median: int
    observations: int


def cheapest_stores(observations: list[Observation], limit: int = NARX_LIMIT) -> list[StorePrice]:
    by_store: dict[int, list[Observation]] = {}
    for o in observations:
        by_store.setdefault(o.store_id, []).append(o)
    prices = [
        StorePrice(store_id=sid, store_name=obs[0].store_name,
                   median=round(statistics.median(o.unit_price for o in obs)), observations=len(obs))
        for sid, obs in by_store.items()
    ]
    return sorted(prices, key=lambda p: (p.median, p.store_name))[:limit]
