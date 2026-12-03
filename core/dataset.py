"""Opt-in training dataset: keep receipt photos with model output and corrected labels.

For users who said yes to /consent, each processed receipt becomes a
`training_samples` row: the photo path, what the model returned (never edited),
and the best known label. The label improves over time:

    model -> user_confirmed (Confirm button) -> user_edited (Edit total) -> team_verified (by hand)

A stronger source is never overwritten by a weaker one. Nothing here may break
the user's flow: every function logs and swallows database errors.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from core.db import DatabaseError, Repository
from core.extract import SYSTEM_PROMPT, ExtractionOutcome
from core.models import Receipt, ReceiptResult

log = logging.getLogger(__name__)

LABEL_SOURCES = ("model", "user_confirmed", "user_edited", "team_verified")
_RANK = {source: rank for rank, source in enumerate(LABEL_SOURCES)}


def prompt_version() -> str:
    """Short hash of the extraction prompt and output schema, to tell dataset versions apart."""
    payload = SYSTEM_PROMPT + json.dumps(Receipt.model_json_schema(), sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:12]


def changed_fields(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


async def record_sample(
    repo: Repository,
    user: dict[str, Any],
    result: ReceiptResult,
    outcome: ExtractionOutcome,
    image_path: str | None,
    width: int | None = None,
    height: int | None = None,
) -> bool:
    """Save a training sample if the user consented. Returns True if one was saved."""
    if not user.get("training_consent") or result.receipt_id is None or result.receipt is None or not image_path:
        return False
    model_output = result.receipt.model_dump(mode="json")
    row = {
        "receipt_id": result.receipt_id,
        "user_id": user["id"],
        "image_path": image_path,
        "image_width": width,
        "image_height": height,
        "qr_raw": result.qr_raw,
        "model": outcome.model,
        "prompt_version": prompt_version(),
        "input_tokens": outcome.input_tokens,
        "output_tokens": outcome.output_tokens,
        "latency_ms": round(outcome.latency_s * 1000),
        "model_output": model_output,
        "label": model_output,
        "label_source": "model",
        "edited_fields": [],
        "fiscal_total": result.fiscal.fiscal_total,
    }
    try:
        await repo.save_training_sample(row)
    except DatabaseError:
        log.warning("training sample not saved for receipt %s", result.receipt_id)
        return False
    return True


async def update_label(repo: Repository, receipt_id: int, receipt: Receipt, source: str) -> None:
    """Replace the label after a confirm or an edit (never downgrade the source)."""
    try:
        sample = await repo.get_training_sample(receipt_id)
        if sample is None or _RANK[source] < _RANK[sample["label_source"]]:
            return
        label = receipt.model_dump(mode="json")
        edited = sorted(set(sample.get("edited_fields") or []) | set(changed_fields(sample["model_output"], label)))
        await repo.update_training_label(receipt_id, label, source, edited)
    except DatabaseError:
        log.warning("training label not updated for receipt %s", receipt_id)


async def mark_confirmed(repo: Repository, receipt_id: int, receipt: Receipt) -> None:
    await update_label(repo, receipt_id, receipt, "user_confirmed")


async def mark_edited(repo: Repository, receipt_id: int, receipt: Receipt) -> None:
    await update_label(repo, receipt_id, receipt, "user_edited")
