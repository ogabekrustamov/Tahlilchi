"""F6 user confirmation: soliq.uz is a JavaScript app, so the user compares the totals."""

from datetime import datetime, timedelta

from bot.card import render_card
from bot.keyboards import receipt_keyboard
from core.config import Settings
from core.fiscal import check_fiscal
from core.models import FiscalResult, FiscalStatus, Flag, FlagType, ReceiptResult, ResultStatus
from core.pipeline import apply_fiscal_answer, apply_portal_total, apply_total_edit
from core.fiscal import portal_expired
from core.validate import TASHKENT
from tests.test_extract import SAMPLE

URL = "https://ofd.soliq.uz/check?t=UZ210317220188&r=130269&c=20261202140211&s=397022433342"


def _result(status=FiscalStatus.QR_UNVERIFIED, purchased_at=None) -> ReceiptResult:
    return ReceiptResult(
        status=ResultStatus.OK, receipt_id=7, receipt=SAMPLE,
        fiscal=FiscalResult(status=status, url=URL),
        flags=[Flag(type=FlagType.OVERCHARGE, detail={"item_index": 0})],
        purchased_at=purchased_at or datetime.now(TASHKENT) - timedelta(hours=1),
    )


def _buttons(result: ReceiptResult) -> list[str]:
    kb = receipt_keyboard(result, "en")
    return [b.callback_data or b.url for row in kb.inline_keyboard for b in row]


def test_browser_check_is_the_default(monkeypatch):
    monkeypatch.delenv("FISCAL_CHECK", raising=False)
    assert Settings(_env_file=None).fiscal_check == "browser"


def test_portal_total_sets_verified_or_mismatch():
    ok = apply_portal_total(_result(), SAMPLE.total)
    assert ok.fiscal.status is FiscalStatus.VERIFIED and ok.fiscal.fiscal_total == SAMPLE.total
    bad = apply_portal_total(_result(), SAMPLE.total - 2000)
    assert bad.fiscal.status is FiscalStatus.MISMATCH
    flag = next(f for f in bad.flags if f.type is FlagType.FISCAL)
    assert flag.detail["fiscal_total"] == SAMPLE.total - 2000
    assert "rc:fiscal_ok:7" not in _buttons(bad)


async def test_no_fetch_builds_link_only():
    result, flags = await check_fiscal(URL, SAMPLE, fetch=False)
    assert result.status is FiscalStatus.QR_UNVERIFIED and result.url == URL and flags == []


def test_unverified_card_offers_compare_buttons():
    buttons = _buttons(_result())
    assert URL in buttons
    assert "rc:fiscal_ok:7" in buttons and "rc:fiscal_bad:7" in buttons
    assert "compare the total" in render_card(_result(), "en")


def test_user_says_match_marks_verified():
    updated = apply_fiscal_answer(_result(), matches=True)
    assert updated.fiscal.status is FiscalStatus.VERIFIED
    assert updated.fiscal.fiscal_total == SAMPLE.total
    assert [f.type for f in updated.flags] == [FlagType.OVERCHARGE]
    assert "rc:fiscal_ok:7" not in _buttons(updated)
    assert "Matches the official receipt" in render_card(updated, "en")


def test_user_says_mismatch_adds_fiscal_flag():
    updated = apply_fiscal_answer(_result(), matches=False)
    assert updated.fiscal.status is FiscalStatus.MISMATCH
    fiscal = [f for f in updated.flags if f.type is FlagType.FISCAL]
    assert fiscal and fiscal[0].detail["user_reported"] is True
    assert "You reported that the total on soliq.uz differs" in render_card(updated, "en")
    # still flagged after the user edits the total
    edited = apply_total_edit(updated, SAMPLE.total + 1000)
    assert any(f.type is FlagType.FISCAL for f in edited.flags)


def test_portal_keeps_receipts_48_hours():
    now = datetime(2026, 12, 3, 12, 0, tzinfo=TASHKENT)
    assert not portal_expired(None, now)
    assert not portal_expired(now - timedelta(hours=47), now)
    assert portal_expired(now - timedelta(hours=49), now)
    assert portal_expired(datetime(2026, 12, 1, 10, 0), now)          # naive = Tashkent time


def test_expired_receipt_has_no_soliq_link_or_buttons():
    old = _result(purchased_at=datetime.now(TASHKENT) - timedelta(days=3))
    buttons = _buttons(old)
    assert URL not in buttons and "rc:fiscal_ok:7" not in buttons
    assert "only for 48 hours" in render_card(old, "en")
