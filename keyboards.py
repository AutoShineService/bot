from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from database import is_favorite

MENU_BUTTON_TEXTS = {
    "search": "🔍 Підбір авто",
    "calc": "🧮 Калькулятор",
    "favorites": "⭐ Обране",
    "manager": "👨‍💼 Менеджер",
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


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=MENU_BUTTON_TEXTS["search"]),
                KeyboardButton(text=MENU_BUTTON_TEXTS["calc"]),
            ],
            [
                KeyboardButton(text=MENU_BUTTON_TEXTS["favorites"]),
                KeyboardButton(text=MENU_BUTTON_TEXTS["manager"]),
            ],
        ],
        resize_keyboard=True,
    )


def build_lot_keyboard(
    user_id: int,
    lot: dict,
    bidfax_url: str | None = None,
) -> InlineKeyboardMarkup:
    lot_num = str(lot.get("lot_number") or "").strip()
    auction_url = (lot.get("url") or "").strip() or "https://www.copart.com/"

    title = str(lot.get("title") or "").strip()
    year = lot.get("year")
    bf_query = f"{year} {title}".strip() if year and title else title
    bidfax_link = (
        bidfax_url
        or f"https://bidfax.info/?s={bf_query.replace(' ', '+')}"
    )

    if is_favorite(user_id, lot_num):
        fav_button = InlineKeyboardButton(
            text="🗑 Видалити из обраного",
            callback_data=f"fav_del:{lot_num}",
        )
    else:
        fav_button = InlineKeyboardButton(
            text="⭐ В обране",
            callback_data=f"fav_add:{lot_num}",
        )

    rows = [
        [
            InlineKeyboardButton(text="🌐 На аукціоні ↗", url=auction_url),
            InlineKeyboardButton(text="📊 Bidfax (продажі) ↗", url=bidfax_link),
        ],
        [
            fav_button,
            InlineKeyboardButton(text="🧮 Розрахунок під ключ", callback_data=f"calc_lot:{lot_num}"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_admin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⭐ Избранное и кто взял", callback_data="adm:favs")],
            [InlineKeyboardButton(text="👥 Посетители бота", callback_data="adm:users")],
            [InlineKeyboardButton(text="👁 Кто что смотрел / делал", callback_data="adm:activity")],
            [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="adm:home")],
        ]
    )
