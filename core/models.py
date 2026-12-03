"""Pydantic models shared by the pipeline, bot and tests.

All money is integer so'm. Never use floats for money.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

ReceiptKind = Literal["cashier", "fiscal", "card_slip", "other"]
PaymentMethod = Literal["cash", "card", "click", "payme", "uzum", "other"]
ReceiptLanguage = Literal["uz-latn", "uz-cyrl", "ru", "mixed"]


class Item(BaseModel):
    """One line on a receipt, as printed."""

    name: str = Field(description="Item name exactly as printed on the receipt")
    qty: float = Field(description="Quantity (pieces, kg or litres)")
    unit_price: int = Field(description="Price per unit in integer so'm")
    line_total: int = Field(description="Line total in integer so'm")


class Receipt(BaseModel):
    """Structured output of the extraction call (SPEC section 6)."""

    is_receipt: bool = Field(description="False if the image is not a shop receipt")
    receipt_kind: ReceiptKind = Field(
        description="cashier | fiscal | card_slip (bank terminal slip, usually total only) | other"
    )
    store_name: str | None = Field(description="Store name as printed, or null")
    store_name_latin: str | None = Field(description="Store name in Uzbek Latin transliteration, or null")
    tax_id: str | None = Field(description="Store tax ID (STIR/INN), or null")
    datetime: str | None = Field(description="Purchase date and time, ISO 8601, Asia/Tashkent, or null")
    items: list[Item] = Field(description="All purchased items in printed order")
    vat: int | None = Field(description="VAT (QQS/НДС) amount in integer so'm, or null")
    total: int | None = Field(description="Receipt total in integer so'm, or null")
    payment_method: PaymentMethod | None = Field(description="Payment method, or null")
    language: ReceiptLanguage = Field(description="Script/language of the receipt")
    low_confidence_fields: list[str] = Field(
        description="Names of fields that were unreadable or uncertain"
    )
    fiscal_module: str | None = Field(
        description="Fiscal module number as printed after FM / FM ID / FM raqami / TI, e.g. VG544170048028, or null"
    )
    fiscal_receipt_number: str | None = Field(
        description="Receipt number in the fiscal module (Chek raqami / Chek № / RS / #037504), digits only, or null"
    )
    fiscal_sign: str | None = Field(
        description="Fiscal sign as printed after FB / FS / Fiskal belgi / Fiskal imzo, digits only, or null"
    )


class FlagType(StrEnum):
    MATH = "math"
    VAT = "vat"
    FISCAL = "fiscal"
    OVERCHARGE = "overcharge"
    LOW_CONFIDENCE = "low_confidence"
    CROSS_CHECK = "cross_check"


class Flag(BaseModel):
    type: FlagType
    detail: dict[str, Any] = Field(default_factory=dict)


class FiscalStatus(StrEnum):
    NO_QR = "no_qr"
    QR_UNVERIFIED = "qr_unverified"
    VERIFIED = "verified"
    MISMATCH = "mismatch"


class FiscalResult(BaseModel):
    status: FiscalStatus = FiscalStatus.NO_QR
    fiscal_total: int | None = None
    url: str | None = None


class ResultStatus(StrEnum):
    OK = "ok"
    NOT_RECEIPT = "not_receipt"
    REFUSED = "refused"
    ERROR = "error"


class CheaperOption(BaseModel):
    """A cheaper store for one item (F7 "Cheaper at" line)."""

    item_index: int
    store_id: int
    store_name: str
    unit_price: int
    saving: int  # so'm per unit versus what the user paid


class ReceiptResult(BaseModel):
    """What the pipeline hands back to the bot (or any other caller)."""

    status: ResultStatus
    receipt_id: int | None = None
    purchase_id: int | None = None  # set once the receipt is linked to a purchase (F13)
    receipt: Receipt | None = None
    flags: list[Flag] = Field(default_factory=list)
    fiscal: FiscalResult = Field(default_factory=FiscalResult)
    cheaper: list[CheaperOption] = Field(default_factory=list)  # up to 3 items
    qr_raw: str | None = None
    store_id: int | None = None
    image_hash: str | None = None
    cached: bool = False  # True when returned from a previous identical upload
    purchased_at: datetime | None = None
    error: str | None = None
