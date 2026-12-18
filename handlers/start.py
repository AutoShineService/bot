import asyncio
import logging

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from config import MANAGER_USERNAME, NOTIFY_IDS
from database import add_watch, get_lot_by_number, list_watches, remove_watch, upsert_user
from handlers.search import parser, send_lot_card

router = Router(name="start")
logger = logging.getLogger(__name__)

POPULAR_MAKES: list[str] = [
    "AUDI", "BMW", "CHEVROLET",
    "FORD", "HONDA", "HYUNDAI",
    "JEEP", "KIA", "LEXUS",
    "MAZDA", "MERCEDES-BENZ", "MITSUBISHI",
    "NISSAN", "SUBARU", "TESLA",
    "TOYOTA", "VOLKSWAGEN", "VOLVO",
]

MODELS_BY_MAKE: dict[str, list[str]] = {
    "LEXUS": ["CT", "ES", "GS", "GX", "GX 550", "IS", "LS", "LX", "NX", "NX 200T", "RX", "RX 350"],
    "TOYOTA": ["CAMRY", "COROLLA", "RAV4", "HIGHLANDER", "PRIUS", "C-HR", "TACOMA", "TUNDRA"],
    "BMW": ["X3", "X5", "328I", "330I", "530I", "540I", "X1", "X7"],
    "AUDI": ["A4", "A6", "Q5", "Q7", "Q3", "A5", "E-TRON"],
    "MERCEDES-BENZ": ["C 300", "E 350", "GLC 300", "GLE 350", "GLA 250", "S 550"],
    "MAZDA": ["CX-5", "CX-9", "MAZDA3", "MAZDA6", "CX-30"],
    "VOLKSWAGEN": ["JETTA", "TIGUAN", "PASSAT", "ATLAS", "GOLF", "ID.4"],
    "HYUNDAI": ["ELANTRA", "TUCSON", "SONATA", "SANTA FE", "KONA"],
    "KIA": ["FORTE", "OPTOMA", "SPORTAGE", "SORENTO", "K5"],
    "HONDA": ["CIVIC", "ACCORD", "CR-V", "HR-V", "PILOT"],
    "FORD": ["FUSION", "ESCAPE", "MUSTANG", "EXPLORER", "F-150"],
    "CHEVROLET": ["MALIBU", "EQUINOX", "TRAVERSE", "BOLT EV", "TAHOE"],
    "NISSAN": ["ROGUE", "SENTRA", "ALTIMA", "KICKS", "PATHFINDER"],
    "SUBARU": ["FORESTER", "OUTBACK", "CROSSTREK", "IMPREZA"],
    "TESLA": ["MODEL 3", "MODEL Y", "MODEL S", "MODEL X"],
    "JEEP": ["COMPASS", "CHEROKEE", "GRAND CHEROKEE", "RENEGADE"],
    "MITSUBISHI": ["OUTLANDER", "ECLIPSE CROSS", "OUTLANDER SPORT"],
    "VOLVO": ["XC60", "XC90", "XC40", "S60"],
}

YEARS_LIST: list[str] = [
    "2016+", "2017+", "2018+", "2019+", "2020+",
    "2021+", "2022+", "2023+", "2024+", "2025+",
]

FUELS_LIST: list[str] = ["Бензин", "Гібрид", "Електро"]

VOLUMES_LIST: list[str] = [
    "1.8 л", "2.0 л", "2.4 л",
    "2.5 л", "3.0 л", "3.3 л",
    "3.4 л", "3.5 л", "4.3 л",
    "4.5 л", "4.6 л", "4.7 л",
    "5.0 л", "5.7 л",
]


class WizardStates(StatesGroup):
    waiting_lot_or_vin = State()
    waiting_make_text = State()
    waiting_model_text = State()
    waiting_year_text = State()


def main_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        resize_keyboard=True,
        keyboard=[
            [KeyboardButton(text="🚗 Шукати авто"), KeyboardButton(text="🧮 Калькулятор розмитнення")],
            [KeyboardButton(text="🔍 Перевірка VIN / Лоту"), KeyboardButton(text="⭐ Обране")],
            [KeyboardButton(text="🔥 Гарячі лоти дня"), KeyboardButton(text="ℹ️ Як ми працюємо")],
            [KeyboardButton(text="👨‍💼 Зв'язатися з менеджером")],
        ],
    )


def _chunk_rows(items: list[tuple[str, str]], cols: int) -> list[list[InlineKeyboardButton]]:
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(items), cols):
        rows.append([InlineKeyboardButton(text=label, callback_data=data) for label, data in items[i : i + cols]])
    return rows


