"""Grouping receipts into purchases (F13), no Telegram code.

The bot decides *when* receipts belong together (album, "Add another receipt"
button, or a confirmed auto-suggest). This module stores the link, re-runs
the cross-check (core/crosscheck.py), picks the primary receipt and rebuilds
price observations so one purchase is counted once in price stats.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime

from core.crosscheck import CCItem, CCReceipt, CrossCheckResult, run_crosscheck, should_suggest_link
from core.db import ReceiptRow, Repository
from core.prices import unit_price_for
from core.validate import TASHKENT

log = logging.getLogger(__name__)

LINK_METHODS = ("album", "manual", "auto")


@dataclass
class PurchaseCheck:
    purchase_id: int
    result: CrossCheckResult
    receipts: list[ReceiptRow]


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=TASHKENT)
    return value


def _item_low_confidence(fields: list[str], index: int) -> bool:
    pattern = re.compile(rf"items?\W*{index}\b")
    return any(pattern.search(f) for f in fields)


def to_cc(row: ReceiptRow) -> CCReceipt:
    fields = row["low_confidence_fields"]
    return CCReceipt(
        id=row["id"],
        kind=row["receipt_kind"],
        items=[
            CCItem(name=i["name_raw"], qty=i["qty"] if i["qty"] is not None else 1,
                   unit_price=i["unit_price"], line_total=i["line_total"], product_id=i["product_id"],
                   low_confidence=_item_low_confidence(fields, n))
            for n, i in enumerate(row["items"])
        ],
        total=row["total"],
        tax_id=row["tax_id"],
        store_name=row["store_name"],
        purchased_at=_aware(row["purchased_at"]),
        qr_raw=row["qr_raw"],
        low_confidence=any(f in ("total", "items") for f in fields),
    )


async def set_observations(repo: Repository, row: ReceiptRow, enabled: bool) -> None:
    """Make this receipt's price observations exist (primary) or not (secondary)."""
    item_ids = [i["id"] for i in row["items"]]
    rows = []
    if enabled and row["store_id"] is not None:
        observed_at = _aware(row["purchased_at"] or row["created_at"]) or datetime.now(TASHKENT)
        for item in row["items"]:
            price = unit_price_for(item["qty"] or 0, item["unit_price"], item["line_total"])
            if item["product_id"] is None or price is None:
                continue
            rows.append({"product_id": item["product_id"], "store_id": row["store_id"], "unit_price": price,
                         "observed_at": observed_at, "source": "user", "receipt_item_id": item["id"]})
    await repo.replace_observations(item_ids, rows)


async def recheck_purchase(repo: Repository, purchase_id: int) -> PurchaseCheck | None:
    """Re-run the cross-check after receipts were added or removed.

    Returns None when fewer than two receipts are left (the purchase is dissolved).
    """
    rows = await repo.purchase_receipts(purchase_id)
    if len(rows) < 2:
        for row in rows:
            await repo.set_receipt_purchase(row["user_id"], row["id"], None)
            await set_observations(repo, row, True)
        await repo.delete_purchase(purchase_id)
        return None

    result = run_crosscheck([to_cc(r) for r in rows])
    primary = next(r for r in rows if r["id"] == result.primary_id)
    await repo.save_purchase_check(
        purchase_id,
        status=result.status.value,
        primary_id=result.primary_id,
        store_id=primary["store_id"],
        purchased_at=primary["purchased_at"],
        flags=result.flags,
    )
    for row in rows:
        await set_observations(repo, row, row["id"] == result.primary_id)
        row["is_primary"] = row["id"] == result.primary_id
    return PurchaseCheck(purchase_id=purchase_id, result=result, receipts=rows)


async def link_receipts(
    repo: Repository, user_id: int, receipt_ids: list[int], link_method: str,
) -> PurchaseCheck | None:
    """Put the receipts into one purchase (reusing one they are already in) and cross-check it."""
    if link_method not in LINK_METHODS:
        raise ValueError(f"unknown link method {link_method!r}")
    ids = list(dict.fromkeys(receipt_ids))
    existing: list[int] = []
    for rid in ids:
        result = await repo.get_receipt(user_id, rid)
        if result is None:
            raise LookupError(f"receipt {rid} not found for this user")
        if result.purchase_id is not None:
            existing.append(result.purchase_id)

    purchase_id = existing[0] if existing else await repo.create_purchase(user_id, link_method)
    # Merge any other purchases these receipts were in.
    for other in dict.fromkeys(existing[1:]):
        if other != purchase_id:
            for row in await repo.purchase_receipts(other):
                await repo.set_receipt_purchase(user_id, row["id"], purchase_id)
            await repo.delete_purchase(other)
    for rid in ids:
        await repo.set_receipt_purchase(user_id, rid, purchase_id)
    return await recheck_purchase(repo, purchase_id)


async def unlink_receipt(repo: Repository, user_id: int, receipt_id: int) -> tuple[bool, PurchaseCheck | None]:
    """Take a receipt out of its purchase. Returns (done, cross-check of what is left)."""
    result = await repo.get_receipt(user_id, receipt_id)
    if result is None or result.purchase_id is None:
        return False, None
    await repo.set_receipt_purchase(user_id, receipt_id, None)
    rows = await repo.user_receipts(user_id)
    row = next((r for r in rows if r["id"] == receipt_id), None)
    if row is not None:
        await set_observations(repo, row, True)
    return True, await recheck_purchase(repo, result.purchase_id)


async def suggest_link(repo: Repository, user_id: int, receipt_id: int) -> ReceiptRow | None:
    """An earlier receipt that looks like the same purchase (auto-suggest rule), or None.

    Only a suggestion: the bot asks the user and links on Yes.
    """
    rows = await repo.user_receipts(user_id)
    new = next((r for r in rows if r["id"] == receipt_id), None)
    if new is None:
        return None
    new_cc = to_cc(new)
    candidates = [
        r for r in rows
        if r["id"] != receipt_id
        and (new["purchase_id"] is None or r["purchase_id"] != new["purchase_id"])
        and should_suggest_link(new_cc, to_cc(r))
    ]
    if not candidates:
        return None
    # Closest in time first.
    return min(candidates, key=lambda r: abs((_aware(r["purchased_at"]) - new_cc.purchased_at).total_seconds()))
