"""Extraction accuracy eval (F4). Calls the real API; costs money.

Usage:  python -m tests.eval_accuracy [--limit N]

For each tests/fixtures/*/ with image.* + expected.json, runs preprocessing
and extraction, then reports the share of receipts with the correct total,
correct date (same day and minute) and correct item count, plus token usage
and a cost estimate.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path

from core.config import get_settings
from core.extract import ExtractionStatus, extract_receipt, make_client
from core.preprocess import prepare_image
from core.db import parse_purchased_at
from core.pipeline import fiscal_link
from core.qr import FISCAL_MARKER, decode_qr

FIXTURES = Path(__file__).parent / "fixtures"

# USD per million tokens (input, output). Update if pricing changes.
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-5-5": (4.00, 20.00),
}


def _same_minute(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return a == b
    try:
        da, db = datetime.fromisoformat(a), datetime.fromisoformat(b)
    except ValueError:
        return False
    return da.replace(tzinfo=None, second=0) == db.replace(tzinfo=None, second=0)


def _fixture_dirs(limit: int | None) -> list[Path]:
    dirs = sorted(d for d in FIXTURES.iterdir() if d.is_dir() and (d / "expected.json").exists())
    return dirs[:limit] if limit else dirs


async def run(limit: int | None) -> None:
    settings = get_settings()
    client = make_client(settings)
    dirs = _fixture_dirs(limit)
    if not dirs:
        print(f"No fixtures in {FIXTURES} (see fixtures/README.md)")
        return

    n = ok_total = ok_date = ok_count = failures = 0
    qr_expected = qr_read = link_ok = 0
    tokens_in = tokens_out = 0
    latencies: list[float] = []

    for d in dirs:
        image = next(iter(sorted(d.glob("image.*"))), None)
        if image is None:
            continue
        expected = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        raw = image.read_bytes()
        prepared = prepare_image(raw)
        qr_raw = decode_qr(raw)
        if expected.get("has_qr"):
            qr_expected += 1
            qr_read += qr_raw is not None and FISCAL_MARKER in qr_raw
        outcome = await extract_receipt(prepared.jpeg_bytes, qr_raw, client=client, settings=settings)
        n += 1
        tokens_in += outcome.input_tokens
        tokens_out += outcome.output_tokens
        latencies.append(outcome.latency_s)

        if outcome.status is not ExtractionStatus.OK or outcome.receipt is None:
            failures += 1
            print(f"{d.name}: {outcome.status} {outcome.error}")
            continue

        got = outcome.receipt
        t_ok = got.total == expected.get("total")
        d_ok = _same_minute(got.datetime, expected.get("datetime"))
        c_ok = len(got.items) == len(expected.get("items", []))
        if expected.get("has_qr"):
            link_ok += fiscal_link(qr_raw, got, parse_purchased_at(got.datetime)).url is not None
        ok_total += t_ok
        ok_date += d_ok
        ok_count += c_ok
        print(
            f"{d.name}: total {'OK' if t_ok else f'FAIL {got.total} != {expected.get('total')}'} | "
            f"date {'OK' if d_ok else 'FAIL'} | items {'OK' if c_ok else f'FAIL {len(got.items)}'} | "
            f"{outcome.latency_s:.1f}s"
        )

    if not n:
        print("No fixture images found.")
        return
    price_in, price_out = PRICES.get(settings.extract_model, (0.0, 0.0))
    cost = tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out
    latencies.sort()
    print()
    print(f"Model: {settings.extract_model}, effort: {settings.extract_effort}, receipts: {n}, failures: {failures}")
    print(f"Correct total:      {ok_total / n:.0%}  (target >= 85%)")
    print(f"Correct date:       {ok_date / n:.0%}")
    print(f"Correct item count: {ok_count / n:.0%}")
    if qr_expected:
        print(f"Fiscal QR decoded:  {qr_read}/{qr_expected}  (target: 4 of 5 readable QRs)")
        print(f"Fiscal link found:  {link_ok}/{qr_expected}  (QR, or rebuilt from printed FM / receipt no / sign)")
    print(f"Median latency:     {latencies[len(latencies) // 2]:.1f}s")
    print(f"Tokens: {tokens_in} in / {tokens_out} out; est. cost ${cost:.4f} (${cost / n:.4f} per receipt)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    asyncio.run(run(parser.parse_args().limit))


if __name__ == "__main__":
    main()
