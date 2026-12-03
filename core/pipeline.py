"""process_receipt: photo bytes -> ReceiptResult (no Telegram code here).

Flow: preprocess -> dedup by hash -> QR decode -> extract -> validate ->
fiscal check (F6) -> normalize items -> price check -> store image + rows
-> price observations.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

import anthropic

from core.config import Settings, get_settings
from core.dataset import record_sample
from core.db import DatabaseError, Repository, get_repository, image_path_for, parse_purchased_at
from core.extract import ExtractionStatus, extract_receipt
from core.fiscal import check_fiscal, fiscal_flags, status_for, user_fiscal_answer
from core.fiscal_compare import PortalReceipt, compare
from core.models import (
    CheaperOption, FiscalResult, FiscalStatus, Flag, FlagType, Receipt, ReceiptResult, ResultStatus,
)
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

    F6 (fiscal.py, Samoyiddin Jo'rayev) fetches this URL and sets verified / mismatch.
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
    # Fiscal check (F6): use the QR if it is a tax-portal link, otherwise a link
    # rebuilt from the printed fiscal fields (FM, receipt no., time, fiscal sign).
    fiscal_qr = fiscal_link(qr_raw, receipt, purchased_at).url or qr_raw
    fiscal, fiscal_flag_list = await check_fiscal(fiscal_qr, receipt, fetch=settings.fiscal_check == "html")
    flags += fiscal_flag_list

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

    # Opt-in training dataset (no-op without consent; never fails the receipt).
    await record_sample(repo, user, result, outcome, path, prepared.width, prepared.height)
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


def apply_total_edit(result: ReceiptResult, new_total: int) -> ReceiptResult:
    """Edit total (F8): set the user's total, re-run validation and the fiscal comparison.

    Overcharge flags don't depend on the total and are kept as they were.
    """
    assert result.receipt is not None
    fields = [f for f in result.receipt.low_confidence_fields if f != "total"]
    receipt = result.receipt.model_copy(update={"total": new_total, "low_confidence_fields": fields})

    fiscal = result.fiscal
    if fiscal.fiscal_total is not None:
        fiscal = fiscal.model_copy(update={"status": status_for(new_total, fiscal.fiscal_total)})

    kept = [f for f in result.flags if f.type is FlagType.OVERCHARGE]
    flags = validate(receipt) + fiscal_flags(receipt, fiscal) + kept
    return result.model_copy(update={"receipt": receipt, "fiscal": fiscal, "flags": flags, "cached": False})


def apply_fiscal_answer(result: ReceiptResult, matches: bool) -> ReceiptResult:
    """User compared the receipt with soliq.uz (F6): verified, or a fiscal mismatch flag."""
    assert result.receipt is not None
    fiscal, new_flags = user_fiscal_answer(result.receipt, result.fiscal, matches)
    flags = [f for f in result.flags if f.type is not FlagType.FISCAL] + new_flags
    return result.model_copy(update={"fiscal": fiscal, "flags": flags, "cached": False})


def apply_portal_total(result: ReceiptResult, portal_total: int) -> ReceiptResult:
    """Total read from the soliq.uz page (browser check): verified or mismatch with both totals."""
    assert result.receipt is not None
    fiscal = result.fiscal.model_copy(update={
        "status": status_for(result.receipt.total, portal_total), "fiscal_total": portal_total})
    flags = [f for f in result.flags if f.type is not FlagType.FISCAL] + fiscal_flags(result.receipt, fiscal)
    return result.model_copy(update={"fiscal": fiscal, "flags": flags, "cached": False})


def apply_portal_check(result: ReceiptResult, portal: PortalReceipt) -> ReceiptResult:
    """Full comparison with the soliq.uz receipt: verified, or mismatch listing every difference."""
    assert result.receipt is not None
    receipt = result.receipt
    differences = compare(receipt, portal)
    fiscal = result.fiscal.model_copy(update={
        "status": FiscalStatus.MISMATCH if differences else FiscalStatus.VERIFIED,
        "fiscal_total": portal.total,
    })
    flags = [f for f in result.flags if f.type is not FlagType.FISCAL]
    if differences:
        flags.append(Flag(type=FlagType.FISCAL, detail={
            "reason": "mismatch",
            "receipt_total": receipt.total,
            "fiscal_total": portal.total,
            "diff": (receipt.total or 0) - (portal.total or 0),
            "differences": differences,
        }))
    return result.model_copy(update={"fiscal": fiscal, "flags": flags, "cached": False})
