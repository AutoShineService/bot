import asyncio
import html
import logging
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from config import ADMIN_ID, MANAGER_USERNAME, NOTIFY_IDS, NOTIFY_USERNAMES
from database import get_bot_stats

router = Router(name="manager")
logger = logging.getLogger(__name__)


def _is_manager(message: Message) -> bool:
    user = message.from_user
    if not user:
        return False
    if ADMIN_ID and user.id == ADMIN_ID:
        return True
    if user.id in NOTIFY_IDS:
        return True
    username = (user.username or "").strip().lstrip("@").lower()
    return bool(username and username in NOTIFY_USERNAMES)


async def notify_managers(bot: Any, text: str) -> None:
    targets = set(NOTIFY_IDS)
    if ADMIN_ID:
        targets.add(ADMIN_ID)
    for chat_id in targets:
        try:
            await bot.send_message(chat_id, text)
        except Exception:
            logger.debug(
                "Не удалось отправить уведомление менеджеру %s",
                chat_id,
                exc_info=True
            )


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if not _is_manager(message):
        return
    stats = await asyncio.to_thread(get_bot_stats)
    if not isinstance(stats, dict):
        stats = {}
    lines = [
        "<b>📊 Статистика AutoShineImport</b>",
        f"• Користувачів: <b>{stats.get('users', 0)}</b>",
        f"• Запитів у стеженні: <b>{stats.get('watches', 0)}</b>",
        f"• Збережених лотів: <b>{stats.get('favorites', 0)}</b>",
        f"• Менеджер: @{html.escape(MANAGER_USERNAME)}",
    ]
    await message.answer("\n".join(lines))


@router.message(F.text == "/manager_ping")
async def cmd_manager_ping(message: Message) -> None:
    if not _is_manager(message):
        return
    await message.answer("pong")
