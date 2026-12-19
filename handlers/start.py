import asyncio
import json
import sqlite3
from urllib.parse import quote_plus

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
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

from database import _DB_LOCK, _get_conn, add_watch, get_lot_by_number, list_watches, remove_watch, upsert_user
from handlers.search import parser, send_lot_card

router = Router(name="start")

MANAGER_TG = "AutoShine_service"

AUCTION_SITES: list[tuple[str, str, str]] = [
    ("🇺🇸 Copart США", "copart_us", "https://www.copart.com/lotSearchResults/?free=true&query="),
    ("🇺🇸 IAAI США", "iaai_us", "https://www.iaai.com/Search?q="),
    ("🇨🇦 Copart Канада", "copart_ca", "https://www.copart.ca/lotSearchResults/?free=true&query="),
    ("🇨🇦 IAAI Канада", "iaai_ca", "https://ca.iaai.com/Search?q="),
]

CATALOG: dict[str, list[str]] = {
    "ACURA": ["ILX", "MDX", "RDX", "TLX"],
    "AUDI": ["A3", "A4", "A6", "Q3", "Q5", "Q7", "Q8", "E-TRON"],
    "BMW": ["328I", "330I", "530I", "540I", "X1", "X3", "X5", "X7"],
    "CHEVROLET": ["BOLT EV", "CAMARO", "EQUINOX", "MALIBU", "TAHOE", "TRAVERSE"],
    "FORD": ["EDGE", "ESCAPE", "EXPLORER", "F-150", "FUSION", "MUSTANG"],
    "HONDA": ["ACCORD", "CIVIC", "CR-V", "HR-V", "PILOT"],
    "HYUNDAI": ["ELANTRA", "KONA", "SANTA FE", "SONATA", "TUCSON"],
    "JEEP": ["CHEROKEE", "COMPASS", "GRAND CHEROKEE", "WRANGLER"],
    "KIA": ["FORTE", "K5", "OPTIMA", "SORENTO", "SPORTAGE"],
    "LEXUS": ["CT", "ES", "GX", "GX 550", "NX", "RX", "RX 350"],
    "MAZDA": ["CX-30", "CX-5", "CX-9", "MAZDA3", "MAZDA6"],
    "MERCEDES-BENZ": ["C 300", "E 350", "GLA 250", "GLC 300", "GLE 350"],
    "NISSAN": ["ALTIMA", "KICKS", "PATHFINDER", "ROGUE", "SENTRA"],
    "SUBARU": ["CROSSTREK", "FORESTER", "OUTBACK", "WRX"],
    "TESLA": ["MODEL 3", "MODEL S", "MODEL X", "MODEL Y"],
    "TOYOTA": ["C-HR", "CAMRY", "COROLLA", "HIGHLANDER", "PRIUS", "RAV4", "TACOMA", "TUNDRA"],
    "VOLKSWAGEN": ["ATLAS", "GOLF", "ID.4", "JETTA", "PASSAT", "TIGUAN"],
    "VOLVO": ["S60", "XC40", "XC60", "XC90"],
}

