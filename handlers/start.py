import asyncio
import logging
import re

import aiohttp
from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from database import (
    _get_conn,
    get_lot_by_number,
    get_user_favorites,
    save_lot_file_id,
    track_user,
)
from keyboards import (
    AUCTION_LABELS,
    MENU_BUTTON_TEXTS,
    lead_manager_kb,
    lot_buttons_kb,
    main_menu_kb,
)
from services.calculator import (
    calculate_ukraine_turnkey,
    estimate_bidfax_avg_sold,
    estimate_turnkey_usd,
)
from services.parser import (
    build_lot_direct_url,
    fetch_lot_by_url_or_code,
    filter_live_lots,
    parse_lot_link_or_code,
)
from texts import (
    HOW_IT_WORKS_TEXT,
    WELCOME_TEXT,
    format_calc_breakdown,
    format_rich_lot_card,
)

router = Router()


class QuickCalcStates(StatesGroup):
    price = State()
    year = State()
    volume = State()


class LookupStates(StatesGroup):
    query = State()


def _find_lot_in_db(query: str) -> dict | None:
    clean = (query or "").strip().upper()
    if not clean:
        return None
    lot = get_lot_by_number(clean)
    if lot:
        return lot
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM lots WHERE UPPER(COALESCE(vin, '')) = ? LIMIT 1",
            (clean,),
        ).fetchone()
    return dict(row) if row else None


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


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await asyncio.to_thread(track_user, message.from_user)
    await message.answer(WELCOME_TEXT, reply_markup=main_menu_kb())


@router.message(F.text == "ℹ️ Як ми працюємо")
async def cmd_how_we_work(message: Message, state: FSMContext) -> None:
    await state.clear()
    await asyncio.to_thread(track_user, message.from_user)
    await message.answer(HOW_IT_WORKS_TEXT, reply_markup=main_menu_kb())


@router.message(F.text == "🔥 Гарячі лоти дня")
async def cmd_hot_lots(message: Message, state: FSMContext) -> None:
    await state.clear()
    await asyncio.to_thread(track_user, message.from_user)
    await message.answer("🔥 Підбираю актуальні лоти на торгах...")
    lots = await filter_live_lots({"brand": "TESLA", "sale_window": "TODAY"})
    if not lots:
        lots = await filter_live_lots({"brand": "KIA", "sale_window": "TODAY"})

    if not lots:
        await message.answer(
            "Зараз не вдалося завантажити гарячі лоти. Скористайтеся кнопкою <b>«🚗 Шукати авто»</b> або залиште заявку менеджеру 👇",
            reply_markup=lead_manager_kb("Цікавлять актуальні пропозиції дня"),
        )
        return

    uid = message.from_user.id if message.from_user else None
    for lot in lots[:3]:
        lot_linked = dict(lot)
        lot_linked["url"] = build_lot_direct_url(lot_linked)
        turnkey = estimate_turnkey_usd(lot_linked)
        low_p, high_p, bidfax_url = estimate_bidfax_avg_sold(lot_linked)
        cur_sym = "CAD" if lot_linked.get("currency") == "CAD" else "$"
        avg_p = int(round((low_p + high_p) / 2))

        caption = (
            format_rich_lot_card(lot_linked, turnkey_usd=turnkey)
            + f"\n📊 <b>Середня ціна таких авто на торгах (Bidfax):</b> ~{avg_p:,} {cur_sym} (від {low_p:,} до {high_p:,} {cur_sym})".replace(",", " ")
        )
        kb = lot_buttons_kb(lot_linked, bidfax_url=bidfax_url, user_id=uid)
        await _send_lot_message(message, lot_linked, caption, kb)


@router.message(F.text == "⭐ Обране")
async def cmd_favorites(message: Message, state: FSMContext) -> None:
    await state.clear()
    uid = message.from_user.id if message.from_user else 0
    await asyncio.to_thread(track_user, message.from_user)
    fav_lots = await asyncio.to_thread(get_user_favorites, uid)
    if not fav_lots:
        await message.answer(
            "⭐ У вас поки немає збережених автомобілів.\n"
            "Під час пошуку натискайте <b>«⭐ В обране»</b> під лотами, які сподобалися.",
            reply_markup=main_menu_kb(),
        )
        return

    await message.answer(f"⭐ <b>Ваші збережені лоти ({len(fav_lots)}):</b>")
    for lot in fav_lots[:10]:
        lot_linked = dict(lot)
        lot_linked["url"] = build_lot_direct_url(lot_linked)
        turnkey = estimate_turnkey_usd(lot_linked)
        low_p, high_p, bidfax_url = estimate_bidfax_avg_sold(lot_linked)
        cur_sym = "CAD" if lot_linked.get("currency") == "CAD" else "$"
        avg_p = int(round((low_p + high_p) / 2))
        caption = (
            format_rich_lot_card(lot_linked, turnkey_usd=turnkey)
            + f"\n📊 <b>Середня ціна таких авто на торгах (Bidfax):</b> ~{avg_p:,} {cur_sym} (від {low_p:,} до {high_p:,} {cur_sym})".replace(",", " ")
        )
        kb = lot_buttons_kb(lot_linked, bidfax_url=bidfax_url, user_id=uid)
        await _send_lot_message(message, lot_linked, caption, kb)


