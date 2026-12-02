"""Entry point: python -m bot.main"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNotFound, TelegramUnauthorizedError

from bot.handlers import build_router
from core.config import get_settings
from core.db import get_repository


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
    try:
        me = await bot.get_me()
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
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