YEARS_LIST = ["2016+", "2017+", "2018+", "2019+", "2020+", "2021+", "2022+", "2023+", "2024+", "2025+"]
FUEL_OPTIONS = ["Бензин", "Електро"]
VOLUME_OPTIONS = ["1.5 л", "2.0 л", "2.5 л", "3.0+ л"]
DRIVE_OPTIONS = ["Передній (FWD)", "Задній (RWD)", "Повний (AWD/4WD)"]
TRANS_OPTIONS = ["Автомат", "Механіка"]
MILEAGE_OPTIONS = ["50 тис. миль", "100 тис. миль", "150 тис. миль"]
AUCTION_DAYS = [
    ("Сьогодні", "today"),
    ("Завтра", "tomorrow"),
    ("Найближчі 3 дні", "3days"),
]
DAY_LABELS = {
    "today": "Сьогодні",
    "tomorrow": "Завтра",
    "3days": "Найближчі 3 дні",
    "ANY": "Будь-який",
}
BUDGET_OPTIONS = [
    ("До 10 000 $", "10000"),
    ("До 15 000 $", "15000"),
    ("До 25 000 $", "25000"),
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


def manager_direct_url(text: str) -> str:
    return f"https://t.me/{MANAGER_TG}?text={quote_plus(text)}"


def _ensure_favorites_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            lot_key TEXT NOT NULL,
            title TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, lot_key)
        )
        """
    )


def _save_favorite_sync(user_id: int, lot_key: str, title: str, payload: dict) -> None:
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_favorites_table(conn)
            conn.execute(
                """
                INSERT INTO favorites (user_id, lot_key, title, payload_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, lot_key) DO UPDATE SET
                    title = excluded.title,
                    payload_json = excluded.payload_json
                """,
                (user_id, lot_key, title, json.dumps(payload, ensure_ascii=False)),
            )


def _list_favorites_sync(user_id: int) -> list[tuple[int, str, str, dict]]:
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_favorites_table(conn)
            rows = conn.execute(
                "SELECT id, lot_key, title, payload_json FROM favorites WHERE user_id = ? ORDER BY id DESC LIMIT 20",
                (user_id,),
            ).fetchall()
    result: list[tuple[int, str, str, dict]] = []
    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
        except Exception:
            payload = {}
        result.append((row["id"], row["lot_key"], row["title"], payload if isinstance(payload, dict) else {}))
    return result


def _remove_favorite_sync(fav_id: int, user_id: int) -> bool:
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_favorites_table(conn)
            cur = conn.execute("DELETE FROM favorites WHERE id = ? AND user_id = ?", (fav_id, user_id))
            return cur.rowcount > 0


def _merged_catalog() -> dict[str, list[str]]:
    merged: dict[str, set[str]] = {make: set(models) for make, models in CATALOG.items()}
    try:
        with _DB_LOCK:
            with _get_conn() as conn:
                rows = conn.execute("SELECT payload_json FROM lot_cache LIMIT 500").fetchall()
        for row in rows:
            try:
                payload = json.loads(row["payload_json"])
            except Exception:
                continue
            if not isinstance(payload, dict):
                continue
            title = str(payload.get("title") or "").upper()
            parts = [p for p in title.replace("-", " ").split() if p.isalpha() and len(p) >= 2]
            if len(parts) >= 2 and parts[0] in merged:
                merged[parts[0]].add(parts[1])
    except sqlite3.Error:
        pass
    return {make: sorted(models) for make, models in merged.items()}


def _chunk(items: list[tuple[str, str]], cols: int) -> list[list[InlineKeyboardButton]]:
    return [
        [InlineKeyboardButton(text=label, callback_data=data) for label, data in items[i : i + cols]]
        for i in range(0, len(items), cols)
    ]


async def _edit_step(message: Message, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        await message.answer(text, reply_markup=markup)
    except Exception:
        await message.answer(text, reply_markup=markup)


def _site_kb() -> InlineKeyboardMarkup:
    by_key = {key: (label, f"wiz:site:{key}") for label, key, _ in AUCTION_SITES}
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=by_key["copart_us"][0], callback_data=by_key["copart_us"][1]),
                InlineKeyboardButton(text=by_key["iaai_us"][0], callback_data=by_key["iaai_us"][1]),
            ],
            [
                InlineKeyboardButton(text=by_key["copart_ca"][0], callback_data=by_key["copart_ca"][1]),
                InlineKeyboardButton(text=by_key["iaai_ca"][0], callback_data=by_key["iaai_ca"][1]),
            ],
            [InlineKeyboardButton(text="🕒 Попередні пошуки", callback_data="wiz:history")],
        ]
    )


def _makes_kb() -> InlineKeyboardMarkup:
    makes = sorted(_merged_catalog().keys())
    return InlineKeyboardMarkup(inline_keyboard=_chunk([(m, f"wiz:make:{m}") for m in makes], 3))


def _models_kb(make: str) -> InlineKeyboardMarkup:
    models = _merged_catalog().get(make.upper(), [])
    rows = _chunk([(m, f"wiz:model:{m}") for m in models], 3) if models else []
    rows.append([InlineKeyboardButton(text="Будь-яка", callback_data="wiz:model:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _years_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(y, f"wiz:year:{y}") for y in YEARS_LIST], 5)
    rows.append([InlineKeyboardButton(text="Будь-які", callback_data="wiz:year:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _fuel_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(f, f"wiz:fuel:{f}") for f in FUEL_OPTIONS], 2)
    rows.append([InlineKeyboardButton(text="Будь-яке", callback_data="wiz:fuel:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _volume_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(v, f"wiz:vol:{v}") for v in VOLUME_OPTIONS], 2)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:vol:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _drive_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(d, f"wiz:drive:{d}") for d in DRIVE_OPTIONS], 2)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:drive:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _trans_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(t, f"wiz:trans:{t}") for t in TRANS_OPTIONS], 2)
    rows.append([InlineKeyboardButton(text="Будь-яка", callback_data="wiz:trans:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _mileage_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(m, f"wiz:mile:{m}") for m in MILEAGE_OPTIONS], 3)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:mile:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _auction_day_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(label, f"wiz:day:{code}") for label, code in AUCTION_DAYS], 3)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:day:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _budget_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=label, callback_data=f"wiz:bn:{val}")] for label, val in BUDGET_OPTIONS]
    rows.append([InlineKeyboardButton(text="Будь-який бюджет", callback_data="wiz:bn:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _build_filtered_search_url(site_key: str, make: str, model: str, year: str) -> str:
    site_map = {key: base for _, key, base in AUCTION_SITES}
    base = site_map.get(site_key, "https://www.copart.com/lotSearchResults/?free=true&query=")
    parts = [
        p
        for p in (
            "" if make == "ANY" else make,
            "" if model == "ANY" else model,
            "" if year == "ANY" else year.rstrip("+"),
        )
        if p
    ]
    return f"{base}{quote_plus(' '.join(parts) if parts else 'auto')}"


def _human_summary_lines(data: dict, site_label: str, buy_now_max: str) -> str:
    make = data.get("make", "ANY")
    model = data.get("model", "ANY")
    car_text = f"{make} {'' if model == 'ANY' else model}".strip() or "Будь-яка марка"
    year = "Будь-який" if data.get("year", "ANY") == "ANY" else data["year"]
    fuel = "Будь-яке" if data.get("fuel", "ANY") == "ANY" else data["fuel"]
    vol = "Будь-який" if data.get("volume", "ANY") == "ANY" else data["volume"]
    drive = "Будь-який" if data.get("drive", "ANY") == "ANY" else data["drive"]
    trans = "Будь-яка" if data.get("transmission", "ANY") == "ANY" else data["transmission"]
    mile = "Будь-який" if data.get("mileage", "ANY") == "ANY" else f"до {data['mileage']}"
    day = DAY_LABELS.get(data.get("auction_day", "ANY"), "Будь-який")
    budget = "Будь-який бюджет" if buy_now_max == "ANY" else f"до {int(buy_now_max):,} $".replace(",", " ")

    return (
        f"• Майданчик: <b>{site_label}</b>\n"
        f"• Авто: <b>{car_text}</b> ({year})\n"
        f"• Паливо / Об'єм: <b>{fuel}</b> / <b>{vol}</b>\n"
        f"• Привід / КПП: <b>{drive}</b> / <b>{trans}</b>\n"
        f"• Пробіг: <b>{mile}</b>\n"
        f"• День аукціону: <b>{day}</b>\n"
        f"• Бюджет: <b>{budget}</b>"
    )


def _extract_lot_price(payload: dict) -> int:
    for key in ("buy_now", "bid", "current_bid", "price"):
        val = payload.get(key)
        if isinstance(val, (int, float)) and val > 0:
            return int(val)
        if isinstance(val, str):
            digits = "".join(ch for ch in val if ch.isdigit())
            if digits:
                return int(digits)
    return 0


async def _send_matching_lots(
    message: Message,
    make: str,
    model: str,
    year: str,
    buy_now_max: str,
) -> int:
    """Отправляет до 3+ подходящих карточек из lot_cache с мягким фильтром по бюджету."""
    make_u = "" if make == "ANY" else make.upper()
    model_u = "" if model == "ANY" else model.upper()
    min_year = int(year.rstrip("+")) if year and year != "ANY" and year.rstrip("+").isdigit() else None
    max_price = int(buy_now_max) if buy_now_max.isdigit() else None

    try:
        with _DB_LOCK:
            with _get_conn() as conn:
                rows = conn.execute("SELECT payload_json FROM lot_cache ORDER BY rowid DESC LIMIT 300").fetchall()
    except sqlite3.Error:
        return 0

    exact: list[dict] = []
    relaxed: list[dict] = []

    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        title = str(payload.get("title") or "").upper()
        if make_u and make_u not in title:
            continue
        if model_u and model_u not in title:
            continue
        if min_year:
            years_in_title = [int(tok) for tok in title.split() if tok.isdigit() and 1990 <= int(tok) <= 2030]
            if years_in_title and years_in_title[0] < min_year:
                continue

        price = _extract_lot_price(payload)
        if max_price is not None and price > 0 and price <= max_price:
            exact.append(payload)
        else:
            relaxed.append(payload)

    chosen = exact[:3]
    if len(chosen) < 3:
        for item in relaxed:
            if item not in chosen:
                chosen.append(item)
            if len(chosen) >= 3:
                break

    for lot in chosen:
        await send_lot_card(message, lot)
    return len(chosen)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if user:
        await asyncio.to_thread(upsert_user, user.id, user.username, user.full_name)
    await message.answer("Вітаю в <b>AutoShineImport</b>! Оберіть потрібний розділ:", reply_markup=main_reply_keyboard())


@router.message(F.text == "🚗 Шукати авто")
async def btn_search_car(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "<b>Крок 1/8.</b> Оберіть майданчик (США зверху, Канада знизу):",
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
        await _edit_step(callback.message, "Історія пошуків поки порожня.", _site_kb())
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
        await _edit_step(callback.message, "<b>Крок 2/8.</b> Яка марка? Оберіть кнопкою або введіть текстом.", _makes_kb())


@router.message(WizardStates.waiting_make_text)
async def msg_wiz_make(message: Message, state: FSMContext) -> None:
    make = (message.text or "").strip().upper()
    if not make:
        await message.answer("Введіть назву марки англійською (наприклад, HONDA).")
        return
    await state.update_data(make=make)
    await state.set_state(WizardStates.waiting_model_text)
    await message.answer(f"<b>Крок 3/8.</b> Модель для <b>{make}</b>:", reply_markup=_models_kb(make))


@router.callback_query(F.data.startswith("wiz:make:"))
async def cb_wiz_make(callback: CallbackQuery, state: FSMContext) -> None:
    make = callback.data.split(":", 2)[2].strip().upper()
    await state.update_data(make=make)
    await state.set_state(WizardStates.waiting_model_text)
    await callback.answer()
    if callback.message:
        await _edit_step(callback.message, f"<b>Крок 3/8.</b> Модель для <b>{make}</b>:", _models_kb(make))


@router.message(WizardStates.waiting_model_text)
async def msg_wiz_model(message: Message, state: FSMContext) -> None:
    model = (message.text or "").strip().upper()
    if not model:
        await message.answer("Введіть модель або оберіть кнопкою.")
        return
    await state.update_data(model=model)
    await state.set_state(WizardStates.waiting_year_text)
    await message.answer("<b>Крок 4/8.</b> Роки випуску:", reply_markup=_years_kb())


@router.callback_query(F.data.startswith("wiz:model:"))
async def cb_wiz_model(callback: CallbackQuery, state: FSMContext) -> None:
    model = callback.data.split(":", 2)[2]
    await state.update_data(model=model)
    await state.set_state(WizardStates.waiting_year_text)
    await callback.answer()
    if callback.message:
        await _edit_step(callback.message, "<b>Крок 4/8.</b> Роки випуску:", _years_kb())


@router.message(WizardStates.waiting_year_text)
async def msg_wiz_year(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    await state.update_data(year=raw or "ANY")
    await state.set_state(None)
    await message.answer("<b>Крок 5/8.</b> Тип палива:", reply_markup=_fuel_kb())


@router.callback_query(F.data.startswith("wiz:year:"))
async def cb_wiz_year(callback: CallbackQuery, state: FSMContext) -> None:
    year = callback.data.split(":", 2)[2]
    await state.update_data(year=year)
    await state.set_state(None)
    await callback.answer()
    if callback.message:
        await _edit_step(callback.message, "<b>Крок 5/8.</b> Тип палива:", _fuel_kb())


@router.callback_query(F.data.startswith("wiz:fuel:"))
async def cb_wiz_fuel(callback: CallbackQuery, state: FSMContext) -> None:
    fuel = callback.data.split(":", 2)[2]
    await state.update_data(fuel=fuel)
    await callback.answer()
    if callback.message:
        await _edit_step(callback.message, "<b>Крок 6/8.</b> Об'єм двигуна:", _volume_kb())


@router.callback_query(F.data.startswith("wiz:vol:"))
async def cb_wiz_vol(callback: CallbackQuery, state: FSMContext) -> None:
    vol = callback.data.split(":", 2)[2]
    await state.update_data(volume=vol)
    await callback.answer()
    if callback.message:
        await _edit_step(callback.message, "<b>Крок 7/8.</b> Привід:", _drive_kb())


@router.callback_query(F.data.startswith("wiz:drive:"))
async def cb_wiz_drive(callback: CallbackQuery, state: FSMContext) -> None:
    drive = callback.data.split(":", 2)[2]
    await state.update_data(drive=drive)
    await callback.answer()
    if callback.message:
        await _edit_step(callback.message, "<b>Крок 8/8.</b> Коробка передач:", _trans_kb())


@router.callback_query(F.data.startswith("wiz:trans:"))
async def cb_wiz_trans(callback: CallbackQuery, state: FSMContext) -> None:
    trans = callback.data.split(":", 2)[2]
    await state.update_data(transmission=trans)
    await callback.answer()
    if callback.message:
        await _edit_step(callback.message, "Пробіг до скількох миль?", _mileage_kb())


@router.callback_query(F.data.startswith("wiz:mile:"))
async def cb_wiz_mile(callback: CallbackQuery, state: FSMContext) -> None:
    mile = callback.data.split(":", 2)[2]
    await state.update_data(mileage=mile)
    await callback.answer()
    if callback.message:
        await _edit_step(callback.message, "На який день аукціон?", _auction_day_kb())


@router.callback_query(F.data.startswith("wiz:day:"))
async def cb_wiz_day(callback: CallbackQuery, state: FSMContext) -> None:
    day = callback.data.split(":", 2)[2]
    await state.update_data(auction_day=day)
    await state.set_state(WizardStates.waiting_buy_now_price)
    await callback.answer()
    if callback.message:
        await _edit_step(
            callback.message,
            "Оберіть бюджет (Ціна Buy Now) або напишіть суму числом у USD:",
            _budget_kb(),
        )


@router.callback_query(F.data.startswith("wiz:bn:"))
async def cb_wiz_bn(callback: CallbackQuery, state: FSMContext) -> None:
    bn = callback.data.split(":", 2)[2]
    await callback.answer()
    if callback.message:
        await _finalize_search(
            callback.message,
            callback.from_user.id if callback.from_user else None,
            state,
            bn,
            edit=True,
        )


@router.message(WizardStates.waiting_buy_now_price)
async def msg_wiz_bn_price(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip().replace("$", "").replace(" ", "")
    bn = raw if raw.isdigit() else "ANY"
    await _finalize_search(message, message.from_user.id if message.from_user else None, state, bn, edit=False)


async def _finalize_search(
    message: Message,
    user_id: int | None,
    state: FSMContext,
    buy_now_max: str,
    edit: bool,
) -> None:
    data = await state.get_data()
    await state.clear()

    site_key = data.get("site", "copart_us")
    site_label = next((label for label, k, _ in AUCTION_SITES if k == site_key), "🇺🇸 Copart США")
    make = data.get("make", "ANY")
    model = data.get("model", "ANY")
    year = data.get("year", "ANY")
    car_label = f"{make} {'' if model == 'ANY' else model}".strip() or "авто"

    if user_id:
        saved_label = f"{site_label} — {car_label} ({year})"
        await asyncio.to_thread(add_watch, user_id, saved_label)

    sent_count = await _send_matching_lots(message, make, model, year, buy_now_max)
    search_url = _build_filtered_search_url(site_key, make, model, year)
    bidfax_url = f"https://en.bidfax.info/?search={quote_plus(car_label)}"
    lead_text = f"Вітаю! Заявка з бота AutoShineImport: {car_label} ({site_label})"

    if sent_count >= 3:
        status_note = f"Підібрано <b>{sent_count}</b> актуальні варіанти за вашими параметрами."
    elif sent_count > 0:
        status_note = (
            f"Зараз у швидкій базі доступно <b>{sent_count}</b> авто за цим запитом. "
            "Решту актуальних торгів дивіться за кнопкою нижче або залиште заявку менеджеру."
        )
    else:
        status_note = (
            "За цими параметрами у швидкій базі зараз немає готових карток — "
            "відкрийте живі торги за кнопкою нижче або передайте запит менеджеру для ручного підбору."
        )

    text = (
        f"🤝 <b>Підбір готовий</b>\n\n"
        f"{_human_summary_lines(data, site_label, buy_now_max)}\n\n"
        f"{status_note}"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"🌐 Всі лоти на {site_label} ↗", url=search_url)],
            [InlineKeyboardButton(text="📊 Історія цін на Bidfax ↗", url=bidfax_url)],
            [InlineKeyboardButton(text="⭐ Зберегти запит в обране", callback_data="fav:save_filter")],
            [InlineKeyboardButton(text="📝 Залишити заявку менеджеру ↗", url=manager_direct_url(lead_text))],
            [InlineKeyboardButton(text="🔄 Новий пошук", callback_data="wiz:restart")],
        ]
    )
    if edit:
        await _edit_step(message, text, kb)
    else:
        await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "wiz:restart")
async def cb_wiz_restart(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.clear()
    if callback.message:
        await _edit_step(
            callback.message,
            "<b>Крок 1/8.</b> Оберіть майданчик (США зверху, Канада знизу):",
            _site_kb(),
        )


@router.callback_query(F.data.startswith("fav:add:"))
async def cb_fav_add(callback: CallbackQuery) -> None:
    user = callback.from_user
    if not user or not callback.message:
        await callback.answer()
        return
    lot_key = callback.data.split(":", 2)[2]
    lot = await asyncio.to_thread(get_lot_by_number, lot_key) or {"lot_number": lot_key, "title": f"Лот {lot_key}"}
    title = str(lot.get("title") or f"Лот {lot_key}")
    await asyncio.to_thread(_save_favorite_sync, user.id, lot_key, title, lot)
    await callback.answer("Додано в обране ⭐", show_alert=False)


@router.callback_query(F.data == "fav:save_filter")
async def cb_fav_save_filter(callback: CallbackQuery) -> None:
    user = callback.from_user
    if not user or not callback.message:
        await callback.answer()
        return
    text = callback.message.text or "Фільтр пошуку"
    key = f"filter:{callback.message.message_id}"
    await asyncio.to_thread(_save_favorite_sync, user.id, key, text[:120], {"summary": text})
    await callback.answer("Збережено в обране ⭐", show_alert=False)


@router.callback_query(F.data.startswith("fav:del:"))
async def cb_fav_del(callback: CallbackQuery) -> None:
    user = callback.from_user
    await callback.answer()
    if not user or not callback.message:
        return
    raw_id = callback.data.split(":", 2)[2]
    if raw_id.isdigit():
        await asyncio.to_thread(_remove_favorite_sync, int(raw_id), user.id)
        await _edit_step(callback.message, "Видалено з обраного.", InlineKeyboardMarkup(inline_keyboard=[]))


@router.message(F.text == "🔍 Перевірка VIN / Лоту")
async def btn_check_vin_lot(message: Message, state: FSMContext) -> None:
    await state.set_state(WizardStates.waiting_lot_or_vin)
    await message.answer("Введіть <b>VIN-код</b> (17 символів) або <b>номер лоту</b>.")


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
        lot = await asyncio.wait_for(parser.fetch_copart_lot(lot_id, domain=domain), timeout=9.0)
        if lot:
            await send_lot_card(message, lot)
            return
        site_label = "🇨🇦 Copart Канада" if "copart.ca" in (domain or "") else "🇺🇸 Copart США"
        lead_text = f"Вітаю! Цікавить лот {lot_id} ({site_label})."
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=f"🌐 Відкрити на {site_label} ↗", url=f"https://www.{domain}/lot/{lot_id}")],
                [InlineKeyboardButton(text="📊 Bidfax ↗", url=f"https://en.bidfax.info/?search={lot_id}")],
                [InlineKeyboardButton(text="⭐ В обране", callback_data=f"fav:add:{lot_id}")],
                [InlineKeyboardButton(text="✍️ Написати менеджеру ↗", url=manager_direct_url(lead_text))],
            ]
        )
        await message.answer(
            f"Не вдалося автоматично завантажити фото для лоту <code>{lot_id}</code>. "
            "Відкрийте його за посиланням або передайте менеджеру:",
            reply_markup=kb,
        )
        return

    lead_text = f"Вітаю! Заявка з бота AutoShineImport: перевірка VIN {vin}"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Історія на Bidfax ↗", url=f"https://en.bidfax.info/?search={vin}")],
            [InlineKeyboardButton(text="✍️ Написати менеджеру ↗", url=manager_direct_url(lead_text))],
        ]
    )
    await message.answer(f"VIN <code>{vin}</code> готовий до перевірки:", reply_markup=kb)


@router.message(F.text == "👨‍💼 Зв'язатися з менеджером")
async def btn_manager(message: Message) -> None:
    text = "Вітаю! Заявка з бота AutoShineImport: потрібна допомога з підбором або перевіркою авто."
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="✍️ Написати менеджеру ↗", url=manager_direct_url(text))]]
    )
    await message.answer(
        "Натисніть кнопку нижче — у чаті з менеджером одразу підставиться готове повідомлення.",
        reply_markup=kb,
    )


@router.message(F.text == "🧮 Калькулятор розмитнення")
async def btn_calculator(message: Message) -> None:
    await message.answer(
        "Розрахунок виконується за тарифами з <code>mad-dev.pp.ua/calculator</code>. "
        "Надішліть <code>/lot &lt;номер&gt;</code>, щоб порахувати конкретне авто."
    )


@router.message(F.text == "⭐ Обране")
async def btn_favorites(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    favs = await asyncio.to_thread(_list_favorites_sync, user.id)
    if not favs:
        await message.answer("Список обраного поки порожній.")
        return
    for fav_id, lot_key, title, payload in favs[:10]:
        if payload.get("lot_number"):
            await send_lot_card(message, payload)
        else:
            kb = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="🗑 Видалити", callback_data=f"fav:del:{fav_id}")]]
            )
            await message.answer(f"⭐ <b>{title}</b>", reply_markup=kb)


@router.message(F.text == "🔥 Гарячі лоти дня")
async def btn_hot_lots(message: Message) -> None:
    await message.answer("Натисніть <b>🚗 Шукати авто</b>, щоб обрати день аукціону та переглянути актуальні пропозиції.")


@router.message(F.text == "ℹ️ Як ми працюємо")
async def btn_how_we_work(message: Message) -> None:
    await message.answer(
        "1. Підбираємо діючі лоти на Copart / IAAI (США та Канада).\n"
        "2. Перевіряємо VIN, історію продажів на Bidfax та фото.\n"
        "3. Рахуємо доставку, аукціонні збори та розмитнення."
    )


@router.message(F.text.startswith("/watch "))
async def cmd_watch(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    q = (message.text or "").split(maxsplit=1)[1].strip()
    if q:
        wid = await asyncio.to_thread(add_watch, user.id, q)
        await message.answer(f"Підписку <code>#{wid}</code> додано.")


@router.message(F.text.startswith("/unwatch "))
async def cmd_unwatch(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    raw_id = (message.text or "").split(maxsplit=1)[1].strip()
    if raw_id.isdigit():
        removed = await asyncio.to_thread(remove_watch, int(raw_id), user.id)
        await message.answer("Видалено." if removed else "Не знайдено.")