def _auction_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Copart", callback_data="wiz:auc:Copart"),
                InlineKeyboardButton(text="IAAI", callback_data="wiz:auc:IAAI"),
            ],
            [InlineKeyboardButton(text="🕒 Попередні пошуки", callback_data="wiz:history")],
        ]
    )


def _makes_kb() -> InlineKeyboardMarkup:
    items = [(m, f"wiz:make:{m}") for m in POPULAR_MAKES]
    return InlineKeyboardMarkup(inline_keyboard=_chunk_rows(items, 3))


def _models_kb(make: str) -> InlineKeyboardMarkup:
    models = MODELS_BY_MAKE.get(make.upper(), ["CAMRY", "RAV4", "X5", "CX-5", "TUCSON", "MODEL 3"])
    rows = _chunk_rows([(m, f"wiz:model:{m}") for m in models], 3)
    rows.append([InlineKeyboardButton(text="Будь-яка", callback_data="wiz:model:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _years_kb() -> InlineKeyboardMarkup:
    rows = _chunk_rows([(y, f"wiz:year:{y}") for y in YEARS_LIST], 5)
    rows.append([InlineKeyboardButton(text="Будь-які", callback_data="wiz:year:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _fuels_kb() -> InlineKeyboardMarkup:
    rows = _chunk_rows([(f, f"wiz:fuel:{f}") for f in FUELS_LIST], 3)
    rows.append([InlineKeyboardButton(text="Будь-яке", callback_data="wiz:fuel:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _volumes_kb() -> InlineKeyboardMarkup:
    rows = _chunk_rows([(v, f"wiz:vol:{v}") for v in VOLUMES_LIST], 3)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:vol:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _notify_managers(message: Message, text: str) -> None:
    if not NOTIFY_IDS:
        return
    for admin_id in NOTIFY_IDS:
        try:
            await message.bot.send_message(chat_id=admin_id, text=text, disable_web_page_preview=True)
        except Exception as exc:
            logger.warning("Failed to notify manager %s: %s", admin_id, exc)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if user:
        await asyncio.to_thread(upsert_user, user.id, user.username, user.full_name)
    await message.answer(
        "Вітаю в <b>AutoShineImport</b>! Оберіть дію в меню або надішліть номер лоту / VIN.",
        reply_markup=main_reply_keyboard(),
    )


@router.message(F.text == "🚗 Шукати авто")
async def btn_search_car(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.update_data(buy_now_only=True)
    await message.answer(
        "🚗 <b>Пошук авто</b>\n\n"
        "Показую авто з <b>Buy Now</b> — їх можна купити одразу за фіксованою ціною, без торгів. "
        "Беру ті, що виставлені цього тижня.\n\n"
        "Де шукаємо?",
        reply_markup=_auction_kb(),
    )


@router.callback_query(F.data == "wiz:history")
async def cb_wiz_history(callback: CallbackQuery) -> None:
    user = callback.from_user
    await callback.answer()
    if not user or not callback.message:
        return
    watches = await asyncio.to_thread(list_watches, user.id)
    if not watches:
        await callback.message.answer("Історія пошуків поки порожня.")
        return
    lines = ["<b>🕒 Попередні пошуки:</b>"]
    for wid, q in watches[:10]:
        lines.append(f"• <code>#{wid}</code>: {q}")
    await callback.message.answer("\n".join(lines))


@router.callback_query(F.data.startswith("wiz:auc:"))
async def cb_wiz_auction(callback: CallbackQuery, state: FSMContext) -> None:
    auction = callback.data.split(":", 2)[2]
    await state.update_data(auction=auction)
    await state.set_state(WizardStates.waiting_make_text)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            f"Шукаю на <b>{auction}</b>.\n"
            "Яка марка? Оберіть кнопкою або напишіть англійською (наприклад: <b>SKODA</b>).",
            reply_markup=_makes_kb(),
        )


@router.callback_query(F.data.startswith("wiz:make:"))
async def cb_wiz_make(callback: CallbackQuery, state: FSMContext) -> None:
    make = callback.data.split(":", 2)[2].strip().upper()
    await state.update_data(make=make)
    await state.set_state(WizardStates.waiting_model_text)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Яка модель? Оберіть кнопкою або напишіть англійською так, як на Copart "
            "(наприклад: <b>CAMRY</b>, <b>CX-5</b> — з дефісом, CX5 не знайде). Або натисніть «Будь-яка».",
            reply_markup=_models_kb(make),
        )


@router.message(WizardStates.waiting_make_text)
async def msg_wiz_make(message: Message, state: FSMContext) -> None:
    make = (message.text or "").strip().upper()
    await state.update_data(make=make)
    await state.set_state(WizardStates.waiting_model_text)
    await message.answer(
        "Яка модель? Оберіть кнопкою або напишіть англійською. Або натисніть «Будь-яка».",
        reply_markup=_models_kb(make),
    )


@router.callback_query(F.data.startswith("wiz:model:"))
async def cb_wiz_model(callback: CallbackQuery, state: FSMContext) -> None:
    model = callback.data.split(":", 2)[2]
    await state.update_data(model=model)
    await state.set_state(WizardStates.waiting_year_text)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Роки випуску? Оберіть рік, з якого шукати (<b>2019+</b> — 2019 і новіші), "
            "або напишіть роки: <b>2018-2021</b>.",
            reply_markup=_years_kb(),
        )


@router.message(WizardStates.waiting_model_text)
async def msg_wiz_model(message: Message, state: FSMContext) -> None:
    model = (message.text or "").strip().upper()
    await state.update_data(model=model)
    await state.set_state(WizardStates.waiting_year_text)
    await message.answer(
        "Роки випуску? Оберіть рік або напишіть роки: <b>2018-2021</b>.",
        reply_markup=_years_kb(),
    )


@router.callback_query(F.data.startswith("wiz:year:"))
async def cb_wiz_year(callback: CallbackQuery, state: FSMContext) -> None:
    year = callback.data.split(":", 2)[2]
    await state.update_data(year=year)
    await state.clear()
    await callback.answer()
    if callback.message:
        await callback.message.answer("Яке паливо?", reply_markup=_fuels_kb())


@router.message(WizardStates.waiting_year_text)
async def msg_wiz_year(message: Message, state: FSMContext) -> None:
    year = (message.text or "").strip()
    await state.update_data(year=year)
    await state.clear()
    await message.answer("Яке паливо?", reply_markup=_fuels_kb())


@router.callback_query(F.data.startswith("wiz:fuel:"))
async def cb_wiz_fuel(callback: CallbackQuery, state: FSMContext) -> None:
    fuel = callback.data.split(":", 2)[2]
    await state.update_data(fuel=fuel)
    await callback.answer()
    if callback.message:
        await callback.message.answer("Який об'єм двигуна?", reply_markup=_volumes_kb())


@router.callback_query(F.data.startswith("wiz:vol:"))
async def cb_wiz_vol(callback: CallbackQuery, state: FSMContext) -> None:
    vol = callback.data.split(":", 2)[2]
    data = await state.get_data()
    await state.clear()
    await callback.answer()

    auction = data.get("auction", "Copart")
    make = data.get("make", "ANY")
    model = data.get("model", "ANY")
    year = data.get("year", "ANY")
    fuel = data.get("fuel", "ANY")

    query_summary = f"{auction} | {make} {model} | {year} | {fuel} | {vol}"
    user = callback.from_user
    if user:
        await asyncio.to_thread(add_watch, user.id, query_summary)

    copart_url = f"https://www.copart.com/lotSearchResults/?free=true&query={make}"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"🌐 Відкрити на {auction} ↗", url=copart_url)],
            [InlineKeyboardButton(text="👨‍💼 Передати менеджеру", url=f"https://t.me/{MANAGER_USERNAME}")],
        ]
    )

    if callback.message:
        await callback.message.answer(
            "✅ <b>Параметри підбору збережено (Buy Now):</b>\n"
            f"• Аукціон: <b>{auction}</b>\n"
            f"• Марка / Модель: <b>{make}</b> / <b>{model}</b>\n"
            f"• Роки: <b>{year}</b>\n"
            f"• Паливо: <b>{fuel}</b>\n"
            f"• Об'єм: <b>{vol}</b>\n\n"
            "Запит автоматично передано менеджеру для підбору актуальних лотів.",
            reply_markup=kb,
        )

    if user and callback.message:
        await _notify_managers(
            callback.message,
            f"🆕 <b>Новий запит на підбір</b>\n"
            f"Клієнт: @{user.username or user.id} (<code>{user.id}</code>)\n"
            f"Фільтри: <code>{query_summary}</code>",
        )


@router.message(F.text == "🔍 Перевірка VIN / Лоту")
async def btn_check_vin_lot(message: Message, state: FSMContext) -> None:
    await state.set_state(WizardStates.waiting_lot_or_vin)
    await message.answer(
        "Введіть <b>VIN-код</b> (17 символів), <b>номер лоту</b> або посилання Copart."
    )


@router.message(WizardStates.waiting_lot_or_vin)
async def process_lot_or_vin(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    lot_id, domain = parser.extract_lot_number(raw)
    vin = parser.extract_vin(raw)

    if not lot_id and not vin:
        await message.answer("Не вдалося розпізнати VIN або номер лоту. Спробуйте ще раз.")
        return

    await state.clear()

    if lot_id:
        status_msg = await message.answer("🔎 Шукаю лот та фото...")
        try:
            lot = await asyncio.wait_for(parser.fetch_copart_lot(lot_id, domain=domain), timeout=9.0)
        except Exception:
            lot = None
        try:
            await status_msg.delete()
        except Exception:
            pass

        if lot:
            await send_lot_card(message, lot)
            return

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🌐 Відкрити лот на Copart ↗", url=f"https://www.{domain}/lot/{lot_id}")],
                [InlineKeyboardButton(text="👨‍💼 Перевірити через менеджера", url=f"https://t.me/{MANAGER_USERNAME}")],
            ]
        )
        await message.answer(
            f"API Copart тимчасово закрив пряму відповідь для лоту <code>{lot_id}</code> "
            "(антибот/IP сервера Render). Відкрийте картку за кнопкою або передайте менеджеру.",
            reply_markup=kb,
        )
        return

    # Поиск по VIN
    search_url = f"https://www.copart.com/lotSearchResults/?free=true&query={vin}"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🌐 Пошук VIN на Copart ↗", url=search_url)],
            [InlineKeyboardButton(text="👨‍💼 Замовити звіт по VIN", url=f"https://t.me/{MANAGER_USERNAME}")],
        ]
    )
    await message.answer(
        f"🔑 VIN <code>{vin}</code> прийнято. Прямий пошук за VIN на Copart відкрито за посиланням "
        "або запит передано менеджеру.",
        reply_markup=kb,
    )
    if message.from_user:
        await _notify_managers(
            message,
            f"🔑 <b>Перевірка VIN</b>\n"
            f"Клієнт: @{message.from_user.username or message.from_user.id}\n"
            f"VIN: <code>{vin}</code>",
        )


