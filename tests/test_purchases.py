"""Purchase grouping (F13 bot side), edit total (F8) and /stats, /narx numbers (F10)."""

from datetime import datetime, timedelta

from core.db import MemoryRepository
from core.models import FiscalResult, FiscalStatus, Flag, FlagType, ReceiptResult, ResultStatus
from core.normalize import ProductSpec
from core.pipeline import apply_total_edit
from core.prices import Observation
from core.purchases import link_receipts, suggest_link, unlink_receipt
from core.stats import cheapest_stores, match_products, month_stats
from core.validate import TASHKENT
from tests.test_extract import SAMPLE

WHEN = datetime(2026, 12, 1, 18, 20, tzinfo=TASHKENT)
MILK = ProductSpec(canonical_name="sut", unit="l", unit_size=1, category="food")
BREAD = ProductSpec(canonical_name="non", unit="pcs", unit_size=1, category="food")


async def save(repo, user_id, *, items, total, kind="cashier", when=WHEN, qr=None, flags=()):
    receipt = SAMPLE.model_validate({
        **SAMPLE.model_dump(), "items": items, "total": total, "receipt_kind": kind, "datetime": when.isoformat(),
    })
    store_id = await repo.get_or_create_store(receipt)
    pids = [await repo.get_or_create_product(MILK if "ut" in i["name"].lower() else BREAD) for i in items]
    result = ReceiptResult(status=ResultStatus.OK, receipt=receipt, store_id=store_id, purchased_at=when,
                           qr_raw=qr, flags=list(flags))
    rid, item_ids = await repo.save_receipt(user_id, result, None, pids)
    # what the pipeline does for a new receipt
    await repo.add_price_observations([
        {"product_id": p, "store_id": store_id, "unit_price": i["unit_price"], "observed_at": when,
         "source": "user", "receipt_item_id": iid}
        for p, i, iid in zip(pids, items, item_ids)
    ])
    return rid


ITEMS = [
    {"name": "Сут 1л", "qty": 2, "unit_price": 12000, "line_total": 24000},
    {"name": "Non", "qty": 1, "unit_price": 4000, "line_total": 4000},
]


async def setup():
    repo = MemoryRepository()
    user, _ = await repo.get_or_create_user(1)
    return repo, user["id"]


async def test_album_link_matching_receipts_counts_prices_once():
    repo, uid = await setup()
    a = await save(repo, uid, items=ITEMS, total=28000)
    b = await save(repo, uid, items=[{**ITEMS[0], "name": "Sut 1 l"}, ITEMS[1]], total=28000, kind="fiscal")
    assert len(repo.observations) == 4

    check = await link_receipts(repo, uid, [a, b], "album")

    assert check.result.status.value == "match"
    assert check.result.primary_id == b  # same item count: fiscal wins the tie
    assert {r["id"]: r["is_primary"] for r in check.receipts} == {a: False, b: True}
    assert len(repo.observations) == 2  # only the primary receipt feeds prices
    assert repo.receipts[a]["purchase_id"] == repo.receipts[b]["purchase_id"] == check.purchase_id


async def test_price_diff_is_flagged_and_stored_on_purchase():
    repo, uid = await setup()
    a = await save(repo, uid, items=ITEMS, total=28000)
    b = await save(repo, uid, items=[{**ITEMS[0], "unit_price": 12500, "line_total": 25000}, ITEMS[1]], total=29000)
    check = await link_receipts(repo, uid, [a, b], "manual")
    checks = sorted(f.detail["check"] for f in check.result.flags)
    assert checks == ["price_diff", "total_diff"]
    assert check.result.status.value == "mismatch"
    assert [f.detail["check"] for f in await repo.purchase_flags(check.purchase_id)] == \
        [f.detail["check"] for f in check.result.flags]


async def test_third_receipt_joins_existing_purchase_and_unlink_dissolves():
    repo, uid = await setup()
    a = await save(repo, uid, items=ITEMS, total=28000)
    b = await save(repo, uid, items=ITEMS, total=28000)
    slip = await save(repo, uid, items=[], total=28000, kind="card_slip")
    first = await link_receipts(repo, uid, [a, b], "album")
    second = await link_receipts(repo, uid, [a, slip], "manual")
    assert second.purchase_id == first.purchase_id
    assert len(second.receipts) == 3
    assert second.result.status.value == "partial"  # card slip is compared on total only

    done, left = await unlink_receipt(repo, uid, slip)
    assert done and left is not None and len(left.receipts) == 2
    done, left = await unlink_receipt(repo, uid, b)
    assert done and left is None  # one receipt left: purchase dissolved
    assert first.purchase_id not in repo.purchases
    assert all(r["purchase_id"] is None and r["is_primary"] for r in repo.receipts.values())
    assert len(repo.observations) == 4  # a and b both count again; the slip has no items


