"""F1: /start, language choice, /help, and the training-data consent (/consent)."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.handlers.common import user_language
from bot.i18n import LANGUAGES, t
from bot.keyboards import ConsentCb, LanguageCb, consent_keyboard, language_keyboard
from bot.menu import button_texts, main_menu
from core.db import DatabaseError, get_repository

router = Router(name="start")


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    try:
        await get_repository().get_or_create_user(message.from_user.id)
    except DatabaseError:
        await message.answer(t("uz", "error"))
        return
    await message.answer(t("uz", "choose_language"), reply_markup=language_keyboard())


@router.callback_query(LanguageCb.filter(F.code.in_(LANGUAGES)))
async def on_language(callback: CallbackQuery, callback_data: LanguageCb) -> None:
    lang = callback_data.code
    try:
        await get_repository().set_language(callback.from_user.id, lang)
    except DatabaseError:
        await callback.answer(t(lang, "error"), show_alert=True)
        return
    await callback.answer()
    if callback.message:
        await callback.message.edit_text(t(lang, "welcome"))
        # A reply keyboard can't be attached by editing, so the menu comes in a new message.
        await callback.message.answer(t(lang, "menu_ready"), reply_markup=main_menu(lang))
        await callback.message.answer(t(lang, "consent_ask"), reply_markup=consent_keyboard(lang))


@router.message(Command("consent"))
async def cmd_consent(message: Message) -> None:
    lang = await user_language(message.from_user.id)
    try:
        user = await get_repository().get_user(message.from_user.id)
    except DatabaseError:
        user = None
    status = "consent_status_yes" if user and user.get("training_consent") else "consent_status_no"
    await message.answer(f"{t(lang, status)}\n\n{t(lang, 'consent_ask')}", reply_markup=consent_keyboard(lang))


@router.callback_query(ConsentCb.filter())
async def on_consent(callback: CallbackQuery, callback_data: ConsentCb) -> None:
    lang = await user_language(callback.from_user.id)
    agreed = callback_data.answer == "yes"
    try:
        await get_repository().set_training_consent(callback.from_user.id, agreed)
    except DatabaseError:
        await callback.answer(t(lang, "error"), show_alert=True)
        return
    await callback.answer()
    if callback.message:
        await callback.message.edit_text(t(lang, "consent_saved_yes" if agreed else "consent_saved_no"))


@router.message(Command("help"))
@router.message(F.text.in_(button_texts("menu_help")))
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    lang = await user_language(message.from_user.id)
    await message.answer(t(lang, "help"), reply_markup=main_menu(lang))


@router.message(F.text.in_(button_texts("menu_language")))
async def btn_language(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(t("uz", "choose_language"), reply_markup=language_keyboard())
