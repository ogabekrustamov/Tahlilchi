"""Photo handler flow with mocked Telegram objects (no network)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.handlers import photo
from core.models import ReceiptResult, ResultStatus
from tests.test_extract import SAMPLE


@pytest.fixture
def message():
    status_msg = SimpleNamespace(edit_text=AsyncMock())
    msg = SimpleNamespace(
        from_user=SimpleNamespace(id=99),
        chat=SimpleNamespace(id=99),
        media_group_id=None,
        answer=AsyncMock(return_value=status_msg),
        photo=[SimpleNamespace(file_id="small"), SimpleNamespace(file_id="large")],
    )
    return msg, status_msg


@pytest.fixture(autouse=True)
def english(monkeypatch):
    monkeypatch.setattr(photo, "user_language", AsyncMock(return_value="en"))
    monkeypatch.setattr(photo, "_download", AsyncMock(return_value=b"img"))


async def test_photo_replies_processing_then_card(message, monkeypatch):
    msg, status_msg = message
    result = ReceiptResult(status=ResultStatus.OK, receipt_id=5, receipt=SAMPLE)
    process = AsyncMock(return_value=result)
    monkeypatch.setattr(photo, "process_receipt", process)

    await photo.on_photo(msg, bot=SimpleNamespace())

    msg.answer.assert_awaited_once_with("⏳ Reading your receipt...")
    photo._download.assert_awaited_once()
    assert photo._download.await_args.args[1] == "large"
    text = status_msg.edit_text.await_args.args[0]
    assert "Korzinka" in text
    assert status_msg.edit_text.await_args.kwargs["reply_markup"] is not None


async def test_not_receipt_message(message, monkeypatch):
    msg, status_msg = message
    monkeypatch.setattr(photo, "process_receipt", AsyncMock(return_value=ReceiptResult(status=ResultStatus.NOT_RECEIPT)))
    await photo.on_photo(msg, bot=SimpleNamespace())
    assert "does not look like a receipt" in status_msg.edit_text.await_args.args[0]


async def test_crash_becomes_friendly_error(message, monkeypatch):
    msg, status_msg = message
    monkeypatch.setattr(photo, "process_receipt", AsyncMock(side_effect=RuntimeError("boom")))
    await photo.on_photo(msg, bot=SimpleNamespace())
    assert "Something went wrong" in status_msg.edit_text.await_args.args[0]
