import asyncio
import html
import logging
import re
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import AUCTION_SITES, MAX_LOTS, MIN_LOTS
from database import (
    add_watch,
    list_favorites,
    list_watches,
    remove_favorite,
    remove_watch,
    save_favorite,
    set_lot_cache_many,
    upsert_user,
)
from handlers.search import lookup_lot, lookup_vin, resolve_lot, send_calc_breakdown, send_lot_card
from keyboards import (
    BTN_CALC,
    BTN_FAVS,
    BTN_HOT,
    BTN_HOW,
    BTN_MANAGER,
    BTN_SEARCH,
    BTN_VIN,
    GENERAL_LEAD_TEXT,
    OPTION_LABELS,
    budget_kb,
    build_search_url,
    day_kb,
    drive_kb,
    fuel_kb,
    lead_manager_kb,
    main_menu_kb,
    makes_kb,
    mileage_kb,
    models_kb,
    search_result_kb,
    site_kb,
    trans_kb,
    volume_kb,
    years_kb,
)
from services.parser import parser
from texts import (
    HELP_TEXT,
    HOW_IT_WORKS_TEXT,
    WELCOME_TEXT,
    car_label_from,
    human_summary,
    plural_variants,
    step_text,
)

router = Router(name="start")
logger = logging.getLogger(__name__)


class WizardStates(StatesGroup):
    waiting_lot_or_vin = State()
    waiting_calc_lot = State()
    waiting_make_text = State()
    waiting_model_text = State()
    waiting_year_text = State()
    waiting_budget_text = State()


STEP_ORDER = ["site", "make", "model", "year", "fuel", "volume", "drive", "trans", "mile", "day", "budget"]

STEP_STATE: dict[str, State] = {
    "make": WizardStates.waiting_make_text,
    "model": WizardStates.waiting_model_text,
    "year": WizardStates.waiting_year_text,
    "budget": WizardStates.waiting_budget_text,
}

FIELD_TO_STEP = {
    "site": "site", "make": "make", "model": "model", "year": "year", "fuel": "fuel",
    "vol": "volume", "drive": "drive", "trans": "trans", "mile": "mile", "day": "day", "bn": "budget",
}
FIELD_TO_KEY = {
    "site": "site", "make": "make", "model": "model", "year": "year", "fuel": "fuel",
    "vol": "volume", "drive": "drive", "trans": "transmission", "mile": "mileage",
    "day": "auction_day", "bn": "budget",
}

EN_MAKE_RE = re.compile(r"^[A-Z0-9][A-Z0-9 .\-/]{0,29}$")
CYRILLIC_RE = re.compile(r"[А-Яа-яЁёІіЇїЄєҐґ]")


def _next_step(step: str, data: dict[str, Any]) -> str:
    nxt = STEP_ORDER[min(STEP_ORDER.index(step) + 1, len(STEP_ORDER) - 1)]
    if nxt == "model" and data.get("make", "ANY") == "ANY":
        nxt = "year"
    if nxt == "volume" and data.get("fuel") == "ev":
        nxt = "drive"
    return nxt


def _prev_step(step: str, data: dict[str, Any]) -> str:
    prev = STEP_ORDER[max(STEP_ORDER.index(step) - 1, 0)]
    if prev == "volume" and data.get("fuel") == "ev":
        prev = "fuel"
    if prev == "model" and data.get("make", "ANY") == "ANY":
        prev = "make"
    return prev


