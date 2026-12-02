"""process_receipt: photo bytes -> ReceiptResult (no Telegram code here).

Flow: preprocess -> dedup by hash -> QR decode -> extract -> validate ->
(fiscal check, F6) -> normalize items -> price check -> store image + rows
-> price observations.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

import anthropic

from core.config import Settings, get_settings
from core.db import DatabaseError, Repository, get_repository, image_path_for, parse_purchased_at
from core.extract import ExtractionStatus, extract_receipt
from core.models import CheaperOption, FiscalResult, FiscalStatus, Flag, Receipt, ReceiptResult, ResultStatus
from core.normalize import normalize_items
from core.preprocess import InvalidImageError, prepare_image
from core.prices import WINDOW, cheaper_option, overcharge_flag, unit_price_for
from core.qr import FISCAL_MARKER, build_soliq_url, decode_qr
from core.validate import TASHKENT, validate

log = logging.getLogger(__name__)

MAX_CHEAPER_LINES = 3


async def check_prices(
    receipt: Receipt,
    store_id: int | None,
    repo: Repository,
    settings: Settings,
    *,
    client: anthropic.AsyncAnthropic | None = None,
    now: datetime | None = None,
) -> tuple[list[int | None], list[Flag], list[CheaperOption]]:
    """Normalize items, then flag overcharges and find cheaper stores (F7).

    Returns (product id per item, overcharge flags, up to 3 cheaper options).
    Any failure degrades to "no price data" instead of failing the receipt.
    """
    if not receipt.items:
        return [], [], []
    now = now or datetime.now(TASHKENT)
    specs = await normalize_items([i.name for i in receipt.items], client=client, settings=settings)

    product_ids: list[int | None] = []
    for spec in specs:
        product_ids.append(await repo.get_or_create_product(spec) if spec else None)

    known = sorted({pid for pid in product_ids if pid is not None})
    observations = await repo.price_observations(known, now - WINDOW)

    flags: list[Flag] = []
    options: list[CheaperOption] = []
    for idx, (item, pid) in enumerate(zip(receipt.items, product_ids)):
        price = unit_price_for(item.qty, item.unit_price, item.line_total)
        if pid is None or price is None:
            continue
        obs = observations.get(pid, [])
        flag = overcharge_flag(idx, item.name, price, obs,
                               threshold=settings.overcharge_threshold, min_obs=settings.overcharge_min_obs)
        if flag:
            flags.append(flag)
        option = cheaper_option(idx, price, store_id, obs)
        if option:
            options.append(option)
    options.sort(key=lambda o: o.saving, reverse=True)
    return product_ids, flags, options[:MAX_CHEAPER_LINES]


def fiscal_link(qr_raw: str | None, receipt: Receipt, purchased_at: datetime | None) -> FiscalResult:
    """Tax-portal link from the QR, or rebuilt from printed fiscal fields.

    F6 (fiscal.py, Person B) fetches this URL and sets verified / mismatch.
    """
    if qr_raw and FISCAL_MARKER in qr_raw:
        return FiscalResult(status=FiscalStatus.QR_UNVERIFIED, url=qr_raw)
    url = build_soliq_url(receipt.fiscal_module, receipt.fiscal_receipt_number, purchased_at, receipt.fiscal_sign)
    if url:
        return FiscalResult(status=FiscalStatus.QR_UNVERIFIED, url=url)
    if qr_raw:
        return FiscalResult(status=FiscalStatus.QR_UNVERIFIED)
    return FiscalResult(status=FiscalStatus.NO_QR)


async def process_receipt(
    image_bytes: bytes,
    telegram_id: int,
    *,
    repo: Repository | None = None,
    client: anthropic.AsyncAnthropic | None = None,
    normalize_client: anthropic.AsyncAnthropic | None = None,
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

    qr_raw = await asyncio.to_thread(decode_qr, image_bytes)  # original: more pixels for the QR

    outcome = await extract_receipt(prepared.jpeg_bytes, qr_raw, client=client, settings=settings)
    if outcome.status is ExtractionStatus.REFUSED:
        return ReceiptResult(status=ResultStatus.REFUSED, error=outcome.error, image_hash=prepared.sha256)
    if outcome.status is ExtractionStatus.ERROR or outcome.receipt is None:
        return ReceiptResult(status=ResultStatus.ERROR, error=outcome.error, image_hash=prepared.sha256)

    receipt = outcome.receipt
    if not receipt.is_receipt:
        return ReceiptResult(status=ResultStatus.NOT_RECEIPT, image_hash=prepared.sha256)

    flags: list[Flag] = validate(receipt)
    purchased_at = parse_purchased_at(receipt.datetime)
    fiscal = fiscal_link(qr_raw, receipt, purchased_at)

    result = ReceiptResult(
        status=ResultStatus.OK,
        receipt=receipt,
        flags=flags,
        fiscal=fiscal,
        qr_raw=qr_raw,
        image_hash=prepared.sha256,
        purchased_at=purchased_at,
    )

    product_ids: list[int | None] = []
    try:
        result.store_id = await repo.get_or_create_store(receipt)
        product_ids, price_flags, result.cheaper = await check_prices(
            receipt, result.store_id, repo, settings, client=normalize_client
        )
        result.flags += price_flags
    except DatabaseError:
        log.warning("price check skipped: database error")

    path = image_path_for(telegram_id, prepared.sha256)
    try:
        await repo.upload_image(path, prepared.jpeg_bytes)
    except DatabaseError:
        log.warning("image upload failed; saving receipt without image")
        path = None

    try:
        result.receipt_id, item_ids = await repo.save_receipt(user["id"], result, path, product_ids or None)
        await _record_observations(repo, result, product_ids, item_ids)
    except DatabaseError:
        # The user still gets the extracted card; buttons that need an id are hidden.
        log.warning("could not save receipt; replying without persistence")
    return result


async def _record_observations(
    repo: Repository, result: ReceiptResult, product_ids: list[int | None], item_ids: list[int]
) -> None:
    """Add this receipt's prices (source='user'). Single receipts are primary (F13)."""
    receipt = result.receipt
    if receipt is None or result.store_id is None or not product_ids:
        return
    observed_at = result.purchased_at or datetime.now(TASHKENT)
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=TASHKENT)
    rows = []
    for item, pid, iid in zip(receipt.items, product_ids, item_ids):
        price = unit_price_for(item.qty, item.unit_price, item.line_total)
        if pid is None or price is None:
            continue
        rows.append({"product_id": pid, "store_id": result.store_id, "unit_price": price,
                     "observed_at": observed_at, "source": "user", "receipt_item_id": iid})
    await repo.add_price_observations(rows)
