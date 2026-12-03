from datetime import datetime

from core.models import FlagType, Receipt
from core.validate import (
    TASHKENT, check_date, check_lines, check_low_confidence, check_sum, check_vat, expected_vat, validate,
)

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=TASHKENT)


def make(items=None, total=36000, vat=None, dt="2026-12-01T18:20:00+05:00", low=None) -> Receipt:
    if items is None:
        items = [
            {"name": "Sut 1l", "qty": 2, "unit_price": 12000, "line_total": 24000},
            {"name": "Non", "qty": 3, "unit_price": 4000, "line_total": 12000},
        ]
    return Receipt(
        is_receipt=True, receipt_kind="cashier", store_name="Korzinka", store_name_latin="Korzinka",
        tax_id="1", datetime=dt, items=items, vat=vat, total=total, payment_method="card",
        language="uz-latn", low_confidence_fields=low or [],
        fiscal_module=None, fiscal_receipt_number=None, fiscal_sign=None,
    )


# --- sum of lines vs total ---
def test_sum_ok():
    assert check_sum(make()) == []


def test_sum_small_rounding_ok():
    assert check_sum(make(total=36100)) == []  # 100 so'm off, under 1% and under 500


def test_sum_mismatch_flagged():
    flags = check_sum(make(total=40000))
    assert flags[0].type is FlagType.MATH
    assert flags[0].detail["items_sum"] == 36000 and flags[0].detail["diff"] == -4000


def test_sum_over_500_flagged_even_when_under_1pct():
    big = [{"name": "TV", "qty": 1, "unit_price": 5_000_000, "line_total": 5_000_000}]
    assert check_sum(make(items=big, total=5_001_000))  # 0.02% but 1000 so'm


def test_sum_skipped_without_items_or_total():
    assert check_sum(make(items=[])) == []
    assert check_sum(make(total=None)) == []


# --- qty x unit_price vs line_total ---
def test_line_ok_including_weighed_goods():
    items = [{"name": "Kartoshka", "qty": 1.25, "unit_price": 6000, "line_total": 7500}]
    assert check_lines(make(items=items, total=7500)) == []


def test_line_mismatch_flagged_with_index():
    items = [
        {"name": "Sut", "qty": 1, "unit_price": 12000, "line_total": 12000},
        {"name": "Non", "qty": 2, "unit_price": 4000, "line_total": 9000},
    ]
    flags = check_lines(make(items=items, total=21000))
    assert len(flags) == 1
    assert flags[0].detail["item_index"] == 1 and flags[0].detail["expected"] == 8000


# --- VAT 12/112 ---
def test_vat_ok():
    assert expected_vat(112000) == 12000
    assert check_vat(make(total=112000, vat=12000, items=[])) == []


def test_vat_wrong_flagged():
    flags = check_vat(make(total=112000, vat=15000, items=[]))
    assert flags[0].type is FlagType.VAT and flags[0].detail["expected"] == 12000


def test_vat_absent_not_checked():
    assert check_vat(make(vat=None)) == []


def test_vat_6_percent_service_not_flagged():
    # Real receipt: 850 000 so'm service, "QQS (6%)" 48 113,21.
    assert check_vat(make(total=850_000, vat=48_113, items=[])) == []


def test_vat_exempt_zero_not_flagged():
    # Real receipt: "QQSsiz 0.00%", VAT 0 on a 1 500 000 so'm service.
    assert check_vat(make(total=1_500_000, vat=0, items=[])) == []


# --- date sanity ---
def test_date_ok():
    assert check_date(make(), NOW) == []


def test_future_date_flagged():
    flags = check_date(make(dt="2026-12-05T10:00:00+05:00"), NOW)
    assert flags[0].type is FlagType.LOW_CONFIDENCE and flags[0].detail["reason"] == "future"


def test_old_date_flagged():
    flags = check_date(make(dt="2025-06-01T10:00:00"), NOW)
    assert flags[0].detail["reason"] == "older_than_1_year"


def test_unparseable_date_flagged():
    assert check_date(make(dt="yesterday"), NOW)[0].detail["reason"] == "unparseable"


# --- low confidence fields ---
def test_low_confidence_fields_become_flags():
    flags = check_low_confidence(make(low=["total", "items[2].unit_price"]))
    assert [f.detail["field"] for f in flags] == ["total", "items[2].unit_price"]
    assert check_low_confidence(make()) == []


def test_validate_clean_receipt_has_no_flags_and_does_not_mutate():
    r = make(total=36000, vat=3857)
    before = r.model_dump()
    assert validate(r, NOW) == []
    assert r.model_dump() == before