def _render(step: str, data: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    n = STEP_ORDER.index(step) + 1
    if step == "site":
        return step_text(n, "Оберіть майданчик (США зверху, Канада знизу):"), site_kb()
    if step == "make":
        return step_text(n, "Яка марка? Оберіть кнопкою або натисніть <b>«Ввести марку (EN)»</b>."), makes_kb()
    if step == "model":
        make = str(data.get("make") or "")
        return (
            step_text(
                n,
                f"Модель для <b>{html.escape(make)}</b>? Оберіть кнопкою або натисніть <b>«Ввести модель (EN)»</b>.",
            ),
            models_kb(make),
        )
    if step == "year":
        return step_text(n, "Роки випуску: від якого року? Оберіть кнопкою або введіть рік (наприклад, 2019)."), years_kb()
    if step == "fuel":
        return step_text(n, "Тип палива:"), fuel_kb()
    if step == "volume":
        return step_text(n, "Об'єм двигуна:"), volume_kb()
    if step == "drive":
        return step_text(n, "Привід:"), drive_kb()
    if step == "trans":
        return step_text(n, "Коробка передач:"), trans_kb()
    if step == "mile":
        return step_text(n, "Максимальний пробіг:"), mileage_kb()
    if step == "day":
        return step_text(n, "На який день аукціон?"), day_kb()
    return (
        step_text(
            n,
            "Бюджет (ціна лоту). Оберіть кнопкою або натисніть <b>«Ввести бюджет вручну ($)»</b>.",
        ),
        budget_kb(),
    )


async def _edit_step(message: Message, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        await message.answer(text, reply_markup=markup)
    except Exception:
        await message.answer(text, reply_markup=markup)


async def _goto(message: Message, state: FSMContext, step: str, *, edit: bool) -> None:
    data = await state.get_data()
    text, markup = _render(step, data)
    await state.set_state(STEP_STATE.get(step))
    if edit:
        await _edit_step(message, text, markup)
    else:
        await message.answer(text, reply_markup=markup)


async def _safe_delete(message: Message | None) -> None:
    if not message:
        return
    try:
        await message.delete()
    except Exception:
        pass


def _filters_from_data(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "site": data.get("site") or "copart_us",
        "make": data.get("make") or "ANY",
        "model": data.get("model") or "ANY",
        "year": data.get("year") or "ANY",
        "fuel": data.get("fuel") or "ANY",
        "volume": data.get("volume") or "ANY",
        "drive": data.get("drive") or "ANY",
        "transmission": data.get("transmission") or "ANY",
        "mileage": data.get("mileage") or "ANY",
        "auction_day": data.get("auction_day") or "ANY",
        "budget": data.get("budget") or "ANY",
    }


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if user:
        await asyncio.to_thread(upsert_user, user.id, user.username, user.full_name)
    await message.answer(WELCOME_TEXT, reply_markup=main_menu_kb())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT)


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    current = await state.get_state()
    await state.clear()
    await message.answer("Дію скасовано." if current else "Немає активної дії.", reply_markup=main_menu_kb())


@router.message(F.text == BTN_SEARCH)
async def btn_search_car(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if user:
        await asyncio.to_thread(upsert_user, user.id, user.username, user.full_name)
    text, markup = _render("site", {})
    await message.answer(text, reply_markup=markup)


@router.message(F.text == BTN_VIN)
async def btn_check_vin_lot(message: Message, state: FSMContext) -> None:
    await state.set_state(WizardStates.waiting_lot_or_vin)
    await message.answer("Введіть <b>VIN-код</b> (17 символів) або <b>номер лоту</b> Copart.\nСкасувати — /cancel")


@router.message(F.text == BTN_CALC)
async def btn_calculator(message: Message, state: FSMContext) -> None:
    await state.set_state(WizardStates.waiting_calc_lot)
    await message.answer(
        "🧮 Надішліть <b>номер лоту</b> Copart або посилання на лот — "
        "я порахую вартість «під ключ» в Україні.\nСкасувати — /cancel"
    )


@router.message(F.text == BTN_MANAGER)
async def btn_manager(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "Натисніть кнопку нижче — у чаті з менеджером одразу підставиться готове повідомлення.",
        reply_markup=lead_manager_kb(GENERAL_LEAD_TEXT),
    )


@router.message(F.text == BTN_HOW)
async def btn_how_we_work(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(HOW_IT_WORKS_TEXT)


@router.message(F.text == BTN_FAVS)
async def btn_favorites(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if not user:
        return
    favs = await asyncio.to_thread(list_favorites, user.id, 10)
    if not favs:
        await message.answer("Список обраного поки порожній. Додавайте лоти кнопкою «⭐ В обране» у картці авто.")
        return
    for fav_id, _lot_key, title, payload in favs:
        if payload.get("lot_number"):
            await send_lot_card(message, payload, user.id)
        else:
            kb = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="🗑 Видалити", callback_data=f"fav:del:{fav_id}")]]
            )
            await message.answer(f"⭐ <b>{html.escape(title)}</b>", reply_markup=kb)


