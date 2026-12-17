from urllib.parse import quote
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from config import MANAGER_USERNAME
from database import is_favorite

AUCTION_LABELS: dict[str, str] = {
    "Copart_US": "Copart США 🇺🇸",
    "IAAI_US": "IAAI США 🇺🇸",
    "Copart_CA": "Copart Канада 🇨🇦",
    "IAAI_CA": "IAAI Канада 🇨🇦",
}

SALE_WINDOW_LABELS: dict[str, str] = {
    "ANY": "Будь-коли",
    "TODAY": "Сьогодні",
    "TOMORROW": "Завтра",
    "3DAYS": "Найближчі 3 дні",
    "BUY_NOW": "Buy Now (купити зараз)",
}

MENU_BUTTON_TEXTS: set[str] = {
    "🔍 Підбір авто",
    "🚗 Шукати авто",
    "🔍 Підібрати авто",
    "🧮 Калькулятор",
    "🧮 Калькулятор розмитнення",
    "🔍 Перевірка VIN / Лоту",
    "🔥 Гарячі лоти дня",
    "ℹ️ Як ми працюємо",
    "⭐ Обране",
    "👨‍💼 Менеджер",
    "👨‍💼 Залишити заявку",
    "👨‍💼 Зв'язатися з менеджером",
}

MODELS_BY_BRAND: dict[str, list[str]] = {
    "TESLA": ["MODEL 3", "MODEL Y", "MODEL S", "MODEL X"],
    "KIA": ["K5", "SPORTAGE", "FORTE", "SORENTO"],
    "HYUNDAI": ["ELANTRA", "TUCSON", "SONATA", "SANTA FE"],
    "BMW": ["X5", "X3", "330I", "530I"],
    "AUDI": ["Q5", "A4", "Q7", "A6"],
    "FORD": ["ESCAPE", "FUSION", "MUSTANG", "EXPLORER"],
    "TOYOTA": ["CAMRY", "RAV4", "COROLLA", "HIGHLANDER"],
    "HONDA": ["CIVIC", "CR-V", "ACCORD", "PILOT"],
    "NISSAN": ["T33", "ROGUE", "SENTRA", "ALTIMA"],
    "VOLKSWAGEN": ["TIGUAN", "JETTA", "PASSAT", "ATLAS"],
}


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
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
        resize_keyboard=True,
    )


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return main_menu_kb()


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
    brands = list(MODELS_BY_BRAND.keys())
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(brands), 2):
        row = [InlineKeyboardButton(text=b, callback_data=f"f_brand:{b}") for b in brands[i : i + 2]]
        rows.append(row)
    rows.append([InlineKeyboardButton(text="⬅️ Назад до аукціону", callback_data="restart_search")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def models_kb(brand: str) -> InlineKeyboardMarkup:
    models = MODELS_BY_BRAND.get((brand or "").upper(), [])
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(models), 2):
        row = [InlineKeyboardButton(text=m, callback_data=f"f_model:{m}") for m in models[i : i + 2]]
        rows.append(row)
    rows.append([InlineKeyboardButton(text="✅ Будь-яка модель", callback_data="f_model:ANY")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад до марок", callback_data="back_to_brand")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def years_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="2024+", callback_data="f_year:2024+"),
                InlineKeyboardButton(text="2022+", callback_data="f_year:2022+"),
            ],
            [
                InlineKeyboardButton(text="2020+", callback_data="f_year:2020+"),
                InlineKeyboardButton(text="2018+", callback_data="f_year:2018+"),
            ],
            [InlineKeyboardButton(text="✅ Будь-який рік", callback_data="f_year:ANY")],
        ]
    )


def sale_window_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔥 Сьогодні", callback_data="f_win:TODAY"),
                InlineKeyboardButton(text="📅 Завтра", callback_data="f_win:TOMORROW"),
            ],
            [
                InlineKeyboardButton(text="⏳ Найближчі 3 дні", callback_data="f_win:3DAYS"),
                InlineKeyboardButton(text="⚡ Buy Now", callback_data="f_win:BUY_NOW"),
            ],
            [InlineKeyboardButton(text="✅ Будь-коли", callback_data="f_win:ANY")],
        ]
    )


def engine_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="1.5 л", callback_data="f_eng:1.5"),
                InlineKeyboardButton(text="2.0 л", callback_data="f_eng:2.0"),
            ],
            [
                InlineKeyboardButton(text="3.0 л", callback_data="f_eng:3.0"),
                InlineKeyboardButton(text="⚡ Електро", callback_data="f_eng:ELECTRIC"),
            ],
            [InlineKeyboardButton(text="✅ Будь-який", callback_data="f_eng:ANY")],
        ]
    )


