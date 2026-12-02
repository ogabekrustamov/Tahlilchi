"""process_receipt: photo bytes -> ReceiptResult (no Telegram code here).

M1 flow: preprocess -> dedup by hash -> extract -> store image + rows.
Later milestones plug in here: QR decode (F3), validation (F5),
fiscal check (F6), normalization and prices (F7).
"""

from __future__ import annotations

import logging

import anthropic

from core.config import Settings, get_settings
from core.db import DatabaseError, Repository, get_repository, image_path_for, parse_purchased_at
from core.extract import ExtractionStatus, extract_receipt
from core.models import FiscalResult, FiscalStatus, Flag, ReceiptResult, ResultStatus
from core.preprocess import InvalidImageError, prepare_image

log = logging.getLogger(__name__)


async def process_receipt(
    image_bytes: bytes,
    telegram_id: int,
    *,
    repo: Repository | None = None,
    client: anthropic.AsyncAnthropic | None = None,
    settings: Settings | None = None,
) -> ReceiptResult:
    settings = settings or get_settings()
    repo = repo or get_repository(settings)

    try:
        prepared = prepare_image(image_bytes)
    except InvalidImageError:
        return ReceiptResult(status=ResultStatus.ERROR, error="invalid_image")

    try:
        user, _ = await repo.get_or_create_user(telegram_id)
        cached = await repo.find_receipt_by_hash(user["id"], prepared.sha256)
    except DatabaseError:
        return ReceiptResult(status=ResultStatus.ERROR, error="database", image_hash=prepared.sha256)
    if cached is not None:
        log.info("dedup hit for user=%s hash=%s; no API call", user["id"], prepared.sha256[:12])
        return cached

    qr_raw: str | None = None  # F3 (M2): decode the fiscal QR here.

    outcome = await extract_receipt(prepared.jpeg_bytes, qr_raw, client=client, settings=settings)
    if outcome.status is ExtractionStatus.REFUSED:
        return ReceiptResult(status=ResultStatus.REFUSED, error=outcome.error, image_hash=prepared.sha256)
    if outcome.status is ExtractionStatus.ERROR or outcome.receipt is None:
        return ReceiptResult(status=ResultStatus.ERROR, error=outcome.error, image_hash=prepared.sha256)

    receipt = outcome.receipt
    if not receipt.is_receipt:
        return ReceiptResult(status=ResultStatus.NOT_RECEIPT, image_hash=prepared.sha256)

    flags: list[Flag] = []  # F5 validation and F7 overcharge flags are added in M2/M3.
    fiscal = FiscalResult(status=FiscalStatus.NO_QR if qr_raw is None else FiscalStatus.QR_UNVERIFIED)

    result = ReceiptResult(
        status=ResultStatus.OK,
        receipt=receipt,
        flags=flags,
        fiscal=fiscal,
        image_hash=prepared.sha256,
        purchased_at=parse_purchased_at(receipt.datetime),
    )

    path = image_path_for(telegram_id, prepared.sha256)
    try:
        await repo.upload_image(path, prepared.jpeg_bytes)
    except DatabaseError:
        log.warning("image upload failed; saving receipt without image")
        path = None

    try:
        result.receipt_id = await repo.save_receipt(user["id"], result, path)
    except DatabaseError:
        # The user still gets the extracted card; buttons that need an id are hidden.
        log.warning("could not save receipt; replying without persistence")
    return result
