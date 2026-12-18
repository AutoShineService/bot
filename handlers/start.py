import asyncio
from urllib.parse import quote_plus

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

from config import MANAGER_USERNAME
from database import add_watch, get_lot_by_number, list_watches, remove_watch, upsert_user
from handlers.search import parser, send_lot_card

router = Router(name="start")

AUCTION_SITES: list[tuple[str, str, str]] = [
    ("🇺🇸 Copart USA", "copart_us", "https://www.copart.com/lotSearchResults/?free=true&query="),
    ("🇨🇦 Copart Canada", "copart_ca", "https://www.copart.ca/lotSearchResults/?free=true&query="),
    ("🇺🇸 IAAI USA", "iaai_us", "https://www.iaai.com/Search?q="),
    ("🇨🇦 IAAI Canada", "iaai_ca", "https://ca.iaai.com/Search?q="),
]

# Модель -> (топливо, объёмы, приводы, КПП)
MODEL_SPECS: dict[str, dict[str, dict[str, list[str]]]] = {
    "TOYOTA": {
        "CAMRY": {
            "fuels": ["Бензин", "Гібрид"],
            "volumes": ["2.5 л", "3.5 л"],
            "drives": ["Передній (FWD)"],
            "transmissions": ["Автомат"],
        },
        "RAV4": {
            "fuels": ["Бензин", "Гібрид", "Плагін-гібрид"],
            "volumes": ["2.5 л"],
            "drives": ["Передній (FWD)", "Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
        "TUNDRA": {
            "fuels": ["Бензин", "Гібрид"],
            "volumes": ["3.4 л", "4.6 л", "5.7 л"],
            "drives": ["Задній (RWD)", "Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
    },
    "LEXUS": {
        "ES": {
            "fuels": ["Бензин", "Гібрид"],
            "volumes": ["2.5 л", "3.5 л"],
            "drives": ["Передній (FWD)"],
            "transmissions": ["Автомат"],
        },
        "RX 350": {
            "fuels": ["Бензин", "Гібрид"],
            "volumes": ["2.4 л", "3.5 л"],
            "drives": ["Передній (FWD)", "Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
        "GX 550": {
            "fuels": ["Бензин"],
            "volumes": ["3.4 л", "4.6 л"],
            "drives": ["Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
    },
    "BMW": {
        "330I": {
            "fuels": ["Бензин"],
            "volumes": ["2.0 л"],
            "drives": ["Задній (RWD)", "Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
        "X5": {
            "fuels": ["Бензин", "Дизель", "Гібрид"],
            "volumes": ["3.0 л", "4.4 л"],
            "drives": ["Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
    },
    "MAZDA": {
        "CX-5": {
            "fuels": ["Бензин", "Дизель"],
            "volumes": ["2.0 л", "2.5 л"],
            "drives": ["Передній (FWD)", "Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
        "MAZDA3": {
            "fuels": ["Бензин"],
            "volumes": ["2.0 л", "2.5 л"],
            "drives": ["Передній (FWD)", "Повний (AWD/4WD)"],
            "transmissions": ["Автомат", "Механіка"],
        },
    },
    "FORD": {
        "MUSTANG": {
            "fuels": ["Бензин"],
            "volumes": ["2.3 л", "5.0 л"],
            "drives": ["Задній (RWD)"],
            "transmissions": ["Автомат", "Механіка"],
        },
        "F-150": {
            "fuels": ["Бензин", "Гібрид", "Дизель"],
            "volumes": ["2.7 л", "3.5 л", "5.0 л"],
            "drives": ["Задній (RWD)", "Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
    },
    "TESLA": {
        "MODEL 3": {
            "fuels": ["Електро"],
            "volumes": ["EV"],
            "drives": ["Задній (RWD)", "Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
        "MODEL Y": {
            "fuels": ["Електро"],
            "volumes": ["EV"],
            "drives": ["Задній (RWD)", "Повний (AWD/4WD)"],
            "transmissions": ["Автомат"],
        },
    },
}

DEFAULT_SPECS = {
    "fuels": ["Бензин", "Гібрид", "Дизель", "Електро"],
    "volumes": ["1.5 л", "2.0 л", "2.5 л", "3.0 л", "3.5 л"],
    "drives": ["Передній (FWD)", "Задній (RWD)", "Повний (AWD/4WD)"],
    "transmissions": ["Автомат", "Механіка"],
}

YEARS_LIST = ["2016+", "2017+", "2018+", "2019+", "2020+", "2021+", "2022+", "2023+", "2024+", "2025+"]
MILEAGE_LIST = ["50 тис. миль", "100 тис. миль", "150 тис. миль"]
AUCTION_DAYS = [
    ("Сьогодні", "today"),
    ("Завтра", "tomorrow"),
    ("Найближчі 3 дні", "3days"),
]


class WizardStates(StatesGroup):
    waiting_lot_or_vin = State()
    waiting_make_text = State()
    waiting_model_text = State()
    waiting_year_text = State()
    waiting_buy_now_price = State()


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
    return [
        [InlineKeyboardButton(text=label, callback_data=data) for label, data in items[i : i + cols]]
        for i in range(0, len(items), cols)
    ]


def _site_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=label, callback_data=f"wiz:site:{key}")] for label, key, _ in AUCTION_SITES]
    rows.append([InlineKeyboardButton(text="🕒 Попередні пошуки", callback_data="wiz:history")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _makes_kb() -> InlineKeyboardMarkup:
    makes = sorted(MODEL_SPECS.keys()) + ["AUDI", "CHEVROLET", "HONDA", "HYUNDAI", "JEEP", "KIA", "NISSAN", "VOLKSWAGEN"]
    unique_makes = list(dict.fromkeys(makes))
    return InlineKeyboardMarkup(inline_keyboard=_chunk_rows([(m, f"wiz:make:{m}") for m in unique_makes], 3))


def _models_kb(make: str) -> InlineKeyboardMarkup:
    models = list(MODEL_SPECS.get(make.upper(), {}).keys())
    if not models:
        models = ["Базова", "Комфорт", "SUV", "Седан"]
    rows = _chunk_rows([(m, f"wiz:model:{m}") for m in models], 3)
    rows.append([InlineKeyboardButton(text="Будь-яка", callback_data="wiz:model:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _years_kb() -> InlineKeyboardMarkup:
    rows = _chunk_rows([(y, f"wiz:year:{y}") for y in YEARS_LIST], 5)
    rows.append([InlineKeyboardButton(text="Будь-які", callback_data="wiz:year:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _get_specs(make: str, model: str) -> dict[str, list[str]]:
    make_map = MODEL_SPECS.get(make.upper(), {})
    if model in make_map:
        return make_map[model]
    if make_map:
        fuels = sorted({f for m in make_map.values() for f in m["fuels"]})
        volumes = sorted({v for m in make_map.values() for v in m["volumes"]})
        drives = sorted({d for m in make_map.values() for d in m["drives"]})
        trans = sorted({t for m in make_map.values() for t in m["transmissions"]})
        return {"fuels": fuels, "volumes": volumes, "drives": drives, "transmissions": trans}
    return DEFAULT_SPECS


def _fuels_kb(make: str, model: str) -> InlineKeyboardMarkup:
    specs = _get_specs(make, model)
    rows = _chunk_rows([(f, f"wiz:fuel:{f}") for f in specs["fuels"]], 3)
    rows.append([InlineKeyboardButton(text="Будь-яке", callback_data="wiz:fuel:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _volumes_kb(make: str, model: str) -> InlineKeyboardMarkup:
    specs = _get_specs(make, model)
    rows = _chunk_rows([(v, f"wiz:vol:{v}") for v in specs["volumes"]], 3)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:vol:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _drives_kb(make: str, model: str) -> InlineKeyboardMarkup:
    specs = _get_specs(make, model)
    rows = _chunk_rows([(d, f"wiz:drive:{d}") for d in specs["drives"]], 2)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:drive:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _trans_kb(make: str, model: str) -> InlineKeyboardMarkup:
    specs = _get_specs(make, model)
    rows = _chunk_rows([(t, f"wiz:trans:{t}") for t in specs["transmissions"]], 2)
    rows.append([InlineKeyboardButton(text="Будь-яка", callback_data="wiz:trans:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _mileage_kb() -> InlineKeyboardMarkup:
    rows = _chunk_rows([(m, f"wiz:mile:{m}") for m in MILEAGE_LIST], 3)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:mile:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _auction_day_kb() -> InlineKeyboardMarkup:
    rows = _chunk_rows([(label, f"wiz:day:{code}") for label, code in AUCTION_DAYS], 3)
    rows.append([InlineKeyboardButton(text="Будь-який день", callback_data="wiz:day:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _buy_now_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Будь-яка", callback_data="wiz:bn:ANY")]])


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if user:
        await asyncio.to_thread(upsert_user, user.id, user.username, user.full_name)
    await message.answer(
        "Вітаю в <b>AutoShineImport</b>! Оберіть дію в меню або надішліть VIN / номер лоту.",
        reply_markup=main_reply_keyboard(),
    )


@router.message(F.text == "🚗 Шукати авто")
async def btn_search_car(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "🚗 <b>Пошук діючих аукціонних лотів</b>\n\n"
        "Оберіть майданчик (США або Канада):",
        reply_markup=_site_kb(),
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
    lines = ["<b>🕒 Попередні пошуки:</b>"] + [f"• <code>#{wid}</code>: {q}" for wid, q in watches[:10]]
    await callback.message.answer("\n".join(lines))


@router.callback_query(F.data.startswith("wiz:site:"))
async def cb_wiz_site(callback: CallbackQuery, state: FSMContext) -> None:
    site_key = callback.data.split(":", 2)[2]
    await state.update_data(site=site_key)
    await state.set_state(WizardStates.waiting_make_text)
    await callback.answer()
    if callback.message:
        await callback.message.answer("Яка марка? Оберіть кнопкою або введіть англійською.", reply_markup=_makes_kb())


@router.callback_query(F.data.startswith("wiz:make:"))
async def cb_wiz_make(callback: CallbackQuery, state: FSMContext) -> None:
    make = callback.data.split(":", 2)[2].strip().upper()
    await state.update_data(make=make)
    await state.set_state(WizardStates.waiting_model_text)
    await callback.answer()
    if callback.message:
        await callback.message.answer(f"Модель для <b>{make}</b>:", reply_markup=_models_kb(make))


@router.message(WizardStates.waiting_make_text)
async def msg_wiz_make(message: Message, state: FSMContext) -> None:
    make = (message.text or "").strip().upper()
    await state.update_data(make=make)
    await state.set_state(WizardStates.waiting_model_text)
    await message.answer(f"Модель для <b>{make}</b>:", reply_markup=_models_kb(make))


@router.callback_query(F.data.startswith("wiz:model:"))
async def cb_wiz_model(callback: CallbackQuery, state: FSMContext) -> None:
    model = callback.data.split(":", 2)[2]
    await state.update_data(model=model)
    await state.set_state(WizardStates.waiting_year_text)
    await callback.answer()
    if callback.message:
        await callback.message.answer("Роки випуску (наприклад <b>2019+</b> або <b>2018-2021</b>):", reply_markup=_years_kb())


@router.message(WizardStates.waiting_model_text)
async def msg_wiz_model(message: Message, state: FSMContext) -> None:
    model = (message.text or "").strip().upper()
    await state.update_data(model=model)
    await state.set_state(WizardStates.waiting_year_text)
    await message.answer("Роки випуску (наприклад <b>2019+</b> або <b>2018-2021</b>):", reply_markup=_years_kb())


async def _ask_fuel(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    make = data.get("make", "")
    model = data.get("model", "ANY")
    await message.answer("Яке паливо?", reply_markup=_fuels_kb(make, model))


@router.callback_query(F.data.startswith("wiz:year:"))
async def cb_wiz_year(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(year=callback.data.split(":", 2)[2])
    await state.set_state(None)
    await callback.answer()
    if callback.message:
        await _ask_fuel(callback.message, state)


@router.message(WizardStates.waiting_year_text)
async def msg_wiz_year(message: Message, state: FSMContext) -> None:
    await state.update_data(year=(message.text or "").strip())
    await state.set_state(None)
    await _ask_fuel(message, state)


@router.callback_query(F.data.startswith("wiz:fuel:"))
async def cb_wiz_fuel(callback: CallbackQuery, state: FSMContext) -> None:
    fuel = callback.data.split(":", 2)[2]
    data = await state.update_data(fuel=fuel)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Який об'єм двигуна?",
            reply_markup=_volumes_kb(data.get("make", ""), data.get("model", "ANY")),
        )


@router.callback_query(F.data.startswith("wiz:vol:"))
async def cb_wiz_vol(callback: CallbackQuery, state: FSMContext) -> None:
    vol = callback.data.split(":", 2)[2]
    data = await state.update_data(volume=vol)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Який привід?",
            reply_markup=_drives_kb(data.get("make", ""), data.get("model", "ANY")),
        )


@router.callback_query(F.data.startswith("wiz:drive:"))
async def cb_wiz_drive(callback: CallbackQuery, state: FSMContext) -> None:
    drive = callback.data.split(":", 2)[2]
    data = await state.update_data(drive=drive)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Яка коробка передач?",
            reply_markup=_trans_kb(data.get("make", ""), data.get("model", "ANY")),
        )


@router.callback_query(F.data.startswith("wiz:trans:"))
async def cb_wiz_trans(callback: CallbackQuery, state: FSMContext) -> None:
    trans = callback.data.split(":", 2)[2]
    await state.update_data(transmission=trans)
    await callback.answer()
    if callback.message:
        await callback.message.answer("Пробіг до скількох миль?", reply_markup=_mileage_kb())


@router.callback_query(F.data.startswith("wiz:mile:"))
async def cb_wiz_mile(callback: CallbackQuery, state: FSMContext) -> None:
    mile = callback.data.split(":", 2)[2]
    await state.update_data(mileage=mile)
    await callback.answer()
    if callback.message:
        await callback.message.answer("На який день аукціон?", reply_markup=_auction_day_kb())


@router.callback_query(F.data.startswith("wiz:day:"))
async def cb_wiz_day(callback: CallbackQuery, state: FSMContext) -> None:
    day = callback.data.split(":", 2)[2]
    await state.update_data(auction_day=day)
    await state.set_state(WizardStates.waiting_buy_now_price)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Ціна Buy Now до скількох доларів? Напишіть число (наприклад: <b>8000</b>) або натисніть «Будь-яка».",
            reply_markup=_buy_now_kb(),
        )


@router.callback_query(F.data == "wiz:bn:ANY")
async def cb_wiz_bn_any(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if callback.message:
        await _finalize_search(callback.message, callback.from_user.id if callback.from_user else None, state, "ANY")


@router.message(WizardStates.waiting_buy_now_price)
async def msg_wiz_bn_price(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip().replace("$", "")
    bn = raw if raw.isdigit() else "ANY"
    await _finalize_search(message, message.from_user.id if message.from_user else None, state, bn)


async def _finalize_search(message: Message, user_id: int | None, state: FSMContext, buy_now_max: str) -> None:
    data = await state.get_data()
    await state.clear()

    site_key = data.get("site", "copart_us")
    site_map = {k: (label, base) for label, k, base in AUCTION_SITES}
    site_label, base_url = site_map.get(site_key, ("🇺🇸 Copart USA", "https://www.copart.com/lotSearchResults/?free=true&query="))

    make = data.get("make", "ANY")
    model = data.get("model", "ANY")
    query_terms = [t for t in (make, "" if model == "ANY" else model) if t and t != "ANY"]
    q_encoded = quote_plus(" ".join(query_terms) if query_terms else "auto")
    search_url = f"{base_url}{q_encoded}"

    summary = (
        f"{site_label} | {make} {model} | {data.get('year', 'ANY')} | "
        f"{data.get('fuel', 'ANY')} | {data.get('volume', 'ANY')} | "
        f"{data.get('drive', 'ANY')} | {data.get('transmission', 'ANY')} | "
        f"mile:{data.get('mileage', 'ANY')} | day:{data.get('auction_day', 'ANY')} | bn:{buy_now_max}"
    )
    if user_id:
        await asyncio.to_thread(add_watch, user_id, summary)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"🌐 Відкрити лоти ({site_label}) ↗", url=search_url)],
            [InlineKeyboardButton(text="👨‍💼 Менеджер", url=f"https://t.me/{MANAGER_USERNAME}")],
        ]
    )
    await message.answer(
        "✅ <b>Фільтри для діючого аукціону сформовано:</b>\n"
        f"• Майданчик: <b>{site_label}</b>\n"
        f"• Марка / Модель: <b>{make}</b> / <b>{model}</b>\n"
        f"• Роки: <b>{data.get('year', 'ANY')}</b>\n"
        f"• Паливо / Об'єм: <b>{data.get('fuel', 'ANY')}</b> / <b>{data.get('volume', 'ANY')}</b>\n"
        f"• Привід / КПП: <b>{data.get('drive', 'ANY')}</b> / <b>{data.get('transmission', 'ANY')}</b>\n"
        f"• Пробіг: <b>{data.get('mileage', 'ANY')}</b>\n"
        f"• День аукціону: <b>{data.get('auction_day', 'ANY')}</b>\n"
        f"• Buy Now max: <b>{buy_now_max}</b>",
        reply_markup=kb,
    )


@router.message(F.text == "🔍 Перевірка VIN / Лоту")
async def btn_check_vin_lot(message: Message, state: FSMContext) -> None:
    await state.set_state(WizardStates.waiting_lot_or_vin)
    await message.answer("Введіть <b>VIN-код</b> (17 символів), <b>номер лоту</b> або посилання Copart.")


@router.message(WizardStates.waiting_lot_or_vin)
async def process_lot_or_vin(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    lot_id, domain = parser.extract_lot_number(raw)
    vin = parser.extract_vin(raw)

    if not lot_id and not vin:
        await message.answer("Не вдалося розпізнати VIN або номер лоту.")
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
                [InlineKeyboardButton(text="🇨🇦 Перевірити на Copart CA ↗", url=f"https://www.copart.ca/lot/{lot_id}")],
            ]
        )
        await message.answer(
            f"Прямий запит до API Copart для лоту <code>{lot_id}</code> не повернув картку. Відкрийте за посиланням:",
            reply_markup=kb,
        )
        return

    q = quote_plus(vin)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🇺🇸 Copart USA", url=f"https://www.copart.com/lotSearchResults/?free=true&query={q}")],
            [InlineKeyboardButton(text="🇨🇦 Copart CA", url=f"https://www.copart.ca/lotSearchResults/?free=true&query={q}")],
            [InlineKeyboardButton(text="🇺🇸 IAAI USA", url=f"https://www.iaai.com/Search?q={q}")],
            [InlineKeyboardButton(text="🇨🇦 IAAI CA", url=f"https://ca.iaai.com/Search?q={q}")],
        ]
    )
    await message.answer(f"🔑 Пошук VIN <code>{vin}</code> по 4 майданчиках:", reply_markup=kb)


@router.message(F.text == "🧮 Калькулятор розмитнення")
async def btn_calculator(message: Message) -> None:
    await message.answer("Надішліть <code>/lot &lt;номер&gt;</code> і натисніть <b>🧮 Розрахувати</b> під карткою.")


@router.message(F.text == "⭐ Обране")
async def btn_favorites(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    watches = await asyncio.to_thread(list_watches, user.id)
    if not watches:
        await message.answer("Список обраного порожній.")
        return
    lines = ["<b>⭐ Ваші підписки / обране:</b>"]
    for wid, q in watches[:15]:
        cached_lot = await asyncio.to_thread(get_lot_by_number, q)
        extra = f" — {cached_lot.get('title')}" if cached_lot and cached_lot.get("title") else ""
        lines.append(f"• <code>#{wid}</code>: {q}{extra}")
    await message.answer("\n".join(lines))


@router.message(F.text == "🔥 Гарячі лоти дня")
async def btn_hot_lots(message: Message) -> None:
    await message.answer("Натисніть <b>🚗 Шукати авто</b>, щоб обрати день аукціону та фільтри.")


@router.message(F.text == "ℹ️ Як ми працюємо")
async def btn_how_we_work(message: Message) -> None:
    await message.answer(
        "1. Підбираємо діючі лоти на Copart / IAAI (США та Канада).\n"
        "2. Перевіряємо VIN, фото та історію.\n"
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
        return
    removed = await asyncio.to_thread(remove_watch, int(raw_id), user.id)
    await message.answer("Видалено." if removed else "Не знайдено.")