@router.message(QuickCalcStates.price, ~F.text.in_(MENU_BUTTON_TEXTS))
async def quick_calc_step_price(message: Message, state: FSMContext) -> None:
    raw_text = (message.text or "").strip()
    if "http://" in raw_text or "https://" in raw_text or re.fullmatch(r"\d{6,10}", raw_text):
        lot = await fetch_lot_by_url_or_code(raw_text)
        if lot:
            await state.clear()
            calc = calculate_ukraine_turnkey(
                lot_price=int(lot["price"]),
                year=int(lot["year"]),
                engine_type=str(lot.get("engine_code", "gasoline")),
                volume_l=float(lot.get("volume", 2.0)),
                region=str(lot.get("region", "US")),
                currency=str(lot.get("currency", "USD")),
            )
            title = f"{lot['year']} {lot['title']} (Лот {lot['lot_number']})"
            text = format_calc_breakdown(title, calc)
            kb = lead_manager_kb(f"Розрахунок по посиланню/лоту {title}, ~{calc['total']}$ під ключ")
            await message.answer(text, reply_markup=kb)
            return

    digits = re.sub(r"[^\d]", "", raw_text)
    if not digits:
        await message.answer(
            "Введіть ціну числом у USD (наприклад: <b>8500</b>) або надішліть коректне посилання/номер лоту:"
        )
        return
    await state.update_data(price=int(digits))
    await state.set_state(QuickCalcStates.year)
    await message.answer("Крок 2 з 3 · Введіть <b>рік випуску</b> автомобіля (наприклад: <b>2021</b>):")


@router.message(QuickCalcStates.year, ~F.text.in_(MENU_BUTTON_TEXTS))
async def quick_calc_step_year(message: Message, state: FSMContext) -> None:
    digits = re.sub(r"[^\d]", "", message.text or "")
    year = int(digits) if digits else 2021
    if year < 1990 or year > 2026:
        await message.answer("Введіть коректний рік випуску від 1990 до 2026 (наприклад: <b>2021</b>):")
        return
    await state.update_data(year=year)
    await state.set_state(QuickCalcStates.volume)
    await message.answer(
        "Крок 3 з 3 · Введіть <b>об'єм двигуна в літрах</b> (наприклад: <b>2.0</b>) або напишіть <b>електро</b>:",
    )


@router.message(QuickCalcStates.volume, ~F.text.in_(MENU_BUTTON_TEXTS))
async def quick_calc_step_volume(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip().lower()
    data = await state.get_data()
    price = int(data.get("price", 8000))
    year = int(data.get("year", 2021))

    if "ел" in raw or raw == "0" or raw == "0.0":
        engine_type = "electric"
        volume_l = 0.0
    else:
        cleaned = raw.replace(",", ".")
        m = re.search(r"\d+(\.\d+)?", cleaned)
        volume_l = float(m.group(0)) if m else 2.0
        engine_type = "gasoline"

    await state.clear()
    calc = calculate_ukraine_turnkey(
        lot_price=price,
        year=year,
        engine_type=engine_type,
        volume_l=volume_l,
        region="US",
        currency="USD",
    )
    title = f"Авто {year} р. (ставка {price:,}$)".replace(",", " ")
    text = format_calc_breakdown(title, calc)
    kb = lead_manager_kb(f"Розрахунок для авто {year} р., лот {price}$, орієнтовно ~{calc['total']}$ під ключ")
    await message.answer(text, reply_markup=kb)


@router.message(LookupStates.query, ~F.text.in_(MENU_BUTTON_TEXTS))
async def cmd_lookup_result(message: Message, state: FSMContext) -> None:
    raw_query = (message.text or "").strip()
    query = raw_query.upper()
    await state.clear()
    uid = message.from_user.id if message.from_user else None

    if not query:
        await message.answer("Будь ласка, введіть коректне посилання, VIN-код або номер лоту.")
        return

    parsed_info = parse_lot_link_or_code(raw_query)
    found = await fetch_lot_by_url_or_code(raw_query)
    if not found:
        found = await asyncio.to_thread(_find_lot_in_db, parsed_info["lot_number"] or query)

    if not found:
        await message.answer(
            f"Запит <code>{query}</code> не знайдено серед завантажених лотів. "
            f"Натисніть кнопку нижче — менеджер перевірить VIN/лот по базах та аукціонах (для закритих розділів аукціону потрібна авторизація) 👇",
            reply_markup=lead_manager_kb(f"Перевірити VIN / лот: {query}"),
        )
        return

    found = dict(found)
    found["url"] = parsed_info["url"] or build_lot_direct_url(found)

    turnkey = estimate_turnkey_usd(found)
    low_p, high_p, bidfax_url = estimate_bidfax_avg_sold(found)
    cur_sym = "CAD" if found.get("currency") == "CAD" else "$"
    avg_p = int(round((low_p + high_p) / 2))
    auc_label = AUCTION_LABELS.get(found.get("auction", ""), found.get("auction", ""))

    caption = (
        f"🔍 <b>Інформація за запитом ({auc_label}):</b>\n"
        + format_rich_lot_card(found, turnkey_usd=turnkey)
        + f"\n📊 <b>Середня ціна таких авто на торгах (Bidfax):</b> ~{avg_p:,} {cur_sym} (від {low_p:,} до {high_p:,} {cur_sym})".replace(",", " ")
    )
    kb = lot_buttons_kb(found, bidfax_url=bidfax_url, user_id=uid)
    await _send_lot_message(message, found, caption, kb)


@router.callback_query(F.data.startswith("fav_remove:"))
async def remove_fav_cb(callback: CallbackQuery) -> None:
    await callback.answer("Оновлено", show_alert=False)
