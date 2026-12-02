import io

from PIL import Image

from core.config import Settings
from core.db import MemoryRepository
from core.models import ResultStatus
from core.pipeline import process_receipt
from tests.test_extract import SAMPLE, FakeClient, _response

SETTINGS = Settings(_env_file=None, anthropic_api_key="test")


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
