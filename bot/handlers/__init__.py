from aiogram import Router

from bot.handlers import callbacks, commands, edit, errors, photo, start


def build_router() -> Router:
    router = Router()
    # edit must come before photo: photo's catch-all text handler would eat the new total.
    router.include_routers(errors.router, start.router, commands.router, edit.router, photo.router,
                           callbacks.router)
    return router
