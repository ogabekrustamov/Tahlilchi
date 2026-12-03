"""Entry point: python -m bot.main"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError, TelegramNotFound, TelegramUnauthorizedError
from aiogram.types import BotCommand, MenuButtonCommands, MenuButtonWebApp, WebAppInfo

from bot.i18n import LANGUAGES, t

from bot.handlers import build_router
from core.config import get_settings
from core.db import get_repository


STARTUP_ATTEMPTS = 4


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    if not settings.telegram_bot_token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set (copy .env.example to .env)")
    if not settings.anthropic_api_key:
        logging.warning("ANTHROPIC_API_KEY is not set; the SDK will try other credential sources")

    get_repository(settings)  # fail fast on bad Supabase config
    bot = Bot(settings.telegram_bot_token.strip().strip('"').strip("'"),
              default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    me = None
    for attempt in range(1, STARTUP_ATTEMPTS + 1):
        try:
            me = await bot.get_me()
            break
        except TelegramNetworkError as exc:
            logging.warning("can't reach api.telegram.org (attempt %d/%d): %s", attempt, STARTUP_ATTEMPTS, exc)
            if attempt == STARTUP_ATTEMPTS:
                await bot.session.close()
                sys.exit("Can't reach api.telegram.org. Check your internet connection or VPN, then run again.")
            await asyncio.sleep(3 * attempt)
        except (TelegramNotFound, TelegramUnauthorizedError):
            await bot.session.close()
            sys.exit(
                "Telegram rejected TELEGRAM_BOT_TOKEN. Copy the full token from @BotFather "
                "(looks like 123456789:AA...; no quotes, no spaces, no 'bot' prefix) into .env."
            )
    logging.info("running as @%s", me.username)
    dp = Dispatcher()
    dp.include_router(build_router())
    try:
        # Keep updates sent while the bot was restarting (e.g. during a Railway redeploy).
        await bot.delete_webhook(drop_pending_updates=False)
        await set_commands(bot)
        await set_menu_button(bot)
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


COMMANDS = ("start", "help", "stats", "narx", "dashboard", "consent", "delete")


async def set_commands(bot: Bot) -> None:
    """Command menu in each language (Telegram picks it by the user's app language)."""
    try:
        for lang in LANGUAGES:
            commands = [BotCommand(command=c, description=t(lang, f"cmd_{c}")) for c in COMMANDS]
            await bot.set_my_commands(commands, language_code=None if lang == "uz" else lang)
    except Exception:
        logging.warning("could not set the bot command menu", exc_info=True)


async def set_menu_button(bot: Bot) -> None:
    """The button next to the message field opens the dashboard as a Telegram Mini App (https only)."""
    base = get_settings().dashboard_url.rstrip("/")
    try:
        if base.startswith("https://"):
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="Tahlilchi", web_app=WebAppInfo(url=base))
            )
        else:
            await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception:
        logging.warning("could not set the menu button", exc_info=True)


if __name__ == "__main__":
    asyncio.run(main())
