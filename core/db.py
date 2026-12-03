"""Persistence: Supabase (Postgres + private storage bucket) or in-memory.

If SUPABASE_URL / SUPABASE_SERVICE_KEY are empty the bot runs with an
in-memory repository, so everyone can run it locally without a database.
The Supabase client is synchronous; calls run in a worker thread.

Receipt rows returned by `user_receipts` / `purchase_receipts` share one shape
(see `ReceiptRow`) so the purchase and stats logic in core/ works with either backend.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
from datetime import datetime
from typing import Any, Protocol, TypedDict

from core.config import Settings, get_settings
from core.fiscal import portal_url
from core.models import FiscalResult, FiscalStatus, Flag, Receipt, ReceiptResult, ResultStatus
from core.normalize import ProductSpec
from core.prices import Observation

log = logging.getLogger(__name__)

DB_TIMEOUT_S = 10
STORAGE_PAGE = 100


class DatabaseError(RuntimeError):
    """A Supabase call failed; the bot shows a friendly error."""


class ItemRow(TypedDict):
    id: int
    name_raw: str
    product_id: int | None
    qty: float | None
    unit_price: int | None
    line_total: int | None
    category: str | None


class ReceiptRow(TypedDict):
    id: int
    user_id: int
    purchase_id: int | None
    receipt_kind: str
    is_primary: bool
    store_id: int | None
    store_name: str | None
    tax_id: str | None
    purchased_at: datetime | None
    created_at: datetime | None
    total: int | None
    qr_raw: str | None
    fiscal_status: str
    low_confidence_fields: list[str]
    items: list[ItemRow]
    flag_types: list[str]


def image_path_for(telegram_id: int, image_hash: str) -> str:
    return f"{telegram_id}/{image_hash}.jpg"


def parse_purchased_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _dt(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return parse_purchased_at(str(value).replace("Z", "+00:00"))


def _result_from_rows(receipt_row: dict[str, Any], flag_rows: list[dict[str, Any]], *,
                      cached: bool = True) -> ReceiptResult:
    receipt = Receipt.model_validate(receipt_row["raw_json"])
    return ReceiptResult(
        status=ResultStatus.OK,
        receipt_id=receipt_row["id"],
        purchase_id=receipt_row.get("purchase_id"),
        receipt=receipt,
        flags=[Flag(type=f["type"], detail=f["detail"]) for f in flag_rows],
        fiscal=FiscalResult(
            status=FiscalStatus(receipt_row.get("fiscal_status") or "no_qr"),
            fiscal_total=receipt_row.get("fiscal_total"),
            url=portal_url(receipt_row.get("qr_raw")),
        ),
        qr_raw=receipt_row.get("qr_raw"),
        store_id=receipt_row.get("store_id"),
        image_hash=receipt_row.get("image_hash"),
        cached=cached,
        purchased_at=parse_purchased_at(receipt.datetime),
    )


class Repository(Protocol):
    # users
    async def get_user(self, telegram_id: int) -> dict[str, Any] | None: ...
    async def get_or_create_user(self, telegram_id: int) -> tuple[dict[str, Any], bool]: ...
    async def set_language(self, telegram_id: int, language: str) -> None: ...
    async def delete_user(self, telegram_id: int) -> bool: ...
    async def create_dashboard_token(self, user_id: int, token: str, expires_at: datetime) -> None: ...
    async def set_training_consent(self, telegram_id: int, consent: bool) -> None: ...
    # training dataset (opt-in)
    async def save_training_sample(self, row: dict[str, Any]) -> None: ...
    async def get_training_sample(self, receipt_id: int) -> dict[str, Any] | None: ...
    async def update_training_label(self, receipt_id: int, label: dict[str, Any], label_source: str,
                                    edited_fields: list[str]) -> None: ...
    async def list_training_samples(self, sources: list[str] | None = None) -> list[dict[str, Any]]: ...
    async def download_image(self, path: str) -> bytes: ...
    # receipts
    async def find_receipt_by_hash(self, user_id: int, image_hash: str) -> ReceiptResult | None: ...
    async def get_receipt(self, user_id: int, receipt_id: int) -> ReceiptResult | None: ...
    async def upload_image(self, path: str, jpeg_bytes: bytes) -> None: ...
    async def save_receipt(
        self, user_id: int, result: ReceiptResult, image_path: str | None,
        product_ids: list[int | None] | None = None,
    ) -> tuple[int, list[int]]: ...
    async def update_receipt(self, user_id: int, receipt_id: int, result: ReceiptResult) -> bool: ...
    async def set_confirmed(self, user_id: int, receipt_id: int) -> bool: ...
    async def delete_receipt(self, user_id: int, receipt_id: int) -> bool: ...
    async def user_receipts(self, user_id: int) -> list[ReceiptRow]: ...
    # stores, products, prices
    async def get_or_create_store(self, receipt: Receipt) -> int | None: ...
    async def get_or_create_product(self, spec: ProductSpec) -> int: ...
    async def list_products(self) -> list[dict[str, Any]]: ...
    async def price_observations(self, product_ids: list[int], since: datetime) -> dict[int, list[Observation]]: ...
    async def add_price_observations(self, rows: list[dict[str, Any]]) -> None: ...
    async def replace_observations(self, receipt_item_ids: list[int], rows: list[dict[str, Any]]) -> None: ...
    # purchases (F13)
    async def create_purchase(self, user_id: int, link_method: str) -> int: ...
    async def set_receipt_purchase(self, user_id: int, receipt_id: int, purchase_id: int | None) -> bool: ...
    async def purchase_receipts(self, purchase_id: int) -> list[ReceiptRow]: ...
    async def save_purchase_check(
        self, purchase_id: int, *, status: str, primary_id: int | None, store_id: int | None,
        purchased_at: datetime | None, flags: list[Flag],
    ) -> None: ...
    async def purchase_flags(self, purchase_id: int) -> list[Flag]: ...
    async def delete_purchase(self, purchase_id: int) -> None: ...


# --- in-memory ---------------------------------------------------------------------

class MemoryRepository:
    """In-process store for local development and tests. Data is lost on restart."""

    def __init__(self) -> None:
        self._ids = itertools.count(1)
        self.users: dict[int, dict[str, Any]] = {}
        self.receipts: dict[int, dict[str, Any]] = {}
        self.flags: dict[int, list[dict[str, Any]]] = {}
        self.images: dict[str, bytes] = {}
        self.stores: dict[int, dict[str, Any]] = {}
        self.products: dict[tuple, int] = {}
        self.product_rows: dict[int, dict[str, Any]] = {}
        self.items: dict[int, dict[str, Any]] = {}
        self.observations: list[dict[str, Any]] = []
        self.purchases: dict[int, dict[str, Any]] = {}
        self.purchase_flag_rows: dict[int, list[dict[str, Any]]] = {}
        self.dashboard_tokens: dict[str, dict[str, Any]] = {}
        self.training: dict[int, dict[str, Any]] = {}  # receipt_id -> sample

    def load_seed(self) -> None:
        """Add the seed prices (core/seed_data.py), like db/seed.sql does in Supabase."""
        from core import seed_data

        store_ids = {}
        for name in seed_data.STORES:
            sid = next(self._ids)
            self.stores[sid] = {"id": sid, "name": name, "name_latin": name, "tax_id": None}
            store_ids[name] = sid
        for name, unit, store, price in seed_data.observations():
            key = (name, unit, 1)
            if key not in self.products:
                pid = next(self._ids)
                self.products[key] = pid
                self.product_rows[pid] = {"id": pid, "canonical_name": name, "unit": unit,
                                          "unit_size": 1, "category": "food"}
            self.observations.append({"product_id": self.products[key], "store_id": store_ids[store],
                                      "unit_price": price, "observed_at": seed_data.OBSERVED_AT,
                                      "source": "seed", "receipt_item_id": None})

    # users
    async def get_user(self, telegram_id: int) -> dict[str, Any] | None:
        return self.users.get(telegram_id)

    async def get_or_create_user(self, telegram_id: int) -> tuple[dict[str, Any], bool]:
        if telegram_id in self.users:
            return self.users[telegram_id], False
        user = {"id": next(self._ids), "telegram_id": telegram_id, "language": "uz", "training_consent": False}
        self.users[telegram_id] = user
        return user, True

    async def set_language(self, telegram_id: int, language: str) -> None:
        user, _ = await self.get_or_create_user(telegram_id)
        user["language"] = language

    async def delete_user(self, telegram_id: int) -> bool:
        user = self.users.pop(telegram_id, None)
        if user is None:
            return False
        for rid in [rid for rid, r in self.receipts.items() if r["user_id"] == user["id"]]:
            await self.delete_receipt(user["id"], rid)
        for pid in [pid for pid, p in self.purchases.items() if p["user_id"] == user["id"]]:
            await self.delete_purchase(pid)
        self.dashboard_tokens = {k: v for k, v in self.dashboard_tokens.items() if v["user_id"] != user["id"]}
        prefix = f"{telegram_id}/"
        self.images = {k: v for k, v in self.images.items() if not k.startswith(prefix)}
        return True

    async def create_dashboard_token(self, user_id: int, token: str, expires_at: datetime) -> None:
        self.dashboard_tokens[token] = {"user_id": user_id, "expires_at": expires_at}

    async def set_training_consent(self, telegram_id: int, consent: bool) -> None:
        user, _ = await self.get_or_create_user(telegram_id)
        user["training_consent"] = consent
        user["consent_at"] = datetime.now().astimezone()
        if not consent:
            self.training = {k: v for k, v in self.training.items() if v["user_id"] != user["id"]}

    async def save_training_sample(self, row: dict[str, Any]) -> None:
        sid = next(self._ids)
        self.training[row["receipt_id"]] = {"id": sid, "label_source": "model", "edited_fields": [], **row}

    async def get_training_sample(self, receipt_id: int) -> dict[str, Any] | None:
        return self.training.get(receipt_id)

    async def update_training_label(self, receipt_id: int, label: dict[str, Any], label_source: str,
                                    edited_fields: list[str]) -> None:
        if receipt_id in self.training:
            self.training[receipt_id].update(label=label, label_source=label_source, edited_fields=edited_fields)

    async def list_training_samples(self, sources: list[str] | None = None) -> list[dict[str, Any]]:
        return [s for s in self.training.values() if sources is None or s["label_source"] in sources]

    async def download_image(self, path: str) -> bytes:
        return self.images[path]

    # receipts
    def _flags_for(self, rid: int) -> list[dict[str, Any]]:
        return self.flags.get(rid, [])

    async def find_receipt_by_hash(self, user_id: int, image_hash: str) -> ReceiptResult | None:
        for row in self.receipts.values():
            if row["user_id"] == user_id and row["image_hash"] == image_hash:
                return _result_from_rows(row, self._flags_for(row["id"]))
        return None

    async def get_receipt(self, user_id: int, receipt_id: int) -> ReceiptResult | None:
        row = self.receipts.get(receipt_id)
        if not row or row["user_id"] != user_id:
            return None
        return _result_from_rows(row, self._flags_for(receipt_id), cached=False)

    async def upload_image(self, path: str, jpeg_bytes: bytes) -> None:
        self.images[path] = jpeg_bytes

    async def save_receipt(
        self, user_id: int, result: ReceiptResult, image_path: str | None,
        product_ids: list[int | None] | None = None,
    ) -> tuple[int, list[int]]:
        assert result.receipt is not None
        rid = next(self._ids)
        self.receipts[rid] = {
            "id": rid,
            "user_id": user_id,
            "purchase_id": None,
            "receipt_kind": result.receipt.receipt_kind,
            "is_primary": True,
            "store_id": result.store_id,
            "purchased_at": result.purchased_at,
            "created_at": datetime.now().astimezone(),
            "total": result.receipt.total,
            "image_hash": result.image_hash,
            "image_path": image_path,
            "qr_raw": result.qr_raw,
            "raw_json": result.receipt.model_dump(mode="json"),
            "fiscal_status": result.fiscal.status.value,
            "fiscal_total": result.fiscal.fiscal_total,
            "confirmed": False,
        }
        self.flags[rid] = [f.model_dump(mode="json") for f in result.flags]
        item_ids = []
        for idx, it in enumerate(result.receipt.items):
            iid = next(self._ids)
            pid = product_ids[idx] if product_ids else None
            self.items[iid] = {"id": iid, "receipt_id": rid, "name_raw": it.name, "product_id": pid,
                               "qty": it.qty, "unit_price": it.unit_price, "line_total": it.line_total}
            item_ids.append(iid)
        return rid, item_ids

    async def update_receipt(self, user_id: int, receipt_id: int, result: ReceiptResult) -> bool:
        row = self.receipts.get(receipt_id)
        if not row or row["user_id"] != user_id or result.receipt is None:
            return False
        row.update({
            "total": result.receipt.total,
            "raw_json": result.receipt.model_dump(mode="json"),
            "fiscal_status": result.fiscal.status.value,
            "fiscal_total": result.fiscal.fiscal_total,
        })
        self.flags[receipt_id] = [f.model_dump(mode="json") for f in result.flags]
        return True

    async def set_confirmed(self, user_id: int, receipt_id: int) -> bool:
        row = self.receipts.get(receipt_id)
        if not row or row["user_id"] != user_id:
            return False
        row["confirmed"] = True
        return True

    async def delete_receipt(self, user_id: int, receipt_id: int) -> bool:
        row = self.receipts.get(receipt_id)
        if not row or row["user_id"] != user_id:
            return False
        del self.receipts[receipt_id]
        self.flags.pop(receipt_id, None)
        self.training.pop(receipt_id, None)
        item_ids = {iid for iid, it in self.items.items() if it["receipt_id"] == receipt_id}
        for iid in item_ids:
            del self.items[iid]
        self.observations = [o for o in self.observations if o.get("receipt_item_id") not in item_ids]
        if row.get("image_path"):
            self.images.pop(row["image_path"], None)
        return True

    def _row(self, r: dict[str, Any]) -> ReceiptRow:
        store = self.stores.get(r["store_id"]) or {}
        raw = r.get("raw_json") or {}
        items: list[ItemRow] = []
        for it in sorted((i for i in self.items.values() if i["receipt_id"] == r["id"]), key=lambda i: i["id"]):
            category = next((p["category"] for p in self.product_rows.values() if p["id"] == it["product_id"]), None)
            items.append({"id": it["id"], "name_raw": it["name_raw"], "product_id": it["product_id"],
                          "qty": it.get("qty"), "unit_price": it.get("unit_price"),
                          "line_total": it.get("line_total"), "category": category})
        return {
            "id": r["id"], "user_id": r["user_id"], "purchase_id": r.get("purchase_id"),
            "receipt_kind": r.get("receipt_kind", "cashier"), "is_primary": r.get("is_primary", True),
            "store_id": r.get("store_id"), "store_name": store.get("name_latin") or store.get("name"),
            "tax_id": store.get("tax_id"), "purchased_at": r.get("purchased_at"),
            "created_at": r.get("created_at"), "total": r.get("total"), "qr_raw": r.get("qr_raw"),
            "fiscal_status": r.get("fiscal_status", "no_qr"),
            "low_confidence_fields": raw.get("low_confidence_fields") or [],
            "items": items,
            "flag_types": [f["type"] for f in self._flags_for(r["id"])],
        }

    async def user_receipts(self, user_id: int) -> list[ReceiptRow]:
        return [self._row(r) for r in self.receipts.values() if r["user_id"] == user_id]

    # stores, products, prices
    async def get_or_create_store(self, receipt: Receipt) -> int | None:
        if not receipt.store_name:
            return None
        for sid, row in self.stores.items():
            if row["name"] == receipt.store_name and row["tax_id"] == receipt.tax_id:
                return sid
        sid = next(self._ids)
        self.stores[sid] = {"id": sid, "name": receipt.store_name, "name_latin": receipt.store_name_latin,
                            "tax_id": receipt.tax_id}
        return sid

    async def get_or_create_product(self, spec: ProductSpec) -> int:
        if spec.key not in self.products:
            pid = next(self._ids)
            self.products[spec.key] = pid
            self.product_rows[pid] = {"id": pid, "canonical_name": spec.canonical_name, "unit": spec.unit,
                                      "unit_size": spec.unit_size, "category": spec.category}
        return self.products[spec.key]

    async def list_products(self) -> list[dict[str, Any]]:
        return list(self.product_rows.values())

    async def price_observations(self, product_ids: list[int], since: datetime) -> dict[int, list[Observation]]:
        out: dict[int, list[Observation]] = {pid: [] for pid in product_ids}
        for o in self.observations:
            if o["product_id"] in out and o["observed_at"] >= since:
                store = self.stores.get(o["store_id"], {})
                out[o["product_id"]].append(Observation(
                    product_id=o["product_id"], store_id=o["store_id"],
                    store_name=store.get("name_latin") or store.get("name") or "?",
                    unit_price=o["unit_price"], observed_at=o["observed_at"], source=o["source"],
                ))
        return out

    async def add_price_observations(self, rows: list[dict[str, Any]]) -> None:
        self.observations.extend(rows)

    async def replace_observations(self, receipt_item_ids: list[int], rows: list[dict[str, Any]]) -> None:
        ids = set(receipt_item_ids)
        self.observations = [o for o in self.observations if o.get("receipt_item_id") not in ids]
        self.observations.extend(rows)

    # purchases
    async def create_purchase(self, user_id: int, link_method: str) -> int:
        pid = next(self._ids)
        self.purchases[pid] = {"id": pid, "user_id": user_id, "link_method": link_method,
                               "cross_check_status": "single", "store_id": None, "purchased_at": None}
        return pid

    async def set_receipt_purchase(self, user_id: int, receipt_id: int, purchase_id: int | None) -> bool:
        row = self.receipts.get(receipt_id)
        if not row or row["user_id"] != user_id:
            return False
        row["purchase_id"] = purchase_id
        if purchase_id is None:
            row["is_primary"] = True
        return True

    async def purchase_receipts(self, purchase_id: int) -> list[ReceiptRow]:
        return [self._row(r) for r in sorted(self.receipts.values(), key=lambda r: r["id"])
                if r.get("purchase_id") == purchase_id]

    async def save_purchase_check(
        self, purchase_id: int, *, status: str, primary_id: int | None, store_id: int | None,
        purchased_at: datetime | None, flags: list[Flag],
    ) -> None:
        p = self.purchases[purchase_id]
        p.update({"cross_check_status": status, "store_id": store_id, "purchased_at": purchased_at})
        for r in self.receipts.values():
            if r.get("purchase_id") == purchase_id:
                r["is_primary"] = r["id"] == primary_id
        self.purchase_flag_rows[purchase_id] = [f.model_dump(mode="json") for f in flags]

    async def purchase_flags(self, purchase_id: int) -> list[Flag]:
        return [Flag.model_validate(f) for f in self.purchase_flag_rows.get(purchase_id, [])]

    async def delete_purchase(self, purchase_id: int) -> None:
        self.purchases.pop(purchase_id, None)
        self.purchase_flag_rows.pop(purchase_id, None)
        for r in self.receipts.values():
            if r.get("purchase_id") == purchase_id:
                r["purchase_id"] = None


# --- Supabase ---------------------------------------------------------------------

_RECEIPT_ROW_SELECT = (
    "id, user_id, purchase_id, receipt_kind, is_primary, store_id, purchased_at, created_at, total, "
    "qr_raw, fiscal_status, raw_json, "
    "stores!receipts_store_id_fkey(name, name_latin, tax_id), "
    "receipt_items(id, name_raw, product_id, qty, unit_price, line_total, products(category)), "
    "flags!flags_receipt_id_fkey(type)"
)


def _receipt_row_from_api(r: dict[str, Any]) -> ReceiptRow:
    store = r.get("stores") or {}
    raw = r.get("raw_json") or {}
    items: list[ItemRow] = [
        {"id": i["id"], "name_raw": i["name_raw"], "product_id": i.get("product_id"),
         "qty": float(i["qty"]) if i.get("qty") is not None else None,
         "unit_price": i.get("unit_price"), "line_total": i.get("line_total"),
         "category": (i.get("products") or {}).get("category")}
        for i in sorted(r.get("receipt_items") or [], key=lambda i: i["id"])
    ]
    return {
        "id": r["id"], "user_id": r["user_id"], "purchase_id": r.get("purchase_id"),
        "receipt_kind": r.get("receipt_kind") or "cashier", "is_primary": bool(r.get("is_primary", True)),
        "store_id": r.get("store_id"), "store_name": store.get("name_latin") or store.get("name"),
        "tax_id": store.get("tax_id"), "purchased_at": _dt(r.get("purchased_at")),
        "created_at": _dt(r.get("created_at")), "total": r.get("total"), "qr_raw": r.get("qr_raw"),
        "fiscal_status": r.get("fiscal_status") or "no_qr",
        "low_confidence_fields": raw.get("low_confidence_fields") or [],
        "items": items,
        "flag_types": [f["type"] for f in r.get("flags") or []],
    }


class SupabaseRepository:
    """Supabase-backed repository. Uses the service key (backend only)."""

    def __init__(self, settings: Settings) -> None:
        from supabase import ClientOptions, create_client

        self._bucket = settings.supabase_bucket
        self._client = create_client(
            settings.supabase_url,
            settings.supabase_service_key,
            options=ClientOptions(
                postgrest_client_timeout=DB_TIMEOUT_S,
                storage_client_timeout=DB_TIMEOUT_S,
            ),
        )

    async def _run(self, fn):
        try:
            return await asyncio.to_thread(fn)
        except Exception as exc:  # supabase raises several unrelated error types
            log.exception("supabase call failed")
            raise DatabaseError(str(exc)) from exc

    def _t(self, name: str):
        return self._client.table(name)

    # users
    async def get_user(self, telegram_id: int) -> dict[str, Any] | None:
        res = await self._run(lambda: self._t("users").select("*").eq("telegram_id", telegram_id).limit(1).execute())
        return res.data[0] if res.data else None

    async def get_or_create_user(self, telegram_id: int) -> tuple[dict[str, Any], bool]:
        existing = await self.get_user(telegram_id)
        if existing:
            return existing, False
        res = await self._run(
            lambda: self._t("users").upsert({"telegram_id": telegram_id}, on_conflict="telegram_id").execute()
        )
        return res.data[0], True

    async def set_language(self, telegram_id: int, language: str) -> None:
        await self.get_or_create_user(telegram_id)
        await self._run(
            lambda: self._t("users").update({"language": language}).eq("telegram_id", telegram_id).execute()
        )

    async def _storage_paths(self, folder: str) -> list[str]:
        paths: list[str] = []
        offset = 0
        while True:
            page = await self._run(lambda offset=offset: self._client.storage.from_(self._bucket).list(
                folder, {"limit": STORAGE_PAGE, "offset": offset}))
            paths += [f"{folder}/{obj['name']}" for obj in page or []]
            if not page or len(page) < STORAGE_PAGE:
                return paths
            offset += STORAGE_PAGE

    async def delete_user(self, telegram_id: int) -> bool:
        """Delete the user's rows (cascade) and every image under {telegram_id}/."""
        user = await self.get_user(telegram_id)
        if user is None:
            return False
        res = await self._run(lambda: self._t("receipts").select("image_path").eq("user_id", user["id"]).execute())
        paths = {r["image_path"] for r in res.data if r.get("image_path")}
        paths.update(await self._storage_paths(str(telegram_id)))
        paths_list = sorted(paths)
        for i in range(0, len(paths_list), STORAGE_PAGE):
            chunk = paths_list[i:i + STORAGE_PAGE]
            await self._run(lambda chunk=chunk: self._client.storage.from_(self._bucket).remove(chunk))
        # users -> receipts, purchases, dashboard_tokens cascade; receipts -> items, flags, observations.
        await self._run(lambda: self._t("users").delete().eq("id", user["id"]).execute())
        return True

    async def create_dashboard_token(self, user_id: int, token: str, expires_at: datetime) -> None:
        await self._run(lambda: self._t("dashboard_tokens").insert(
            {"token": token, "user_id": user_id, "expires_at": expires_at.isoformat()}).execute())

    async def set_training_consent(self, telegram_id: int, consent: bool) -> None:
        user, _ = await self.get_or_create_user(telegram_id)
        await self._run(lambda: self._t("users").update({
            "training_consent": consent, "consent_at": datetime.now().astimezone().isoformat(),
        }).eq("id", user["id"]).execute())
        if not consent:
            await self._run(lambda: self._t("training_samples").delete().eq("user_id", user["id"]).execute())

    async def save_training_sample(self, row: dict[str, Any]) -> None:
        await self._run(lambda: self._t("training_samples").upsert(row, on_conflict="receipt_id").execute())

    async def get_training_sample(self, receipt_id: int) -> dict[str, Any] | None:
        res = await self._run(lambda: self._t("training_samples").select("*")
                              .eq("receipt_id", receipt_id).limit(1).execute())
        return res.data[0] if res.data else None

    async def update_training_label(self, receipt_id: int, label: dict[str, Any], label_source: str,
                                    edited_fields: list[str]) -> None:
        await self._run(lambda: self._t("training_samples").update({
            "label": label, "label_source": label_source, "edited_fields": edited_fields,
            "updated_at": datetime.now().astimezone().isoformat(),
        }).eq("receipt_id", receipt_id).execute())

    async def list_training_samples(self, sources: list[str] | None = None) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        page = 1000
        while True:
            query = self._t("training_samples").select("*").order("id")
            if sources:
                query = query.in_("label_source", sources)
            res = await self._run(lambda query=query, start=len(rows): query.range(start, start + page - 1).execute())
            rows += res.data
            if len(res.data) < page:
                return rows

    async def download_image(self, path: str) -> bytes:
        return await self._run(lambda: self._client.storage.from_(self._bucket).download(path))

    # receipts
    async def _receipt_flags(self, receipt_id: int) -> list[dict[str, Any]]:
        res = await self._run(lambda: self._t("flags").select("type, detail").eq("receipt_id", receipt_id).execute())
        return res.data

    async def find_receipt_by_hash(self, user_id: int, image_hash: str) -> ReceiptResult | None:
        res = await self._run(
            lambda: self._t("receipts")
            .select("id, purchase_id, store_id, image_hash, raw_json, fiscal_status, fiscal_total, qr_raw")
            .eq("user_id", user_id).eq("image_hash", image_hash).limit(1).execute()
        )
        if not res.data:
            return None
        row = res.data[0]
        return _result_from_rows(row, await self._receipt_flags(row["id"]))

    async def get_receipt(self, user_id: int, receipt_id: int) -> ReceiptResult | None:
        res = await self._run(
            lambda: self._t("receipts")
            .select("id, purchase_id, store_id, image_hash, raw_json, fiscal_status, fiscal_total, qr_raw")
            .eq("id", receipt_id).eq("user_id", user_id).limit(1).execute()
        )
        if not res.data:
            return None
        return _result_from_rows(res.data[0], await self._receipt_flags(receipt_id), cached=False)

    async def upload_image(self, path: str, jpeg_bytes: bytes) -> None:
        await self._run(
            lambda: self._client.storage.from_(self._bucket).upload(
                path, jpeg_bytes, {"content-type": "image/jpeg", "upsert": "true"}
            )
        )

    async def save_receipt(
        self, user_id: int, result: ReceiptResult, image_path: str | None,
        product_ids: list[int | None] | None = None,
    ) -> tuple[int, list[int]]:
        receipt = result.receipt
        assert receipt is not None
        row = {
            "user_id": user_id,
            "receipt_kind": receipt.receipt_kind,
            "store_id": result.store_id,
            "purchased_at": result.purchased_at.isoformat() if result.purchased_at else None,
            "total": receipt.total,
            "vat": receipt.vat,
            "payment_method": receipt.payment_method,
            "qr_raw": result.qr_raw,
            "fiscal_status": result.fiscal.status.value,
            "fiscal_total": result.fiscal.fiscal_total,
            "image_path": image_path,
            "image_hash": result.image_hash,
            "raw_json": receipt.model_dump(mode="json"),
        }
        res = await self._run(lambda: self._t("receipts").insert(row).execute())
        receipt_id = res.data[0]["id"]

        item_ids: list[int] = []
        if receipt.items:
            items = [
                {
                    "receipt_id": receipt_id,
                    "name_raw": it.name,
                    "product_id": product_ids[idx] if product_ids else None,
                    "qty": it.qty,
                    "unit_price": it.unit_price,
                    "line_total": it.line_total,
                }
                for idx, it in enumerate(receipt.items)
            ]
            res = await self._run(lambda: self._t("receipt_items").insert(items).execute())
            item_ids = [r["id"] for r in res.data]
        await self._insert_receipt_flags(receipt_id, result.flags)
        return receipt_id, item_ids

    async def _insert_receipt_flags(self, receipt_id: int, flags: list[Flag]) -> None:
        if flags:
            rows = [{"receipt_id": receipt_id, "type": f.type.value, "detail": f.detail} for f in flags]
            await self._run(lambda: self._t("flags").insert(rows).execute())

    async def update_receipt(self, user_id: int, receipt_id: int, result: ReceiptResult) -> bool:
        receipt = result.receipt
        if receipt is None:
            return False
        res = await self._run(
            lambda: self._t("receipts").update({
                "total": receipt.total,
                "raw_json": receipt.model_dump(mode="json"),
                "fiscal_status": result.fiscal.status.value,
                "fiscal_total": result.fiscal.fiscal_total,
            }).eq("id", receipt_id).eq("user_id", user_id).execute()
        )
        if not res.data:
            return False
        await self._run(lambda: self._t("flags").delete().eq("receipt_id", receipt_id).execute())
        await self._insert_receipt_flags(receipt_id, result.flags)
        return True

    async def set_confirmed(self, user_id: int, receipt_id: int) -> bool:
        res = await self._run(
            lambda: self._t("receipts").update({"confirmed": True})
            .eq("id", receipt_id).eq("user_id", user_id).execute()
        )
        return bool(res.data)

    async def delete_receipt(self, user_id: int, receipt_id: int) -> bool:
        res = await self._run(
            lambda: self._t("receipts").delete().eq("id", receipt_id).eq("user_id", user_id).execute()
        )
        if not res.data:
            return False
        path = res.data[0].get("image_path")
        if path:
            await self._run(lambda: self._client.storage.from_(self._bucket).remove([path]))
        return True

    async def user_receipts(self, user_id: int) -> list[ReceiptRow]:
        res = await self._run(
            lambda: self._t("receipts").select(_RECEIPT_ROW_SELECT).eq("user_id", user_id)
            .order("created_at", desc=True).limit(1000).execute()
        )
        return [_receipt_row_from_api(r) for r in res.data]

    # stores, products, prices
    async def get_or_create_store(self, receipt: Receipt) -> int | None:
        if not receipt.store_name:
            return None
        query = self._t("stores").select("id").eq("name", receipt.store_name)
        query = query.eq("tax_id", receipt.tax_id) if receipt.tax_id else query.is_("tax_id", "null")
        res = await self._run(lambda: query.limit(1).execute())
        if res.data:
            return res.data[0]["id"]
        res = await self._run(
            lambda: self._t("stores")
            .insert({"name": receipt.store_name, "name_latin": receipt.store_name_latin, "tax_id": receipt.tax_id})
            .execute()
        )
        return res.data[0]["id"]

    async def get_or_create_product(self, spec: ProductSpec) -> int:
        row = {"canonical_name": spec.canonical_name, "unit": spec.unit, "unit_size": spec.unit_size,
               "category": spec.category}
        res = await self._run(
            lambda: self._t("products").upsert(row, on_conflict="canonical_name,unit,unit_size").execute()
        )
        return res.data[0]["id"]

    async def list_products(self) -> list[dict[str, Any]]:
        res = await self._run(
            lambda: self._t("products").select("id, canonical_name, unit, unit_size, category").limit(5000).execute()
        )
        return [{**p, "unit_size": float(p["unit_size"])} for p in res.data]

    async def price_observations(self, product_ids: list[int], since: datetime) -> dict[int, list[Observation]]:
        out: dict[int, list[Observation]] = {pid: [] for pid in product_ids}
        if not product_ids:
            return out
        res = await self._run(
            lambda: self._t("price_observations")
            .select("product_id, store_id, unit_price, observed_at, source, stores(name, name_latin)")
            .in_("product_id", product_ids)
            .gte("observed_at", since.isoformat())
            .execute()
        )
        for o in res.data:
            store = o.get("stores") or {}
            out[o["product_id"]].append(Observation(
                product_id=o["product_id"], store_id=o["store_id"],
                store_name=store.get("name_latin") or store.get("name") or "?",
                unit_price=o["unit_price"], observed_at=o["observed_at"], source=o["source"],
            ))
        return out

    async def add_price_observations(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        payload = [{**r, "observed_at": r["observed_at"].isoformat()} for r in rows]
        await self._run(lambda: self._t("price_observations").insert(payload).execute())

    async def replace_observations(self, receipt_item_ids: list[int], rows: list[dict[str, Any]]) -> None:
        if receipt_item_ids:
            await self._run(lambda: self._t("price_observations").delete()
                            .in_("receipt_item_id", receipt_item_ids).execute())
        await self.add_price_observations(rows)

    # purchases
    async def create_purchase(self, user_id: int, link_method: str) -> int:
        res = await self._run(lambda: self._t("purchases").insert(
            {"user_id": user_id, "link_method": link_method}).execute())
        return res.data[0]["id"]

    async def set_receipt_purchase(self, user_id: int, receipt_id: int, purchase_id: int | None) -> bool:
        update: dict[str, Any] = {"purchase_id": purchase_id}
        if purchase_id is None:
            update["is_primary"] = True
        res = await self._run(lambda: self._t("receipts").update(update)
                              .eq("id", receipt_id).eq("user_id", user_id).execute())
        return bool(res.data)

    async def purchase_receipts(self, purchase_id: int) -> list[ReceiptRow]:
        res = await self._run(
            lambda: self._t("receipts").select(_RECEIPT_ROW_SELECT).eq("purchase_id", purchase_id)
            .order("id").execute()
        )
        return [_receipt_row_from_api(r) for r in res.data]

    async def save_purchase_check(
        self, purchase_id: int, *, status: str, primary_id: int | None, store_id: int | None,
        purchased_at: datetime | None, flags: list[Flag],
    ) -> None:
        await self._run(lambda: self._t("purchases").update({
            "cross_check_status": status, "store_id": store_id,
            "purchased_at": purchased_at.isoformat() if purchased_at else None,
        }).eq("id", purchase_id).execute())
        await self._run(lambda: self._t("receipts").update({"is_primary": False})
                        .eq("purchase_id", purchase_id).execute())
        if primary_id is not None:
            await self._run(lambda: self._t("receipts").update({"is_primary": True}).eq("id", primary_id).execute())
        await self._run(lambda: self._t("flags").delete().eq("purchase_id", purchase_id)
                        .eq("type", "cross_check").execute())
        if flags:
            rows = [{"purchase_id": purchase_id, "type": f.type.value, "detail": f.detail} for f in flags]
            await self._run(lambda: self._t("flags").insert(rows).execute())

    async def purchase_flags(self, purchase_id: int) -> list[Flag]:
        res = await self._run(lambda: self._t("flags").select("type, detail")
                              .eq("purchase_id", purchase_id).execute())
        return [Flag(type=f["type"], detail=f["detail"]) for f in res.data]

    async def delete_purchase(self, purchase_id: int) -> None:
        # receipts.purchase_id is "on delete set null"; flags cascade.
        await self._run(lambda: self._t("purchases").delete().eq("id", purchase_id).execute())


_repo: Repository | None = None


def get_repository(settings: Settings | None = None) -> Repository:
    global _repo
    if _repo is None:
        settings = settings or get_settings()
        if settings.use_supabase:
            _repo = SupabaseRepository(settings)
            log.info("using Supabase repository")
        else:
            memory = MemoryRepository()
            memory.load_seed()
            _repo = memory
            log.warning("SUPABASE_URL not set: using in-memory repository with seed prices (data is lost on restart)")
    return _repo
