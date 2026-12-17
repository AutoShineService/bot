import asyncio
import html
import re
from urllib.parse import quote

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMIN_ID, MANAGER_USERNAME, NOTIFY_IDS, NOTIFY_USERNAMES
from database import (
    get_all_user_ids,
    get_bot_stats,
    get_favorites_overview,
    get_recent_users,
    log_user_search,
    track_user,
)
from keyboards import MENU_BUTTON_TEXTS, lead_manager_kb
from services.calculator import calculate_ukraine_turnkey
from services.parser import get_auction_search_url
from texts import MANAGER_TEXT, format_calc_breakdown

router = Router()

MOTO_VIN_PREFIXES = (
    "JH2",
    "1HF",
    "JYA",
    "JY3",
    "JY4",
    "JKA",
    "JKB",
    "JK",
    "JS1",
    "1HD",
    "5HD",
    "WB1",
    "ZDM",
    "VBK",
    "SMT",
    "56K",
    "ZD4",
    "5VP",
    "MD2",
)


def _is_motorcycle_vin(code: str) -> bool:
    if len(code) != 17:
        return False
    return code.startswith(MOTO_VIN_PREFIXES)


class CalcStates(StatesGroup):
    region = State()
    engine_type = State()
    year = State()
    volume = State()
    price = State()


class VinCheckState(StatesGroup):
    waiting_vin = State()


class AdminBroadcastState(StatesGroup):
    waiting_content = State()


def _is_owner(user_id: int, username: str | None) -> bool:
    if ADMIN_ID and user_id == ADMIN_ID:
        return True
    if user_id in NOTIFY_IDS:
        return True
    if username and username.lstrip("@").strip().lower() in NOTIFY_USERNAMES:
        return True
    return False


def _admin_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👥 Посетители бота (кто смотрел авто)", callback_data="adm:users")],
            [InlineKeyboardButton(text="⭐ Избранное (кто какое авто взял)", callback_data="adm:favs")],
            [InlineKeyboardButton(text="📢 Сделать рассылку всем", callback_data="adm:broadcast")],
            [InlineKeyboardButton(text="🔄 Обновить статистику", callback_data="adm:refresh")],
        ]
    )


async def _render_admin_panel(target: Message, edit: bool = False) -> None:
    stats = await asyncio.to_thread(get_bot_stats)
    text = (
        "🔐 <b>Панель владельца AutoShine Import</b>\n\n"
        f"👥 <b>Всего посетителей в базе:</b> {stats['users']}\n"
        f"🟢 <b>Заходили сегодня:</b> {stats['active_today']}\n"
        f"⭐ <b>Добавлений в «Обране»:</b> {stats['favs']}\n\n"
        "Выберите действие ниже:"
    )
    if edit:
        await target.edit_text(text, reply_markup=_admin_menu_kb())
    else:
        await target.answer(text, reply_markup=_admin_menu_kb())


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    if not _is_owner(message.from_user.id, message.from_user.username):
        return
    await state.clear()
    await _render_admin_panel(message, edit=False)


@router.callback_query(F.data == "adm:refresh")
async def cb_admin_refresh(callback: CallbackQuery) -> None:
    if not _is_owner(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer("Обновлено")
    await _render_admin_panel(callback.message, edit=True)


@router.callback_query(F.data == "adm:users")
async def cb_admin_users(callback: CallbackQuery) -> None:
    if not _is_owner(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer()

    users = await asyncio.to_thread(get_recent_users, 25)
    if not users:
        await callback.message.edit_text("Пока нет посетителей в базе.", reply_markup=_admin_menu_kb())
        return

    lines = ["👥 <b>Последние 25 посетителей бота:</b>\n"]
    for i, u in enumerate(users, 1):
        uid = u["user_id"]
        uname = (u.get("username") or "").lstrip("@").strip()
        fname = html.escape((u.get("full_name") or "Без имени").strip())
        last_act = (u.get("last_active") or u.get("last_seen") or u.get("created_at") or "")[:16]
        last_q = html.escape((u.get("last_query") or "ещё не искал").strip())
        cnt = int(u.get("searches_count") or 0)

        user_link = f'<a href="tg://user?id={uid}">{fname}</a>'
        tag = f" (@{html.escape(uname)})" if uname else f" (ID: <code>{uid}</code>)"
        lines.append(
            f"{i}. {user_link}{tag}\n"
            f"   🕒 {last_act} · 🔍 поисков: {cnt}\n"
            f"   🚘 Смотрел: <i>{last_q}</i>"
        )

    full_text = "\n".join(lines)
    if len(full_text) > 3900:
        full_text = full_text[:3900] + "\n..."

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⭐ Избранное (кто какое авто взял)", callback_data="adm:favs")],
            [InlineKeyboardButton(text="📢 Сделать рассылку по базе", callback_data="adm:broadcast")],
            [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="adm:refresh")],
        ]
    )
    await callback.message.edit_text(full_text, reply_markup=kb)


