import asyncio
import html
import logging
import re

import aiohttp
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, Message

from config import ADMIN_ID, NOTIFY_IDS, NOTIFY_USERNAMES
from database import (
    get_lot_by_number,
    get_recipient_ids_by_usernames,
    log_user_search,
    save_lot_file_id,
    toggle_favorite,
    track_user,
)
from keyboards import (
    AUCTION_LABELS,
    MENU_BUTTON_TEXTS,
    SALE_WINDOW_LABELS,
    auction_kb,
    brands_kb,
    drive_kb,
    engine_kb,
    lead_manager_kb,
    lot_buttons_kb,
    mileage_kb,
    models_kb,
    not_found_kb,
    price_kb,
    sale_window_kb,
    years_kb,
)
from services.calculator import (
    calculate_ukraine_turnkey,
    estimate_bidfax_avg_sold,
    estimate_turnkey_usd,
)
from services.parser import (
    build_bidfax_search_url,
    build_direct_auction_url,
    build_lot_direct_url,
    filter_live_lots,
)
from texts import build_filter_summary, format_calc_breakdown, format_rich_lot_card

router = Router()


class WizardFilter(StatesGroup):
    auction = State()
    brand = State()
    model = State()
    year = State()
    sale_window = State()
    engine = State()
    drive = State()
    mileage = State()
    price = State()


def _attach_target_links(lot: dict) -> tuple[dict, str]:
    lot_copy = dict(lot)
    lot_url = build_lot_direct_url(lot_copy)
    lot_copy["url"] = lot_url
    _, _, bidfax_url = estimate_bidfax_avg_sold(lot_copy)
    return lot_copy, bidfax_url


async def _send_lot_message(message: Message, lot: dict, caption: str, kb) -> None:
    lot_num = str(lot.get("lot_number") or "")
    file_id = (lot.get("tg_file_id") or "").strip()
    photo_url = (lot.get("photo") or "").strip()

    if file_id:
        try:
            await asyncio.wait_for(
                message.answer_photo(photo=file_id, caption=caption, reply_markup=kb),
                timeout=8.0,
            )
            return
        except Exception as exc:
            logging.warning("send_photo by file_id failed (lot=%s): %s", lot_num, exc)

    if photo_url:
        try:
            sent_msg = await asyncio.wait_for(
                message.answer_photo(photo=photo_url, caption=caption, reply_markup=kb),
                timeout=8.0,
            )
            if sent_msg.photo:
                await asyncio.to_thread(
                    save_lot_file_id,
                    lot_num,
                    sent_msg.photo[-1].file_id,
                )
            return
        except Exception as exc:
            logging.warning("send_photo by url failed (lot=%s, url=%s): %s", lot_num, photo_url, exc)

        try:
            auc = str(lot.get("auction") or "")
            referer = "https://www.copart.ca/" if auc.endswith("_CA") else "https://www.copart.com/"
            timeout = aiohttp.ClientTimeout(total=8)
            dl_headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                "Referer": referer,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            }
            async with aiohttp.ClientSession(headers=dl_headers, timeout=timeout) as session:
                async with session.get(photo_url) as resp:
                    ctype = (resp.headers.get("Content-Type") or "").lower()
                    if resp.status == 200 and ("image/" in ctype or not ctype):
                        img_bytes = await resp.read()
                        if len(img_bytes) > 2048:
                            photo_file = BufferedInputFile(
                                img_bytes,
                                filename=f"{lot_num or 'lot'}.jpg",
                            )
                            sent_msg = await asyncio.wait_for(
                                message.answer_photo(photo=photo_file, caption=caption, reply_markup=kb),
                                timeout=10.0,
                            )
                            if sent_msg.photo:
                                await asyncio.to_thread(
                                    save_lot_file_id,
                                    lot_num,
                                    sent_msg.photo[-1].file_id,
                                )
                            return
                        logging.warning("downloaded image too small (lot=%s, bytes=%s)", lot_num, len(img_bytes))
                    else:
                        logging.warning(
                            "image download bad status/type (lot=%s, status=%s, ctype=%s)",
                            lot_num,
                            resp.status,
                            ctype,
                        )
        except Exception as exc:
            logging.warning("image download failed (lot=%s, url=%s): %s", lot_num, photo_url, exc)
    else:
        logging.info("lot has empty photo url (lot=%s, title=%s)", lot_num, lot.get("title"))

    await message.answer(caption, reply_markup=kb)


