"""Product normalization (F7): raw item names -> canonical products.

One batched NORMALIZE_MODEL (Haiku) call per receipt with structured
output. Results are cached by raw name, so a name is normalized once
per process. canonical_name is generic Uzbek Latin, lowercase, no brand
(e.g. "sut", "non", "tuxum"), so `/narx sut` matches it directly.
"""

from __future__ import annotations

import logging
import time
from typing import Literal

import anthropic
from pydantic import BaseModel, Field, ValidationError

from core.config import Settings, get_settings
from core.seed_data import SEED_PRODUCTS

log = logging.getLogger(__name__)

Unit = Literal["l", "kg", "pcs"]
Category = Literal["food", "pharmacy", "household", "transport", "other"]

MAX_TOKENS = 4000
REQUEST_TIMEOUT_S = 30.0

SYSTEM_PROMPT_TEMPLATE = """\
You map item names from shop receipts in Uzbekistan to canonical products so prices can be compared across stores.

For each input item return:
- canonical_name: the generic product in Uzbek Latin, lowercase, singular, no brand, no size. Examples: "sut" (milk), "non" (bread), "tuxum" (eggs), "shakar" (sugar), "o'simlik yog'i" (vegetable oil), "guruch" (rice), "un" (flour), "qora choy" (black tea), "ichimlik suvi" (drinking water), "kartoshka", "paratsetamol". Use the same name for the same product from different stores and scripts ("Сут 1л", "Молоко 1л" and "Sut 1 l" are all "sut").
- unit: "l" for liquids, "kg" for goods sold by weight or packed by weight, "pcs" for countable goods.
- unit_size: the pack size in that unit (1 for "1 l", 0.9 for "900 ml", 0.5 for "500 g", 10 for "10 dona" eggs). Use 1 for goods sold loose by weight (price is per kg) and when no size is printed.
- category: food | pharmacy | household | transport | other.
Return exactly one entry per input index. Never invent sizes that are not printed; use 1.

These canonical names already have prices in the database. When an item is one of these products, use the name exactly as written (with unit kg or l and unit_size 1 for loose goods): {seed_names}.
"""
SYSTEM_PROMPT = SYSTEM_PROMPT_TEMPLATE.replace("{seed_names}", ", ".join(f'"{n}"' for n in SEED_PRODUCTS))


class ProductSpec(BaseModel):
    canonical_name: str
    unit: Unit
    unit_size: float
    category: Category

    @property
    def key(self) -> tuple[str, str, float]:
        return (self.canonical_name, self.unit, self.unit_size)


class NormalizedItem(ProductSpec):
    index: int = Field(description="Index of the input item")


class NormalizedBatch(BaseModel):
    items: list[NormalizedItem]


_cache: dict[str, ProductSpec] = {}


def _cache_key(name: str) -> str:
    return " ".join(name.lower().split())


def clear_cache() -> None:
    _cache.clear()


def make_client(settings: Settings | None = None) -> anthropic.AsyncAnthropic:
    settings = settings or get_settings()
    return anthropic.AsyncAnthropic(
        api_key=settings.anthropic_api_key or None, timeout=REQUEST_TIMEOUT_S, max_retries=1
    )


async def normalize_items(
    names: list[str],
    *,
    client: anthropic.AsyncAnthropic | None = None,
    settings: Settings | None = None,
) -> list[ProductSpec | None]:
    """Return one ProductSpec per name (None where normalization failed)."""
    settings = settings or get_settings()
    result: list[ProductSpec | None] = [_cache.get(_cache_key(n)) for n in names]
    missing = [i for i, spec in enumerate(result) if spec is None]
    if not missing:
        return result

    client = client or make_client(settings)
    listing = "\n".join(f"{j}. {names[i]}" for j, i in enumerate(missing))
    started = time.monotonic()
    try:
        response = await client.messages.parse(
            model=settings.normalize_model,
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": f"Items:\n{listing}"}],
            output_format=NormalizedBatch,
            output_config={"effort": "low"},
        )
    except (anthropic.APIError, ValidationError, ValueError) as exc:
        log.warning("normalization failed: %s", exc)
        return result

    log.info(
        "normalize model=%s items=%d in=%d out=%d latency=%.2fs stop=%s",
        response.model, len(missing), response.usage.input_tokens, response.usage.output_tokens,
        time.monotonic() - started, response.stop_reason,
    )
    batch = response.parsed_output
    if response.stop_reason != "end_turn" or batch is None:
        return result

    for entry in batch.items:
        if 0 <= entry.index < len(missing):
            i = missing[entry.index]
            spec = ProductSpec(
                canonical_name=entry.canonical_name.strip().lower(),
                unit=entry.unit,
                unit_size=entry.unit_size if entry.unit_size > 0 else 1,
                category=entry.category,
            )
            result[i] = spec
            _cache[_cache_key(names[i])] = spec
    return result