@router.callback_query(F.data == "adm:favs")
async def cb_admin_favs(callback: CallbackQuery) -> None:
    if not _is_owner(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer()

    fav_lots = await asyncio.to_thread(get_favorites_overview, 15)
    if not fav_lots:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="adm:refresh")]
            ]
        )
        await callback.message.edit_text(
            "⭐ Пока никто не добавил авто в «Обране».",
            reply_markup=kb,
        )
        return

    lines = ["⭐ <b>Авто в избранном и кто их взял:</b>\n"]
    for idx, item in enumerate(fav_lots, 1):
        lot_num = html.escape(str(item.get("lot_number") or ""))
        year = item.get("year")
        title = (item.get("title") or "").strip()
        price = item.get("price")
        cur_sym = "CAD" if item.get("currency") == "CAD" else "$"
        url = (item.get("url") or "").strip()

        if title:
            car_label = f"{year} {title}".strip() if year else title
            car_html = html.escape(car_label)
            if url:
                car_line = f'<a href="{html.escape(url)}">{car_html}</a> (Лот <code>{lot_num}</code>)'
            else:
                car_line = f"{car_html} (Лот <code>{lot_num}</code>)"
        else:
            car_line = f"Лот <code>{lot_num}</code>"

        price_part = ""
        if price is not None:
            price_part = f" · 💵 {int(price):,} {cur_sym}".replace(",", " ")

        lines.append(f"{idx}. 🚘 <b>{car_line}</b>{price_part}")

        users_list = item.get("users") or []
        if not users_list:
            lines.append("   └ <i>Пользователь не найден в базе</i>")
        else:
            for u in users_list:
                uid = u.get("user_id")
                uname = (u.get("username") or "").lstrip("@").strip()
                fname = html.escape((u.get("full_name") or "Клиент").strip())
                when = html.escape(str(u.get("created_at") or "")[:16])
                u_link = f'<a href="tg://user?id={uid}">{fname}</a>' if uid else fname
                u_tag = f" (@{html.escape(uname)})" if uname else f" (ID: <code>{uid}</code>)"
                lines.append(f"   └ 👤 {u_link}{u_tag} — <i>{when}</i>")

        lines.append("")

    full_text = "\n".join(lines).strip()
    if len(full_text) > 3900:
        full_text = full_text[:3900] + "\n..."

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👥 Посетители бота", callback_data="adm:users")],
            [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="adm:refresh")],
        ]
    )
    await callback.message.edit_text(full_text, reply_markup=kb)


@router.callback_query(F.data == "adm:broadcast")
async def cb_admin_broadcast_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_owner(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer()
    await state.set_state(AdminBroadcastState.waiting_content)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отменить рассылку", callback_data="adm:cancel_bc")]
        ]
    )
    await callback.message.edit_text(
        "📢 <b>Создание рассылки для всех пользователей бота</b>\n\n"
        "Отправьте следующим сообщением <b>текст</b> (или <b>фото с подписью</b>), "
        "который нужно разослать всем посетителям:",
        reply_markup=kb,
    )


@router.callback_query(F.data == "adm:cancel_bc")
async def cb_admin_broadcast_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("Отменено")
    await state.clear()
    await _render_admin_panel(callback.message, edit=True)


