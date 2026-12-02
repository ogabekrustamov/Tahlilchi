from datetime import datetime, timedelta

from core.crosscheck import (
    CCItem, CCReceipt, CrossCheckStatus, latinize, match_items, pick_primary, run_crosscheck,
    should_suggest_link,
)

T0 = datetime(2026, 12, 1, 18, 20)
ITEMS = [
    {"name": "Sut 1 l", "qty": 1, "unit_price": 12000, "line_total": 12000},
    {"name": "Non", "qty": 2, "unit_price": 4000, "line_total": 8000},
    {"name": "Tuxum 10 dona", "qty": 1, "unit_price": 18000, "line_total": 18000},
]


def receipt(rid, items=ITEMS, total=38000, kind="cashier", tax_id="301234567", at=T0, **kw):
    return CCReceipt(id=rid, kind=kind, items=[CCItem(**i) for i in items], total=total,
                     tax_id=tax_id, purchased_at=at, **kw)


def checks(result):
    return sorted(f.detail["check"] for f in result.flags)


def test_single_receipt():
    assert run_crosscheck([receipt(1)]).status is CrossCheckStatus.SINGLE


def test_identical_receipts_match():
    result = run_crosscheck([receipt(1), receipt(2, kind="fiscal")])
    assert result.status is CrossCheckStatus.MATCH
    assert result.flags == [] and result.matched_items == 3


def test_missing_item():
    result = run_crosscheck([receipt(1), receipt(2, items=ITEMS[:2], total=20000)])
    assert result.status is CrossCheckStatus.MISMATCH
    assert checks(result) == ["missing_item", "total_diff"]
    missing = next(f for f in result.flags if f.detail["check"] == "missing_item")
    assert missing.detail["name"] == "Tuxum 10 dona" and missing.detail["missing_on"] == 2


def test_extra_item_on_other_receipt():
    extra = ITEMS + [{"name": "Shakar 1 kg", "qty": 1, "unit_price": 14000, "line_total": 14000}]
    result = run_crosscheck([receipt(1, items=extra, total=52000), receipt(2)])
    # receipt 1 has more items, so it is primary; receipt 2 lacks Shakar -> missing_item
    assert result.primary_id == 1
    assert "missing_item" in checks(result)
    result = run_crosscheck([receipt(1, items=ITEMS[:2], total=20000), receipt(2, items=ITEMS[:2] + [ITEMS[2]])])
    assert result.primary_id == 2


def test_different_price():
    changed = [dict(ITEMS[0], unit_price=12500, line_total=12500), *ITEMS[1:]]
    result = run_crosscheck([receipt(1), receipt(2, items=changed, total=38500)])
    assert result.status is CrossCheckStatus.MISMATCH
    assert checks(result) == ["price_diff", "total_diff"]
    price = next(f for f in result.flags if f.detail["check"] == "price_diff")
    assert (price.detail["price_a"], price.detail["price_b"]) == (12000, 12500)


def test_different_quantity():
    changed = [ITEMS[0], dict(ITEMS[1], qty=3, line_total=12000), ITEMS[2]]
    result = run_crosscheck([receipt(1), receipt(2, items=changed, total=42000)])
    assert "qty_diff" in checks(result)
    assert result.status is CrossCheckStatus.MISMATCH


def test_different_totals_only():
    result = run_crosscheck([receipt(1), receipt(2, total=39500)])
    assert checks(result) == ["total_diff"]
    assert result.flags[0].detail["diff"] == 1500


def test_card_slip_matching_total_is_partial():
    result = run_crosscheck([receipt(1), receipt(2, items=[], kind="card_slip", total=38000)])
    assert result.status is CrossCheckStatus.PARTIAL and result.flags == []


def test_card_slip_different_total_is_mismatch():
    result = run_crosscheck([receipt(1), receipt(2, items=[], kind="card_slip", total=40000)])
    assert result.status is CrossCheckStatus.MISMATCH
    assert checks(result) == ["total_diff"]


def test_mixed_script_names_match():
    assert latinize("Сут 1л") == "sut 1 l"
    cyr = [{"name": "Сут 1л", "qty": 1, "unit_price": 12000, "line_total": 12000},
           {"name": "НОН", "qty": 2, "unit_price": 4000, "line_total": 8000},
           {"name": "Тухум 10 дона", "qty": 1, "unit_price": 18000, "line_total": 18000}]
    result = run_crosscheck([receipt(1), receipt(2, items=cyr, kind="fiscal")])
    assert result.status is CrossCheckStatus.MATCH, checks(result)


def test_product_id_match_beats_name_and_line_total_last_resort():
    a = [CCItem(name="Milk", qty=1, unit_price=12000, line_total=12000, product_id=7),
         CCItem(name="XK-221", qty=1, unit_price=5000, line_total=5000)]
    b = [CCItem(name="Sut", qty=1, unit_price=12000, line_total=12000, product_id=7),
         CCItem(name="Mahsulot", qty=1, unit_price=5000, line_total=5000)]
    pairs = match_items(a, b)
    assert [(p.a, p.b, p.method) for p in pairs] == [(0, 0, "product_id"), (1, 1, "line_total")]


def test_store_and_time_warnings_do_not_make_mismatch():
    result = run_crosscheck([receipt(1), receipt(2, tax_id="999", at=T0 + timedelta(minutes=45))])
    assert checks(result) == ["store_diff", "time_diff"]
    assert result.status is CrossCheckStatus.MATCH


def test_primary_prefers_fiscal_on_ties():
    assert pick_primary([receipt(1), receipt(2, kind="fiscal")]) == 2


def test_auto_suggest_rule():
    base = receipt(1)
    assert should_suggest_link(receipt(2, at=T0 + timedelta(minutes=10), total=38200), base)
    assert not should_suggest_link(receipt(2, at=T0 + timedelta(minutes=20)), base)
    assert not should_suggest_link(receipt(2, tax_id="999"), base)
    assert not should_suggest_link(receipt(2, total=45000), base)
    assert should_suggest_link(receipt(2, total=45000, qr_raw="q"), receipt(1, qr_raw="q"))
