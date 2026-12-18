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

CATALOG: dict[str, dict[str, dict[str, list[str]]]] = {
    "ACURA": {
        "ILX": {"fuels": ["Бензин"], "volumes": ["2.4 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "MDX": {"fuels": ["Бензин", "Гібрид"], "volumes": ["3.0 л", "3.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "RDX": {"fuels": ["Бензин"], "volumes": ["2.0 л", "3.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "TLX": {"fuels": ["Бензин"], "volumes": ["2.0 л", "2.4 л", "3.0 л", "3.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "AUDI": {
        "A3": {"fuels": ["Бензин", "Дизель"], "volumes": ["1.4 л", "1.8 л", "2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "A4": {"fuels": ["Бензин", "Дизель"], "volumes": ["2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "A6": {"fuels": ["Бензин", "Дизель", "Гібрид"], "volumes": ["2.0 л", "3.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "Q3": {"fuels": ["Бензин"], "volumes": ["2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "Q5": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л", "3.0 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "Q7": {"fuels": ["Бензин", "Дизель", "Гібрид"], "volumes": ["2.0 л", "3.0 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "Q8": {"fuels": ["Бензин", "Гібрид"], "volumes": ["3.0 л", "4.0 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "E-TRON": {"fuels": ["Електро"], "volumes": ["EV"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "BMW": {
        "328I": {"fuels": ["Бензин"], "volumes": ["2.0 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "330I": {"fuels": ["Бензин"], "volumes": ["2.0 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "530I": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "540I": {"fuels": ["Бензин", "Гібрид"], "volumes": ["3.0 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "X1": {"fuels": ["Бензин"], "volumes": ["2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "X3": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л", "3.0 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "X5": {"fuels": ["Бензин", "Дизель", "Гібрид"], "volumes": ["2.0 л", "3.0 л", "4.4 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "X7": {"fuels": ["Бензин", "Гібрид"], "volumes": ["3.0 л", "4.4 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "CHEVROLET": {
        "BOLT EV": {"fuels": ["Електро"], "volumes": ["EV"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "CAMARO": {"fuels": ["Бензин"], "volumes": ["2.0 л", "3.6 л", "6.2 л"], "drives": ["Задній (RWD)"], "transmissions": ["Автомат", "Механіка"]},
        "EQUINOX": {"fuels": ["Бензин", "Дизель"], "volumes": ["1.5 л", "1.6 л", "2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "MALIBU": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.5 л", "1.8 л", "2.0 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "TAHOE": {"fuels": ["Бензин", "Дизель"], "volumes": ["3.0 л", "5.3 л", "6.2 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "TRAVERSE": {"fuels": ["Бензин"], "volumes": ["2.5 л", "3.6 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "FORD": {
        "EDGE": {"fuels": ["Бензин"], "volumes": ["2.0 л", "2.7 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "ESCAPE": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.5 л", "2.0 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "EXPLORER": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.3 л", "3.0 л", "3.3 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "F-150": {"fuels": ["Бензин", "Гібрид", "Дизель"], "volumes": ["2.7 л", "3.0 л", "3.5 л", "5.0 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "FUSION": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.5 л", "2.0 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "MUSTANG": {"fuels": ["Бензин", "Електро"], "volumes": ["2.3 л", "5.0 л", "EV"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат", "Механіка"]},
    },
    "HONDA": {
        "ACCORD": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.5 л", "2.0 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "CIVIC": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.5 л", "2.0 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат", "Механіка"]},
        "CR-V": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.5 л", "2.0 л", "2.4 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "HR-V": {"fuels": ["Бензин"], "volumes": ["1.8 л", "2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "PILOT": {"fuels": ["Бензин"], "volumes": ["3.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "HYUNDAI": {
        "ELANTRA": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.6 л", "2.0 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "KONA": {"fuels": ["Бензин", "Електро"], "volumes": ["1.6 л", "2.0 л", "EV"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "SANTA FE": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.6 л", "2.0 л", "2.4 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "SONATA": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.6 л", "2.0 л", "2.4 л", "2.5 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "TUCSON": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.6 л", "2.0 л", "2.4 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "JEEP": {
        "CHEROKEE": {"fuels": ["Бензин"], "volumes": ["2.0 л", "2.4 л", "3.2 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "COMPASS": {"fuels": ["Бензин"], "volumes": ["2.0 л", "2.4 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "GRAND CHEROKEE": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л", "3.6 л", "5.7 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "WRANGLER": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л", "3.6 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат", "Механіка"]},
    },
    "KIA": {
        "FORTE": {"fuels": ["Бензин"], "volumes": ["1.6 л", "2.0 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "K5": {"fuels": ["Бензин"], "volumes": ["1.6 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "OPTIMA": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.6 л", "2.0 л", "2.4 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "SORENTO": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.6 л", "2.4 л", "2.5 л", "3.3 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "SPORTAGE": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.6 л", "2.0 л", "2.4 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "LEXUS": {
        "CT": {"fuels": ["Гібрид"], "volumes": ["1.8 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "ES": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.5 л", "3.5 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "GX": {"fuels": ["Бензин"], "volumes": ["4.6 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "GX 550": {"fuels": ["Бензин", "Гібрид"], "volumes": ["3.4 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "NX": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л", "2.4 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "RX": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л", "2.4 л", "3.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "RX 350": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.4 л", "3.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "MAZDA": {
        "CX-30": {"fuels": ["Бензин"], "volumes": ["2.0 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "CX-5": {"fuels": ["Бензин", "Дизель"], "volumes": ["2.0 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "CX-9": {"fuels": ["Бензин"], "volumes": ["2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "MAZDA3": {"fuels": ["Бензин"], "volumes": ["2.0 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат", "Механіка"]},
        "MAZDA6": {"fuels": ["Бензин"], "volumes": ["2.5 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
    },
    "MERCEDES-BENZ": {
        "C 300": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "E 350": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л", "3.5 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "GLA 250": {"fuels": ["Бензин"], "volumes": ["2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "GLC 300": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "GLE 350": {"fuels": ["Бензин", "Дизель", "Гібрид"], "volumes": ["2.0 л", "3.0 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "NISSAN": {
        "ALTIMA": {"fuels": ["Бензин"], "volumes": ["2.0 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "KICKS": {"fuels": ["Бензин"], "volumes": ["1.6 л", "2.0 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "PATHFINDER": {"fuels": ["Бензин"], "volumes": ["3.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "ROGUE": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.5 л", "2.0 л", "2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "SENTRA": {"fuels": ["Бензин"], "volumes": ["1.8 л", "2.0 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
    },
    "SUBARU": {
        "CROSSTREK": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л", "2.5 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "FORESTER": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.5 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "OUTBACK": {"fuels": ["Бензин"], "volumes": ["2.4 л", "2.5 л", "3.6 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "WRX": {"fuels": ["Бензин"], "volumes": ["2.0 л", "2.4 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Механіка", "Автомат"]},
    },
    "TESLA": {
        "MODEL 3": {"fuels": ["Електро"], "volumes": ["EV"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "MODEL S": {"fuels": ["Електро"], "volumes": ["EV"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "MODEL X": {"fuels": ["Електро"], "volumes": ["EV"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "MODEL Y": {"fuels": ["Електро"], "volumes": ["EV"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "TOYOTA": {
        "C-HR": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.8 л", "2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "CAMRY": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.5 л", "3.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "COROLLA": {"fuels": ["Бензин", "Гібрид"], "volumes": ["1.8 л", "2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "HIGHLANDER": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.4 л", "2.5 л", "3.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "PRIUS": {"fuels": ["Гібрид"], "volumes": ["1.8 л", "2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "RAV4": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.5 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "TACOMA": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.4 л", "2.7 л", "3.5 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат", "Механіка"]},
        "TUNDRA": {"fuels": ["Бензин", "Гібрид"], "volumes": ["3.4 л", "4.6 л", "5.7 л"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "VOLKSWAGEN": {
        "ATLAS": {"fuels": ["Бензин"], "volumes": ["2.0 л", "3.6 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "GOLF": {"fuels": ["Бензин"], "volumes": ["1.4 л", "1.8 л", "2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат", "Механіка"]},
        "ID.4": {"fuels": ["Електро"], "volumes": ["EV"], "drives": ["Задній (RWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "JETTA": {"fuels": ["Бензин"], "volumes": ["1.4 л", "1.5 л", "2.0 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат", "Механіка"]},
        "PASSAT": {"fuels": ["Бензин", "Дизель"], "volumes": ["1.8 л", "2.0 л", "2.5 л", "3.6 л"], "drives": ["Передній (FWD)"], "transmissions": ["Автомат"]},
        "TIGUAN": {"fuels": ["Бензин"], "volumes": ["2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
    "VOLVO": {
        "S60": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "XC40": {"fuels": ["Бензин", "Електро"], "volumes": ["2.0 л", "EV"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "XC60": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л"], "drives": ["Передній (FWD)", "Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
        "XC90": {"fuels": ["Бензин", "Гібрид"], "volumes": ["2.0 л"], "drives": ["Повний (AWD/4WD)"], "transmissions": ["Автомат"]},
    },
}

YEARS_LIST = ["2016+", "2017+", "2018+", "2019+", "2020+", "2021+", "2022+", "2023+", "2024+", "2025+"]
MILEAGE_LIST = ["50 тис. миль", "100 тис. миль", "150 тис. миль"]
AUCTION_DAYS = [("Сьогодні", "today"), ("Завтра", "tomorrow"), ("Найближчі 3 дні", "3days")]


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


def _db_catalog_overlay() -> dict[str, dict[str, dict[str, list[str]]]]:
    overlay: dict[str, dict[str, dict[str, list[str]]]] = {}
    try:
        with _DB_LOCK:
            with _get_conn() as conn:
                rows = conn.execute("SELECT payload_json FROM lot_cache LIMIT 500").fetchall()
    except sqlite3.Error:
        return overlay

    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        title = str(payload.get("title") or "").upper()
        parts = [p for p in title.replace("-", " ").split() if p.isalpha() and len(p) >= 2]
        if len(parts) < 2:
            continue
        make, model = parts[0], parts[1]
        if make in CATALOG and model not in CATALOG[make]:
            overlay.setdefault(make, {})[model] = {
                "fuels": ["Бензин", "Гібрид", "Електро"],
                "volumes": ["2.0 л", "2.5 л", "3.0 л"],
                "drives": ["Передній (FWD)", "Задній (RWD)", "Повний (AWD/4WD)"],
                "transmissions": ["Автомат", "Механіка"],
            }
    return overlay


def _merged_catalog() -> dict[str, dict[str, dict[str, list[str]]]]:
    merged = {k: dict(v) for k, v in CATALOG.items()}
    for make, models in _db_catalog_overlay().items():
        merged.setdefault(make, {}).update(models)
    return merged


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
    models = sorted(_merged_catalog().get(make.upper(), {}).keys())
    rows = _chunk([(m, f"wiz:model:{m}") for m in models], 3) if models else []
    rows.append([InlineKeyboardButton(text="Будь-яка", callback_data="wiz:model:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _years_kb() -> InlineKeyboardMarkup:
    rows = _chunk([(y, f"wiz:year:{y}") for y in YEARS_LIST], 5)
    rows.append([InlineKeyboardButton(text="Будь-які", callback_data="wiz:year:ANY")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _get_specs(make: str, model: str) -> dict[str, list[str]]:
    catalog = _merged_catalog()
    make_map = catalog.get(make.upper(), {})
    if model in make_map:
        return make_map[model]
    if make_map:
        return {
            "fuels": sorted({f for m in make_map.values() for f in m["fuels"]}),
            "volumes": sorted({v for m in make_map.values() for v in m["volumes"]}),
            "drives": sorted({d for m in make_map.values() for d in m["drives"]}),
            "transmissions": sorted({t for m in make_map.values() for t in m["transmissions"]}),
        }
    return {
        "fuels": ["Бензин", "Гібрид", "Дизель", "Електро"],
        "volumes": ["1.5 л", "2.0 л", "2.5 л", "3.0 л", "3.5 л"],
        "drives": ["Передній (FWD)", "Задній (RWD)", "Повний (AWD/4WD)"],
        "transmissions": ["Автомат", "Механіка"],
    }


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


def _estimate_turnkey_usd(data: dict, buy_now_max: str) -> int | None:
    if not buy_now_max.isdigit():
        return None
    lot_price = int(buy_now_max)
    # Базовая оценка по тарифам калькулятора (доставка + брокер + сертификация + ориентир сборов)
    make = (data.get("make") or "").upper()
    fuel = data.get("fuel") or ""
    dim_addon = 100 if make in {"LEXUS", "TOYOTA", "BMW", "MERCEDES-BENZ", "AUDI"} else 0
    if fuel == "Електро":
        return int(lot_price * 1.15 + 1650 + dim_addon)
    return int(lot_price * 1.38 + 2100 + dim_addon)


async def _send_cached_matches(message: Message, site_key: str, make: str, model: str, year: str) -> int:
    """Отправляет карточки с фото и данными из lot_cache, если они совпадают с запросом."""
    needle = f"{'' if make == 'ANY' else make} {'' if model == 'ANY' else model}".strip().upper()
    if not needle:
        return 0
    try:
        with _DB_LOCK:
            with _get_conn() as conn:
                rows = conn.execute("SELECT payload_json FROM lot_cache LIMIT 200").fetchall()
    except sqlite3.Error:
        return 0

    sent = 0
    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        title = str(payload.get("title") or "").upper()
        if needle not in title:
            continue
        if year and year != "ANY":
            yr = year.rstrip("+")
            if yr.isdigit() and yr not in title:
                continue
        await send_lot_card(message, payload)
        sent += 1
        if sent >= 3:
            break
    return sent


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if user:
        await asyncio.to_thread(upsert_user, user.id, user.username, user.full_name)
    await message.answer("Вітаю в <b>AutoShineImport</b>!", reply_markup=main_reply_keyboard())


@router.message(F.text == "🚗 Шукати авто")
async def btn_search_car(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "<b>Крок 1/8.</b> Оберіть майданчик (Америка зверху, Канада знизу):",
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
        await _edit_step(callback.message, "<b>Крок 2/8.</b> Яка марка? Оберіть або введіть текстом.", _makes_kb())


@router.message(WizardStates.waiting_make_text)
async def msg_wiz_make(message: Message, state: FSMContext) -> None:
    make = (message.text or "").strip().upper()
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


@router.callback_query(F.data.startswith("wiz:year:"))
async def cb_wiz_year(callback: CallbackQuery, state: FSMContext) -> None:
    year = callback.data.split(":", 2)[2]
    data = await state.update_data(year=year)
    await state.set_state(None)
    await callback.answer()
    specs = _get_specs(data.get("make", ""), data.get("model", "ANY"))
    rows = _chunk([(f, f"wiz:fuel:{f}") for f in specs["fuels"]], 3)
    rows.append([InlineKeyboardButton(text="Будь-яке", callback_data="wiz:fuel:ANY")])
    if callback.message:
        await _edit_step(callback.message, "<b>Крок 5/8.</b> Яке паливо?", InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("wiz:fuel:"))
async def cb_wiz_fuel(callback: CallbackQuery, state: FSMContext) -> None:
    fuel = callback.data.split(":", 2)[2]
    data = await state.update_data(fuel=fuel)
    await callback.answer()
    specs = _get_specs(data.get("make", ""), data.get("model", "ANY"))
    rows = _chunk([(v, f"wiz:vol:{v}") for v in specs["volumes"]], 3)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:vol:ANY")])
    if callback.message:
        await _edit_step(callback.message, "<b>Крок 6/8.</b> Об'єм двигуна:", InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("wiz:vol:"))
async def cb_wiz_vol(callback: CallbackQuery, state: FSMContext) -> None:
    vol = callback.data.split(":", 2)[2]
    data = await state.update_data(volume=vol)
    await callback.answer()
    specs = _get_specs(data.get("make", ""), data.get("model", "ANY"))
    rows = _chunk([(d, f"wiz:drive:{d}") for d in specs["drives"]], 2)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:drive:ANY")])
    if callback.message:
        await _edit_step(callback.message, "<b>Крок 7/8.</b> Привід:", InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("wiz:drive:"))
async def cb_wiz_drive(callback: CallbackQuery, state: FSMContext) -> None:
    drive = callback.data.split(":", 2)[2]
    data = await state.update_data(drive=drive)
    await callback.answer()
    specs = _get_specs(data.get("make", ""), data.get("model", "ANY"))
    rows = _chunk([(t, f"wiz:trans:{t}") for t in specs["transmissions"]], 2)
    rows.append([InlineKeyboardButton(text="Будь-яка", callback_data="wiz:trans:ANY")])
    if callback.message:
        await _edit_step(callback.message, "<b>Крок 8/8.</b> Коробка передач:", InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("wiz:trans:"))
async def cb_wiz_trans(callback: CallbackQuery, state: FSMContext) -> None:
    trans = callback.data.split(":", 2)[2]
    await state.update_data(transmission=trans)
    await callback.answer()
    rows = _chunk([(m, f"wiz:mile:{m}") for m in MILEAGE_LIST], 3)
    rows.append([InlineKeyboardButton(text="Будь-який", callback_data="wiz:mile:ANY")])
    if callback.message:
        await _edit_step(callback.message, "Пробіг до скількох миль?", InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("wiz:mile:"))
async def cb_wiz_mile(callback: CallbackQuery, state: FSMContext) -> None:
    mile = callback.data.split(":", 2)[2]
    await state.update_data(mileage=mile)
    await callback.answer()
    rows = _chunk([(label, f"wiz:day:{code}") for label, code in AUCTION_DAYS], 3)
    if callback.message:
        await _edit_step(callback.message, "На який день аукціон?", InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("wiz:day:"))
async def cb_wiz_day(callback: CallbackQuery, state: FSMContext) -> None:
    day = callback.data.split(":", 2)[2]
    await state.update_data(auction_day=day)
    await state.set_state(WizardStates.waiting_buy_now_price)
    await callback.answer()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Будь-яка", callback_data="wiz:bn:ANY")]])
    if callback.message:
        await _edit_step(callback.message, "Ціна Buy Now до скількох USD (число або «Будь-яка»)?", kb)


@router.callback_query(F.data == "wiz:bn:ANY")
async def cb_wiz_bn_any(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if callback.message:
        await _finalize_search(callback.message, callback.from_user.id if callback.from_user else None, state, "ANY", edit=True)


@router.message(WizardStates.waiting_buy_now_price)
async def msg_wiz_bn_price(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip().replace("$", "")
    bn = raw if raw.isdigit() else "ANY"
    await _finalize_search(message, message.from_user.id if message.from_user else None, state, bn, edit=False)


async def _finalize_search(message: Message, user_id: int | None, state: FSMContext, buy_now_max: str, edit: bool) -> None:
    data = await state.get_data()
    await state.clear()

    site_key = data.get("site", "copart_us")
    site_label = next((label for label, k, _ in AUCTION_SITES if k == site_key), "🇺🇸 Copart США")
    make = data.get("make", "ANY")
    model = data.get("model", "ANY")
    year = data.get("year", "ANY")

    summary = (
        f"{site_label} | {make} {model} | {year} | {data.get('fuel', 'ANY')} | "
        f"{data.get('volume', 'ANY')} | {data.get('drive', 'ANY')} | {data.get('transmission', 'ANY')} | "
        f"mile:{data.get('mileage', 'ANY')} | day:{data.get('auction_day', 'ANY')} | bn:{buy_now_max}"
    )
    if user_id:
        await asyncio.to_thread(add_watch, user_id, summary)

    sent_cached = await _send_cached_matches(message, site_key, make, model, year)
    est = _estimate_turnkey_usd(data, buy_now_max)
    est_line = f"\n🇺🇦 Орієнтовно «під ключ» (за лімітом): <b>~{est} $</b>" if est else ""

    search_url = _build_filtered_search_url(site_key, make, model, year)
    bidfax_url = f"https://en.bidfax.info/?search={quote_plus(f'{make} {model}'.strip())}"
    lead_text = f"Вітаю! Заявка з бота AutoShineImport: {make} {model} ({site_label}, фільтри: {summary})."

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"🌐 Всі лоти на {site_label} ↗", url=search_url)],
            [InlineKeyboardButton(text="📊 Історія цін на Bidfax ↗", url=bidfax_url)],
            [InlineKeyboardButton(text="⭐ Зберегти запит в обране", callback_data="fav:save_filter")],
            [InlineKeyboardButton(text="📝 Залишити заявку менеджеру ↗", url=manager_direct_url(lead_text))],
            [InlineKeyboardButton(text="🔄 Новий пошук", callback_data="wiz:restart")],
        ]
    )
    text = (
        f"🤝 Знайдено в кеші: <b>{sent_cached}</b> картки.{est_line}\n"
        f"Фільтри: <code>{summary}</code>"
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
        await _edit_step(callback.message, "<b>Крок 1/8.</b> Оберіть майданчик (Америка зверху, Канада знизу):", _site_kb())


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
    await message.answer("Введіть <b>VIN-код</b> або <b>номер лоту</b>.")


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
        lot = await asyncio.wait_for(parser.fetch_copart_lot(lot_id, domain=domain), timeout=9.0)
        if lot:
            await send_lot_card(message, lot)
            return
        lead_text = f"Вітаю! Цікавить лот {lot_id} (Copart)."
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🌐 Copart США", url=f"https://www.copart.com/lot/{lot_id}")],
                [InlineKeyboardButton(text="📊 Bidfax", url=f"https://en.bidfax.info/?search={lot_id}")],
                [InlineKeyboardButton(text="⭐ В обране", callback_data=f"fav:add:{lot_id}")],
                [InlineKeyboardButton(text="✍️ Написати менеджеру", url=manager_direct_url(lead_text))],
            ]
        )
        await message.answer(f"Лот <code>{lot_id}</code> не вдалося завантажити напряму. Відкрийте за посиланням:", reply_markup=kb)
        return

    lead_text = f"Вітаю! Потрібна перевірка VIN {vin}."
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Bidfax по VIN", url=f"https://en.bidfax.info/?search={vin}")],
            [InlineKeyboardButton(text="✍️ Написати менеджеру", url=manager_direct_url(lead_text))],
        ]
    )
    await message.answer(f"VIN <code>{vin}</code>:", reply_markup=kb)


@router.message(F.text == "👨‍💼 Зв'язатися з менеджером")
async def btn_manager(message: Message) -> None:
    text = "Добрий день, пишу з бота AutoShineImport. Потрібно перевірити модель / VIN / лот та розрахувати авто."
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✍️ Написати менеджеру", url=manager_direct_url(text))]])
    await message.answer(f"<code>{text}</code>", reply_markup=kb)


@router.message(F.text == "🧮 Калькулятор розмитнення")
async def btn_calculator(message: Message) -> None:
    await message.answer("Розрахунок будується за тарифами з <code>mad-dev.pp.ua/calculator</code>. Надішліть <code>/lot &lt;номер&gt;</code>.")


@router.message(F.text == "⭐ Обране")
async def btn_favorites(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    favs = await asyncio.to_thread(_list_favorites_sync, user.id)
    if not favs:
        await message.answer("Список обраного порожній.")
        return
    for fav_id, lot_key, title, payload in favs[:10]:
        if payload.get("lot_number"):
            await send_lot_card(message, payload)
        else:
            kb = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="🗑 Видалити", callback_data=f"fav:del:{fav_id}")]]
            )
            await message.answer(f"⭐ <code>{lot_key}</code> — <b>{title}</b>", reply_markup=kb)


@router.message(F.text == "🔥 Гарячі лоти дня")
async def btn_hot_lots(message: Message) -> None:
    await message.answer("Натисніть <b>🚗 Шукати авто</b>, щоб обрати день аукціону.")


@router.message(F.text == "ℹ️ Як ми працюємо")
async def btn_how_we_work(message: Message) -> None:
    await message.answer("1. Підбираємо лоти на Copart / IAAI (США та Канада).\n2. Перевіряємо VIN та фото.\n3. Рахуємо доставку й розмитнення.")


@router.message(F.text.startswith("/watch "))
async def cmd_watch(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    q = (message.text or "").split(maxsplit=1)[1].strip()
    if q:
        wid = await asyncio.to_thread(add_watch, user.id, q)
        await message.answer(f"Додано <code>#{wid}</code>")


@router.message(F.text.startswith("/unwatch "))
async def cmd_unwatch(message: Message) -> None:
    user = message.from_user
    if not user:
        return
    raw_id = (message.text or "").split(maxsplit=1)[1].strip()
    if raw_id.isdigit():
        removed = await asyncio.to_thread(remove_watch, int(raw_id), user.id)
        await message.answer("Видалено." if removed else "Не знайдено.")
