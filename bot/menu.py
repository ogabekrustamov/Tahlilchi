"""Main menu: a persistent reply keyboard, so users tap buttons instead of typing commands."""

from __future__ import annotations

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

from bot.i18n import LANGUAGES, t

# Rows of menu buttons (text keys in bot/texts/*.json).
MENU_ROWS = (
    ("menu_narx", "menu_stats"),
    ("menu_dashboard", "menu_help"),
    ("menu_language", "menu_delete"),
)


def main_menu(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t(lang, key)) for key in row] for row in MENU_ROWS],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder=t(lang, "menu_placeholder"),
    )


def button_texts(key: str) -> set[str]:
    """The button's text in every language (the user may switch language later)."""
    return {t(lang, key) for lang in LANGUAGES}


def all_button_texts() -> set[str]:
    return {text for row in MENU_ROWS for key in row for text in button_texts(key)}
