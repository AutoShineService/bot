from typing import Any
from urllib.parse import quote, quote_plus

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from config import AUCTION_SITES, MANAGER_USERNAME
from services.calculator import build_bidfax_url

# ------------------------------------------------------------ кнопки головного меню

BTN_SEARCH = "🚗 Шукати авто"
BTN_CALC = "🧮 Калькулятор розмитнення"
BTN_VIN = "🔍 Перевірка VIN / Лоту"
BTN_FAVS = "⭐ Обране"
BTN_HOT = "🔥 Гарячі лоти дня"
BTN_HOW = "ℹ️ Як ми працюємо"
BTN_MANAGER = "👨‍💼 Зв'язатися з менеджером"

# ------------------------------------------------------------ довідники опцій майстра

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
    "LEXUS": ["CT", "ES", "GX", "NX", "RX"],
    "MAZDA": ["CX-30", "CX-5", "CX-9", "MAZDA3", "MAZDA6"],
    "MERCEDES-BENZ": ["C 300", "E 350", "GLA 250", "GLC 300", "GLE 350"],
    "NISSAN": ["ALTIMA", "KICKS", "PATHFINDER", "ROGUE", "SENTRA"],
    "SUBARU": ["CROSSTREK", "FORESTER", "OUTBACK", "WRX"],
    "TESLA": ["MODEL 3", "MODEL S", "MODEL X", "MODEL Y"],
    "TOYOTA": ["C-HR", "CAMRY", "COROLLA", "HIGHLANDER", "PRIUS", "RAV4", "TACOMA", "TUNDRA"],
    "VOLKSWAGEN": ["ATLAS", "GOLF", "ID.4", "JETTA", "PASSAT", "TIGUAN"],
    "VOLVO": ["S60", "XC40", "XC60", "XC90"],
}

YEARS_LIST = [f"{y}+" for y in range(2016, 2026)]

FUEL_OPTIONS = {"gas": "⛽ Бензин", "ev": "⚡ Електро", "ANY": "Будь-яке"}
VOLUME_OPTIONS = {"15": "1.5 л", "20": "2.0 л", "25": "2.5 л", "30": "3.0+ л", "ANY": "Будь-який"}
DRIVE_OPTIONS = {
    "FWD": "Передній (FWD)",
    "RWD": "Задній (RWD)",
    "AWD": "Повний (AWD/4WD)",
    "ANY": "Будь-який",
}
TRANS_OPTIONS = {"AT": "Автомат", "MT": "Механіка", "ANY": "Будь-яка"}
MILEAGE_OPTIONS = {
    "50000": "До 50 тис. миль",
    "100000": "До 100 тис. миль",
    "150000": "До 150 тис. миль",
    "ANY": "Будь-який",
}
DAY_OPTIONS = {
    "today": "Сьогодні",
    "tomorrow": "Завтра",
    "3days": "Найближчі 3 дні",
    "ANY": "Будь-який",
}
BUDGET_OPTIONS = {
    "10000": "До 10 000 $",
    "15000": "До 15 000 $",
    "25000": "До 25 000 $",
    "ANY": "Будь-який бюджет",
}

# Поле callback -> {значення: підпис}. Використовується для валідації та підсумку.
OPTION_LABELS: dict[str, dict[str, str]] = {
    "site": {k: v["label"] for k, v in AUCTION_SITES.items()},
    "fuel": FUEL_OPTIONS,
    "vol": VOLUME_OPTIONS,
    "drive": DRIVE_OPTIONS,
    "trans": TRANS_OPTIONS,
    "mile": MILEAGE_OPTIONS,
    "day": DAY_OPTIONS,
    "bn": BUDGET_OPTIONS,
}


# ------------------------------------------------------------ допоміжні функції

def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def _chunk(items: list[tuple[str, str]], cols: int) -> list[list[InlineKeyboardButton]]:
    return [[_btn(label, data) for label, data in items[i : i + cols]] for i in range(0, len(items), cols)]