@router.message(F.text == BTN_HOT)
async def btn_hot_lots(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    wait = await message.answer("🔥 Підбираю найближчі лоти...")
    filters = _filters_from_data({"site": "copart_us", "auction_day": "3days"})
    count, _meta = await _find_and_send(message, user.id if user else None, filters, limit=3)
    await _safe_delete(wait)
    if count == 0:
        await message.answer(
            "Зараз не вдалося підібрати гарячі лоти. Натисніть «🚗 Шукати авто» або напишіть менеджеру.",
            reply_markup=lead_manager_kb(GENERAL_LEAD_TEXT),
        )
    else:
        await message.answer("Хочете підібрати під свої параметри? Натисніть «🚗 Шукати авто».")


@router.callback_query(F.data == "wiz:restart")
async def cb_wiz_restart(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.clear()
    if callback.message:
        text, markup = _render("site", {})
        await callback.message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "wiz:history")
async def cb_wiz_history(callback: CallbackQuery) -> None:
    await callback.answer()
    user = callback.from_user
    if not user or not callback.message:
        return
    watches = await asyncio.to_thread(list_watches, user.id)
    if not watches:
        await callback.message.answer("Історія пошуків поки порожня.")
        return
    lines = ["<b>🕒 Попередні пошуки:</b>"] + [f"• <code>#{wid}</code>: {html.escape(q)}" for wid, q in watches[:10]]
    await callback.message.answer("\n".join(lines))


@router.callback_query(F.data.startswith("wiz:back:"))
async def cb_wiz_back(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    step = (callback.data or "").split(":", 2)[2]
    if step not in STEP_ORDER or not callback.message:
        return
    data = await state.get_data()
    await _goto(callback.message, state, _prev_step(step, data), edit=True)


@router.callback_query(F.data.startswith("wiz:pick:"))
async def cb_wiz_pick(callback: CallbackQuery, state: FSMContext) -> None:
    parts = (callback.data or "").split(":", 3)
    if len(parts) != 4:
        await callback.answer()
        return
    _, _, field, value = parts
    step = FIELD_TO_STEP.get(field)
    if not step:
        await callback.answer()
        return
    if value != "CUSTOM" and field in OPTION_LABELS and value not in OPTION_LABELS[field]:
        await callback.answer("Кнопка застаріла. Почніть пошук заново.", show_alert=True)
        return
    await callback.answer()
    if not callback.message:
        return

    if field == "make" and value == "CUSTOM":
        await state.set_state(WizardStates.waiting_make_text)
        await _edit_step(
            callback.message,
            "✍️ Введіть марку авто <b>виключно англійською мовою</b> (наприклад: <code>PORSCHE</code>, <code>RIVIAN</code>, <code>LUCID</code>).\n"
            "Для скасування — /cancel",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="wiz:back:make")]]),
        )
        return

    if field == "model" and value == "CUSTOM":
        make = str((await state.get_data()).get("make") or "").strip()
        await state.set_state(WizardStates.waiting_model_text)
        await _edit_step(
            callback.message,
            f"✍️ Введіть модель для <b>{html.escape(make)}</b> <b>виключно англійською мовою</b> "
            "(наприклад: <code>CAYENNE</code>, <code>R1S</code>, <code>CX-5</code>).\n"
            "Для скасування — /cancel",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="wiz:back:model")]]),
        )
        return

    if field == "bn" and value == "CUSTOM":
        await state.set_state(WizardStates.waiting_budget_text)
        await _edit_step(
            callback.message,
            "✍️ Введіть максимальний бюджет у USD числом (наприклад: <code>5000</code>, <code>35000</code>, <code>50000</code>).\n"
            "Для скасування — /cancel",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="wiz:back:budget")]]),
        )
        return

    updates: dict[str, Any] = {FIELD_TO_KEY[field]: value}
    if field == "fuel":
        updates["volume"] = "ANY"
    if field == "make":
        updates["model"] = "ANY"
    await state.update_data(**updates)
    data = await state.get_data()

    if step == "budget":
        await _finalize(callback.message, callback.from_user.id if callback.from_user else None, state, delete_source=True)
        return
    await _goto(callback.message, state, _next_step(step, data), edit=True)


@router.message(WizardStates.waiting_make_text, F.text, ~F.text.startswith("/"))
async def msg_wiz_make(message: Message, state: FSMContext) -> None:
    raw = re.sub(r"\s+", " ", message.text or "").strip()
    if CYRILLIC_RE.search(raw):
        await message.answer("❗ Марку потрібно ввести <b>виключно англійською</b> (наприклад, <code>PORSCHE</code> або <code>RIVIAN</code>).")
        return
    make = raw.upper()
    if not EN_MAKE_RE.match(make):
        await message.answer("Введіть коректну назву марки англійською, наприклад <b>PORSCHE</b>.")
        return
    await state.update_data(make=make, model="ANY")
    data = await state.get_data()
    await _goto(message, state, _next_step("make", data), edit=False)


