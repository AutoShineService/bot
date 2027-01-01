import asyncio
import logging
import os

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN
from database import init_db
from handlers.manager import router as manager_router
from handlers.search import router as search_router
from handlers.start import router as start_router
from services.parser import parser

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

_POLLING_STARTED = False


async def _health_handler(_request: web.Request) -> web.Response:
    return web.Response(text="OK")


async def start_health_server() -> web.AppRunner:
    port = int(os.getenv("PORT", "10000"))
    app = web.Application()
    app.router.add_get("/", _health_handler)
    app.router.add_get("/health", _health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info("Health web server listening on 0.0.0.0:%s", port)
    return runner


async def main() -> None:
    global _POLLING_STARTED
    if _POLLING_STARTED:
        logger.warning("Polling уже запущен в этом процессе — повторный запуск пропущен")
        return
    _POLLING_STARTED = True

    await asyncio.to_thread(init_db)

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())

    dp.include_router(start_router)
    dp.include_router(search_router)
    dp.include_router(manager_router)

    runner = await start_health_server()
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await asyncio.sleep(2)
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
            handle_signals=False,
        )
    finally:
        _POLLING_STARTED = False
        await parser.aclose()
        await bot.session.close()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
