import asyncio
import logging
import os
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import TelegramObject
from aiohttp import web

from config import BOT_TOKEN
from database import init_db, register_user
from handlers import manager, search, start
from services.parser import refresh_live_lots

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


class UserTrackingMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user and not user.is_bot:
            full_name = " ".join(p for p in (user.first_name, user.last_name) if p).strip()
            await asyncio.to_thread(register_user, user.id, user.username, full_name)
        return await handler(event, data)


async def periodic_refresh_task() -> None:
    while True:
        await asyncio.sleep(1800)
        try:
            await refresh_live_lots()
        except Exception as e:
            logging.warning(f"Ошибка фонового обновления лотов: {e}")


# Заглушка веб-сервера для Render Free Web Service
async def health_handler(request: web.Request) -> web.Response:
    return web.Response(text="AutoShineImport Bot is running!")


async def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN в переменных окружения")

    await asyncio.to_thread(init_db)
    await refresh_live_lots()

    app = web.Application()
    app.router.add_get("/", health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.info(f"Веб-заглушка запущена на порту {port}")

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.update.outer_middleware(UserTrackingMiddleware())

    dp.include_router(start.router)
    dp.include_router(search.router)
    dp.include_router(manager.router)

    await bot.delete_webhook(drop_pending_updates=True)

    bg_task = asyncio.create_task(periodic_refresh_task())
    logging.info("AutoShineImport Bot (US & Canada) запущен и готов к работе!")
    try:
        await dp.start_polling(bot, allowed_updates=["message", "callback_query"])
    finally:
        bg_task.cancel()
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
