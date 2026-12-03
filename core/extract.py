"""AI extraction (F4): one vision call to EXTRACT_MODEL -> Receipt.

Uses structured outputs bound to the Receipt schema, so the reply is
validated JSON. Refusals and API failures come back as typed outcomes the
bot can turn into friendly messages.
"""

from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass, field
from enum import StrEnum

import anthropic
from pydantic import ValidationError

from core.config import Settings, get_settings
from core.models import Receipt

log = logging.getLogger(__name__)

REQUEST_TIMEOUT_S = 60.0
MAX_TOKENS = 8000
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM_PROMPT = """\
You extract structured data from photos of shop receipts in Uzbekistan.

Rules:
- Receipts may mix Uzbek Latin, Uzbek Cyrillic and Russian. Keep item and store names exactly as printed. Give store_name_latin as an Uzbek Latin transliteration.
- All amounts are integers in so'm. "125 000,00", "125.000" and "125 000" all mean 125000. Never output decimals for money.
- qty is the printed quantity (pieces, kg or litres; may be fractional for weighed goods).
- Never invent a value. If a field is unreadable or missing, use null (or omit the item) and add the field name to low_confidence_fields (e.g. "total", "datetime", "items[3].unit_price").
- datetime is ISO 8601 in Asia/Tashkent local time, e.g. "2026-12-02T14:35:00+05:00".
- vat is the printed VAT amount (QQS / НДС), not a rate.
- receipt_kind: "fiscal" if it is the fiscal receipt with the tax-portal QR/fiscal sign, "card_slip" for a bank terminal slip (usually total only, no items), "cashier" for an ordinary store receipt, "other" otherwise.
- If QR data is provided and contains a total, still report what is printed on the receipt; the comparison happens later in code.
- If the image is not a shop receipt, set is_receipt to false, items to [] and the other fields to null where allowed.

Reading Uzbek receipts (learned from real receipts):
- The total is the amount actually charged: JAMI, To'lov uchun (jami), TO'LOV UCHUN, ИТОГО, Итого к оплате. If a discount (CHEGIRMA / скидка) is printed separately, still report the charged total; do not subtract it yourself.
- Number formats: "11 000,00", "35'500", "=19580", "1500000.00", "20,890" (comma as thousands separator in a unit price) are all whole so'm.
- Weighed goods: "424g*20,890 = 8 857,00" means qty 0.424 (kg), unit_price 20890 (per kg), line_total 8857.
- Numbers after "QQS", "Shu jumladan QQS", "sh.zh. QQS" or a second number under a line price are VAT amounts, never quantities or prices. If no quantity is printed, qty is 1.
- vat is the receipt's total VAT (QQS JAMI / Jami QQS / Shu jumladan QQS / QQS qiymati); "QQS siz" or "QQSsiz" means 0.
- Ignore promotions, advertising text, cashback notes and the bank card-terminal section (card number, RRN, terminal); they are not items. Item names may be cut off or wrapped onto two lines: join wrapped lines, keep cut names as printed.
- Dates appear as 27-11-26, 01.12.26, 17-11-2026 15:04:58, 2026-12-02 14:02:07 or a DT field 20261201201848 (YYYYMMDDhhmmss). Day comes before month.
- tax_id: the number after STIR, Stir, STIR/JSHSHR or ИНН.
- payment_method: card for Plastik karta, BANK, Naqdsiz, БЕЗНАЛИЧНЫ, PL.KARTA, Uzcard, Humo; cash for Naqd with a non-zero amount.
- If the top of the receipt is torn off, set store fields to null; never guess a store from the layout.
"""


class ExtractionStatus(StrEnum):
    OK = "ok"
    REFUSED = "refused"
    ERROR = "error"


@dataclass
class ExtractionOutcome:
    status: ExtractionStatus
    receipt: Receipt | None = None
    error: str | None = None
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    raw_json: str | None = None
    extra: dict = field(default_factory=dict)


def make_client(settings: Settings | None = None) -> anthropic.AsyncAnthropic:
    settings = settings or get_settings()
    # max_retries=1: "retry once, then reply with a friendly error" (F4).
    return anthropic.AsyncAnthropic(
        api_key=settings.anthropic_api_key or None,
        timeout=REQUEST_TIMEOUT_S,
        max_retries=1,
    )


def build_user_content(jpeg_bytes: bytes, qr_raw: str | None) -> list[dict]:
    return [
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": base64.standard_b64encode(jpeg_bytes).decode("ascii"),
            },
        },
        {
            "type": "text",
            "text": f"QR data: {qr_raw or 'none'}\nExtract this receipt.",
        },
    ]


async def extract_receipt(
    jpeg_bytes: bytes,
    qr_raw: str | None = None,
    *,
    client: anthropic.AsyncAnthropic | None = None,
    settings: Settings | None = None,
) -> ExtractionOutcome:
    settings = settings or get_settings()
    client = client or make_client(settings)

    kwargs: dict = {
        "model": settings.extract_model,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": build_user_content(jpeg_bytes, qr_raw)}],
        "output_format": Receipt,
        "output_config": {"effort": settings.extract_effort},
    }
    if settings.enable_refusal_fallback:
        # On a policy decline the API re-runs the request on a fallback model.
        kwargs["betas"] = [FALLBACK_BETA]
        kwargs["fallbacks"] = "default"

    started = time.monotonic()
    try:
        response = await client.beta.messages.parse(**kwargs)
    except (ValidationError, ValueError) as exc:
        # Output that does not match the schema (e.g. truncated JSON).
        log.warning("extraction output failed validation: %s", exc)
        return ExtractionOutcome(ExtractionStatus.ERROR, error="invalid_output",
                                 latency_s=time.monotonic() - started)
    except anthropic.APIConnectionError as exc:  # includes timeouts
        log.warning("extraction connection error: %s", exc)
        return ExtractionOutcome(ExtractionStatus.ERROR, error="connection",
                                 latency_s=time.monotonic() - started)
    except anthropic.RateLimitError as exc:
        log.warning("extraction rate limited: %s", exc)
        return ExtractionOutcome(ExtractionStatus.ERROR, error="rate_limited",
                                 latency_s=time.monotonic() - started)
    except anthropic.APIStatusError as exc:
        log.error("extraction API error %s: %s", exc.status_code, exc.message)
        return ExtractionOutcome(ExtractionStatus.ERROR, error=f"api_{exc.status_code}",
                                 latency_s=time.monotonic() - started)

    latency = time.monotonic() - started
    usage = response.usage
    outcome_base = {
        "model": response.model,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "latency_s": latency,
    }
    log.info(
        "extract model=%s in=%d out=%d latency=%.2fs stop=%s",
        response.model, usage.input_tokens, usage.output_tokens, latency, response.stop_reason,
    )

    if response.stop_reason == "refusal":
        category = getattr(response.stop_details, "category", None) if response.stop_details else None
        return ExtractionOutcome(ExtractionStatus.REFUSED, error=f"refusal:{category}", **outcome_base)

    if response.stop_reason == "max_tokens":
        return ExtractionOutcome(ExtractionStatus.ERROR, error="max_tokens", **outcome_base)

    receipt = response.parsed_output
    if receipt is None:
        return ExtractionOutcome(ExtractionStatus.ERROR, error="no_output", **outcome_base)

    # Read the text block (thinking blocks may come first), keep raw JSON for the DB.
    raw = next((b.text for b in response.content if b.type == "text"), None)
    return ExtractionOutcome(ExtractionStatus.OK, receipt=receipt, raw_json=raw, **outcome_base)
