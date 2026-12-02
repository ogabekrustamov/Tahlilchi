import json
from pathlib import Path

from bot.i18n import LANGUAGES, t

TEXTS = Path(__file__).parent.parent / "bot" / "texts"


def test_all_languages_have_the_same_keys():
    keys = {lang: set(json.loads((TEXTS / f"{lang}.json").read_text(encoding="utf-8"))) for lang in LANGUAGES}
    assert keys["uz"] == keys["ru"] == keys["en"]


def test_unknown_language_falls_back_to_uzbek():
    assert t("de", "card_total") == t("uz", "card_total")


def test_format_args():
    assert "3" in t("en", "card_more_items", n=3)