@router.message(AdminBroadcastState.waiting_content)
async def process_admin_broadcast(message: Message, state: FSMContext) -> None:
    if not _is_owner(message.from_user.id, message.from_user.username):
        await state.clear()
        return

    await state.clear()
    user_ids = await asyncio.to_thread(get_all_user_ids)
    if not user_ids:
        await message.answer("База пользователей пуста.")
        return

    status_msg = await message.answer(f"⏳ Запускаю рассылку на <b>{len(user_ids)}</b> чел...")
    sent_ok = 0
    failed = 0

    for uid in user_ids:
        try:
            await message.copy_to(chat_id=uid)
            sent_ok += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    await status_msg.edit_text(
        "✅ <b>Рассылка завершена!</b>\n\n"
        f"📨 Успешно доставлено: <b>{sent_ok}</b>\n"
        f"🚫 Не доставлено (бот заблокирован): <b>{failed}</b>",
        reply_markup=_admin_menu_kb(),
    )


@router.message(
    F.text.in_(["👨‍💼 Залишити заявку", "👨‍💼 Зв'язатися з менеджером", "👨‍💼 Менеджер"])
)
async def contact_manager(message: Message, state: FSMContext) -> None:
    await state.clear()
    await asyncio.to_thread(track_user, message.from_user)
    await message.answer(MANAGER_TEXT, reply_markup=lead_manager_kb())


@router.message(F.text.in_(["🧮 Калькулятор розмитнення", "🧮 Калькулятор"]))
async def start_calc(message: Message, state: FSMContext) -> None:
    await state.clear()
    await asyncio.to_thread(track_user, message.from_user)
    await state.set_state(CalcStates.region)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🇺🇸 США (ставка в $)", callback_data="calc_reg:US"),
                InlineKeyboardButton(text="🇨🇦 Канада (ставка в CAD)", callback_data="calc_reg:CA"),
            ]
        ]
    )
    await message.answer(
        "🧮 <b>Калькулятор розмитнення та доставки</b>\n\nЗвідки плануєте пригін авто?",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("calc_reg:"))
async def calc_step_engine(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    reg = callback.data.split(":", 1)[1]
    await state.update_data(region=reg, currency="CAD" if reg == "CA" else "USD")
    await state.set_state(CalcStates.engine_type)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⛽ Бензин", callback_data="calc_eng:gasoline"),
                InlineKeyboardButton(text="🛢 Дизель", callback_data="calc_eng:diesel"),
            ],
            [InlineKeyboardButton(text="⚡ Електромобіль", callback_data="calc_eng:electric")],
        ]
    )
    await callback.message.edit_text("Оберіть тип двигуна:", reply_markup=kb)


