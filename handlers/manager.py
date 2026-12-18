import asyncio
import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMIN_ID, MANAGER_USERNAME, NOTIFY_IDS, NOTIFY_USERNAMES
from database import get_all_user_ids, get_bot_stats

router = Router(name="manager")
logger = logging.getLogger(__name__)


class BroadcastStates(StatesGroup):
    waiting_text = State()


def _is_manager(user_id: int | None, username: str | None) -> bool:
    if user_id and (user_id == ADMIN_ID or user_id in NOTIFY_IDS):
        return True
    clean_username = (username or "").lstrip("@").strip().lower()
    return bool(clean_username and clean_username in NOTIFY_USERNAMES)


def _manager_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="mgr:stats"),
                InlineKeyboardButton(text="📣 Рассылка", callback_data="mgr:broadcast"),
            ],
            [InlineKeyboardButton(text="❌ Закрыть", callback_data="mgr:close")],
        ]
    )


def _format_stats_text(stats: dict[str, int]) -> str:
    return (
        "<b>Панель менеджера</b>\n\n"
        f"👥 Пользователей: <b>{stats.get('users', 0)}</b>\n"
        f"🔔 Подписок (watches): <b>{stats.get('watches', 0)}</b>\n"
        f"⚡ Лотов в кэше: <b>{stats.get('cached_lots', 0)}</b>\n"
        f"👤 Менеджер: @{MANAGER_USERNAME}"
    )


@router.message(Command("admin", "manager", "stats"))
async def cmd_manager_panel(message: Message) -> None:
    user = message.from_user
    if not user or not _is_manager(user.id, user.username):
        await message.answer("⛔ Недостаточно прав для доступа к панели менеджера.")
        return

    stats = await asyncio.to_thread(get_bot_stats)
    await message.answer(_format_stats_text(stats), reply_markup=_manager_keyboard())


@router.callback_query(F.data == "mgr:stats")
async def cb_manager_stats(callback: CallbackQuery) -> None:
    user = callback.from_user
    if not _is_manager(user.id, user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return

    stats = await asyncio.to_thread(get_bot_stats)
    await callback.answer("Обновлено")
    if callback.message:
        try:
            await callback.message.edit_text(
                _format_stats_text(stats),
                reply_markup=_manager_keyboard(),
            )
        except Exception:
            await callback.message.answer(_format_stats_text(stats), reply_markup=_manager_keyboard())


@router.callback_query(F.data == "mgr:broadcast")
async def cb_manager_broadcast(callback: CallbackQuery, state: FSMContext) -> None:
    user = callback.from_user
    if not _is_manager(user.id, user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await state.set_state(BroadcastStates.waiting_text)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Отправьте текст рассылки одним сообщением (поддерживается HTML).\n"
            "Для отмены введите <code>/cancel</code>."
        )


@router.callback_query(F.data == "mgr:close")
async def cb_manager_close(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    if callback.message:
        try:
            await callback.message.delete()
        except Exception:
            pass


@router.message(Command("cancel"))
async def cmd_cancel_broadcast(message: Message, state: FSMContext) -> None:
    current = await state.get_state()
    if current is None:
        return
    await state.clear()
    await message.answer("Рассылка отменена.")


async def _run_broadcast(message: Message, text: str) -> None:
    user_ids = await asyncio.to_thread(get_all_user_ids)
    if not user_ids:
        await message.answer("В базе пока нет пользователей для рассылки.")
        return

    progress_msg = await message.answer(f"📣 Запускаю рассылку по {len(user_ids)} пользователям...")
    sent = 0
    failed = 0

    for uid in user_ids:
        try:
            await message.bot.send_message(chat_id=uid, text=text, disable_web_page_preview=True)
            sent += 1
        except Exception as exc:
            failed += 1
            logger.warning("Broadcast failed for user %s: %s", uid, exc)
        await asyncio.sleep(0.05)

    try:
        await progress_msg.delete()
    except Exception:
        pass

    await message.answer(
        f"✅ Рассылка завершена.\n"
        f"Доставлено: <b>{sent}</b>\n"
        f"Ошибок: <b>{failed}</b>"
    )


@router.message(BroadcastStates.waiting_text)
async def process_broadcast_text(message: Message, state: FSMContext) -> None:
    user = message.from_user
    if not user or not _is_manager(user.id, user.username):
        await state.clear()
        return

    text = (message.html_text or message.text or "").strip()
    await state.clear()
    if not text:
        await message.answer("Пустое сообщение, рассылка отменена.")
        return

    await _run_broadcast(message, text)


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message) -> None:
    user = message.from_user
    if not user or not _is_manager(user.id, user.username):
        await message.answer("⛔ Недостаточно прав.")
        return

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Использование: <code>/broadcast Текст сообщения</code>")
        return

    await _run_broadcast(message, parts[1].strip())
