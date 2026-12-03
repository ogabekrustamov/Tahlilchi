import io

from PIL import Image

from core.config import Settings
from core.db import MemoryRepository
from core.models import ResultStatus
from core.pipeline import process_receipt
from datetime import datetime, timedelta

import pytest

from core import normalize
from core.models import FlagType
from core.normalize import NormalizedBatch
from core.validate import TASHKENT
from tests.test_extract import SAMPLE, FakeClient, _response
from tests.test_normalize import FakeClient as FakeNormalizeClient

SETTINGS = Settings(_env_file=None, anthropic_api_key="test")


@pytest.fixture(autouse=True)
def no_network_normalize(monkeypatch):
    """Every test gets a fake Haiku client that maps any item to 'sut 1 l'."""
    normalize.clear_cache()

    class AnyMilk(FakeNormalizeClient):
        async def _parse(self, **kwargs):
            n = kwargs["messages"][0]["content"].count("\n")
            self.batch = NormalizedBatch(items=[
                {"index": i, "canonical_name": "sut", "unit": "l", "unit_size": 1, "category": "food"}
                for i in range(n)
            ])
            return await super()._parse(**kwargs)

    fake = AnyMilk(None)
    monkeypatch.setattr(normalize, "make_client", lambda settings=None: fake)
    yield fake
    normalize.clear_cache()


def _photo(color="white") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (900, 1600), color).save(buf, format="JPEG")
    return buf.getvalue()


async def test_same_photo_twice_makes_one_api_call():
    repo, client, photo = MemoryRepository(), FakeClient(_response()), _photo()

    first = await process_receipt(photo, 42, repo=repo, client=client, settings=SETTINGS)
    second = await process_receipt(photo, 42, repo=repo, client=client, settings=SETTINGS)

    assert first.status is ResultStatus.OK and not first.cached
    assert second.status is ResultStatus.OK and second.cached
    assert second.receipt_id == first.receipt_id
    assert second.receipt.total == SAMPLE.total
    assert len(client.calls) == 1
    assert repo.images == {f"42/{first.image_hash}.jpg": repo.images[f"42/{first.image_hash}.jpg"]}


async def test_same_photo_from_another_user_is_processed_again():
    repo, client, photo = MemoryRepository(), FakeClient(_response()), _photo()
    await process_receipt(photo, 1, repo=repo, client=client, settings=SETTINGS)
    await process_receipt(photo, 2, repo=repo, client=client, settings=SETTINGS)
    assert len(client.calls) == 2


async def test_not_a_receipt_is_not_saved():
    not_receipt = SAMPLE.model_copy(update={"is_receipt": False, "items": []})
    repo = MemoryRepository()
    result = await process_receipt(_photo(), 7, repo=repo, client=FakeClient(_response(parsed=not_receipt)), settings=SETTINGS)
    assert result.status is ResultStatus.NOT_RECEIPT
    assert repo.receipts == {} and repo.images == {}


async def test_refusal_status():
    result = await process_receipt(_photo(), 7, repo=MemoryRepository(),
                                   client=FakeClient(_response("refusal", None)), settings=SETTINGS)
    assert result.status is ResultStatus.REFUSED


async def test_invalid_image():
    result = await process_receipt(b"nope", 7, repo=MemoryRepository(), client=FakeClient(_response()), settings=SETTINGS)
    assert result.status is ResultStatus.ERROR and result.error == "invalid_image"


async def test_inflated_milk_price_is_flagged_and_cheaper_store_shown():
    repo = MemoryRepository()
    now = datetime.now(TASHKENT)
    milk = await repo.get_or_create_product(normalize.ProductSpec(
        canonical_name="sut", unit="l", unit_size=1, category="food"))
    for sid, (name, price) in enumerate([("Makro", 9000), ("Havas", 9500), ("Baraka", 10000)], start=1000):
        repo.stores[sid] = {"id": sid, "name": name, "name_latin": name, "tax_id": str(sid)}
        repo.observations.append({"product_id": milk, "store_id": sid, "unit_price": price,
                                  "observed_at": now - timedelta(days=2), "source": "seed"})
    # SAMPLE: 2 x 12 000 so'm, median 9 500 -> +26%: under the 1.3 threshold
    receipt = SAMPLE.model_validate({**SAMPLE.model_dump(), "datetime": now.isoformat()})
    result = await process_receipt(_photo(), 5, repo=repo, client=FakeClient(_response(parsed=receipt)), settings=SETTINGS)
    assert not [f for f in result.flags if f.type is FlagType.OVERCHARGE]
    assert result.cheaper[0].store_name == "Makro" and result.cheaper[0].saving == 3000

    inflated = receipt.model_validate({**receipt.model_dump(), "items": [
        {"name": "Сут 1л", "qty": 1, "unit_price": 14000, "line_total": 14000}], "total": 14000, "vat": None})
    result = await process_receipt(_photo("grey"), 5, repo=repo, client=FakeClient(_response(parsed=inflated)), settings=SETTINGS)
    over = [f for f in result.flags if f.type is FlagType.OVERCHARGE]
    assert over and over[0].detail["median"] == 9750  # 3 seed + first receipt (12 000)

    # Both receipts became user observations for the store.
    assert len([o for o in repo.observations if o["source"] == "user"]) == 2


async def test_validation_flags_reach_the_result():
    bad = SAMPLE.model_validate({**SAMPLE.model_dump(), "total": 30000})
    result = await process_receipt(_photo(), 8, repo=MemoryRepository(), client=FakeClient(_response(parsed=bad)), settings=SETTINGS)
    assert any(f.type is FlagType.MATH for f in result.flags)


def test_fiscal_link_from_qr_or_printed_fields():
    from core.models import FiscalStatus
    from core.pipeline import fiscal_link

    when = datetime(2026, 12, 2, 14, 2, 11)
    qr = "https://ofd.soliq.uz/check?t=X&r=1&c=2&s=3"
    assert fiscal_link(qr, SAMPLE, when).url == qr
    built = fiscal_link("https://krzn.uz/promo", SAMPLE, when)  # promo QR only -> rebuild from printed fields
    assert built.status is FiscalStatus.QR_UNVERIFIED
    assert built.url == "https://ofd.soliq.uz/check?t=UZ210317220188&r=130269&c=20261202140211&s=397022433342"
    bare = SAMPLE.model_copy(update={"fiscal_module": None})
    assert fiscal_link(None, bare, when).status is FiscalStatus.NO_QR
