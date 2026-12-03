"""Photo vs the official soliq.uz receipt (data recorded from the real portal page, 03.12.2026)."""

import json
from pathlib import Path

from bot.card import render_card
from core.fiscal_compare import compare, parse_portal_json
from core.models import FiscalResult, FiscalStatus, FlagType, Receipt, ReceiptResult, ResultStatus
from core.pipeline import apply_portal_check

FIXTURE = Path("tests/fixtures/004_korzinka_banan")
PORTAL = parse_portal_json(json.loads((FIXTURE / "soliq_page_data.json").read_text()))


def _receipt(**changes) -> Receipt:
    data = json.loads((FIXTURE / "expected.json").read_text())
    data = {k: v for k, v in data.items() if k in Receipt.model_fields}
    data = {"store_name_latin": None, **data}
    data.update(is_receipt=True, language="uz-latn", low_confidence_fields=[], **changes)
    return Receipt.model_validate(data)


def _fields(diffs):
    return sorted(d["field"] for d in diffs)


def test_portal_json_is_parsed():
    assert PORTAL.total == 8857 and PORTAL.vat == 949 and PORTAL.tin == "202099756"
    assert PORTAL.number == "130269" and PORTAL.paid_at.strftime("%d.%m %H:%M") == "02.12 14:02"
    assert len(PORTAL.items) == 1 and PORTAL.items[0].qty == 0.424 and PORTAL.items[0].line_total == 8857


def test_real_receipt_matches_portal():
    assert compare(_receipt(), PORTAL) == []


def test_changed_total_and_vat_are_reported():
    assert _fields(compare(_receipt(total=9500, vat=1018), PORTAL)) == ["total", "vat"]


def test_item_not_on_portal_and_wrong_amount():
    items = [
        {"name": "Banan Ekvador, kg", "qty": 0.5, "unit_price": 20890, "line_total": 10445},
        {"name": "Coca-Cola 1.5 l", "qty": 1, "unit_price": 14000, "line_total": 14000},
    ]
    diffs = compare(_receipt(items=items, total=24445), PORTAL)
    assert _fields(diffs) == ["item_missing", "item_qty", "item_total", "total"]
    missing = next(d for d in diffs if d["field"] == "item_missing")
    assert missing["name"] == "Coca-Cola 1.5 l" and missing["item_index"] == 1


def test_other_store_and_time():
    diffs = compare(_receipt(tax_id="300000001", datetime="2026-12-02T15:30:00+05:00"), PORTAL)
    assert _fields(diffs) == ["datetime", "tax_id"]


def test_card_lists_differences():
    receipt = _receipt(total=9500)
    result = ReceiptResult(status=ResultStatus.OK, receipt_id=3, receipt=receipt,
                           fiscal=FiscalResult(status=FiscalStatus.QR_UNVERIFIED, url="https://ofd.soliq.uz/check"))
    checked = apply_portal_check(result, PORTAL)
    assert checked.fiscal.status is FiscalStatus.MISMATCH and checked.fiscal.fiscal_total == 8857
    assert any(f.type is FlagType.FISCAL for f in checked.flags)
    card = render_card(checked, "uz")
    assert "soliq.uz dagi rasmiy chek bilan farq" in card and "8 857" in card and "9 500" in card

    ok = apply_portal_check(result.model_copy(update={"receipt": _receipt()}), PORTAL)
    assert ok.fiscal.status is FiscalStatus.VERIFIED and not ok.flags
    assert "soliq.uz dagi rasmiy chek bilan mos" in render_card(ok, "uz")
