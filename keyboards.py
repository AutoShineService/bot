from urllib.parse import quote
from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from config import MANAGER_USERNAME

MENU_BUTTON_TEXTS = {
    "🚗 Шукати авто",
    "🔥 Гарячі лоти дня",
    "🧮 Калькулятор розмитнення",
    "🔍 Перевірка VIN / Лоту",
    "⭐ Обране",
    "👨‍💼 Залишити заявку",
    "ℹ️ Як ми працюємо",
}

AUCTION_LABELS: dict[str, str] = {
    "Copart_US": "🇺🇸 Copart США",
    "IAAI_US": "🇺🇸 IAAI США",
    "Copart_CA": "🇨🇦 Copart Канада",
    "IAAI_CA": "🇨🇦 IAAI Канада",
}

SALE_WINDOW_LABELS: dict[str, str] = {
    "TODAY": "Сьогодні",
    "TOMORROW": "Завтра",
    "3DAYS": "Найближчі 3 дні",
    "BUY_NOW": "Buy Now (купити зараз)",
    "ANY": "Будь-які найближчі",
}

POPULAR_BRANDS = [
    "TESLA", "NISSAN", "BMW",
    "AUDI", "MERCEDES-BENZ", "TOYOTA",
    "FORD", "HONDA", "HYUNDAI",
    "KIA", "VOLKSWAGEN", "LEXUS",
    "MAZDA", "SUBARU", "JEEP",
    "VOLVO", "CHEVROLET", "MITSUBISHI",
]

MODELS_BY_BRAND: dict[str, list[str]] = {
    "TESLA": ["MODEL 3", "MODEL Y", "MODEL S", "MODEL X", "CYBERTRUCK"],
    "NISSAN": ["ROGUE", "T33", "SENTRA", "ALTIMA", "LEAF", "PATHFINDER", "KICKS"],
    "KIA": ["K5", "SPORTAGE", "SORENTO", "OPTIMA", "FORTE", "NIRO"],
    "MERCEDES-BENZ": ["C-CLASS", "E-CLASS", "GLC", "GLE", "CLA", "S-CLASS"],
    "BMW": ["3 SERIES", "5 SERIES", "X3", "X5", "X1", "X6"],
    "AUDI": ["A4", "A6", "Q5", "Q7", "A5", "E-TRON"],
    "TOYOTA": ["CAMRY", "RAV4", "COROLLA", "HIGHLANDER", "PRIUS", "TACOMA"],
    "FORD": ["FUSION", "ESCAPE", "MUSTANG", "EXPLORER", "EDGE", "F-150"],
    "HONDA": ["CIVIC", "ACCORD", "CR-V", "HR-V", "PILOT"],
    "HYUNDAI": ["ELANTRA", "SONATA", "TUCSON", "SANTA FE", "KONA"],
    "VOLKSWAGEN": ["JETTA", "PASSAT", "TIGUAN", "ATLAS", "GOLF"],
    "LEXUS": ["RX", "NX", "ES", "IS", "GX"],
    "MAZDA": ["CX-5", "MAZDA3", "MAZDA6", "CX-9", "CX-30"],
    "SUBARU": ["OUTBACK", "FORESTER", "CROSSTREK", "IMPREZA", "WRX"],
    "JEEP": ["GRAND CHEROKEE", "CHEROKEE", "COMPASS", "WRANGLER"],
    "VOLVO": ["XC60", "XC90", "S60", "V60", "XC40"],
    "CHEVROLET": ["MALIBU", "EQUINOX", "CRUZE", "TRAX", "CAMARO"],
    "MITSUBISHI": ["OUTLANDER", "ECLIPSE CROSS", "ASX", "LANCER"],
}


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🚗 Шукати авто"), KeyboardButton(text="🔥 Гарячі лоти дня")],
            [KeyboardButton(text="🧮 Калькулятор розмитнення"), KeyboardButton(text="🔍 Перевірка VIN / Лоту")],
            [KeyboardButton(text="⭐ Обране"), KeyboardButton(text="👨‍💼 Залишити заявку")],
            [KeyboardButton(text="ℹ️ Як ми працюємо")],
        ],
        resize_keyboard=True,
    )


def auction_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🇺🇸 Copart США", callback_data="f_auc:Copart_US"),
                InlineKeyboardButton(text="🇺🇸 IAAI США", callback_data="f_auc:IAAI_US"),
            ],
            [
                InlineKeyboardButton(text="🇨🇦 Copart Канада", callback_data="f_auc:Copart_CA"),
                InlineKeyboardButton(text="🇨🇦 IAAI Канада", callback_data="f_auc:IAAI_CA"),
            ],
        ]
    )


