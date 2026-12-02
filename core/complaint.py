"""Complaint draft (F9): a short factual complaint the user sends themselves.

The text is written by EXTRACT_MODEL from the receipt data and its flags
(no image). The bot only shows it; it never sends anything on the user's behalf.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

import anthropic

from core.config import Settings, get_settings
from core.models import FiscalResult, Flag, Receipt

log = logging.getLogger(__name__)

MAX_TOKENS = 4000
REQUEST_TIMEOUT_S = 45.0
FALLBACK_BETA = "server-side-fallback-2026-07-01"

LANGUAGE_NAMES = {"uz": "Uzbek (Latin script)", "ru": "Russian"}

SYSTEM_PROMPT = """\
You write short consumer complaints for shoppers in Uzbekistan, addressed to the consumer-protection agency or the tax authority.

Rules:
- Write in {language}. Plain text, no Markdown.
- Use only the facts in the JSON you are given. Never invent amounts, dates, names or laws. If a fact is null, leave it out.
- Include: store name, store tax ID (STIR/INN) if known, purchase date and time, receipt total, and each problem with the concrete numbers from the flags.
- Explain each problem in one plain sentence (e.g. "the fiscal receipt shows 120 000 so'm but I was charged 125 000 so'm").
- End with a polite request to check the store and take appropriate action.
- Leave placeholders in square brackets for the sender's name and phone number.
- At most 150 words. Amounts as "125 000 so'm".
- Output only the complaint text.
"""

FLAG_EXPLANATIONS = {
    "math": "the item lines do not add up (see detail)",
    "vat": "the printed VAT does not match 12% VAT included in the total",
    "fiscal": "fiscal receipt problem: missing QR code or the tax portal shows different data",
    "overcharge": "price far above the median price at other stores",
    "cross_check": "receipts of the same purchase do not match each other",
}


@dataclass
class ComplaintOutcome:
    text: str | None
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


def complaint_language(user_language: str) -> str:
    return user_language if user_language in LANGUAGE_NAMES else "uz"


def build_facts(receipt: Receipt, flags: list[Flag], fiscal: FiscalResult | None = None) -> dict:
    """Deterministic, minimal facts for the model (no user data)."""
    problems = [
        {"type": f.type.value, "meaning": FLAG_EXPLANATIONS.get(f.type.value), "detail": f.detail}
        for f in flags
        if f.type.value != "low_confidence"
    ]
    return {
        "store_name": receipt.store_name,
        "store_name_latin": receipt.store_name_latin,
        "tax_id": receipt.tax_id,
        "purchased_at": receipt.datetime,
        "total": receipt.total,
        "vat": receipt.vat,
        "payment_method": receipt.payment_method,
        "fiscal_status": fiscal.status.value if fiscal else None,
        "fiscal_total": fiscal.fiscal_total if fiscal else None,
        "problems": problems,
    }


async def draft_complaint(
    receipt: Receipt,
    flags: list[Flag],
    user_language: str,
    fiscal: FiscalResult | None = None,
    *,
    client: anthropic.AsyncAnthropic | None = None,
    settings: Settings | None = None,
) -> ComplaintOutcome:
    settings = settings or get_settings()
    facts = build_facts(receipt, flags, fiscal)
    if not facts["problems"]:
        return ComplaintOutcome(text=None, error="no_flags")

    lang = complaint_language(user_language)
    client = client or anthropic.AsyncAnthropic(
        api_key=settings.anthropic_api_key or None, timeout=REQUEST_TIMEOUT_S, max_retries=1
    )
    kwargs: dict = {
        "model": settings.extract_model,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM_PROMPT.format(language=LANGUAGE_NAMES[lang]),
        "messages": [{"role": "user", "content": json.dumps(facts, ensure_ascii=False)}],
        "output_config": {"effort": "low"},
    }
    if settings.enable_refusal_fallback:
        kwargs["betas"] = [FALLBACK_BETA]
        kwargs["fallbacks"] = "default"

    started = time.monotonic()
    try:
        response = await client.beta.messages.create(**kwargs)
    except anthropic.APIConnectionError as exc:
        log.warning("complaint connection error: %s", exc)
        return ComplaintOutcome(text=None, error="connection")
    except anthropic.APIStatusError as exc:
        log.error("complaint API error %s: %s", exc.status_code, exc.message)
        return ComplaintOutcome(text=None, error=f"api_{exc.status_code}")

    usage = response.usage
    log.info("complaint model=%s in=%d out=%d latency=%.2fs stop=%s", response.model,
             usage.input_tokens, usage.output_tokens, time.monotonic() - started, response.stop_reason)
    if response.stop_reason == "refusal":
        return ComplaintOutcome(text=None, error="refusal", input_tokens=usage.input_tokens,
                                output_tokens=usage.output_tokens)
    text = "\n".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        return ComplaintOutcome(text=None, error="empty")
    return ComplaintOutcome(text=text, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)
