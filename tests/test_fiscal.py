"""Fiscal check (F6) with a mocked HTTP transport (no network)."""

import time

import httpx
import pytest

from core import fiscal
from core.fiscal import check_fiscal, parse_amount, parse_total, portal_url
from core.models import FiscalStatus, FlagType
from tests.test_extract import SAMPLE  # total 24000

QR = "https://ofd.soliq.uz/check?t=UZ170703100124&r=1234&c=20261201182000&s=123456789012"

PAGE = """
<html><body><table>
  <tr><td>Sut 1l</td><td>2</td><td>24 000,00</td></tr>
  <tr><td>QQS jami</td><td>2 571,43</td></tr>
  <tr><td>Jami to'lov:</td><td>{total}</td></tr>
</table></body></html>
"""
JS_PAGE = '<html><body><div id="root"></div><script>render({total: 24000})</script></body></html>'


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    fiscal.clear_cache()
    monkeypatch.setattr(fiscal, "_limiter", fiscal._RateLimiter(0))
    yield
    fiscal.clear_cache()


def client_for(handler):
    calls = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return handler(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(wrapped)), calls


def html(body: str, status: int = 200):
    return lambda request: httpx.Response(status, text=body)


# --- parsing -------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("125 000,00", 125000), ("125.000", 125000), ("125,000.00", 125000),
    ("125000", 125000), ("24 000,00", 24000), ("abc", None),
])
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


def test_parse_total_skips_vat_row():
    assert parse_total(PAGE.format(total="24 000,00")) == 24000


def test_parse_total_russian_plain_text():
    assert parse_total("<div>Итого к оплате: 31 500.00 сум</div>") == 31500


def test_parse_total_none_on_js_page():
    assert parse_total(JS_PAGE) is None


def test_portal_url_only_soliq_hosts():
    assert portal_url(QR) == QR
    assert portal_url("http://ofd.soliq.uz/check?t=1").startswith("https://ofd.soliq.uz/")
    assert portal_url("https://evil.example.com/check?t=1") is None
    assert portal_url("https://soliq.uz.evil.com/x") is None
    assert portal_url("t=A&r=1&c=20261201182000&s=9").startswith("https://ofd.soliq.uz/check?t=A")
    assert portal_url("LOYALTY-123") is None


# --- the four statuses -------------------------------------------------------------

async def test_no_qr_flags_missing_fiscal_receipt():
    result, flags = await check_fiscal(None, SAMPLE)
    assert result.status is FiscalStatus.NO_QR
    assert [f.type for f in flags] == [FlagType.FISCAL]
    assert flags[0].detail["reason"] == "no_qr"


async def test_no_qr_on_card_slip_is_not_flagged():
    slip = SAMPLE.model_copy(update={"receipt_kind": "card_slip", "items": []})
    _, flags = await check_fiscal(None, slip)
    assert flags == []


async def test_verified_when_totals_match():
    client, _ = client_for(html(PAGE.format(total="24 000,00")))
    result, flags = await check_fiscal(QR, SAMPLE, client=client)
    assert result.status is FiscalStatus.VERIFIED
    assert result.fiscal_total == 24000
    assert result.url == QR
    assert flags == []


async def test_mismatch_when_totals_differ():
    # Hand-edited fixture: the tax portal shows less than the printed receipt.
    client, _ = client_for(html(PAGE.format(total="22 500,00")))
    result, flags = await check_fiscal(QR, SAMPLE, client=client)
    assert result.status is FiscalStatus.MISMATCH
    assert flags[0].detail == {"reason": "mismatch", "receipt_total": 24000, "fiscal_total": 22500, "diff": 1500}


@pytest.mark.parametrize("handler", [
    html(JS_PAGE),
    html("Not found", 404),
    lambda request: (_ for _ in ()).throw(httpx.ConnectTimeout("timeout")),
])
async def test_unverified_when_page_unusable(handler):
    client, _ = client_for(handler)
    result, flags = await check_fiscal(QR, SAMPLE, client=client)
    assert result.status is FiscalStatus.QR_UNVERIFIED
    assert result.url == QR  # the bot shows an "Open on soliq.uz" button
    assert flags == []


async def test_foreign_qr_is_never_fetched():
    client, calls = client_for(html(PAGE.format(total="24 000")))
    result, _ = await check_fiscal("https://example.com/promo", SAMPLE, client=client)
    assert result.status is FiscalStatus.QR_UNVERIFIED and result.url is None
    assert calls == []


# --- cache and rate limit -------------------------------------------------------------

async def test_same_qr_fetched_once():
    client, calls = client_for(html(PAGE.format(total="24 000")))
    await check_fiscal(QR, SAMPLE, client=client)
    await check_fiscal(QR, SAMPLE, client=client)
    assert len(calls) == 1


async def test_rate_limit_spaces_requests(monkeypatch):
    monkeypatch.setattr(fiscal, "_limiter", fiscal._RateLimiter(0.2))
    client, calls = client_for(html(PAGE.format(total="24 000")))
    started = time.monotonic()
    await check_fiscal(QR + "1", SAMPLE, client=client)
    await check_fiscal(QR + "2", SAMPLE, client=client)
    assert len(calls) == 2
    assert time.monotonic() - started >= 0.2