async def test_suggest_link_same_store_time_and_total():
    repo, uid = await setup()
    a = await save(repo, uid, items=ITEMS, total=28000)
    far = await save(repo, uid, items=ITEMS, total=28000, when=WHEN + timedelta(hours=2))
    b = await save(repo, uid, items=[], total=28000, kind="card_slip", when=WHEN + timedelta(minutes=3))
    other_total = await save(repo, uid, items=[], total=50000, kind="card_slip", when=WHEN + timedelta(minutes=4))

    assert (await suggest_link(repo, uid, b))["id"] == a
    assert await suggest_link(repo, uid, other_total) is None
    assert (await suggest_link(repo, uid, far)) is None


async def test_other_users_receipts_cannot_be_linked():
    repo, uid = await setup()
    other, _ = await repo.get_or_create_user(2)
    a = await save(repo, uid, items=ITEMS, total=28000)
    b = await save(repo, other["id"], items=ITEMS, total=28000)
    try:
        await link_receipts(repo, uid, [a, b], "manual")
    except LookupError:
        pass
    else:
        raise AssertionError("linked another user's receipt")


# --- edit total ---------------------------------------------------------------

def test_edit_total_revalidates_and_rechecks_fiscal():
    receipt = SAMPLE.model_copy(update={"total": 99000, "low_confidence_fields": ["total"]})
    result = ReceiptResult(
        status=ResultStatus.OK, receipt=receipt,
        fiscal=FiscalResult(status=FiscalStatus.MISMATCH, fiscal_total=24000),
        flags=[Flag(type=FlagType.MATH, detail={}), Flag(type=FlagType.OVERCHARGE, detail={"item_index": 0})],
    )
    edited = apply_total_edit(result, 24000)
    assert edited.receipt.total == 24000
    assert edited.receipt.low_confidence_fields == []
    assert edited.fiscal.status is FiscalStatus.VERIFIED
    assert [f.type for f in edited.flags] == [FlagType.OVERCHARGE]


async def test_update_receipt_replaces_flags():
    repo, uid = await setup()
    rid = await save(repo, uid, items=ITEMS, total=99000, flags=[Flag(type=FlagType.MATH, detail={})])
    current = await repo.get_receipt(uid, rid)
    assert await repo.update_receipt(uid, rid, apply_total_edit(current, 28000))
    again = await repo.get_receipt(uid, rid)
    assert again.receipt.total == 28000
    assert all(f.type is not FlagType.MATH for f in again.flags)


# --- /stats, /narx, /delete -------------------------------------------------------

async def test_month_stats_counts_purchase_once():
    repo, uid = await setup()
    a = await save(repo, uid, items=ITEMS, total=28000, flags=[Flag(type=FlagType.FISCAL, detail={})])
    b = await save(repo, uid, items=ITEMS, total=28000)
    await save(repo, uid, items=ITEMS, total=28000, when=WHEN - timedelta(days=40))
    await link_receipts(repo, uid, [a, b], "album")

    stats = month_stats(await repo.user_receipts(uid), now=WHEN)
    assert stats.receipts == 1
    assert stats.total == 28000
    assert stats.by_category == {"food": 28000}
    assert stats.flagged == 1


def test_match_products_handles_cyrillic_and_typos():
    products = [{"id": 1, "canonical_name": "sut"}, {"id": 2, "canonical_name": "non"},
                {"id": 3, "canonical_name": "sut", "unit_size": 0.5}, {"id": 4, "canonical_name": "shakar"}]
    assert {p["id"] for p in match_products(products, "Сут")} == {1, 3}
    assert {p["id"] for p in match_products(products, "shakr")} == {4}
    assert match_products(products, "zzzzzz") == []


def test_cheapest_stores_sorted_by_median():
    def obs(store, price):
        return Observation(product_id=1, store_id=store, store_name=f"S{store}", unit_price=price, observed_at=WHEN)
    result = cheapest_stores([obs(1, 13000), obs(1, 12000), obs(2, 11000), obs(3, 15000)], limit=2)
    assert [(p.store_name, p.median) for p in result] == [("S2", 11000), ("S1", 12500)]


async def test_delete_user_removes_everything():
    repo, uid = await setup()
    a = await save(repo, uid, items=ITEMS, total=28000)
    b = await save(repo, uid, items=ITEMS, total=28000)
    await link_receipts(repo, uid, [a, b], "album")
    repo.images["1/x.jpg"] = b"img"
    await repo.create_dashboard_token(uid, "tok", WHEN)

    assert await repo.delete_user(1)
    assert repo.receipts == {} and repo.items == {} and repo.observations == []
    assert repo.purchases == {} and repo.images == {} and repo.dashboard_tokens == {}
    assert await repo.get_user(1) is None
