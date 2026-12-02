"""Extraction tests with a fake Anthropic client (no network, no API key)."""

from types import SimpleNamespace

import anthropic
import httpx2

from core.config import Settings
from core.extract import ExtractionStatus, build_user_content, extract_receipt
from core.models import Receipt

SAMPLE = Receipt(
    is_receipt=True,
    receipt_kind="cashier",
    store_name="KORZINKA",
    store_name_latin="Korzinka",
    tax_id="123456789",
    datetime="2026-12-01T18:20:00+05:00",
    items=[{"name": "Сут 1л", "qty": 2, "unit_price": 12000, "line_total": 24000}],
    vat=2571,
    total=24000,
    payment_method="card",
    language="mixed",
    low_confidence_fields=[],
    fiscal_module="UZ210317220188",
    fiscal_receipt_number="130269",
    fiscal_sign="397022433342",
)


def _response(stop_reason="end_turn", parsed=SAMPLE):
    text = SimpleNamespace(type="text", text=parsed.model_dump_json() if parsed else "")
    return SimpleNamespace(
        model="claude-sonnet-5-5",
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(category="other") if stop_reason == "refusal" else None,
        usage=SimpleNamespace(input_tokens=1500, output_tokens=300),
        content=[SimpleNamespace(type="thinking", thinking=""), text],
        parsed_output=parsed,
    )


class FakeClient:
    def __init__(self, result):
        self.result = result
        self.calls: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    async def _parse(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


SETTINGS = Settings(_env_file=None, anthropic_api_key="test")


async def test_ok_returns_receipt_and_logs_usage():
    client = FakeClient(_response())
    outcome = await extract_receipt(b"jpeg", "https://ofd.soliq.uz/x", client=client, settings=SETTINGS)
    assert outcome.status is ExtractionStatus.OK
    assert outcome.receipt.total == 24000
    assert outcome.input_tokens == 1500
    assert outcome.raw_json and '"total":24000' in outcome.raw_json

    call = client.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["output_format"] is Receipt
    assert call["output_config"] == {"effort": "low"}
    assert call["fallbacks"] == "default"
    assert "ofd.soliq.uz" in call["messages"][0]["content"][1]["text"]


async def test_fallback_can_be_disabled():
    client = FakeClient(_response())
    settings = Settings(_env_file=None, enable_refusal_fallback=False)
    await extract_receipt(b"jpeg", client=client, settings=settings)
    assert "fallbacks" not in client.calls[0]
    assert "betas" not in client.calls[0]


async def test_refusal():
    outcome = await extract_receipt(b"x", client=FakeClient(_response("refusal", None)), settings=SETTINGS)
    assert outcome.status is ExtractionStatus.REFUSED


async def test_max_tokens_is_error():
    outcome = await extract_receipt(b"x", client=FakeClient(_response("max_tokens")), settings=SETTINGS)
    assert outcome.status is ExtractionStatus.ERROR
    assert outcome.error == "max_tokens"


async def test_connection_error():
    exc = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
    outcome = await extract_receipt(b"x", client=FakeClient(exc), settings=SETTINGS)
    assert outcome.status is ExtractionStatus.ERROR
    assert outcome.error == "connection"


def test_qr_none_text():
    content = build_user_content(b"abc", None)
    assert content[0]["source"]["media_type"] == "image/jpeg"
    assert "QR data: none" in content[1]["text"]