@router.message(WizardStates.waiting_model_text, F.text, ~F.text.startswith("/"))
async def msg_wiz_model(message: Message, state: FSMContext) -> None:
    raw = re.sub(r"\s+", " ", message.text or "").strip()
    if CYRILLIC_RE.search(raw):
        await message.answer("❗ Модель потрібно ввести <b>виключно англійською</b> (наприклад, <code>CAYENNE</code> або <code>R1S</code>).")
        return
    model = raw.upper()
    if not EN_MAKE_RE.match(model):
        await message.answer("Введіть коректну модель англійською, наприклад <b>CX-5</b>, або оберіть кнопкою.")
        return
    await state.update_data(model=model)
    data = await state.get_data()
    await _goto(message, state, _next_step("model", data), edit=False)


@router.message(WizardStates.waiting_year_text, F.text, ~F.text.startswith("/"))
async def msg_wiz_year(message: Message, state: FSMContext) -> None:
    match = re.search(r"\b(19[9]\d|20[0-3]\d)\b", message.text or "")
    if not match:
        await message.answer("Введіть рік чотирма цифрами, наприклад <b>2019</b>, або оберіть кнопкою.")
        return
    await state.update_data(year=f"{match.group(1)}+")
    data = await state.get_data()
    await _goto(message, state, _next_step("year", data), edit=False)


@router.message(WizardStates.waiting_budget_text, F.text, ~F.text.startswith("/"))
async def msg_wiz_budget(message: Message, state: FSMContext) -> None:
    digits = re.sub(r"[\s$,]", "", message.text or "")
    if not digits.isdigit() or int(digits) <= 0:
        await message.answer("Введіть суму числом у USD, наприклад <b>5000</b> або <b>35000</b>, або оберіть кнопкою.")
        return
    await state.update_data(budget=str(int(digits)))
    await _finalize(message, message.from_user.id if message.from_user else None, state, delete_source=False)


async def _find_and_send(
    message: Message,
    user_id: int | None,
    filters: dict[str, Any],
    limit: int = MAX_LOTS,
) -> tuple[int, dict[str, Any]]:
    try:
        lots, meta = await parser.find_lots(filters, limit=limit)
    except Exception:
        logger.exception("Пошук лотів завершився помилкою")
        return 0, {"live_supported": True, "live_ok": False}

    if not lots:
        return 0, meta

    enriched = await asyncio.gather(*(parser.enrich_lot(l) for l in lots), return_exceptions=True)
    final = [e if isinstance(e, dict) else l for l, e in zip(lots, enriched)]
    try:
        await asyncio.to_thread(set_lot_cache_many, final)
    except Exception:
        logger.exception("Не вдалося зберегти лоти в кеш")

    sent = 0
    for lot in final:
        try:
            await send_lot_card(message, lot, user_id, album=True)
            sent += 1
        except Exception:
            logger.exception("Не вдалося надіслати картку лоту %s", lot.get("lot_number"))
    return sent, meta


async def _finalize(message: Message, user_id: int | None, state: FSMContext, *, delete_source: bool) -> None:
    data = await state.get_data()
    await state.clear()
    filters = _filters_from_data(data)

    site = AUCTION_SITES.get(filters["site"], AUCTION_SITES["copart_us"])
    site_label = site["label"]
    car_label = car_label_from(filters)

    wait = await message.answer("🔎 Шукаю актуальні лоти за вашими параметрами. Це займе кілька секунд...")
    if delete_source:
        await _safe_delete(message)

    if user_id:
        try:
            await asyncio.to_thread(add_watch, user_id, f"{site_label} — {car_label} ({filters['year']})")
        except Exception:
            logger.exception("add_watch failed")

    count, meta = await _find_and_send(wait, user_id, filters)
    await _safe_delete(wait)

    if count >= MIN_LOTS:
        header = "🤝 <b>Підбір готовий</b>"
        status = f"Підібрано <b>{count}</b> {plural_variants(count)} за вашими параметрами."
    elif count > 0:
        header = "🤝 <b>Підбір готовий</b>"
        status = (
            f"Знайдено <b>{count}</b> {plural_variants(count)} — показано доступні варіанти (частину фільтрів пом'якшено, щоб не залишати видачу порожньою). "
            "Менеджер може підібрати більше варіантів."
        )
    else:
        header = "ℹ️ <b>Автоматична видача порожня</b>"
        status = (
            "😕 Зараз аукціон не віддав лоти по API/пошуку для цього запиту. Відкрийте майданчик за кнопкою нижче "
            "або залиште заявку менеджеру — підберемо вручну."
        )

    note = ""
    if not meta.get("live_supported", True):
        note = (
            "\n\nℹ️ Пошук по IAAI працює через резервні джерела (IAAI/Bidfax/пошук) — "
            "повний список дивіться за кнопкою нижче."
        )
    elif not meta.get("live_ok", True) and count == 0:
        note = "\n\nℹ️ Аукціон тимчасово не відповідає або обмежує запити. Спробуйте за кілька хвилин."

    text = f"{header}\n\n{human_summary(filters)}\n\n{status}{note}"
    await message.answer(
        text,
        reply_markup=search_result_kb(build_search_url(filters), site_label, car_label, found=count > 0),
    )