@router.callback_query(F.data.startswith("calc_eng:"))
async def calc_step_year(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    eng = callback.data.split(":", 1)[1]
    await state.update_data(engine_type=eng)
    await state.set_state(CalcStates.year)
    await callback.message.edit_text("Введіть <b>рік випуску</b> авто (наприклад: <code>2021</code>):")


@router.message(CalcStates.year, ~F.text.in_(MENU_BUTTON_TEXTS))
async def calc_step_vol(message: Message, state: FSMContext) -> None:
    raw = re.sub(r"[^\d]", "", message.text or "")
    year = int(raw) if len(raw) == 4 else 2021
    await state.update_data(year=year)
    data = await state.get_data()
    cur = data.get("currency", "USD")

    if data.get("engine_type") == "electric":
        await state.update_data(volume=0.0)
        await state.set_state(CalcStates.price)
        await message.answer(f"Введіть <b>ціну авто на аукціоні в {cur}</b> (наприклад: <code>12000</code>):")
        return

    await state.set_state(CalcStates.volume)
    await message.answer("Введіть <b>об'єм двигуна в літрах</b> (наприклад: <code>2.0</code> або <code>2.5</code>):")


@router.message(CalcStates.volume, ~F.text.in_(MENU_BUTTON_TEXTS))
async def calc_step_price(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").replace(",", ".").strip()
    try:
        vol = float(re.findall(r"\d+(?:\.\d+)?", raw)[0])
    except Exception:
        vol = 2.0
    data = await state.get_data()
    cur = data.get("currency", "USD")
    await state.update_data(volume=vol)
    await state.set_state(CalcStates.price)
    await message.answer(f"Введіть <b>ціну авто на аукціоні в {cur}</b> (наприклад: <code>9500</code>):")


@router.message(CalcStates.price, ~F.text.in_(MENU_BUTTON_TEXTS))
async def calc_finish(message: Message, state: FSMContext) -> None:
    digits = re.sub(r"[^\d]", "", message.text or "")
    price = int(digits) if digits else 10000
    data = await state.get_data()
    await state.clear()

    reg = data.get("region", "US")
    cur = data.get("currency", "USD")
    eng = data.get("engine_type", "gasoline")
    year = int(data.get("year", 2021))
    vol = float(data.get("volume", 2.0))

    calc = calculate_ukraine_turnkey(price, year, eng, vol, region=reg, currency=cur)
    eng_label = (
        "Електро"
        if eng == "electric"
        else f"{vol} л ({'Бензин' if eng == 'gasoline' else 'Дизель'})"
    )
    title = f"{year} р. · {eng_label}"

    uid = message.from_user.id if message.from_user else None
    await asyncio.to_thread(
        log_user_search,
        uid,
        f"Калькулятор ({reg}): {title}, ставка {price} {cur}",
    )

    text = format_calc_breakdown(title, calc)
    kb = lead_manager_kb(f"Розрахунок ({reg}): {title}, ставка {price} {cur} (~{calc['total']}$ під ключ)")
    await message.answer(text, reply_markup=kb)


@router.message(F.text == "🔍 Перевірка VIN / Лоту")
async def start_vin_check(message: Message, state: FSMContext) -> None:
    await state.clear()
    await asyncio.to_thread(track_user, message.from_user)
    await state.set_state(VinCheckState.waiting_vin)
    await message.answer(
        "🔍 <b>Перевірка авто або мото по VIN / номеру лота</b>\n\n"
        "Надішліть <b>17-значний VIN-код</b> (наприклад: <code>5YJ3E1EB4NF214890</code>) "
        "або <b>номер лота</b> Copart / IAAI (США чи Канада):"
    )


@router.message(VinCheckState.waiting_vin, ~F.text.in_(MENU_BUTTON_TEXTS))
async def process_vin_check(message: Message, state: FSMContext) -> None:
    code = re.sub(r"[^A-Za-z0-9]", "", message.text or "").upper()
    if len(code) < 6:
        await message.answer("Введіть коректний VIN-код (17 символів) або номер лота (від 6 цифр).")
        return

    await state.clear()

    is_moto = _is_motorcycle_vin(code)
    label = "VIN мотоцикла" if is_moto else ("VIN авто" if len(code) == 17 else "Лот")

    uid = message.from_user.id if message.from_user else None
    await asyncio.to_thread(log_user_search, uid, f"{label}: {code}")

    bidfax_url = f"https://bidfax.info/?s={quote(code)}"
    mgr_text = (
        f"Вітаю! Перевірте, будь ласка, мотоцикл за VIN {code} (історія торгів)."
        if is_moto
        else f"Вітаю! Перевірте, будь ласка, авто за кодом {code} (Carfax / історія торгів)."
    )
    mgr_url = (
        f"https://t.me/{MANAGER_USERNAME}?text={quote(mgr_text)}"
        if MANAGER_USERNAME
        else "https://t.me/"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🇺🇸 Copart США ↗", url=get_auction_search_url("Copart_US", code)),
                InlineKeyboardButton(text="🇺🇸 IAAI США ↗", url=get_auction_search_url("IAAI_US", code)),
            ],
            [
                InlineKeyboardButton(text="🇨🇦 Copart Канада ↗", url=get_auction_search_url("Copart_CA", code)),
                InlineKeyboardButton(text="🇨🇦 IAAI Канада ↗", url=get_auction_search_url("IAAI_CA", code)),
            ],
            [InlineKeyboardButton(text="📊 Історія торгів (Bidfax) ↗", url=bidfax_url)],
            [InlineKeyboardButton(text="📋 Замовити перевірку у менеджера", url=mgr_url)],
        ]
    )

    if is_moto:
        text = (
            f"🏍 <b>Виявлено VIN мотоцикла:</b> <code>{code}</code>\n\n"
            "Це не легкове авто, тому підбір авто тут не підходить.\n"
            "Відкрийте прямий пошук за цим VIN на аукціонах нижче або напишіть менеджеру для перевірки історії 👇"
        )
    else:
        text = (
            f"✅ <b>Перевірка коду:</b> <code>{code}</code>\n\n"
            "Оберіть майданчик для пошуку лота (США або Канада) або замовте повний звіт "
            "<b>Carfax / AutoCheck</b> у менеджера 👇"
        )

    await message.answer(text, reply_markup=kb)
