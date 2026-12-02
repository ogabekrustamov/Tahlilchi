"""Persistence: Supabase (Postgres + private storage bucket) or in-memory.

If SUPABASE_URL / SUPABASE_SERVICE_KEY are empty the bot runs with an
in-memory repository, so everyone can run it locally without a database.
The Supabase client is synchronous; calls run in a worker thread.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
from datetime import datetime
from typing import Any, Protocol

from core.config import Settings, get_settings
from core.fiscal import portal_url
from core.normalize import ProductSpec
from core.prices import Observation
from core.models import FiscalResult, FiscalStatus, Flag, Receipt, ReceiptResult, ResultStatus

log = logging.getLogger(__name__)

DB_TIMEOUT_S = 10


class DatabaseError(RuntimeError):
    """A Supabase call failed; the bot shows a friendly error."""


def image_path_for(telegram_id: int, image_hash: str) -> str:
    return f"{telegram_id}/{image_hash}.jpg"


def parse_purchased_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _result_from_rows(receipt_row: dict[str, Any], flag_rows: list[dict[str, Any]]) -> ReceiptResult:
    receipt = Receipt.model_validate(receipt_row["raw_json"])
    return ReceiptResult(
        status=ResultStatus.OK,
        receipt_id=receipt_row["id"],
        receipt=receipt,
        flags=[Flag(type=f["type"], detail=f["detail"]) for f in flag_rows],
        fiscal=FiscalResult(
            status=FiscalStatus(receipt_row.get("fiscal_status") or "no_qr"),
            fiscal_total=receipt_row.get("fiscal_total"),
            url=portal_url(receipt_row.get("qr_raw")),
        ),
        image_hash=receipt_row.get("image_hash"),
        cached=True,
        purchased_at=parse_purchased_at(receipt.datetime),
    )


class Repository(Protocol):
    async def get_user(self, telegram_id: int) -> dict[str, Any] | None: ...
    async def get_or_create_user(self, telegram_id: int) -> tuple[dict[str, Any], bool]: ...
    async def set_language(self, telegram_id: int, language: str) -> None: ...
    async def find_receipt_by_hash(self, user_id: int, image_hash: str) -> ReceiptResult | None: ...
    async def upload_image(self, path: str, jpeg_bytes: bytes) -> None: ...
    async def get_or_create_store(self, receipt: Receipt) -> int | None: ...
    async def get_or_create_product(self, spec: ProductSpec) -> int: ...
    async def price_observations(self, product_ids: list[int], since: datetime) -> dict[int, list[Observation]]: ...
    async def save_receipt(
        self, user_id: int, result: ReceiptResult, image_path: str | None,
        product_ids: list[int | None] | None = None,
    ) -> tuple[int, list[int]]: ...
    async def add_price_observations(self, rows: list[dict[str, Any]]) -> None: ...
    async def set_confirmed(self, user_id: int, receipt_id: int) -> bool: ...
    async def delete_receipt(self, user_id: int, receipt_id: int) -> bool: ...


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
        self.items: dict[int, dict[str, Any]] = {}
        self.observations: list[dict[str, Any]] = []

    async def get_user(self, telegram_id: int) -> dict[str, Any] | None:
        return self.users.get(telegram_id)

    async def get_or_create_user(self, telegram_id: int) -> tuple[dict[str, Any], bool]:
        if telegram_id in self.users:
            return self.users[telegram_id], False
        user = {"id": next(self._ids), "telegram_id": telegram_id, "language": "uz"}
        self.users[telegram_id] = user
        return user, True

    async def set_language(self, telegram_id: int, language: str) -> None:
        user, _ = await self.get_or_create_user(telegram_id)
        user["language"] = language

    async def find_receipt_by_hash(self, user_id: int, image_hash: str) -> ReceiptResult | None:
        for row in self.receipts.values():
            if row["user_id"] == user_id and row["image_hash"] == image_hash:
                return _result_from_rows(row, self.flags.get(row["id"], []))
        return None

    async def upload_image(self, path: str, jpeg_bytes: bytes) -> None:
        self.images[path] = jpeg_bytes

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
            self.products[spec.key] = next(self._ids)
        return self.products[spec.key]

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

    async def save_receipt(
        self, user_id: int, result: ReceiptResult, image_path: str | None,
        product_ids: list[int | None] | None = None,
    ) -> tuple[int, list[int]]:
        assert result.receipt is not None
        rid = next(self._ids)
        self.receipts[rid] = {
            "id": rid,
            "user_id": user_id,
            "store_id": result.store_id,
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
            self.items[iid] = {"id": iid, "receipt_id": rid, "name_raw": it.name, "product_id": pid}
            item_ids.append(iid)
        return rid, item_ids

    async def add_price_observations(self, rows: list[dict[str, Any]]) -> None:
        self.observations.extend(rows)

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
        item_ids = {iid for iid, it in self.items.items() if it["receipt_id"] == receipt_id}
        for iid in item_ids:
            del self.items[iid]
        self.observations = [o for o in self.observations if o.get("receipt_item_id") not in item_ids]
        if row.get("image_path"):
            self.images.pop(row["image_path"], None)
        return True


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

    async def get_user(self, telegram_id: int) -> dict[str, Any] | None:
        res = await self._run(
            lambda: self._client.table("users").select("*").eq("telegram_id", telegram_id).limit(1).execute()
        )
        return res.data[0] if res.data else None

    async def get_or_create_user(self, telegram_id: int) -> tuple[dict[str, Any], bool]:
        existing = await self.get_user(telegram_id)
        if existing:
            return existing, False
        res = await self._run(
            lambda: self._client.table("users")
            .upsert({"telegram_id": telegram_id}, on_conflict="telegram_id")
            .execute()
        )
        return res.data[0], True

    async def set_language(self, telegram_id: int, language: str) -> None:
        await self.get_or_create_user(telegram_id)
        await self._run(
            lambda: self._client.table("users").update({"language": language}).eq("telegram_id", telegram_id).execute()
        )

    async def find_receipt_by_hash(self, user_id: int, image_hash: str) -> ReceiptResult | None:
        res = await self._run(
            lambda: self._client.table("receipts")
            .select("id, image_hash, raw_json, fiscal_status, fiscal_total, qr_raw")
            .eq("user_id", user_id)
            .eq("image_hash", image_hash)
            .limit(1)
            .execute()
        )
        if not res.data:
            return None
        row = res.data[0]
        flags = await self._run(
            lambda: self._client.table("flags").select("type, detail").eq("receipt_id", row["id"]).execute()
        )
        return _result_from_rows(row, flags.data)

    async def upload_image(self, path: str, jpeg_bytes: bytes) -> None:
        await self._run(
            lambda: self._client.storage.from_(self._bucket).upload(
                path, jpeg_bytes, {"content-type": "image/jpeg", "upsert": "true"}
            )
        )

    async def get_or_create_store(self, receipt: Receipt) -> int | None:
        if not receipt.store_name:
            return None
        query = self._client.table("stores").select("id").eq("name", receipt.store_name)
        query = query.eq("tax_id", receipt.tax_id) if receipt.tax_id else query.is_("tax_id", "null")
        res = await self._run(lambda: query.limit(1).execute())
        if res.data:
            return res.data[0]["id"]
        res = await self._run(
            lambda: self._client.table("stores")
            .insert({"name": receipt.store_name, "name_latin": receipt.store_name_latin, "tax_id": receipt.tax_id})
            .execute()
        )
        return res.data[0]["id"]

    async def get_or_create_product(self, spec: ProductSpec) -> int:
        row = {"canonical_name": spec.canonical_name, "unit": spec.unit, "unit_size": spec.unit_size,
               "category": spec.category}
        res = await self._run(
            lambda: self._client.table("products")
            .upsert(row, on_conflict="canonical_name,unit,unit_size")
            .execute()
        )
        return res.data[0]["id"]

    async def price_observations(self, product_ids: list[int], since: datetime) -> dict[int, list[Observation]]:
        out: dict[int, list[Observation]] = {pid: [] for pid in product_ids}
        if not product_ids:
            return out
        res = await self._run(
            lambda: self._client.table("price_observations")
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
        await self._run(lambda: self._client.table("price_observations").insert(payload).execute())

    async def save_receipt(
        self, user_id: int, result: ReceiptResult, image_path: str | None,
        product_ids: list[int | None] | None = None,
    ) -> tuple[int, list[int]]:
        receipt = result.receipt
        assert receipt is not None
        store_id = result.store_id
        row = {
            "user_id": user_id,
            "receipt_kind": receipt.receipt_kind,
            "store_id": store_id,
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
        res = await self._run(lambda: self._client.table("receipts").insert(row).execute())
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
            res = await self._run(lambda: self._client.table("receipt_items").insert(items).execute())
            item_ids = [r["id"] for r in res.data]
        if result.flags:
            flags = [{"receipt_id": receipt_id, "type": f.type.value, "detail": f.detail} for f in result.flags]
            await self._run(lambda: self._client.table("flags").insert(flags).execute())
        return receipt_id, item_ids

    async def set_confirmed(self, user_id: int, receipt_id: int) -> bool:
        res = await self._run(
            lambda: self._client.table("receipts")
            .update({"confirmed": True})
            .eq("id", receipt_id)
            .eq("user_id", user_id)
            .execute()
        )
        return bool(res.data)

    async def delete_receipt(self, user_id: int, receipt_id: int) -> bool:
        res = await self._run(
            lambda: self._client.table("receipts")
            .delete()
            .eq("id", receipt_id)
            .eq("user_id", user_id)
            .execute()
        )
        if not res.data:
            return False
        path = res.data[0].get("image_path")
        if path:
            await self._run(lambda: self._client.storage.from_(self._bucket).remove([path]))
        return True


_repo: Repository | None = None


def get_repository(settings: Settings | None = None) -> Repository:
    global _repo
    if _repo is None:
        settings = settings or get_settings()
        if settings.use_supabase:
            _repo = SupabaseRepository(settings)
            log.info("using Supabase repository")
        else:
            _repo = MemoryRepository()
            log.warning("SUPABASE_URL not set: using in-memory repository (data is lost on restart)")
    return _repo