def _with_back(rows: list[list[InlineKeyboardButton]], step: str) -> InlineKeyboardMarkup:
    rows.append([_btn("⬅️ Назад", f"wiz:back:{step}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _options_kb(field: str, step: str, options: dict[str, str], cols: int) -> InlineKeyboardMarkup:
    items = [(label, f"wiz:pick:{field}:{value}") for value, label in options.items() if value != "ANY"]
    rows = _chunk(items, cols)
    if "ANY" in options:
        rows.append([_btn(options["ANY"], f"wiz:pick:{field}:ANY")])
    return _with_back(rows, step)


def manager_url(text: str) -> str:
    base = f"https://t.me/{MANAGER_USERNAME}" if MANAGER_USERNAME else "https://t.me/"
    return f"{base}?text={quote(text, safe='')}"


def lot_lead_text(lot: dict[str, Any]) -> str:
    number = str(lot.get("lot_number") or "").strip()
    title = str(lot.get("title") or "").strip() or "авто"
    auction = str(lot.get("auction") or "").strip()
    currency = str(lot.get("currency") or "USD")
    try:
        price = int(lot.get("price") or lot.get("bid") or lot.get("buy_now") or 0)
    except (TypeError, ValueError):
        price = 0
    details = [title]
    if auction:
        details.append(auction)
    if price > 0:
        details.append(f"ставка {price} {currency}")
    return f"Вітаю! Цікавить лот {number} ({', '.join(details)})."


def request_lead_text(car_label: str, site_label: str) -> str:
    return f"Вітаю! Заявка з бота AutoShineImport: {car_label} ({site_label})"


def vin_lead_text(vin: str) -> str:
    return f"Вітаю! Заявка з бота AutoShineImport: перевірка VIN {vin}"


GENERAL_LEAD_TEXT = "Вітаю! Хочу проконсультуватися щодо підбору та пригону авто з США/Канади."


# ------------------------------------------------------------ головне меню

def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        resize_keyboard=True,
        keyboard=[
            [KeyboardButton(text=BTN_SEARCH), KeyboardButton(text=BTN_CALC)],
            [KeyboardButton(text=BTN_VIN), KeyboardButton(text=BTN_FAVS)],
            [KeyboardButton(text=BTN_HOT), KeyboardButton(text=BTN_HOW)],
            [KeyboardButton(text=BTN_MANAGER)],
        ],
    )


# ------------------------------------------------------------ кроки майстра

def site_kb() -> InlineKeyboardMarkup:
    keys = list(AUCTION_SITES.keys())
    rows = [
        [_btn(AUCTION_SITES[k]["label"], f"wiz:pick:site:{k}") for k in keys[i : i + 2]]
        for i in range(0, len(keys), 2)
    ]
    rows.append([_btn("🕒 Попередні пошуки", "wiz:history")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def makes_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(m, f"wiz:pick:make:{m}") for m in sorted(CATALOG)], 3)
    rows.append([_btn("Будь-яка марка", "wiz:pick:make:ANY")])
    return _with_back(rows, "make")


def models_kb(make: str) -> InlineKeyboardMarkup:
    models = list(dict.fromkeys(CATALOG.get((make or "").upper(), [])))
    rows = _chunk([(m, f"wiz:pick:model:{m}") for m in models], 3)
    rows.append([_btn("Будь-яка модель", "wiz:pick:model:ANY")])
    return _with_back(rows, "model")


def years_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(y, f"wiz:pick:year:{y}") for y in YEARS_LIST], 5)
    rows.append([_btn("Будь-який рік", "wiz:pick:year:ANY")])
    return _with_back(rows, "year")


def fuel_kb() -> InlineKeyboardMarkup:
    return _options_kb("fuel", "fuel", FUEL_OPTIONS, 2)


def volume_kb() -> InlineKeyboardMarkup:
    return _options_kb("vol", "volume", VOLUME_OPTIONS, 2)


def drive_kb() -> InlineKeyboardMarkup:
    return _options_kb("drive", "drive", DRIVE_OPTIONS, 1)