def drive_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="FWD (передній)", callback_data="f_drv:FWD"),
                InlineKeyboardButton(text="RWD (задній)", callback_data="f_drv:RWD"),
            ],
            [
                InlineKeyboardButton(text="AWD (повний)", callback_data="f_drv:AWD"),
                InlineKeyboardButton(text="✅ Будь-який", callback_data="f_drv:ANY"),
            ],
        ]
    )


def mileage_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="до 30 000 миль", callback_data="f_mil:30000"),
                InlineKeyboardButton(text="до 60 000 миль", callback_data="f_mil:60000"),
            ],
            [
                InlineKeyboardButton(text="до 90 000 миль", callback_data="f_mil:90000"),
                InlineKeyboardButton(text="✅ Будь-який", callback_data="f_mil:ANY"),
            ],
        ]
    )


def price_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="до 8 000", callback_data="f_prc:8000"),
                InlineKeyboardButton(text="до 12 000", callback_data="f_prc:12000"),
            ],
            [
                InlineKeyboardButton(text="до 18 000", callback_data="f_prc:18000"),
                InlineKeyboardButton(text="до 25 000", callback_data="f_prc:25000"),
            ],
            [InlineKeyboardButton(text="✅ Будь-яка", callback_data="f_prc:ANY")],
        ]
    )


def lot_buttons_kb(
    lot: dict,
    bidfax_url: str | None = None,
    user_id: int | None = None,
) -> InlineKeyboardMarkup:
    lot_num = str(lot.get("lot_number") or "").strip()
    auction_url = (lot.get("url") or "").strip() or "https://www.copart.com/"

    title = str(lot.get("title") or "").strip()
    year = lot.get("year")
    bf_query = f"{year} {title}".strip() if year and title else title
    bidfax_link = bidfax_url or f"https://bidfax.info/?s={bf_query.replace(' ', '+')}"

    saved = bool(user_id and lot_num and is_favorite(user_id, lot_num))
    fav_btn = InlineKeyboardButton(
        text="✅ В обраному (натисніть, щоб прибрати)" if saved else "⭐ В обране",
        callback_data=f"fav:{lot_num}",
    )

    rows = [
        [
            InlineKeyboardButton(text="🌐 На аукціоні ↗", url=auction_url),
            InlineKeyboardButton(text="📊 Bidfax (продажі) ↗", url=bidfax_link),
        ],
        [
            fav_btn,
            InlineKeyboardButton(text="🧮 Розрахунок під ключ", callback_data=f"calc_lot:{lot_num}"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_lot_keyboard(
    user_id: int,
    lot: dict,
    bidfax_url: str | None = None,
) -> InlineKeyboardMarkup:
    return lot_buttons_kb(lot=lot, bidfax_url=bidfax_url, user_id=user_id)


def lead_manager_kb(context_note: str = "") -> InlineKeyboardMarkup:
    msg = (
        f"Вітаю! Цікавить підбір/розрахунок авто: {context_note}"
        if context_note
        else "Вітаю! Хочу проконсультуватися щодо підбору та пригону авто з США/Канади."
    )
    mgr_url = f"https://t.me/{MANAGER_USERNAME}?text={quote(msg)}" if MANAGER_USERNAME else "https://t.me/"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📝 Залишити заявку менеджеру ↗", url=mgr_url)],
        ]
    )


def not_found_kb(summary: str = "") -> InlineKeyboardMarkup:
    msg = f"Вітаю! Не знайшло лотів по запиту: {summary}. Допоможіть підібрати варіанти."
    mgr_url = f"https://t.me/{MANAGER_USERNAME}?text={quote(msg)}" if MANAGER_USERNAME else "https://t.me/"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📝 Залишити заявку менеджеру ↗", url=mgr_url)],
            [InlineKeyboardButton(text="🔄 Новий пошук", callback_data="restart_search")],
        ]
    )


def build_admin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⭐ Избранное и кто взял", callback_data="adm:favs")],
            [InlineKeyboardButton(text="👥 Посетители бота", callback_data="adm:users")],
            [InlineKeyboardButton(text="📢 Сделать рассылку всем", callback_data="adm:broadcast")],
            [InlineKeyboardButton(text="🔄 Обновить статистику", callback_data="adm:refresh")],
        ]
    )
