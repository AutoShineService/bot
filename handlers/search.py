import asyncio
import json
import re
import sqlite3
from urllib.parse import quote_plus

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, URLInputFile

import services.parser as _parser_mod
from database import _DB_LOCK, _get_conn, get_lot_by_number

router = Router(name="search")

MANAGER_TG = "AutoShine_service"
VIN_RE = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b", re.IGNORECASE)


def _resolve_parser():
    existing = getattr(_parser_mod, "parser", None)
    if existing is not None:
        return existing
    for cls_name in ("AuctionParser", "CopartParser", "Parser"):
        cls = getattr(_parser_mod, cls_name, None)
        if callable(cls):
            return cls()
    return None


parser = _resolve_parser()


def _extract_lot_and_domain(raw: str) -> tuple[str | None, str]:
    if parser is not None and hasattr(parser, "extract_lot_number"):
        lot_id, domain = parser.extract_lot_number(raw)
        return lot_id, domain or "copart.com"
    digits = "".join(ch for ch in raw if ch.isdigit())
    domain = "copart.ca" if "copart.ca" in raw.lower() else "copart.com"
    return (digits if len(digits) >= 5 else None), domain


async def _fetch_lot_fallback(lot_id: str, domain: str) -> dict | None:
    if parser is None:
        return None
    for method_name in ("fetch_copart_lot", "fetch_lot", "get_lot"):
        fn = getattr(parser, method_name, None)
        if callable(fn):
            try:
                res = fn(lot_id, domain=domain) if method_name == "fetch_copart_lot" else fn(lot_id)
                if asyncio.iscoroutine(res):
                    return await asyncio.wait_for(res, timeout=9.0)
                return res
            except TypeError:
                try:
                    res = fn(lot_id)
                    if asyncio.iscoroutine(res):
                        return await asyncio.wait_for(res, timeout=9.0)
                    return res
                except Exception:
                    return None
            except Exception:
                return None
    return None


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


def _parse_usd(value: object) -> int:
    if isinstance(value, (int, float)) and value > 0:
        return int(value)
    if isinstance(value, str):
        digits = "".join(ch for ch in value if ch.isdigit())
        if digits:
            return int(digits)
    return 0


def _estimate_turnkey_usd(lot: dict) -> int | None:
    price = _parse_usd(lot.get("buy_now") or lot.get("bid") or lot.get("current_bid") or lot.get("price"))
    if price <= 0:
        return None
    title = str(lot.get("title") or "").upper()
    engine = str(lot.get("engine") or "").lower()
    is_electric = "електр" in engine or "ev" in engine or "tesla" in title or "id.4" in title or "bolt" in title
    dim_addon = 0
    if any(k in title for k in ("PILOT", "TUNDRA", "F-150", "TAHOE", "GX", "QX80", "SUBURBAN")):
        dim_addon = 350
    elif any(k in title for k in ("RAV4", "CR-V", "RX", "GLC", "GLE", "X5", "X3", "Q5", "HIGHLANDER", "SANTA FE", "TUCSON")):
        dim_addon = 100
    if is_electric:
        return int(price * 1.15 + 1650 + dim_addon)
    return int(price * 1.38 + 2100 + dim_addon)


def _format_lot_caption(lot: dict) -> str:
    lot_no = str(lot.get("lot_number") or "")
    title = str(lot.get("title") or f"Лот {lot_no}")
    auction = str(lot.get("auction") or "Copart США 🇺🇸")
    price = _parse_usd(lot.get("buy_now") or lot.get("bid") or lot.get("current_bid") or lot.get("price"))
    turnkey = lot.get("turnkey_usd") or _estimate_turnkey_usd(lot)

    price_line = f"💵 Поточна ціна на торгах: <b>{price:,} $</b>".replace(",", " ") if price else "💵 Ціна: уточнюється"
    turnkey_line = (
        f"\n🇺🇦 Орієнтовно «під ключ» в Україні: ~<b>{int(turnkey):,} $</b>\n"
        "<i>(включено доставку, розмитнення, брокера та сертифікацію; без вартості ремонту)</i>"
    ).replace(",", " ") if turnkey else ""

    sale_date = lot.get("sale_status") or lot.get("sale_date") or "—"
    odometer = lot.get("odometer") or "—"
    engine = lot.get("engine") or "—"
    drive = lot.get("drive") or ""
    engine_line = f"{engine} · {drive}".strip(" ·")
    damage = lot.get("damage") or "—"
    condition = lot.get("condition") or "✅ Заводиться і їде (Run & Drive)"
    location = lot.get("location") or "—"
    vin = lot.get("vin") or "—"
    bidfax_avg = lot.get("bidfax_avg")
    bidfax_line = f"\n📊 Середня ціна таких авто на торгах (Bidfax): <b>{bidfax_avg}</b>" if bidfax_avg else ""

    lot_line = f" · Лот <code>{lot_no}</code>" if lot_no else ""
    return (
        f"🚗 <b>{title}</b>\n"
        f"🏛 Майданчик: {auction}{lot_line}\n"
        f"{price_line}{turnkey_line}\n\n"
        f"📅 Коли торги: {sale_date}\n"
        f"🛣 Пробіг: {odometer}\n"
        f"⚙️ Двигун та привід: {engine_line}\n"
        f"🔧 Пошкодження: {damage}\n"
        f"🚦 Стан: {condition}\n"
        f"📍 Локація: {location}\n"
        f"🔑 VIN: <code>{vin}</code>"
        f"{bidfax_line}"
    )