@router.message(F.text == "🧮 Калькулятор розмитнення")
async def btn_calculator(message: Message) -> None:
    await message.answer(
        "Щоб порахувати лот, надішліть <code>/lot &lt;номер&gt;</code> і натисніть <b>🧮 Розрахувати</b> під карткою."
    )


@router.message(F.text == "⭐ Обране")
async def btn_favorites(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    watches = await asyncio.to_thread(list_watches, user.id)
    if not watches:
        await message.answer("Список обраного порожній. Додайте запит: <code>/watch &lt;лот або модель&gt;</code>.")
        return
    lines = ["<b>⭐ Ваші підписки / обране:</b>"]
    for wid, q in watches[:15]:
        cached_lot = await asyncio.to_thread(get_lot_by_number, q)
        extra = f" — {cached_lot.get('title')}" if cached_lot and cached_lot.get("title") else ""
        lines.append(f"• <code>#{wid}</code>: {q}{extra}")
    await message.answer("\n".join(lines))


@router.message(F.text == "🔥 Гарячі лоти дня")
async def btn_hot_lots(message: Message) -> None:
    await message.answer(
        "Надішліть номер лоту через <code>/lot &lt;номер&gt;</code> або натисніть <b>🚗 Шукати авто</b> для підбору Buy Now."
    )


@router.message(F.text == "ℹ️ Як ми працюємо")
async def btn_how_we_work(message: Message) -> None:
    await message.answer(
        "1. Підбираємо авто на Copart / IAAI.\n"
        "2. Перевіряємо лот, фото та історію.\n"
        "3. Рахуємо доставку, збори та розмитнення.\n"
        "4. Супроводжуємо до передачі авто в Україні."
    )


@router.message(F.text == "👨‍💼 Зв'язатися з менеджером")
async def btn_manager(message: Message) -> None:
    await message.answer(
        f"Менеджер: @{MANAGER_USERNAME}",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="✍️ Написати менеджеру", url=f"https://t.me/{MANAGER_USERNAME}")]]
        ),
    )


@router.message(F.text.startswith("/watch "))
async def cmd_watch(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    query = (message.text or "").split(maxsplit=1)[1].strip()
    if not query:
        await message.answer("Вкажіть текст або номер лоту після <code>/watch</code>.")
        return
    wid = await asyncio.to_thread(add_watch, user.id, query)
    await message.answer(f"Підписку <code>#{wid}</code> додано: <b>{query}</b>")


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
    await message.answer(f"Підписку <code>#{raw_id}</code> видалено." if removed else "Підписку не знайдено.")
