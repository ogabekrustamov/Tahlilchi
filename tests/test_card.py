from datetime import datetime

from bot.card import MAX_ITEM_LINES, money, render_card
from core.models import Flag, FlagType, ReceiptResult, ResultStatus
from tests.test_extract import SAMPLE


def _result(**receipt_updates) -> ReceiptResult:
    receipt = SAMPLE.model_validate({**SAMPLE.model_dump(), **receipt_updates})
    return ReceiptResult(
        status=ResultStatus.OK, receipt_id=1, receipt=receipt,
        purchased_at=datetime.fromisoformat(receipt.datetime) if receipt.datetime else None,
    )


def test_money_uses_space_thousands():
    assert money(125000, "uz") == "125 000 so'm"
    assert money(None, "en") == "unknown"


def test_card_has_store_date_total_and_fiscal_badge():
    card = render_card(_result(), "en")
    assert "Korzinka" in card
    assert "01.12.2026 18:20" in card
    assert "24 000 so'm" in card
    assert "No fiscal QR code found" in card
    assert "Сут 1л: 2 × 12 000 so'm = 24 000 so'm" in card


def test_long_receipt_is_truncated():
    items = [{"name": f"Item {i}", "qty": 1, "unit_price": 1000, "line_total": 1000} for i in range(20)]
    card = render_card(_result(items=items), "en")
    assert "Item 14" in card and "Item 15" not in card
    assert f"+{20 - MAX_ITEM_LINES} more" in card


def test_flagged_item_is_marked_and_names_are_escaped():
    result = _result(items=[{"name": "<b>Sut</b>", "qty": 1, "unit_price": 1, "line_total": 1}])
    result.flags = [Flag(type=FlagType.OVERCHARGE, detail={"item_index": 0})]
    card = render_card(result, "en")
    assert "⚠️ &lt;b&gt;Sut&lt;/b&gt;" in card
    assert "Warnings: 1" in card
