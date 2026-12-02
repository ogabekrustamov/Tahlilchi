from aiogram import Router

from bot.handlers import callbacks, photo, start


def build_router() -> Router:
    router = Router()
    router.include_routers(start.router, photo.router, callbacks.router)
    return router
