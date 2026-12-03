"""Extraction accuracy eval (F4). Calls the real API; costs money.

Usage:
    python -m tests.eval_accuracy                     # model and effort from .env
    python -m tests.eval_accuracy --limit 3
    python -m tests.eval_accuracy --compare           # Haiku 5.5 vs Sonnet 5.5, same fixtures
    python -m tests.eval_accuracy --models claude-haiku-5-5,claude-sonnet-5-5 --efforts low,medium
    python -m tests.eval_accuracy --compare --json eval_results.json

For each tests/fixtures/*/ with image.* + expected.json, runs preprocessing,
QR decode and extraction, then reports:

- per receipt: correct total, date (same day and minute), item count;
- per item: each labeled item is matched to an extracted item (name
  similarity after Cyrillic -> Latin, then line total), and we report the
  share with the correct line total, quantity and unit price, plus items the
  model missed or invented;
- per field: STIR (tax ID), VAT, payment method, receipt kind;
- token usage, cost and latency.

With several models or efforts it runs each on the same fixtures and prints a
side-by-side table (accuracy, cost per receipt, median latency), ready to paste
into the README.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from core.config import get_settings
from core.crosscheck import name_similarity
from core.db import parse_purchased_at
from core.extract import ExtractionStatus, extract_receipt, make_client
from core.pipeline import fiscal_link
from core.preprocess import prepare_image
from core.qr import FISCAL_MARKER, decode_qr

FIXTURES = Path(__file__).parent / "fixtures"

# USD per million tokens (input, output). Update if pricing changes.
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-5-5": (4.00, 20.00),
}
COMPARE_MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5")
# Server-side refusal fallback is not offered for Haiku; the eval turns it off there.
NO_SERVER_FALLBACK = ("claude-haiku",)
ITEM_NAME_MIN = 60  # rapidfuzz token_set_ratio to accept a name match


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


# --- item matching -------------------------------------------------------------


def _get(item, key):
    return item.get(key) if isinstance(item, dict) else getattr(item, key, None)


def match_items(expected: list, got: list) -> list[tuple[int, int]]:
    """Pair labeled items with extracted items, best pairs first, each used once.

    Score = name similarity (0-100) + 50 if the line totals are equal. A pair
    needs a name match >= ITEM_NAME_MIN or an equal line total.
    """
    candidates = []
    for i, e in enumerate(expected):
        for j, g in enumerate(got):
            sim = name_similarity(str(_get(e, "name") or ""), str(_get(g, "name") or ""))
            same_total = _get(e, "line_total") is not None and _get(e, "line_total") == _get(g, "line_total")
            if sim >= ITEM_NAME_MIN or same_total:
                candidates.append((sim + 50 * same_total, i, j))
    pairs, used_e, used_g = [], set(), set()
    for _, i, j in sorted(candidates, reverse=True):
        if i not in used_e and j not in used_g:
            pairs.append((i, j))
            used_e.add(i)
            used_g.add(j)
    return sorted(pairs)


@dataclass
class ItemScore:
    expected: int = 0
    extracted: int = 0
    matched: int = 0
    line_total_ok: int = 0
    qty_ok: int = 0
    unit_price_ok: int = 0

    def add(self, other: "ItemScore") -> None:
        for k in asdict(self):
            setattr(self, k, getattr(self, k) + getattr(other, k))


def score_items(expected: list, got: list) -> ItemScore:
    s = ItemScore(expected=len(expected), extracted=len(got))
    for i, j in match_items(expected, got):
        e, g = expected[i], got[j]
        s.matched += 1
        s.line_total_ok += _get(e, "line_total") == _get(g, "line_total")
        s.qty_ok += _qty_equal(_get(e, "qty"), _get(g, "qty"))
        s.unit_price_ok += _get(e, "unit_price") == _get(g, "unit_price")
    return s


def _qty_equal(a, b) -> bool:
    if a is None or b is None:
        return a == b
    return abs(float(a) - float(b)) < 1e-3


# --- one run ---------------------------------------------------------------------


FIELDS = ("tax_id", "vat", "payment_method", "receipt_kind")


@dataclass
class RunResult:
    model: str
    effort: str
    receipts: int = 0
    failures: int = 0
    total_ok: int = 0
    date_ok: int = 0
    count_ok: int = 0
    field_ok: dict = field(default_factory=lambda: {f: 0 for f in FIELDS})
    field_n: dict = field(default_factory=lambda: {f: 0 for f in FIELDS})
    items: ItemScore = field(default_factory=ItemScore)
    qr_expected: int = 0
    qr_read: int = 0
    link_ok: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    latencies: list = field(default_factory=list)
    per_receipt: list = field(default_factory=list)

    @property
    def cost(self) -> float:
        price_in, price_out = PRICES.get(self.model, (0.0, 0.0))
        return self.tokens_in / 1e6 * price_in + self.tokens_out / 1e6 * price_out

    def pct(self, ok: int, n: int | None = None) -> str:
        n = self.receipts if n is None else n
        return f"{ok / n:.0%}" if n else "n/a"

    def summary(self) -> dict:
        it = self.items
        return {
            "model": self.model,
            "effort": self.effort,
            "receipts": self.receipts,
            "failures": self.failures,
            "correct_total": self.pct(self.total_ok),
            "correct_date": self.pct(self.date_ok),
            "correct_item_count": self.pct(self.count_ok),
            "items_found": self.pct(it.matched, it.expected),
            "item_line_total": self.pct(it.line_total_ok, it.expected),
            "item_qty": self.pct(it.qty_ok, it.expected),
            "item_unit_price": self.pct(it.unit_price_ok, it.expected),
            "items_invented": it.extracted - it.matched,
            **{f"field_{f}": self.pct(self.field_ok[f], self.field_n[f]) for f in FIELDS},
            "fiscal_qr_decoded": f"{self.qr_read}/{self.qr_expected}",
            "fiscal_link_found": f"{self.link_ok}/{self.qr_expected}",
            "cost_total_usd": round(self.cost, 4),
            "cost_per_receipt_usd": round(self.cost / self.receipts, 4) if self.receipts else None,
            "median_latency_s": round(statistics.median(self.latencies), 1) if self.latencies else None,
        }


async def run_one(model: str, effort: str, dirs: list[Path], qr_cache: dict, verbose: bool = True) -> RunResult:
    update = {"extract_model": model, "extract_effort": effort}
    if model.startswith(NO_SERVER_FALLBACK):
        update["enable_refusal_fallback"] = False
    settings = get_settings().model_copy(update=update)
    client = make_client(settings)
    res = RunResult(model=model, effort=effort)

    for d in dirs:
        image = next(iter(sorted(d.glob("image.*"))), None)
        if image is None:
            continue
        expected = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        raw = image.read_bytes()
        prepared = prepare_image(raw)
        if d.name not in qr_cache:  # QR decode is model-independent: do it once
            qr_cache[d.name] = decode_qr(raw)
        qr_raw = qr_cache[d.name]
        if expected.get("has_qr"):
            res.qr_expected += 1
            res.qr_read += qr_raw is not None and FISCAL_MARKER in qr_raw
        outcome = await extract_receipt(prepared.jpeg_bytes, qr_raw, client=client, settings=settings)
        res.receipts += 1
        res.tokens_in += outcome.input_tokens
        res.tokens_out += outcome.output_tokens
        res.latencies.append(outcome.latency_s)

        if outcome.status is not ExtractionStatus.OK or outcome.receipt is None:
            res.failures += 1
            res.per_receipt.append({"fixture": d.name, "status": str(outcome.status), "error": outcome.error})
            if verbose:
                print(f"  {d.name}: {outcome.status} {outcome.error}")
            continue

        got = outcome.receipt
        t_ok = got.total == expected.get("total")
        d_ok = _same_minute(got.datetime, expected.get("datetime"))
        c_ok = len(got.items) == len(expected.get("items", []))
        items = score_items(expected.get("items", []), got.items)
        res.items.add(items)
        for f in FIELDS:
            if f in expected:
                res.field_n[f] += 1
                res.field_ok[f] += getattr(got, f, None) == expected[f]
        if expected.get("has_qr"):
            res.link_ok += fiscal_link(qr_raw, got, parse_purchased_at(got.datetime)).url is not None
        res.total_ok += t_ok
        res.date_ok += d_ok
        res.count_ok += c_ok
        res.per_receipt.append({
            "fixture": d.name, "total_ok": t_ok, "date_ok": d_ok, "item_count_ok": c_ok,
            "items": asdict(items), "latency_s": round(outcome.latency_s, 2),
        })
        if verbose:
            print(
                f"  {d.name}: total {'OK' if t_ok else f'FAIL {got.total} != {expected.get('total')}'} | "
                f"date {'OK' if d_ok else 'FAIL'} | items {'OK' if c_ok else f'FAIL {len(got.items)}'} "
                f"({items.line_total_ok}/{items.expected} line totals) | {outcome.latency_s:.1f}s"
            )
    return res


# --- printing --------------------------------------------------------------------


def print_single(res: RunResult) -> None:
    s = res.summary()
    print()
    print(f"Model: {res.model}, effort: {res.effort}, receipts: {res.receipts}, failures: {res.failures}")
    print(f"Correct total:      {s['correct_total']}  (target >= 85%)")
    print(f"Correct date:       {s['correct_date']}")
    print(f"Correct item count: {s['correct_item_count']}")
    print(f"Items found:        {s['items_found']} of {res.items.expected} labeled items "
          f"({s['items_invented']} extra items the label doesn't have)")
    print(f"  line total:       {s['item_line_total']}")
    print(f"  quantity:         {s['item_qty']}")
    print(f"  unit price:       {s['item_unit_price']}")
    print("Fields:             " + ", ".join(f"{f} {s['field_' + f]}" for f in FIELDS))
    if res.qr_expected:
        print(f"Fiscal QR decoded:  {s['fiscal_qr_decoded']}")
        print(f"Fiscal link found:  {s['fiscal_link_found']}  (QR, or rebuilt from printed FM / receipt no / sign)")
    print(f"Median latency:     {s['median_latency_s']}s")
    print(f"Tokens: {res.tokens_in} in / {res.tokens_out} out; est. cost ${res.cost:.4f} "
          f"(${s['cost_per_receipt_usd']} per receipt)")


COMPARE_ROWS = [
    ("Correct total", "correct_total"),
    ("Correct date", "correct_date"),
    ("Correct item count", "correct_item_count"),
    ("Items found", "items_found"),
    ("Item line total", "item_line_total"),
    ("Item quantity", "item_qty"),
    ("Item unit price", "item_unit_price"),
    ("Extra items", "items_invented"),
    ("STIR (tax ID)", "field_tax_id"),
    ("VAT", "field_vat"),
    ("Payment method", "field_payment_method"),
    ("Failures", "failures"),
    ("Cost per receipt (USD)", "cost_per_receipt_usd"),
    ("Median latency (s)", "median_latency_s"),
]


def compare_table(results: list[RunResult]) -> str:
    """Markdown table, one column per model/effort."""
    summaries = [r.summary() for r in results]
    head = "| Metric | " + " | ".join(f"{s['model']} ({s['effort']})" for s in summaries) + " |"
    sep = "| --- |" + " --- |" * len(summaries)
    rows = [f"| {label} | " + " | ".join(str(s[key]) for s in summaries) + " |" for label, key in COMPARE_ROWS]
    return "\n".join([head, sep, *rows])


async def run(models: list[str], efforts: list[str], limit: int | None, json_out: str | None) -> None:
    dirs = _fixture_dirs(limit)
    if not dirs:
        print(f"No fixtures in {FIXTURES} (see fixtures/README.md)")
        return
    qr_cache: dict = {}
    results = []
    for model in models:
        for effort in efforts:
            print(f"== {model}, effort {effort}, {len(dirs)} fixtures")
            res = await run_one(model, effort, dirs, qr_cache)
            if not res.receipts:
                print("No fixture images found.")
                return
            print_single(res)
            results.append(res)
    if len(results) > 1:
        print()
        print(compare_table(results))
    if json_out:
        payload = {
            "date": datetime.now().date().isoformat(),
            "fixtures": len(dirs),
            "runs": [{**r.summary(), "per_receipt": r.per_receipt} for r in results],
        }
        Path(json_out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nWrote {json_out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--models", help="comma-separated model ids (default: EXTRACT_MODEL from .env)")
    parser.add_argument("--efforts", help="comma-separated effort levels (default: EXTRACT_EFFORT from .env)")
    parser.add_argument("--compare", action="store_true", help=f"shortcut for --models {','.join(COMPARE_MODELS)}")
    parser.add_argument("--json", dest="json_out", help="also write results to this JSON file")
    args = parser.parse_args()
    settings = get_settings()
    models = list(COMPARE_MODELS) if args.compare else (
        args.models.split(",") if args.models else [settings.extract_model]
    )
    efforts = args.efforts.split(",") if args.efforts else [settings.extract_effort]
    asyncio.run(run([m.strip() for m in models], [e.strip() for e in efforts], args.limit, args.json_out))


if __name__ == "__main__":
    main()
