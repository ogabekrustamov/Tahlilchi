"""Overcharge-flag check on known cases (F7). Offline: no API key, no network.

Usage:  python -m tests.eval_overcharge [--threshold 1.3] [--min-obs 3]

Two parts, both using the real `core.prices.overcharge_flag`:

1. Real shelf prices (leave-one-out). Each of the seed prices (narxtahlil.uz,
   25.11.2026) is treated as if a shopper paid it, and compared with the other
   chains' prices for the same product. This shows how often a normal posted
   price in a big chain would be flagged: these are the flags a shopper would
   actually see on a receipt from that chain.
2. Planted overcharges. For every product with enough prices, a price at
   k x the market median is planted (k from 0.9 to 2.0), and we check that
   the flag fires exactly when the price is above the threshold.

It also prints the price spread between chains, which the README cites.
"""

from __future__ import annotations

import argparse
import statistics
from datetime import datetime

from core.prices import Observation, overcharge_flag
from core.seed_data import OBSERVED_AT, PRODUCTS, STORES

MULTIPLIERS = (0.9, 1.0, 1.1, 1.2, 1.29, 1.31, 1.4, 1.5, 2.0)


def _obs(prices: list[tuple[int, int]], at: datetime) -> list[Observation]:
    return [
        Observation(product_id=0, store_id=s, store_name=STORES[s], unit_price=p, observed_at=at, source="seed")
        for s, p in prices
    ]


def leave_one_out(threshold: float, min_obs: int) -> tuple[int, list[tuple]]:
    checked, flagged = 0, []
    for name, _unit, row in PRODUCTS:
        for i, price in enumerate(row):
            if price is None:
                continue
            others = _obs([(j, p) for j, p in enumerate(row) if j != i and p], OBSERVED_AT)
            flag = overcharge_flag(0, name, price, others, threshold=threshold, min_obs=min_obs)
            if len(others) >= min_obs:
                checked += 1
            if flag:
                flagged.append((name, STORES[i], price, flag.detail["median"], flag.detail["percent_above"]))
    return checked, flagged


def planted(threshold: float, min_obs: int) -> dict:
    tp = fp = tn = fn = 0
    for name, _unit, row in PRODUCTS:
        market = [(j, p) for j, p in enumerate(row) if p]
        if len(market) < min_obs:
            continue
        median = statistics.median(p for _, p in market)
        for k in MULTIPLIERS:
            price = round(median * k)
            should = price > threshold * median
            got = overcharge_flag(0, name, price, _obs(market, OBSERVED_AT), threshold=threshold, min_obs=min_obs)
            tp += should and got is not None
            fn += should and got is None
            fp += (not should) and got is not None
            tn += (not should) and got is None
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn}


def spreads() -> list[tuple[float, str, tuple, tuple]]:
    out = []
    for name, _unit, row in PRODUCTS:
        priced = [(p, STORES[i]) for i, p in enumerate(row) if p]
        lo, hi = min(priced), max(priced)
        out.append(((hi[0] - lo[0]) / lo[0] * 100, name, lo, hi))
    return sorted(out, reverse=True)


def basket() -> tuple[list[str], dict[str, int]]:
    full = [(name, row) for name, _u, row in PRODUCTS if all(row)]
    return [n for n, _ in full], {s: sum(row[i] for _, row in full) for i, s in enumerate(STORES)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--threshold", type=float, default=1.3)
    parser.add_argument("--min-obs", type=int, default=3)
    args = parser.parse_args()

    checked, flagged = leave_one_out(args.threshold, args.min_obs)
    print(f"1. Real shelf prices: {len(flagged)} of {checked} flagged at {args.threshold:.2f} x median")
    for name, store, price, median, pct in flagged:
        print(f"   {store:9} {name:22} {price:>7} so'm vs median {median:>7}  (+{pct}%)")

    m = planted(args.threshold, args.min_obs)
    n = sum(m.values())
    print(f"2. Planted prices: {n} cases, correct {m['tp'] + m['tn']}/{n}; "
          f"missed {m['fn']}, false flags {m['fp']}")

    rows = spreads()
    gaps = [r[0] for r in rows]
    print(f"3. Price spread between chains, {len(rows)} products: median {statistics.median(gaps):.0f}%, "
          f"{sum(g > 30 for g in gaps)} products over 30%")
    for gap, name, lo, hi in rows[:5]:
        print(f"   {name:22} {lo[0]:>7} ({lo[1]}) .. {hi[0]:>7} ({hi[1]})  +{gap:.0f}%")
    names, totals = basket()
    cheap, dear = min(totals.items(), key=lambda kv: kv[1]), max(totals.items(), key=lambda kv: kv[1])
    print(f"4. Basket of the {len(names)} products every chain prices: "
          f"{cheap[1]} so'm at {cheap[0]} .. {dear[1]} so'm at {dear[0]} "
          f"(+{(dear[1] - cheap[1]) / cheap[1] * 100:.1f}%)")


if __name__ == "__main__":
    main()