def trans_kb() -> InlineKeyboardMarkup:
    return _options_kb("trans", "trans", TRANS_OPTIONS, 2)


def mileage_kb() -> InlineKeyboardMarkup:
    return _options_kb("mile", "mile", MILEAGE_OPTIONS, 1)


def day_kb() -> InlineKeyboardMarkup:
    return _options_kb("day", "day", DAY_OPTIONS, 1)


def budget_kb() -> InlineKeyboardMarkup:
    return _options_kb("bn", "budget", BUDGET_OPTIONS, 1)


# ------------------------------------------------------------ результати пошуку

def build_search_url(filters: dict[str, Any]) -> str:
    site = AUCTION_SITES.get(str(filters.get("site")), AUCTION_SITES["copart_us"])
    parts = [
        str(filters.get(k) or "")
        for k in ("make", "model")
        if str(filters.get(k) or "ANY") != "ANY"
    ]
    year = str(filters.get("year") or "ANY")
    if year != "ANY":
        parts.append(year.rstrip("+"))
    return f"{site['search_url']}{quote_plus(' '.join(parts) if parts else 'auto')}"


def search_result_kb(
    search_url: str,
    site_label: str,
    car_label: str,
    found: bool,
) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"🌐 Всі лоти на {site_label} ↗", url=search_url)],
        [InlineKeyboardButton(text="📊 Історія цін на Bidfax ↗", url=f"https://en.bidfax.info/?search={quote_plus(car_label)}")],
    ]
    if found:
        rows.append([_btn("⭐ Зберегти запит в обране", "fav:save_filter")])
    rows.append(
        [InlineKeyboardButton(text="📝 Залишити заявку менеджеру ↗", url=manager_url(request_lead_text(car_label, site_label)))]
    )
    rows.append([_btn("🔄 Новий пошук", "wiz:restart")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ------------------------------------------------------------ картка лоту

def lot_card_kb(lot: dict[str, Any], saved: bool = False) -> InlineKeyboardMarkup:
    lot_no = str(lot.get("lot_number") or "").strip()
    site = AUCTION_SITES.get(str(lot.get("site_key")), AUCTION_SITES["copart_us"])
    auction_url = str(lot.get("url") or "").strip() or (
        f"{site['lot_url']}{lot_no}" if lot_no else site["search_url"]
    )

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text="🌐 На аукціоні ↗", url=auction_url),
            InlineKeyboardButton(text="📊 Bidfax (продажі) ↗", url=build_bidfax_url(lot)),
        ]
    ]
    if lot_no:
        fav = _btn("✅ В обраному (прибрати)", f"fav:rm:{lot_no}") if saved else _btn("⭐ В обране", f"fav:add:{lot_no}")
        rows.append([fav, _btn("🧮 Розрахунок під ключ", f"calc:lot:{lot_no}")])
    rows.append([InlineKeyboardButton(text="✍️ Написати менеджеру ↗", url=manager_url(lot_lead_text(lot)))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ------------------------------------------------------------ менеджер / помилки

def lead_manager_kb(text: str = GENERAL_LEAD_TEXT, label: str = "✍️ Написати менеджеру ↗") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=label, url=manager_url(text))]])


def lot_not_found_kb(lot_key: str, domain: str = "copart.com") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🌐 Copart ↗", url=f"https://www.{domain}/lot/{lot_key}")],
            [InlineKeyboardButton(text="📊 Bidfax ↗", url=f"https://en.bidfax.info/?search={quote_plus(lot_key)}")],
            [InlineKeyboardButton(text="✍️ Написати менеджеру ↗", url=manager_url(f"Вітаю! Цікавить лот {lot_key} (Copart)."))],
        ]
    )


def vin_kb(vin: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Історія на Bidfax ↗", url=f"https://en.bidfax.info/?search={quote_plus(vin)}")],
            [InlineKeyboardButton(text="✍️ Написати менеджеру ↗", url=manager_url(vin_lead_text(vin)))],
        ]
    )
