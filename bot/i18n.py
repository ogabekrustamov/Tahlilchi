"""Tiny i18n helper over bot/texts/{uz,ru,en}.json."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

LANGUAGES = ("uz", "ru", "en")
DEFAULT_LANGUAGE = "uz"
_TEXTS_DIR = Path(__file__).parent / "texts"


@lru_cache
def _load(lang: str) -> dict[str, str]:
    return json.loads((_TEXTS_DIR / f"{lang}.json").read_text(encoding="utf-8"))


def t(lang: str | None, key: str, **kwargs: object) -> str:
    lang = lang if lang in LANGUAGES else DEFAULT_LANGUAGE
    text = _load(lang).get(key) or _load(DEFAULT_LANGUAGE).get(key) or key
    return text.format(**kwargs) if kwargs else text
