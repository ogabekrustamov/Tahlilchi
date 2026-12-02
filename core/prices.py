"""Price check (F7): 30-day median, overcharge flag, cheapest store.

Pure functions over price observations; the pipeline loads observations
from the database and passes them in, which keeps this easy to test.
"""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from pydantic import BaseModel

from core.models import Flag, FlagType

WINDOW = timedelta(days=30)


class Observation(BaseModel):
    product_id: int
    store_id: int
    store_name: str
    unit_price: int  # so'm per product unit_size
    observed_at: datetime
    source: str = "user"  # 'user' | 'seed'
    receipt_id: int | None = None


class CheaperOption(BaseModel):
    item_index: int
    store_id: int
    store_name: str
    unit_price: int
    saving: int  # so'm per unit versus what the user paid


def unit_price_for(qty: float, unit_price: int | None, line_total: int | None) -> int | None:
    """Price per sold unit; falls back to line_total / qty."""
    if unit_price:
        return unit_price
    if line_total and qty:
        return round(line_total / qty)
    return None


def recent(observations: list[Observation], now: datetime, exclude_receipt_id: int | None = None) -> list[Observation]:
    since = now - WINDOW
    return [
        o for o in observations
        if o.observed_at >= since and (exclude_receipt_id is None or o.receipt_id != exclude_receipt_id)
    ]


def median_price(observations: list[Observation]) -> int | None:
    if not observations:
        return None
    return round(statistics.median(o.unit_price for o in observations))


def overcharge_flag(
    item_index: int,
    name: str,
    price: int,
    observations: list[Observation],
    *,
    threshold: float,
    min_obs: int,
) -> Flag | None:
    """Flag if price > threshold x median, given at least min_obs observations."""
    if len(observations) < min_obs:
        return None
    median = median_price(observations)
    if not median or price <= threshold * median:
        return None
    return Flag(type=FlagType.OVERCHARGE, detail={
        "item_index": item_index,
        "name": name,
        "price": price,
        "median": median,
        "percent_above": round((price - median) / median * 100),
        "observations": len(observations),
    })


def cheapest_store(observations: list[Observation]) -> tuple[int, str, int] | None:
    """(store_id, store_name, median price at that store) for the cheapest store."""
    by_store: dict[int, list[Observation]] = {}
    for o in observations:
        by_store.setdefault(o.store_id, []).append(o)
    if not by_store:
        return None
    store_id, obs = min(by_store.items(), key=lambda kv: (median_price(kv[1]), kv[0]))
    return store_id, obs[0].store_name, median_price(obs)


def cheaper_option(
    item_index: int, price: int, store_id: int | None, observations: list[Observation]
) -> CheaperOption | None:
    """Cheapest other store for this product, if it is cheaper than what the user paid."""
    others = [o for o in observations if o.store_id != store_id]
    best = cheapest_store(others)
    if best is None or best[2] >= price:
        return None
    return CheaperOption(item_index=item_index, store_id=best[0], store_name=best[1],
                         unit_price=best[2], saving=price - best[2])
