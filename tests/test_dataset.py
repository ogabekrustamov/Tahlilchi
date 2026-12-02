"""Opt-in training dataset: consent, label upgrades, deletion and export."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import core.db
from bot.handlers import start
from bot.keyboards import ConsentCb
from core.dataset import mark_confirmed, mark_edited, prompt_version
from core.db import MemoryRepository
from core.pipeline import apply_total_edit, process_receipt
from scripts.export_dataset import export
from tests.test_extract import SAMPLE, FakeClient, _response
from tests.test_pipeline import SETTINGS, _photo, no_network_normalize  # noqa: F401 (autouse fixture)

TG_ID = 55


async def run(repo, consent: bool):
    await repo.set_training_consent(TG_ID, consent)
    return await process_receipt(_photo(), TG_ID, repo=repo, client=FakeClient(_response()), settings=SETTINGS)


async def test_no_sample_without_consent():
    repo = MemoryRepository()
    result = await run(repo, consent=False)
    assert result.receipt_id is not None
    assert repo.training == {}


async def test_sample_saved_with_consent():
    repo = MemoryRepository()
    result = await run(repo, consent=True)
    sample = repo.training[result.receipt_id]
    assert sample["image_path"] == f"{TG_ID}/{result.image_hash}.jpg"
    assert sample["model_output"] == sample["label"] == SAMPLE.model_dump(mode="json")
    assert sample["label_source"] == "model"
    assert sample["model"] == "claude-sonnet-5-5"
    assert sample["input_tokens"] == 1500 and sample["output_tokens"] == 300
    assert sample["prompt_version"] == prompt_version() and len(prompt_version()) == 12
    assert sample["image_width"] and sample["image_height"]


async def test_labels_upgrade_but_never_downgrade():
    repo = MemoryRepository()
    result = await run(repo, consent=True)
    rid = result.receipt_id

    await mark_confirmed(repo, rid, result.receipt)
    assert repo.training[rid]["label_source"] == "user_confirmed"

    edited = apply_total_edit(result, 25000)
    await mark_edited(repo, rid, edited.receipt)
    assert repo.training[rid]["label_source"] == "user_edited"
    assert repo.training[rid]["label"]["total"] == 25000
    assert repo.training[rid]["model_output"]["total"] == SAMPLE.total  # never edited
    assert "total" in repo.training[rid]["edited_fields"]

    await mark_confirmed(repo, rid, result.receipt)  # weaker source: ignored
    assert repo.training[rid]["label"]["total"] == 25000


async def test_revoking_consent_and_deleting_remove_samples():
    repo = MemoryRepository()
    first = await run(repo, consent=True)
    await repo.set_training_consent(TG_ID, False)
    assert repo.training == {}

    await repo.set_training_consent(TG_ID, True)
    second = await process_receipt(_photo("gray"), TG_ID, repo=repo, client=FakeClient(_response()), settings=SETTINGS)
    assert second.receipt_id in repo.training
    user = await repo.get_user(TG_ID)
    await repo.delete_receipt(user["id"], second.receipt_id)
    assert repo.training == {}
    assert first.receipt_id not in repo.training

    await run(repo, consent=True)
    await repo.delete_user(TG_ID)
    assert repo.training == {}


async def test_export_writes_images_and_labels_without_user_ids(tmp_path):
    repo = MemoryRepository()
    result = await run(repo, consent=True)
    await mark_confirmed(repo, result.receipt_id, result.receipt)

    counts = await export(repo, tmp_path)
    assert counts == {"exported": 1, "missing_image": 0}
    lines = (tmp_path / "labels.jsonl").read_text(encoding="utf-8").splitlines()
    row = json.loads(lines[0])
    assert (tmp_path / row["image"]).read_bytes().startswith(b"\xff\xd8")  # JPEG
    assert row["label_source"] == "user_confirmed"
    assert str(TG_ID) not in lines[0] and "user_id" not in row

    assert (await export(repo, tmp_path / "reviewed", ["team_verified"]))["exported"] == 0


async def test_consent_button(monkeypatch):
    repo = MemoryRepository()
    monkeypatch.setattr(core.db, "_repo", repo)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(from_user=SimpleNamespace(id=TG_ID), message=message, answer=AsyncMock())

    await start.on_consent(callback, ConsentCb(answer="yes"))
    assert (await repo.get_user(TG_ID))["training_consent"] is True
    await start.on_consent(callback, ConsentCb(answer="no"))
    assert (await repo.get_user(TG_ID))["training_consent"] is False