@router.callback_query(F.data == "fav:save_filter")
async def cb_fav_save_filter(callback: CallbackQuery) -> None:
    user = callback.from_user
    if not user or not callback.message:
        await callback.answer()
        return
    text = callback.message.text or "Фільтр пошуку"
    key = f"filter:{callback.message.message_id}"
    await asyncio.to_thread(save_favorite, user.id, key, text[:120], {"summary": text})
    await callback.answer("Запит збережено в обране ⭐")


@router.callback_query(F.data.startswith("fav:del:"))
async def cb_fav_del(callback: CallbackQuery) -> None:
    user = callback.from_user
    await callback.answer()
    if not user or not callback.message:
        return
    raw_id = (callback.data or "").split(":", 2)[2]
    if raw_id.isdigit():
        await asyncio.to_thread(remove_favorite, int(raw_id), user.id)
        await _edit_step(callback.message, "Видалено з обраного.", InlineKeyboardMarkup(inline_keyboard=[]))


@router.message(WizardStates.waiting_lot_or_vin, F.text, ~F.text.startswith("/"))
async def process_lot_or_vin(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    vin = parser.extract_vin(raw)
    lot_id, _ = parser.extract_lot_number(raw)
    if not vin and not lot_id:
        await message.answer(
            "Не бачу коректних даних. Введіть <b>VIN</b> (17 символів) або <b>номер лоту</b> (6–10 цифр)."
        )
        return
    await state.clear()
    user_id = message.from_user.id if message.from_user else None
    if vin:
        await lookup_vin(message, vin, user_id)
    else:
        await lookup_lot(message, raw, user_id)


@router.message(WizardStates.waiting_calc_lot, F.text, ~F.text.startswith("/"))
async def process_calc_lot(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    lot_id, _ = parser.extract_lot_number(raw)
    if not lot_id:
        await message.answer("Надішліть <b>номер лоту</b> (6–10 цифр) або посилання на лот Copart.")
        return
    await state.clear()
    wait = await message.answer("🧮 Рахую...")
    lot, _, _ = await resolve_lot(raw)
    await _safe_delete(wait)
    if not lot:
        await message.answer(
            f"Не вдалося отримати дані лоту <code>{lot_id}</code>. Менеджер порахує вручну.",
            reply_markup=lead_manager_kb(f"Вітаю! Потрібен розрахунок по лоту {lot_id}."),
        )
        return
    await send_calc_breakdown(message, lot)


@router.message(Command("watch"))
async def cmd_watch(message: Message, command: CommandObject) -> None:
    user = message.from_user
    query = (command.args or "").strip()
    if not user:
        return
    if not query:
        await message.answer("Використання: <code>/watch HONDA PILOT 2020</code>")
        return
    wid = await asyncio.to_thread(add_watch, user.id, query)
    await message.answer(f"Запит <code>#{wid}</code> збережено.")


@router.message(Command("unwatch"))
async def cmd_unwatch(message: Message, command: CommandObject) -> None:
    user = message.from_user
    raw_id = (command.args or "").strip().lstrip("#")
    if not user:
        return
    if not raw_id.isdigit():
        await message.answer("Використання: <code>/unwatch 12</code>")
        return
    removed = await asyncio.to_thread(remove_watch, int(raw_id), user.id)
    await message.answer("Видалено." if removed else "Такого запиту не знайдено.")
