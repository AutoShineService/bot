import asyncio
import logging
import os

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, ErrorEvent

from config import BOT_TOKEN
from database import init_db
from handlers import manager, search, start
from services.parser import parser
from texts import GENERIC_ERROR_TEXT

logger = logging.getLogger(__name__)


async def _health_handler(_request: web.Request) -> web.Response:
    return web.Response(status=200, text="OK")


async def _start_web_server() -> web.AppRunner:
    port = int(os.getenv("PORT", "10000"))
    app = web.Application()
    app.router.add_get("/", _health_handler)
    app.router.add_get("/health", _health_handler)

    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=port)
    await site.start()
    logger.info("Health web server listening on 0.0.0.0:%s", port)
    return runner


async def _on_error(event: ErrorEvent) -> bool:
    logger.error("Необроблена помилка: %s", event.exception, exc_info=event.exception)
    update = event.update
    try:
        if update.callback_query:
            await update.callback_query.answer("Сталася помилка. Спробуйте ще раз.", show_alert=True)
        elif update.message:
            await update.message.answer(GENERIC_ERROR_TEXT)
    except Exception:
        pass
    return True


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not set in environment or .env")

    await asyncio.to_thread(init_db)
    runner = await _start_web_server()

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(manager.router)
    dp.include_router(start.router)
    dp.include_router(search.router)
    dp.errors.register(_on_error)

    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Головне меню"),
                BotCommand(command="lot", description="Картка лоту Copart"),
                BotCommand(command="help", description="Допомога"),
                BotCommand(command="cancel", description="Скасувати дію"),
            ]
        )
    except Exception:
        logger.warning("Не вдалося встановити список команд", exc_info=True)

    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
        )
    finally:
        await parser.aclose()
        await bot.session.close()
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped")
