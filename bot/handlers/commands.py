"""F10 commands: /stats, /narx, /delete, /dashboard (/help lives in start.py)."""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta
from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.card import _qty, money
from bot.handlers.common import user_language
from bot.i18n import t
from bot.keyboards import DeleteMeCb, delete_me_keyboard
from bot.linking import pending_links
from bot.menu import button_texts
from core.config import get_settings
from core.db import DatabaseError, get_repository
from core.prices import WINDOW
from core.stats import cheapest_stores, match_products, month_stats
from core.validate import TASHKENT

log = logging.getLogger(__name__)
router = Router(name="commands")

DASHBOARD_TTL = timedelta(hours=24)
MONTHS = {
    "uz": ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentyabr", "oktyabr",
           "noyabr", "dekabr"],
    "ru": ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
           "ноябрь", "декабрь"],
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"],
}


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    lang = await user_language(message.from_user.id)
    repo = get_repository()
    try:
        user = await repo.get_user(message.from_user.id)
        rows = await repo.user_receipts(user["id"]) if user else []
    except DatabaseError:
        await message.answer(t(lang, "error"))
        return
    now = datetime.now(TASHKENT)
    stats = month_stats(rows, now)
    if stats.receipts == 0 and stats.flagged == 0:
        await message.answer(t(lang, "stats_empty"))
        return
    month = f"{MONTHS.get(lang, MONTHS['en'])[now.month - 1]} {now.year}"
    lines = [
        f"<b>{t(lang, 'stats_title', month=month)}</b>",
        t(lang, "stats_total", total=money(stats.total, lang), n=stats.receipts),
        "",
    ]
    for category, amount in stats.by_category.items():
        lines.append(f"• {t(lang, 'cat_' + category)}: {money(amount, lang)}")
    lines += ["", t(lang, "stats_flagged", n=stats.flagged)]
    await message.answer("\n".join(lines))


class NarxQuery(StatesGroup):
    waiting = State()


# --- menu buttons (bot/menu.py): same actions as the commands ---------------------

@router.message(F.text.in_(button_texts("menu_stats")))
async def btn_stats(message: Message, state: FSMContext) -> None:
    await state.clear()
    await cmd_stats(message)


@router.message(F.text.in_(button_texts("menu_narx")))
async def btn_narx(message: Message, state: FSMContext) -> None:
    lang = await user_language(message.from_user.id)
    await state.set_state(NarxQuery.waiting)
    await message.answer(t(lang, "narx_ask"))


@router.message(F.text.in_(button_texts("menu_dashboard")))
async def btn_dashboard(message: Message, state: FSMContext) -> None:
    await state.clear()
    await cmd_dashboard(message)


@router.message(F.text.in_(button_texts("menu_delete")))
async def btn_delete(message: Message, state: FSMContext) -> None:
    await state.clear()
    await cmd_delete(message)


@router.message(StateFilter(NarxQuery.waiting), F.text & ~F.text.startswith("/"))
async def on_narx_query(message: Message, state: FSMContext) -> None:
    await state.clear()
    await send_prices(message, message.text.strip())


@router.message(Command("narx"))
async def cmd_narx(message: Message, command: CommandObject, state: FSMContext) -> None:
    query = (command.args or "").strip()
    if not query:
        await btn_narx(message, state)   # ask for the product name
        return
    await send_prices(message, query)


async def send_prices(message: Message, query: str) -> None:
    lang = await user_language(message.from_user.id)
    repo = get_repository()
    try:
        products = match_products(await repo.list_products(), query)
        observations = await repo.price_observations([p["id"] for p in products], datetime.now(TASHKENT) - WINDOW)
    except DatabaseError:
        await message.answer(t(lang, "error"))
        return
    # Prices are per pack size, so compare within one size: the one with the most data.
    best = max(products, key=lambda p: len(observations.get(p["id"], [])), default=None)
    stores = cheapest_stores(observations.get(best["id"], [])) if best else []
    if not stores:
        await message.answer(t(lang, "narx_not_found", query=escape(query)))
        return
    size = f"{_qty(float(best['unit_size']))} {best['unit']}"
    lines = [f"<b>{t(lang, 'narx_title', name=escape(best['canonical_name']), size=size)}</b>"]
    for n, store in enumerate(stores, 1):
        lines.append(t(lang, "narx_line", n=n, store=escape(store.store_name), price=money(store.median, lang),
                       obs=store.observations))
    await message.answer("\n".join(lines))


@router.message(Command("delete"))
async def cmd_delete(message: Message) -> None:
    lang = await user_language(message.from_user.id)
    await message.answer(t(lang, "delete_confirm"), reply_markup=delete_me_keyboard(lang))


@router.callback_query(DeleteMeCb.filter())
async def on_delete_me(callback: CallbackQuery, callback_data: DeleteMeCb, state: FSMContext) -> None:
    lang = await user_language(callback.from_user.id)
    if callback_data.answer != "yes":
        await callback.answer()
        if callback.message:
            await callback.message.edit_text(t(lang, "cancelled"))
        return
    try:
        await get_repository().delete_user(callback.from_user.id)
    except DatabaseError:
        await callback.answer(t(lang, "error"), show_alert=True)
        return
    pending_links.clear(callback.from_user.id)
    await state.clear()
    await callback.answer()
    if callback.message:
        # The user row is gone, so this text uses the language they had.
        await callback.message.edit_text(t(lang, "delete_done"))


@router.message(Command("dashboard"))
async def cmd_dashboard(message: Message) -> None:
    lang = await user_language(message.from_user.id)
    base = get_settings().dashboard_url.rstrip("/")
    if not base:
        await message.answer(t(lang, "dashboard_not_configured"))
        return
    token = secrets.token_urlsafe(24)
    repo = get_repository()
    try:
        user, _ = await repo.get_or_create_user(message.from_user.id)
        await repo.create_dashboard_token(user["id"], token, datetime.now(TASHKENT) + DASHBOARD_TTL)
    except DatabaseError:
        await message.answer(t(lang, "error"))
        return
    kb = InlineKeyboardBuilder()
    link = f"{base}/me?t={token}"
    if link.startswith("https://"):
        # Opens inside Telegram as a Mini App (Telegram allows only https here).
        kb.button(text=t(lang, "dashboard_open"), web_app=WebAppInfo(url=link))
    else:  # local http://localhost while developing: a normal link
        kb.button(text=t(lang, "dashboard_open"), url=link)
    await message.answer(t(lang, "dashboard_link"), reply_markup=kb.as_markup())
