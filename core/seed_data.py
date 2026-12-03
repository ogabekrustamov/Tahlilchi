"""Seed prices (F12, task C5): hand-entered public prices, source = 'seed'.

Source: the supermarket price table on https://narxtahlil.uz/supermarketlar/
(the page credits the Central Bank of Uzbekistan), prices for 25.11.2026.
Integer so'm per 1 kg or 1 l. None = that chain has no price for the product.

This module is the single source: `python -m db.make_seed` writes db/seed.sql
from it, the in-memory repository loads it for local runs, and the product
normalizer uses SEED_PRODUCTS as the preferred canonical names.

The overcharge check only looks at the last 30 days, so refresh these numbers
and OBSERVED_AT before a demo after 25.12.2026.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

SOURCE_URL = "https://narxtahlil.uz/supermarketlar/"
OBSERVED_AT = datetime(2026, 11, 25, 12, 0, tzinfo=timezone(timedelta(hours=5)))
STORES = ("Baraka", "Havas", "Korzinka", "Magnit", "Makro", "Olma")

# (canonical_name, unit, price per store in STORES order); unit_size is 1, category food.
PRODUCTS: list[tuple[str, str, list[int | None]]] = [
    ("un 1-nav","kg",[10450,10500,7995,6490,9872,None]),
    ("un oliy nav","kg",[13900,13250,13245,12990,13490,13990]),
    ("guruch alanga","kg",[18222,17900,17745,17490,18877,16995]),
    ("guruch lazer","kg",[21555,21500,20995,19990,21655,20495]),
    ("mol go'shti lahm","kg",[169900,None,175990,179990,163990,None]),
    ("muzlatilgan go'sht","kg",[99900,94950,89990,None,None,None]),
    ("qiyma","kg",[124900,84950,119990,139990,92990,None]),
    ("mol go'shti sarpanja","kg",[None,None,139990,149990,129990,None]),
    ("qo'y go'shti son","kg",[None,None,174990,178990,162990,None]),
    ("tovuq boldiri","kg",[49900,44900,39990,46990,37490,44990]),
    ("tovuq go'shti butun","kg",[49900,48900,49990,None,38990,44990]),
    ("kungaboqar yog'i","l",[28900,29900,28390,27990,27490,28990]),
    ("paxta yog'i","l",[None,23450,25544,None,25490,None]),
    ("banan","kg",[19900,22900,19490,22990,19590,20590]),
    ("kartoshka","kg",[6900,6850,7990,8490,8190,8990]),
    ("sabzi","kg",[5900,5450,4490,6490,5490,5890]),
    ("piyoz","kg",[6900,6450,6990,8490,7490,7490]),
    ("pomidor","kg",[21900,23850,24990,23490,26990,23990]),
    ("bodring","kg",[18900,25950,17990,19490,26990,26990]),
    ("shakar","kg",[12111,13475,11995,12990,12155,11995]),
]

SEED_PRODUCTS: tuple[str, ...] = tuple(name for name, _, _ in PRODUCTS)


def observations() -> list[tuple[str, str, str, int]]:
    """(canonical_name, unit, store, price) for every known price."""
    return [(name, unit, STORES[i], price)
            for name, unit, prices in PRODUCTS
            for i, price in enumerate(prices) if price is not None]
