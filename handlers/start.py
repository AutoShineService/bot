import asyncio

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from config import MANAGER_USERNAME
from database import add_watch, get_lot_by_number, list_watches, remove_watch, upsert_user
from handlers.search import parser, send_lot_card

router = Router(name="start")


class SearchInputStates(StatesGroup):
    waiting_lot_or_vin = State()
    waiting_watch_query = State()


def main_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        resize_keyboard=True,
        keyboard=[
            [
                KeyboardButton(text="🚗 Шукати авто"),
                KeyboardButton(text="🧮 Калькулятор розмитнення"),
            ],
            [
                KeyboardButton(text="🔍 Перевірка VIN / Лоту"),
                KeyboardButton(text="⭐ Обране"),
            ],
            [
                KeyboardButton(text="🔥 Гарячі лоти дня"),
                KeyboardButton(text="ℹ️ Як ми працюємо"),
            ],
            [
                KeyboardButton(text="👨‍💼 Зв'язатися з менеджером"),
            ],
        ],
    )


def _manager_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✍️ Написати менеджеру", url=f"https://t.me/{MANAGER_USERNAME}")]
        ]
    )


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if user:
        await asyncio.to_thread(upsert_user, user.id, user.username, user.full_name)

    await message.answer(
        "Вітаю в <b>AutoShineImport</b>! Оберіть дію в меню нижче або надішліть номер лоту "
        "(наприклад, <code>/lot 80964546</code>).",
        reply_markup=main_reply_keyboard(),
    )


@router.message(F.text == "🚗 Шукати авто")
async def btn_search_car(message: Message, state: FSMContext) -> None:
    await state.set_state(SearchInputStates.waiting_lot_or_vin)
    await message.answer(
        "Надішліть номер лоту або посилання Copart (наприклад, <code>80964546</code>)."
    )


@router.message(F.text == "🔍 Перевірка VIN / Лоту")
async def btn_check_vin_lot(message: Message, state: FSMContext) -> None:
    await state.set_state(SearchInputStates.waiting_lot_or_vin)
    await message.answer(
        "Введіть номер лоту Copart або посилання на картку авто для перевірки."
    )


@router.message(F.text == "🧮 Калькулятор розмитнення")
async def btn_calculator(message: Message) -> None:
    await message.answer(
        "Щоб порахувати лот, надішліть <code>/lot &lt;номер&gt;</code> і натисніть "
        "<b>🧮 Розрахувати</b> під карткою авто."
    )


@router.message(F.text == "⭐ Обране")
async def btn_favorites(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    watches = await asyncio.to_thread(list_watches, user.id)
    if not watches:
        await message.answer(
            "Список обраного порожній. Додати запит: <code>/watch &lt;лот або модель&gt;</code>."
        )
        return

    lines = ["<b>⭐ Ваші підписки / обране:</b>"]
    for watch_id, query_text in watches[:15]:
        cached_lot = await asyncio.to_thread(get_lot_by_number, query_text)
        extra = f" — {cached_lot.get('title')}" if cached_lot and cached_lot.get("title") else ""
        lines.append(f"• <code>#{watch_id}</code>: {query_text}{extra}")
    await message.answer("\n".join(lines))


@router.message(F.text == "🔥 Гарячі лоти дня")
async def btn_hot_lots(message: Message) -> None:
    await message.answer(
        "Введіть номер лоту Copart через <code>/lot &lt;номер&gt;</code> або просто надішліть посилання."
    )


@router.message(F.text == "ℹ️ Як ми працюємо")
async def btn_how_we_work(message: Message) -> None:
    await message.answer(
        "1. Підбираємо авто на Copart / IAAI.\n"
        "2. Перевіряємо лот, фото та історію.\n"
        "3. Рахуємо доставку, аукціонні збори та розмитнення.\n"
        "4. Супроводжуємо до передачі авто в Україні."
    )


@router.message(F.text == "👨‍💼 Зв'язатися з менеджером")
async def btn_manager(message: Message) -> None:
    await message.answer(
        f"Менеджер: @{MANAGER_USERNAME}",
        reply_markup=_manager_markup(),
    )


@router.message(SearchInputStates.waiting_lot_or_vin)
async def process_lot_input(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    lot_id, domain = parser.extract_lot_number(raw)
    if not lot_id:
        await message.answer(
            "Не вдалося розпізнати номер лоту. Введіть 7–10 цифр або посилання Copart."
        )
        return

    await state.clear()
    status_msg = await message.answer("🔎 Шукаю лот та фото...")
    try:
        lot = await asyncio.wait_for(parser.fetch_copart_lot(lot_id, domain=domain), timeout=8.0)
    except Exception:
        lot = None

    try:
        await status_msg.delete()
    except Exception:
        pass

    if not lot:
        await message.answer(
            f"Не вдалося отримати дані лоту <code>{lot_id}</code>. Спробуйте ще раз або відкрийте на Copart."
        )
        return

    await send_lot_card(message, lot)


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