@router.message(F.text.in_(["🚗 Шукати авто", "🔍 Підібрати авто", "🔍 Підбір авто"]))
async def step_1_auction(message: Message, state: FSMContext) -> None:
    await state.clear()
    await asyncio.to_thread(track_user, message.from_user)
    await state.set_state(WizardFilter.auction)
    await message.answer(
        "Крок 1 з 9 · Оберіть аукціон та країну, де шукаємо авто (<b>США 🇺🇸</b> або <b>Канада 🇨🇦</b>):",
        reply_markup=auction_kb(),
    )


@router.callback_query(F.data == "restart_search")
async def restart_search(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.clear()
    await state.set_state(WizardFilter.auction)
    await callback.message.edit_text(
        "Крок 1 з 9 · Оберіть аукціон та країну, де шукаємо авто (<b>США 🇺🇸</b> або <b>Канада 🇨🇦</b>):",
        reply_markup=auction_kb(),
    )


@router.callback_query(F.data == "back_to_brand")
async def back_to_brand(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    data = await state.get_data()
    auc_code = data.get("auction") or "Copart_US"
    auc_label = AUCTION_LABELS.get(auc_code, auc_code)
    await state.set_state(WizardFilter.brand)
    await callback.message.edit_text(
        f"Крок 2 з 9 · Майданчик: <b>{auc_label}</b>.\n"
        f"Оберіть марку авто кнопкою або напишіть її англійською (наприклад: <b>KIA</b>, <b>TOYOTA</b>, <b>BMW</b>):",
        reply_markup=brands_kb(),
    )


@router.callback_query(F.data.startswith("f_auc:"))
async def step_2_brand(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    auc_code = callback.data.split(":", 1)[1]
    auc_label = AUCTION_LABELS.get(auc_code, auc_code)
    await state.update_data(auction=auc_code)
    await state.set_state(WizardFilter.brand)
    await callback.message.edit_text(
        f"Крок 2 з 9 · Майданчик: <b>{auc_label}</b>.\n"
        f"Оберіть марку авто кнопкою або напишіть її англійською (наприклад: <b>KIA</b>, <b>TOYOTA</b>, <b>BMW</b>):",
        reply_markup=brands_kb(),
    )


@router.callback_query(F.data.startswith("f_brand:"))
async def step_3_model_btn(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    brand = callback.data.split(":", 1)[1]
    await _ask_model(callback.message, state, brand, edit=True)


@router.message(WizardFilter.brand, ~F.text.in_(MENU_BUTTON_TEXTS))
async def step_3_model_txt(message: Message, state: FSMContext) -> None:
    brand = (message.text or "").strip().upper()
    await _ask_model(message, state, brand, edit=False)


async def _ask_model(message: Message, state: FSMContext, brand: str, edit: bool) -> None:
    data = await state.get_data()
    auc_code = data.get("auction") or "Copart_US"
    auc_label = AUCTION_LABELS.get(auc_code, auc_code)
    await state.update_data(auction=auc_code, brand=brand)
    await state.set_state(WizardFilter.model)
    text = (
        f"Крок 3 з 9 · Марка: <b>{brand}</b> ({auc_label}).\n"
        f"Оберіть конкретну модель кнопкою, напишіть її англійською (наприклад: <b>SPORTAGE</b>, <b>CAMRY</b>) "
        f"або натисніть <b>«Будь-яка»</b>, щоб подивитись усі моделі цієї марки:"
    )
    if edit:
        await message.edit_text(text, reply_markup=models_kb(brand))
    else:
        await message.answer(text, reply_markup=models_kb(brand))


@router.callback_query(F.data.startswith("f_model:"))
async def step_4_year_btn(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    model = callback.data.split(":", 1)[1]
    await _ask_year(callback.message, state, model, edit=True)


@router.message(WizardFilter.model, ~F.text.in_(MENU_BUTTON_TEXTS))
async def step_4_year_txt(message: Message, state: FSMContext) -> None:
    model = (message.text or "").strip().upper()
    await _ask_year(message, state, model, edit=False)


async def _ask_year(message: Message, state: FSMContext, model: str, edit: bool) -> None:
    await state.update_data(model=model)
    await state.set_state(WizardFilter.year)
    text = (
        "Крок 4 з 9 · З якого року випуску шукаємо авто?\n"
        "Натисніть кнопку (наприклад, <b>2022+</b> — це 2022 рік і новіші) або напишіть діапазон: <b>2020-2024</b>."
    )
    if edit:
        await message.edit_text(text, reply_markup=years_kb())
    else:
        await message.answer(text, reply_markup=years_kb())


@router.callback_query(F.data.startswith("f_year:"))
async def step_5_sale_window_btn(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    raw = callback.data.split(":", 1)[1]
    if raw == "ANY":
        await state.update_data(year_min=None, year_max=None, year_label="ANY")
    else:
        y_min = int(raw.replace("+", ""))
        await state.update_data(year_min=y_min, year_max=2026, year_label=f"{y_min}+")
    await _ask_sale_window(callback.message, state, edit=True)


@router.message(WizardFilter.year, ~F.text.in_(MENU_BUTTON_TEXTS))
async def step_5_sale_window_txt(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    m_range = re.match(r"^(20\d{2})\s*[-–]\s*(20\d{2})$", raw)
    m_single = re.match(r"^(20\d{2})\+?$", raw)
    if m_range:
        y1, y2 = int(m_range.group(1)), int(m_range.group(2))
        await state.update_data(year_min=y1, year_max=y2, year_label=f"{y1}–{y2}")
    elif m_single:
        y1 = int(m_single.group(1))
        await state.update_data(year_min=y1, year_max=2026, year_label=f"{y1}+")
    else:
        await state.update_data(year_min=None, year_max=None, year_label="ANY")
    await _ask_sale_window(message, state, edit=False)


async def _ask_sale_window(message: Message, state: FSMContext, edit: bool) -> None:
    await state.set_state(WizardFilter.sale_window)
    text = (
        "Крок 5 з 9 · Коли дивимось торги?\n"
        "Оберіть варіант (<b>Buy Now</b> — авто, які можна купити одразу без очікування аукціону):"
    )
    if edit:
        await message.edit_text(text, reply_markup=sale_window_kb())
    else:
        await message.answer(text, reply_markup=sale_window_kb())


@router.callback_query(F.data.startswith("f_win:"))
async def step_6_engine(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    win = callback.data.split(":", 1)[1]
    await state.update_data(sale_window=win, sale_window_label=SALE_WINDOW_LABELS.get(win, win))
    await state.set_state(WizardFilter.engine)
    await callback.message.edit_text("Крок 6 з 9 · Оберіть тип або об'єм двигуна:", reply_markup=engine_kb())


@router.callback_query(F.data.startswith("f_eng:"))
async def step_7_drive(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    eng = callback.data.split(":", 1)[1]
    labels = {"1.5": "1.5 л", "2.0": "2.0 л", "3.0": "3.0 л", "ELECTRIC": "Електро", "ANY": "ANY"}
    await state.update_data(engine=eng, engine_label=labels.get(eng, eng))
    await state.set_state(WizardFilter.drive)
    await callback.message.edit_text("Крок 7 з 9 · Який привід вам підходить?", reply_markup=drive_kb())


@router.callback_query(F.data.startswith("f_drv:"))
async def step_8_mileage(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    drv = callback.data.split(":", 1)[1]
    labels = {"FWD": "передній привід", "RWD": "задній привід", "AWD": "повний привід", "ANY": "ANY"}
    await state.update_data(drive=drv, drive_label=labels.get(drv, drv))
    await state.set_state(WizardFilter.mileage)
    await callback.message.edit_text(
        "Крок 8 з 9 · Максимальний пробіг на одометрі (1 миля ≈ 1,6 км):",
        reply_markup=mileage_kb(),
    )


@router.callback_query(F.data.startswith("f_mil:"))
async def step_9_price(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    mil = callback.data.split(":", 1)[1]
    data = await state.get_data()
    cur = "CAD" if str(data.get("auction", "")).endswith("_CA") else "USD ($)"
    await state.update_data(mileage_max=None if mil == "ANY" else int(mil))
    await state.set_state(WizardFilter.price)
    await callback.message.edit_text(
        f"Крок 9 з 9 · Бюджет ставки на самому аукціоні (без доставки та розмитнення) у <b>{cur}</b>.\n"
        f"Оберіть кнопкою, напишіть своє число (наприклад: <b>12000</b>) або натисніть <b>«Будь-яка»</b>:",
        reply_markup=price_kb(),
    )


@router.callback_query(F.data.startswith("f_prc:"))
async def finish_wizard_btn(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    prc = callback.data.split(":", 1)[1]
    await state.update_data(price_max=None if prc == "ANY" else int(prc))
    await _execute_search(callback.message, state, edit_header=True)


@router.message(WizardFilter.price, ~F.text.in_(MENU_BUTTON_TEXTS))
async def finish_wizard_txt(message: Message, state: FSMContext) -> None:
    digits = re.sub(r"[^\d]", "", message.text or "")
    await state.update_data(price_max=int(digits) if digits else None)
    await _execute_search(message, state, edit_header=False)


async def _execute_search(message: Message, state: FSMContext, edit_header: bool) -> None:
    filters = await state.get_data()

    if not filters.get("brand"):
        await state.clear()
        await state.set_state(WizardFilter.auction)
        text = "Сесія пошуку оновилася. Оберіть аукціон ще раз 👇"
        if edit_header:
            await message.edit_text(text, reply_markup=auction_kb())
        else:
            await message.answer(text, reply_markup=auction_kb())
        return

    summary = build_filter_summary(filters)
    await asyncio.to_thread(log_user_search, message.chat.id, summary)
    await state.update_data(last_summary=summary)
    await state.set_state(None)

    auc_code = filters.get("auction", "Copart_US")
    auc_label = AUCTION_LABELS.get(auc_code, auc_code)
    direct_auction_url = build_direct_auction_url(filters)
    bidfax_all_url = build_bidfax_search_url(
        f"{filters.get('brand', '')} {'ROGUE' if filters.get('model') == 'T33' else (filters.get('model') if filters.get('model') != 'ANY' else '')}".strip()
    )

    header_text = f"🔎 Підбираю лоти з торгів: <b>{summary}</b>..."
    if edit_header:
        await message.edit_text(header_text)
    else:
        await message.answer(header_text)

    lots = await filter_live_lots(filters)
    if not lots:
        kb = not_found_kb(summary)
        kb.inline_keyboard.insert(
            1,
            [InlineKeyboardButton(text=f"🌐 Відкрити пошук на {auc_label} ↗", url=direct_auction_url)],
        )
        kb.inline_keyboard.insert(
            2,
            [InlineKeyboardButton(text="📊 Пошук таких авто на Bidfax ↗", url=bidfax_all_url)],
        )
        await message.answer(
            f"На майданчику <b>{auc_label}</b> за вашими критеріями зараз немає вільних лотів.\n\n"
            f"Ви можете подивитись пропозиції напряму на сайті аукціону (для повного доступу на аукціоні може знадобитись авторизація) або залишити заявку менеджеру 👇",
            reply_markup=kb,
        )
        return

    shown = lots[:4]
    await message.answer(
        f"📋 <b>Знайдено {len(shown)} актуальні варіанти на {auc_label}</b>:\n"
        f"Кнопка аукціону веде одразу на картку конкретного лоту (для перегляду закритих даних на аукціоні може бути потрібна авторизація), а Bidfax — на пошук таких авто."
    )

    uid = message.chat.id
    for lot in shown:
        lot_linked, bidfax_url = _attach_target_links(lot)
        turnkey = estimate_turnkey_usd(lot_linked)
        low_p, high_p, _ = estimate_bidfax_avg_sold(lot_linked)
        cur_sym = "CAD" if lot_linked.get("currency") == "CAD" else "$"
        avg_p = int(round((low_p + high_p) / 2))

        caption = (
            format_rich_lot_card(lot_linked, turnkey_usd=turnkey)
            + f"\n📊 <b>Середня ціна таких авто на торгах (Bidfax):</b> ~{avg_p:,} {cur_sym} (від {low_p:,} до {high_p:,} {cur_sym})".replace(",", " ")
        )
        kb = lot_buttons_kb(lot_linked, bidfax_url=bidfax_url, user_id=uid)
        await _send_lot_message(message, lot_linked, caption, kb)

    footer_kb = lead_manager_kb(summary)
    footer_kb.inline_keyboard.insert(
        0,
        [InlineKeyboardButton(text=f"🌐 Всі лоти на {auc_label} ↗", url=direct_auction_url)],
    )
    footer_kb.inline_keyboard.insert(
        1,
        [InlineKeyboardButton(text="📊 Пошук таких авто на Bidfax ↗", url=bidfax_all_url)],
    )
    footer_kb.inline_keyboard.append(
        [InlineKeyboardButton(text="🔄 Новий пошук", callback_data="restart_search")]
    )

    await message.answer(
        "🤝 <b>Хочете перевірити одне з цих авто або підібрати ще варіанти?</b>\n"
        "Натисніть <b>«📝 Залишити заявку менеджеру»</b> — ми перевіримо історію пошкоджень та порахуємо точну суму в Україні з урахуванням ремонту.",
        reply_markup=footer_kb,
    )


@router.callback_query(F.data.startswith("calc_lot:"))
async def calc_specific_lot(callback: CallbackQuery) -> None:
    await callback.answer()
    lot_num = callback.data.split(":", 1)[1]
    lot = await asyncio.to_thread(get_lot_by_number, lot_num)
    if not lot:
        await callback.message.answer("Лот не знайдено для розрахунку. Спробуйте оновити пошук.")
        return

    calc = calculate_ukraine_turnkey(
        lot_price=int(lot["price"]),
        year=int(lot["year"]),
        engine_type=str(lot.get("engine_code", "gasoline")),
        volume_l=float(lot.get("volume", 2.0)),
        region=str(lot.get("region", "US")),
        currency=str(lot.get("currency", "USD")),
    )
    title = f"{lot['year']} {lot['title']} (Лот {lot_num})"
    text = format_calc_breakdown(title, calc)
    kb = lead_manager_kb(f"Цікавить {title}, попередній розрахунок ~{calc['total']}$ під ключ")
    await callback.message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("fav:"))
async def toggle_fav_cb(callback: CallbackQuery) -> None:
    lot_num = callback.data.split(":", 1)[1]
    user = callback.from_user
    added = await asyncio.to_thread(toggle_favorite, user, lot_num)
    if not added:
        await callback.answer("Видалено з «Обраного».", show_alert=False)
        return

    await callback.answer("⭐ Лот збережено в розділ «Обране»!", show_alert=False)

    lot = await asyncio.to_thread(get_lot_by_number, lot_num)
    db_recipients = await asyncio.to_thread(
        get_recipient_ids_by_usernames,
        NOTIFY_USERNAMES,
        ADMIN_ID,
    )
    recipients = set(db_recipients) | set(NOTIFY_IDS)
    recipients.discard(user.id)

    if not recipients:
        logging.info(
            "fav notify skipped: no recipients found in DB for %s (lot=%s)",
            NOTIFY_USERNAMES,
            lot_num,
        )
        return

    full_name = html.escape(
        " ".join(p for p in (user.first_name, user.last_name) if p).strip() or "Клієнт"
    )
    uname = (user.username or "").strip()
    user_ref = (
        f'<a href="tg://user?id={user.id}">{full_name}</a> (@{html.escape(uname)})'
        if uname
        else f'<a href="tg://user?id={user.id}">{full_name}</a> (ID: <code>{user.id}</code>)'
    )

    if lot:
        lot_linked, _ = _attach_target_links(lot)
        cur_sym = "CAD" if lot_linked.get("currency") == "CAD" else "$"
        car_title = html.escape(f"{lot_linked.get('year', '')} {lot_linked.get('title', '')}".strip())
        price_str = f"{int(lot_linked.get('price', 0)):,} {cur_sym}".replace(",", " ")
        lot_url = lot_linked.get("url") or ""
        notify_text = (
            "🛒 <b>Клієнт додав авто в «Обране» (кошик)!</b>\n\n"
            f"👤 <b>Клієнт:</b> {user_ref}\n"
            f"🚘 <b>Авто:</b> {car_title} (Лот <code>{lot_num}</code>)\n"
            f"💵 <b>Ціна на торгах:</b> {price_str}\n"
            + (f'🔗 <a href="{lot_url}">Відкрити лот на аукціоні</a>' if lot_url else "")
        )
    else:
        notify_text = (
            "🛒 <b>Клієнт додав авто в «Обране» (кошик)!</b>\n\n"
            f"👤 <b>Клієнт:</b> {user_ref}\n"
            f"🚘 <b>Лот:</b> <code>{lot_num}</code>"
        )

    for chat_id in recipients:
        try:
            await callback.bot.send_message(chat_id=chat_id, text=notify_text)
        except Exception as exc:
            logging.warning("Failed to send fav notify to %s: %s", chat_id, exc)