def brands_kb() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(POPULAR_BRANDS), 3):
        rows.append(
            [
                InlineKeyboardButton(text=b, callback_data=f"f_brand:{b}")
                for b in POPULAR_BRANDS[i : i + 3]
            ]
        )
    rows.append([InlineKeyboardButton(text="⬅️ Назад до аукціонів", callback_data="restart_search")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def models_kb(brand: str) -> InlineKeyboardMarkup:
    models = MODELS_BY_BRAND.get(brand.upper(), [])
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(models), 2):
        rows.append(
            [
                InlineKeyboardButton(text=m, callback_data=f"f_model:{m}")
                for m in models[i : i + 2]
            ]
        )
    rows.append([InlineKeyboardButton(text="Будь-яка", callback_data="f_model:ANY")])
    rows.append([InlineKeyboardButton(text="⬅️ Змінити марку", callback_data="back_to_brand")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def years_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="2018+", callback_data="f_year:2018+"),
                InlineKeyboardButton(text="2020+", callback_data="f_year:2020+"),
                InlineKeyboardButton(text="2023+", callback_data="f_year:2023+"),
            ],
            [
                InlineKeyboardButton(text="2024+", callback_data="f_year:2024+"),
                InlineKeyboardButton(text="2025+", callback_data="f_year:2025+"),
            ],
            [InlineKeyboardButton(text="Будь-який", callback_data="f_year:ANY")],
        ]
    )


def sale_window_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🕒 Сьогодні", callback_data="f_win:TODAY"),
                InlineKeyboardButton(text="📅 Завтра", callback_data="f_win:TOMORROW"),
            ],
            [
                InlineKeyboardButton(text="📆 Найближчі 3 дні", callback_data="f_win:3DAYS"),
                InlineKeyboardButton(text="⚡ Buy Now", callback_data="f_win:BUY_NOW"),
            ],
            [InlineKeyboardButton(text="Будь-який", callback_data="f_win:ANY")],
        ]
    )


def engine_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="до 1.5 л", callback_data="f_eng:1.5"),
                InlineKeyboardButton(text="2.0 л", callback_data="f_eng:2.0"),
            ],
            [
                InlineKeyboardButton(text="3.0+ л", callback_data="f_eng:3.0"),
                InlineKeyboardButton(text="⚡ Електро", callback_data="f_eng:ELECTRIC"),
            ],
            [InlineKeyboardButton(text="Будь-який", callback_data="f_eng:ANY")],
        ]
    )


def drive_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Передній (FWD)", callback_data="f_drv:FWD"),
                InlineKeyboardButton(text="Задній (RWD)", callback_data="f_drv:RWD"),
                InlineKeyboardButton(text="Повний (AWD)", callback_data="f_drv:AWD"),
            ],
            [InlineKeyboardButton(text="Будь-який", callback_data="f_drv:ANY")],
        ]
    )


def mileage_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="до 50 000", callback_data="f_mil:50000"),
                InlineKeyboardButton(text="до 80 000", callback_data="f_mil:80000"),
                InlineKeyboardButton(text="до 120 000", callback_data="f_mil:120000"),
            ],
            [InlineKeyboardButton(text="Будь-який", callback_data="f_mil:ANY")],
        ]
    )


def price_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="до 8 000", callback_data="f_prc:8000"),
                InlineKeyboardButton(text="до 12 000", callback_data="f_prc:12000"),
                InlineKeyboardButton(text="до 20 000", callback_data="f_prc:20000"),
            ],
            [InlineKeyboardButton(text="Будь-яка", callback_data="f_prc:ANY")],
        ]
    )


def lot_buttons_kb(lot: dict, bidfax_url: str) -> InlineKeyboardMarkup:
    lot_num = lot.get("lot_number", "")
    title = lot.get("title", "")
    year = lot.get("year", "")
    price = lot.get("price", "")
    cur = lot.get("currency", "USD")
    auc_label = AUCTION_LABELS.get(lot.get("auction", ""), lot.get("auction", ""))
    lot_url = lot.get("url") or "https://www.copart.com/ru/"

    prefill = f"Вітаю! Цікавить лот {lot_num} ({year} {title}, {auc_label}, ставка {price} {cur})."
    mgr_url = f"https://t.me/{MANAGER_USERNAME}?text={quote(prefill)}"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🌐 На аукціоні ↗", url=lot_url),
                InlineKeyboardButton(text="📊 Bidfax (продажі) ↗", url=bidfax_url),
            ],
            [
                InlineKeyboardButton(text="🧮 Розрахунок під ключ", callback_data=f"calc_lot:{lot_num}"),
                InlineKeyboardButton(text="⭐ В обране", callback_data=f"fav:{lot_num}"),
            ],
            [
                InlineKeyboardButton(text="👨‍💼 Замовити / Питання", url=mgr_url),
            ],
        ]
    )


def lead_manager_kb(summary_text: str | None = None) -> InlineKeyboardMarkup:
    if summary_text:
        prefill = f"Вітаю! Заявка з бота AutoShineImport:\n{summary_text}"
    else:
        prefill = "Вітаю! Хочу замовити підбір авто зі США / Канади під ключ."
    mgr_url = f"https://t.me/{MANAGER_USERNAME}?text={quote(prefill)}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📝 Залишити заявку менеджеру", url=mgr_url)],
        ]
    )


def not_found_kb(summary_text: str) -> InlineKeyboardMarkup:
    prefill = f"Вітаю! Прошу підібрати авто за параметрами:\n{summary_text}"
    mgr_url = f"https://t.me/{MANAGER_USERNAME}?text={quote(prefill)}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Повернутися назад", callback_data="restart_search")],
            [InlineKeyboardButton(text="📝 Залишити заявку менеджеру", url=mgr_url)],
        ]
    )