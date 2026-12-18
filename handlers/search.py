import asyncio
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from database import Database
from services.parser import LotParserService

router = Router(name="search")

_db = Database("bot_cache.sqlite3")
_parser = LotParserService(db=_db)


def _lot_keyboard(lot: dict[str, Any]) -> InlineKeyboardMarkup:
    lot_num = str(lot.get("lot_number") or "")
    url = str(lot.get("url") or (f"https://www.copart.com/lot/{lot_num}" if lot_num else "https://www.copart.com"))
    rows = [
        [
            InlineKeyboardButton(text="🧮 Розрахувати", callback_data=f"calc_lot:{lot_num}"),
            InlineKeyboardButton(text="Copart ↗", url=url),
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _format_lot_caption(lot: dict[str, Any]) -> str:
    title = lot.get("title") or f"Лот #{lot.get('lot_number', '—')}"
    buy_now = lot.get("buy_now") or 0
    bid = lot.get("bid") or 0
    lines = [f"<b>{title}</b>"]
    if buy_now:
        lines.append(f"💵 Buy Now: <b>{buy_now} $</b>")
    if bid:
        lines.append(f"🔨 Ставка: <b>{bid} $</b>")
    if lot.get("seller"):
        lines.append(f"🏢 Продавець: {lot['seller']}")
    if lot.get("odometer"):
        lines.append(f"🛣 Пробіг: {lot['odometer']}")
    if lot.get("damage"):
        lines.append(f"💥 Пошкодження: {lot['damage']}")
    if lot.get("location"):
        lines.append(f"📍 Майданчик: {lot['location']}")
    if lot.get("lot_number"):
        lines.append(f"🔢 Лот: <code>{lot['lot_number']}</code>")
    if lot.get("vin"):
        lines.append(f"🔑 VIN: <code>{lot['vin']}</code>")
    if lot.get("from_cache"):
        lines.append("⚡ <i>Дані з кешу</i>")
    return "\n".join(lines)


async def send_lot_card(
    message: Message,
    lot: dict[str, Any],
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    caption = _format_lot_caption(lot)
    kb = reply_markup or _lot_keyboard(lot)

    photo_urls = list(lot.get("images") or [])
    if lot.get("image_url") and lot["image_url"] not in photo_urls:
        photo_urls.insert(0, lot["image_url"])

    photo = None
    if photo_urls:
        try:
            photo = await asyncio.wait_for(_parser.fetch_photo_bytes(photo_urls), timeout=7.0)
        except Exception:
            photo = None

    if photo:
        content, ctype = photo
        ext = "png" if "png" in ctype else ("webp" if "webp" in ctype else "jpg")
        file = BufferedInputFile(content, filename=f"lot_{lot.get('lot_number', 'car')}.{ext}")
        try:
            await message.answer_photo(
                photo=file,
                caption=caption,
                parse_mode="HTML",
                reply_markup=kb,
            )
            return
        except Exception:
            pass

    await message.answer(
        caption,
        parse_mode="HTML",
        reply_markup=kb,
        disable_web_page_preview=False,
    )


@router.message(Command("lot"))
async def cmd_lot(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    query = parts[1].strip() if len(parts) > 1 else ""
    lot_id, domain = _parser.extract_lot_number(query)
    if not lot_id:
        await message.answer("Надішліть номер лоту або посилання Copart, наприклад: <code>/lot 80964546</code>", parse_mode="HTML")
        return

    status_msg = await message.answer("🔎 Шукаю лот та фото...")
    try:
        lot = await asyncio.wait_for(_parser.fetch_copart_lot(lot_id, domain=domain), timeout=8.0)
    except Exception:
        lot = None

    try:
        await status_msg.delete()
    except Exception:
        pass

    if not lot:
        fallback_lot = {
            "lot_number": lot_id,
            "title": f"Лот #{lot_id}",
            "url": f"https://www.{domain}/lot/{lot_id}",
        }
        await message.answer(
            f"Аукціон не віддав дані лоту <code>{lot_id}</code> (можливо, лот знято або обмежено IP).\n"
            f"Відкрийте картку напряму за кнопкою нижче.",
            parse_mode="HTML",
            reply_markup=_lot_keyboard(fallback_lot),
        )
        return

    await send_lot_card(message, lot)


@router.callback_query(F.data.startswith("calc_lot:"))
async def cb_calc_lot(callback: CallbackQuery) -> None:
    lot_id = callback.data.split(":", 1)[1].strip()
    cached = await _parser.get_lot_cached(f"copart:copart.com:{lot_id}")
    await callback.answer()
    if callback.message:
        price_ref = (cached or {}).get("buy_now") or (cached or {}).get("bid") or 0
        await callback.message.answer(
            f"Лот <code>{lot_id}</code> — базова сума для розрахунку: <b>{price_ref} $</b>.\n"
            f"Відкрийте калькулятор або передайте ставку менеджеру.",
            parse_mode="HTML",
        )