def _lot_card_kb(lot: dict) -> InlineKeyboardMarkup:
    lot_no = str(lot.get("lot_number") or "")
    title = str(lot.get("title") or f"Лот {lot_no}")
    auction = str(lot.get("auction") or "Copart США 🇺🇸")
    price = _parse_usd(lot.get("buy_now") or lot.get("bid") or lot.get("current_bid") or lot.get("price"))
    lot_url = str(lot.get("url") or (f"https://www.copart.com/lot/{lot_no}" if lot_no else "https://www.copart.com/ru/"))
    query_for_bidfax = lot_no or title
    bidfax_url = f"https://en.bidfax.info/?search={quote_plus(query_for_bidfax)}"
    lead_text = (
        f"Вітаю! Цікавить лот {lot_no} ({title}, {auction}, ставка {price} USD)."
        if lot_no
        else f"Вітаю! Заявка з бота AutoShineImport: {title} ({auction})"
    )

    fav_data = f"fav:add:{lot_no or quote_plus(title[:32])}"
    calc_data = f"calc:lot:{lot_no or '0'}"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🌐 На аукціоні ↗", url=lot_url),
                InlineKeyboardButton(text="📊 Bidfax (продажі) ↗", url=bidfax_url),
            ],
            [
                InlineKeyboardButton(text="⭐ В обране", callback_data=fav_data),
                InlineKeyboardButton(text="🧮 Розрахунок під ключ", callback_data=calc_data),
            ],
            [
                InlineKeyboardButton(
                    text="✍️ Написати менеджеру ↗",
                    url=f"https://t.me/{MANAGER_TG}?text={quote_plus(lead_text)}",
                )
            ],
        ]
    )


async def send_lot_card(message: Message, lot: dict) -> None:
    caption = _format_lot_caption(lot)[:1024]
    kb = _lot_card_kb(lot)
    photo_url = lot.get("image_url") or lot.get("photo_url")

    if isinstance(photo_url, str) and photo_url.startswith("http"):
        try:
            await message.answer_photo(photo=photo_url, caption=caption, reply_markup=kb)
            return
        except Exception:
            try:
                await message.answer_photo(photo=URLInputFile(photo_url), caption=caption, reply_markup=kb)
                return
            except Exception:
                pass

    await message.answer(caption, reply_markup=kb)


@router.message(Command("lot"))
async def cmd_lot(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Використання: <code>/lot 76659966</code>")
        return
    raw = parts[1].strip()
    lot_id, domain = _extract_lot_and_domain(raw)
    lot_key = lot_id or raw

    lot = await asyncio.to_thread(get_lot_by_number, lot_key)
    if not lot and lot_id:
        lot = await _fetch_lot_fallback(lot_id, domain)

    if not lot:
        lead_text = f"Вітаю! Цікавить лот {lot_key} (Copart)."
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🌐 Copart ↗", url=f"https://www.{domain}/lot/{lot_key}")],
                [InlineKeyboardButton(text="📊 Bidfax ↗", url=f"https://en.bidfax.info/?search={quote_plus(lot_key)}")],
                [InlineKeyboardButton(text="✍️ Написати менеджеру ↗", url=f"https://t.me/{MANAGER_TG}?text={quote_plus(lead_text)}")],
            ]
        )
        await message.answer(f"Лот <code>{lot_key}</code> не знайдено в кеші. Відкрийте за посиланням:", reply_markup=kb)
        return

    await send_lot_card(message, lot)


@router.callback_query(F.data.startswith("calc:lot:"))
async def cb_calc_lot(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.message:
        return
    lot_key = callback.data.split(":", 2)[2]
    lot = await asyncio.to_thread(get_lot_by_number, lot_key) or {"lot_number": lot_key}
    price = _parse_usd(lot.get("buy_now") or lot.get("bid") or lot.get("current_bid") or lot.get("price"))
    turnkey = _estimate_turnkey_usd(lot)

    if not price or not turnkey:
        await callback.message.answer(
            f"Для розрахунку лоту <code>{lot_key}</code> уточніть ставку в менеджера або на <code>mad-dev.pp.ua/calculator</code>."
        )
        return

    await callback.message.answer(
        f"🧮 <b>Розрахунок по лоту {lot_key}</b>\n"
        f"• Ставка / Buy Now: <b>{price:,} $</b>\n"
        f"• Орієнтовно «під ключ» (доставка, збори, мито, брокер, сертифікація): ~<b>{turnkey:,} $</b>\n"
        f"<i>Без урахування ремонту. Тарифи — за mad-dev.pp.ua/calculator.</i>".replace(",", " ")
    )


@router.callback_query(F.data.startswith("fav:add:"))
async def cb_fav_add(callback: CallbackQuery) -> None:
    user = callback.from_user
    if not user:
        await callback.answer()
        return
    lot_key = callback.data.split(":", 2)[2]
    lot = await asyncio.to_thread(get_lot_by_number, lot_key) or {"lot_number": lot_key, "title": f"Лот {lot_key}"}
    title = str(lot.get("title") or f"Лот {lot_key}")
    await asyncio.to_thread(_save_favorite_sync, user.id, lot_key, title, lot)
    await callback.answer("Додано в обране ⭐", show_alert=False)


@router.message(F.text.regexp(VIN_RE))
async def msg_vin_lookup(message: Message) -> None:
    match = VIN_RE.search(message.text or "")
    if not match:
        return
    vin = match.group(0).upper()
    lead_text = f"Вітаю! Заявка з бота AutoShineImport: перевірка VIN {vin}"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Історія на Bidfax ↗", url=f"https://en.bidfax.info/?search={vin}")],
            [InlineKeyboardButton(text="✍️ Написати менеджеру ↗", url=f"https://t.me/{MANAGER_TG}?text={quote_plus(lead_text)}")],
        ]
    )
    await message.answer(f"🔑 VIN <code>{vin}</code>:", reply_markup=kb)
