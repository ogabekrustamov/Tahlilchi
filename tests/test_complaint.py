import json
from types import SimpleNamespace

from core.complaint import build_facts, complaint_language, draft_complaint
from core.config import Settings
from core.models import FiscalResult, FiscalStatus, Flag, FlagType
from tests.test_extract import SAMPLE

SETTINGS = Settings(_env_file=None, anthropic_api_key="test")
MISMATCH = Flag(type=FlagType.FISCAL, detail={"receipt_total": 24000, "fiscal_total": 22500})


class FakeClient:
    def __init__(self, text="Shikoyat matni", stop="end_turn"):
        self.calls = []
        self._text, self._stop = text, stop
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            model="claude-sonnet-5-5", stop_reason=self._stop,
            usage=SimpleNamespace(input_tokens=400, output_tokens=150),
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=self._text)],
        )


def test_facts_include_store_and_problems_but_skip_low_confidence():
    flags = [MISMATCH, Flag(type=FlagType.LOW_CONFIDENCE, detail={"field": "vat"})]
    facts = build_facts(SAMPLE, flags, FiscalResult(status=FiscalStatus.MISMATCH, fiscal_total=22500))
    assert facts["tax_id"] == "123456789" and facts["total"] == 24000
    assert [p["type"] for p in facts["problems"]] == ["fiscal"]
    assert facts["fiscal_total"] == 22500


async def test_uzbek_and_russian_drafts():
    for lang, expected in (("uz", "Uzbek"), ("ru", "Russian"), ("en", "Uzbek")):
        client = FakeClient()
        out = await draft_complaint(SAMPLE, [MISMATCH], lang, client=client, settings=SETTINGS)
        assert out.text == "Shikoyat matni"
        assert expected in client.calls[0]["system"]
        facts = json.loads(client.calls[0]["messages"][0]["content"])
        assert facts["problems"][0]["detail"]["fiscal_total"] == 22500


async def test_no_flags_makes_no_call():
    client = FakeClient()
    out = await draft_complaint(SAMPLE, [], "uz", client=client, settings=SETTINGS)
    assert out.text is None and out.error == "no_flags" and client.calls == []


async def test_refusal():
    out = await draft_complaint(SAMPLE, [MISMATCH], "ru", client=FakeClient(stop="refusal"), settings=SETTINGS)
    assert out.text is None and out.error == "refusal"


def test_language_fallback():
    assert complaint_language("en") == "uz" and complaint_language("ru") == "ru"
