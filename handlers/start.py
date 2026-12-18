import asyncio

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import MANAGER_USERNAME
from database import add_watch, get_lot_by_number, list_watches, remove_watch, upsert_user

router = Router(name="start")


def _main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔎 Пошук лоту", callback_data="menu:search_help"),
                InlineKeyboardButton(text="📌 Підписки", callback_data="menu:watches"),
            ],
            [
                InlineKeyboardButton(text="👤 Менеджер", url=f"https://t.me/{MANAGER_USERNAME}"),
            ],
        ]
    )


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    user = message.from_user
    if user:
        await asyncio.to_thread(upsert_user, user.id, user.username, user.full_name)

    await message.answer(
        "Вітаю! Надішліть номер лоту або посилання Copart (наприклад, <code>/lot 80964546</code>) "
        "або скористайтесь меню нижче.",
        reply_markup=_main_keyboard(),
    )


@router.callback_query(F.data == "menu:search_help")
async def cb_search_help(callback: CallbackQuery) -> None:
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Введіть команду <code>/lot &lt;номер або посилання&gt;</code>.\n"
            "Для підписки на запит: <code>/watch &lt;текст або лот&gt;</code>."
        )


@router.callback_query(F.data == "menu:watches")
async def cb_watches(callback: CallbackQuery) -> None:
    user = callback.from_user
    await callback.answer()
    if not user or not callback.message:
        return

    watches = await asyncio.to_thread(list_watches, user.id)
    if not watches:
        await callback.message.answer("У вас поки немає активних підписок.")
        return

    lines = ["<b>Ваші підписки:</b>"]
    for watch_id, query_text in watches[:15]:
        cached_lot = await asyncio.to_thread(get_lot_by_number, query_text)
        extra = f" — {cached_lot.get('title')}" if cached_lot and cached_lot.get("title") else ""
        lines.append(f"• <code>#{watch_id}</code>: {query_text}{extra}")

    await callback.message.answer("\n".join(lines))


@router.message(F.text.startswith("/watch "))
async def cmd_watch(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    query = (message.text or "").split(maxsplit=1)[1].strip()
    if not query:
        await message.answer("Вкажіть текст або номер лоту після <code>/watch</code>.")
        return
    watch_id = await asyncio.to_thread(add_watch, user.id, query)
    await message.answer(f"Підписку <code>#{watch_id}</code> додано: <b>{query}</b>")


@router.message(F.text.startswith("/unwatch "))
async def cmd_unwatch(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    raw_id = (message.text or "").split(maxsplit=1)[1].strip()
    if not raw_id.isdigit():
        await message.answer("Вкажіть числовий ID підписки, наприклад: <code>/unwatch 1</code>")
        return
    removed = await asyncio.to_thread(remove_watch, int(raw_id), user.id)
    if removed:
        await message.answer(f"Підписку <code>#{raw_id}</code> видалено.")
    else:
        await message.answer("Підписку не знайдено.")
