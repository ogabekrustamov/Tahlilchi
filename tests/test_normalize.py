from types import SimpleNamespace

import pytest

from core import normalize
from core.config import Settings
from core.normalize import NormalizedBatch, normalize_items

SETTINGS = Settings(_env_file=None, anthropic_api_key="test")


class FakeClient:
    def __init__(self, batch, stop="end_turn"):
        self.batch, self.stop, self.calls = batch, stop, []
        self.messages = SimpleNamespace(parse=self._parse)

    async def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            model="claude-haiku-5-5", stop_reason=self.stop, parsed_output=self.batch,
            usage=SimpleNamespace(input_tokens=200, output_tokens=80),
        )


@pytest.fixture(autouse=True)
def fresh_cache():
    normalize.clear_cache()
    yield
    normalize.clear_cache()


def _batch(*entries):
    return NormalizedBatch(items=[
        {"index": i, "canonical_name": n, "unit": u, "unit_size": s, "category": "food"}
        for i, (n, u, s) in enumerate(entries)
    ])


async def test_batches_and_maps_by_index():
    client = FakeClient(_batch(("Sut", "l", 1), ("non", "pcs", 1)))
    specs = await normalize_items(["Сут 1л", "Non"], client=client, settings=SETTINGS)
    assert [s.canonical_name for s in specs] == ["sut", "non"]
    assert len(client.calls) == 1
    assert client.calls[0]["model"] == "claude-haiku-5-5"
    assert "0. Сут 1л" in client.calls[0]["messages"][0]["content"]


async def test_cache_skips_known_names():
    await normalize_items(["Сут 1л"], client=FakeClient(_batch(("sut", "l", 1))), settings=SETTINGS)
    client = FakeClient(_batch(("tuxum", "pcs", 10)))
    specs = await normalize_items(["сут  1Л", "Tuxum 10"], client=client, settings=SETTINGS)
    assert specs[0].canonical_name == "sut" and specs[1].canonical_name == "tuxum"
    assert "Сут" not in client.calls[0]["messages"][0]["content"]


async def test_all_cached_makes_no_call():
    await normalize_items(["Non"], client=FakeClient(_batch(("non", "pcs", 1))), settings=SETTINGS)
    client = FakeClient(None)
    assert (await normalize_items(["Non"], client=client, settings=SETTINGS))[0].canonical_name == "non"
    assert client.calls == []


async def test_failure_returns_none():
    specs = await normalize_items(["X"], client=FakeClient(None, stop="refusal"), settings=SETTINGS)
    assert specs == [None]
