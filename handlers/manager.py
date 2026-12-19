import asyncio
import html
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

from config import ADMIN_ID, MANAGER_USERNAME, NOTIFY_IDS, NOTIFY_USERNAMES
from database import get_all_user_ids, get_bot_stats, get_favorites_overview, get_recent_users

router = Router(name="manager")
logger = logging.getLogger(__name__)


class BroadcastStates(StatesGroup):
    waiting_text = State()


def _is_manager(user_id: int | None, username: str | None) -> bool:
    if user_id and (user_id == ADMIN_ID or user_id in NOTIFY_IDS):
        return True
    clean = (username or "").lstrip("@").strip().lower()
    return bool(clean and clean in NOTIFY_USERNAMES)


def _manager_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="mgr:stats"),
                InlineKeyboardButton(text="📣 Розсилка", callback_data="mgr:broadcast"),
            ],
            [
                InlineKeyboardButton(text="⭐ Обране та хто взяв", callback_data="mgr:favs"),
                InlineKeyboardButton(text="👥 Відвідувачі", callback_data="mgr:users"),
            ],
            [InlineKeyboardButton(text="❌ Закрити", callback_data="mgr:close")],
        ]
    )


def _stats_text(stats: dict[str, int]) -> str:
    return (
        "<b>Панель менеджера</b>\n\n"
        f"👥 Користувачів: <b>{stats.get('users', 0)}</b>\n"
        f"🔔 Збережених запитів: <b>{stats.get('watches', 0)}</b>\n"
        f"⭐ Записів в обраному: <b>{stats.get('favorites', 0)}</b>\n"
        f"⚡ Лотів у кеші: <b>{stats.get('cached_lots', 0)}</b>\n"
        f"👤 Менеджер: @{html.escape(MANAGER_USERNAME)}"
    )


async def _show(callback: CallbackQuery, text: str) -> None:
    if not callback.message:
        return
    try:
        await callback.message.edit_text(text[:4000], reply_markup=_manager_keyboard())
    except Exception:
        await callback.message.answer(text[:4000], reply_markup=_manager_keyboard())


@router.message(Command("admin", "manager", "stats"))
async def cmd_manager_panel(message: Message) -> None:
    user = message.from_user
    if not user or not _is_manager(user.id, user.username):
        await message.answer("⛔ Недостатньо прав для доступу до панелі менеджера.")
        return
    stats = await asyncio.to_thread(get_bot_stats)
    await message.answer(_stats_text(stats), reply_markup=_manager_keyboard())


@router.callback_query(F.data.startswith("mgr:"))
async def cb_manager(callback: CallbackQuery, state: FSMContext) -> None:
    user = callback.from_user
    if not _is_manager(user.id, user.username):
        await callback.answer("Немає доступу", show_alert=True)
        return

    action = (callback.data or "").split(":", 1)[1]

    if action == "close":
        await state.clear()
        await callback.answer()
        if callback.message:
            try:
                await callback.message.delete()
            except Exception:
                pass
        return

    if action == "broadcast":
        await state.set_state(BroadcastStates.waiting_text)
        await callback.answer()
        if callback.message:
            await callback.message.answer(
                "Надішліть текст розсилки одним повідомленням (підтримується HTML).\n"
                "Для скасування — <code>/cancel</code>."
            )
        return

    if action == "stats":
        stats = await asyncio.to_thread(get_bot_stats)
        await callback.answer("Оновлено")
        await _show(callback, _stats_text(stats))
        return

    if action == "favs":
        rows = await asyncio.to_thread(get_favorites_overview, 15)
        await callback.answer()
        if not rows:
            await _show(callback, "⭐ В обраному поки нічого немає.")
            return
        lines = ["<b>⭐ Обране користувачів</b>\n"]
        for r in rows:
            lines.append(
                f"• <code>{html.escape(str(r['lot_key']))}</code> — {html.escape(str(r['title']))[:60]}\n"
                f"  Додали ({r['cnt']}): {html.escape(str(r['users'] or '—'))[:120]}"
            )
        await _show(callback, "\n".join(lines))
        return

    if action == "users":
        rows = await asyncio.to_thread(get_recent_users, 20)
        await callback.answer()
        if not rows:
            await _show(callback, "👥 Відвідувачів поки немає.")
            return
        lines = ["<b>👥 Останні відвідувачі</b>\n"]
        for r in rows:
            name = f"@{r['username']}" if r.get("username") else (r.get("full_name") or "—")
            lines.append(f"• {html.escape(str(name))} · <code>{r['user_id']}</code>")
        await _show(callback, "\n".join(lines))
        return

    await callback.answer()


@router.message(Command("cancel"), BroadcastStates.waiting_text)
async def cmd_cancel_broadcast(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Розсилку скасовано.")


async def _send_one(bot: Bot, uid: int, text: str) -> bool:
    options = LinkPreviewOptions(is_disabled=True)
    for attempt in range(2):
        try:
            await bot.send_message(chat_id=uid, text=text, link_preview_options=options)
            return True
        except TelegramRetryAfter as exc:
            if attempt == 0:
                await asyncio.sleep(exc.retry_after + 1)
                continue
            logger.warning("Broadcast: flood limit for user %s", uid)
        except Exception as exc:
            logger.warning("Broadcast failed for user %s: %s", uid, exc)
        break
    return False


async def _run_broadcast(message: Message, text: str) -> None:
    user_ids = await asyncio.to_thread(get_all_user_ids)
    if not user_ids:
        await message.answer("У базі поки немає користувачів для розсилки.")
        return

    progress = await message.answer(f"📣 Запускаю розсилку по {len(user_ids)} користувачах...")
    sent = failed = 0
    for uid in user_ids:
        if await _send_one(message.bot, uid, text):
            sent += 1
        else:
            failed += 1
        await asyncio.sleep(0.05)

    try:
        await progress.delete()
    except Exception:
        pass
    await message.answer(f"✅ Розсилку завершено.\nДоставлено: <b>{sent}</b>\nПомилок: <b>{failed}</b>")


@router.message(BroadcastStates.waiting_text, F.text, ~F.text.startswith("/"))
async def process_broadcast_text(message: Message, state: FSMContext) -> None:
    user = message.from_user
    if not user or not _is_manager(user.id, user.username):
        await state.clear()
        return
    text = (message.html_text or message.text or "").strip()
    await state.clear()
    if not text:
        await message.answer("Порожнє повідомлення, розсилку скасовано.")
        return
    await _run_broadcast(message, text)


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message) -> None:
    user = message.from_user
    if not user or not _is_manager(user.id, user.username):
        await message.answer("⛔ Недостатньо прав.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Використання: <code>/broadcast Текст повідомлення</code>")
        return
    await _run_broadcast(message, parts[1].strip())
