"""Offline tests for the eval's scoring (no API calls)."""

import asyncio
import json

from core.extract import ExtractionOutcome, ExtractionStatus
from core.models import Receipt
from tests import eval_accuracy as ev


def test_match_items_pairs_by_name_across_scripts():
    expected = [
        {"name": "Сут 1л", "qty": 2, "unit_price": 12000, "line_total": 24000},
        {"name": "Non", "qty": 1, "unit_price": 4000, "line_total": 4000},
    ]
    got = [
        {"name": "NON", "qty": 1, "unit_price": 4000, "line_total": 4000},
        {"name": "Sut 1 l", "qty": 2, "unit_price": 12000, "line_total": 24000},
    ]
    assert ev.match_items(expected, got) == [(0, 1), (1, 0)]


def test_match_items_falls_back_to_line_total():
    expected = [{"name": "УСЛУГА ПО ПРОВЕДЕНИЮ ЭКЗАМЕНОВ", "line_total": 1500000}]
    got = [{"name": "Xizmat", "line_total": 1500000}]
    assert ev.match_items(expected, got) == [(0, 0)]


def test_score_items_counts_each_field():
    expected = [
        {"name": "Coca cola 0.5", "qty": 1, "unit_price": 7000, "line_total": 7000},
        {"name": "Kurt", "qty": 1, "unit_price": 14000, "line_total": 14000},
        {"name": "Sushki", "qty": 1, "unit_price": 7500, "line_total": 7500},
    ]
    got = [
        {"name": "Coca cola 0.5", "qty": 1, "unit_price": 7000, "line_total": 7000},
        {"name": "Kurt", "qty": 2, "unit_price": 7000, "line_total": 14000},
        {"name": "Plastic bag", "qty": 1, "unit_price": 500, "line_total": 500},
    ]
    s = ev.score_items(expected, got)
    assert (s.expected, s.extracted, s.matched) == (3, 3, 2)
    assert (s.line_total_ok, s.qty_ok, s.unit_price_ok) == (2, 1, 1)


def test_run_one_and_compare_table(monkeypatch):
    fixture = ev.FIXTURES / "002_era"
    expected = json.loads((fixture / "expected.json").read_text(encoding="utf-8"))
    fields = {k: v for k, v in expected.items() if k in Receipt.model_fields}
    receipt = Receipt.model_validate(
        {k: None for k in Receipt.model_fields}
        | fields
        | {"is_receipt": True, "language": "mixed", "low_confidence_fields": []}
    )

    async def fake_extract(jpeg, qr_raw, *, client=None, settings=None):
        return ExtractionOutcome(ExtractionStatus.OK, receipt=receipt, model=settings.extract_model,
                                 input_tokens=2000, output_tokens=300, latency_s=1.0)

    monkeypatch.setattr(ev, "extract_receipt", fake_extract)
    monkeypatch.setattr(ev, "make_client", lambda settings: None)
    monkeypatch.setattr(ev, "decode_qr", lambda raw: None)
    results = [
        asyncio.run(ev.run_one(m, "low", [fixture], {}, verbose=False))
        for m in ("claude-haiku-5-5", "claude-sonnet-5-5")
    ]
    for r in results:
        s = r.summary()
        assert s["correct_total"] == "100%"
        assert s["item_line_total"] == "100%"
        assert s["items_invented"] == 0
    assert results[0].cost < results[1].cost
    table = ev.compare_table(results)
    assert "claude-haiku-5-5 (low)" in table and "| Correct total | 100% | 100% |" in table
