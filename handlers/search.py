import asyncio
import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, InputMediaPhoto, Message

from database import (
    get_lot_by_number,
    is_favorite,
    remove_favorite_by_lot,
    save_favorite,
    set_lot_cache_sync,
)
from keyboards import lead_manager_kb, lot_card_kb, lot_not_found_kb, vin_kb
from services.calculator import calculate_for_lot, estimate_turnkey_usd
from services.parser import VIN_RE, parser
from texts import format_calc_breakdown, format_lot_card

router = Router(name="search")
logger = logging.getLogger(__name__)


# ------------------------------------------------------------ відправка картки з фото

async def _try_send_photo(message: Message, photo, caption: str, kb) -> bool:
    try:
        if len(caption) <= 1024:
            await message.answer_photo(photo=photo, caption=caption, reply_markup=kb)
        else:
            await message.answer_photo(photo=photo)
            await message.answer(caption, reply_markup=kb)
        return True
    except Exception as exc:  # Telegram не зміг завантажити фото — пробуємо інший спосіб
        logger.info("Не вдалося надіслати фото: %s", exc)
        return False


async def _try_send_album(message: Message, photos: list, caption: str, kb) -> bool:
    if len(photos) < 2:
        return False
    try:
        media = [
            InputMediaPhoto(
                media=photo,
                caption=caption if idx == 0 and len(caption) <= 1024 else None,
            )
            for idx, photo in enumerate(photos[:4])
        ]
        await message.answer_media_group(media=media)
        if len(caption) > 1024:
            await message.answer(caption, reply_markup=kb)
        else:
            await message.answer("Дії по лоту:", reply_markup=kb)
        return True
    except Exception as exc:
        logger.info("Не вдалося надіслати альбом фото: %s", exc)
        return False


async def send_lot_card(message: Message, lot: dict, user_id: int | None = None, *, album: bool = False) -> None:
    """Фото зверху (або альбом 3–4 фото для підбору), під ним повна інформація та кнопки."""
    lot_no = str(lot.get("lot_number") or "")
    saved = False
    if user_id and lot_no:
        try:
            saved = await asyncio.to_thread(is_favorite, user_id, lot_no)
        except Exception:
            logger.exception("is_favorite failed")

    caption = format_lot_card(lot, estimate_turnkey_usd(lot))
    kb = lot_card_kb(lot, saved=saved)

    urls = [u for u in [lot.get("image_url"), *(lot.get("images") or [])] if isinstance(u, str) and u.startswith("http")]
    urls = list(dict.fromkeys(urls))[:4]

    if urls:
        if album and len(urls) >= 3:
            if await _try_send_album(message, urls, caption, kb):
                return
            downloaded_list = await parser.fetch_photos_bytes(urls, limit=4)
            if len(downloaded_list) >= 3:
                files = [
                    BufferedInputFile(data, filename=f"lot_{i}.{'png' if 'png' in ctype else 'jpg'}")
                    for i, (data, ctype) in enumerate(downloaded_list)
                ]
                if await _try_send_album(message, files, caption, kb):
                    return

        if await _try_send_photo(message, urls[0], caption, kb):
            return
        downloaded = await parser.fetch_photo_bytes(urls)
        if downloaded:
            data, ctype = downloaded
            ext = "png" if "png" in ctype else "jpg"
            if await _try_send_photo(message, BufferedInputFile(data, filename=f"lot.{ext}"), caption, kb):
                return

    await message.answer(caption, reply_markup=kb)


# ------------------------------------------------------------ пошук лоту / VIN

async def resolve_lot(raw: str) -> tuple[dict | None, str, str]:
    """Повертає (лот, номер лоту, домен). Спершу кеш, потім живий запит."""
    lot_id, domain = parser.extract_lot_number(raw)
    if not lot_id:
        return None, "", domain
    lot = await asyncio.to_thread(get_lot_by_number, lot_id)
    if not lot:
        lot = await parser.fetch_copart_lot(lot_id, domain)
    return lot, lot_id, domain


async def _safe_delete(message: Message | None) -> None:
    if not message:
        return
    try:
        await message.delete()
    except Exception:
        pass


async def lookup_lot(message: Message, raw: str, user_id: int | None) -> None:
    wait = await message.answer("🔎 Завантажую авто...")
    lot, lot_id, domain = await resolve_lot(raw)
    if lot:
        lot = await parser.enrich_lot(lot)
        await asyncio.to_thread(set_lot_cache_sync, str(lot.get("lot_number") or lot_id), lot)
    await _safe_delete(wait)

    if not lot:
        await message.answer(
            f"Не вдалося автоматично завантажити лот <code>{lot_id}</code>. Відкрийте його за посиланнями нижче:",
            reply_markup=lot_not_found_kb(lot_id, domain),
        )
        return
    await send_lot_card(message, lot, user_id)


async def lookup_vin(message: Message, vin: str, user_id: int | None) -> None:
    wait = await message.answer("🔎 Шукаю авто за VIN...")
    found: dict | None = None
    try:
        results = await asyncio.gather(
            parser.search_copart("copart_us", vin, size=5),
            parser.search_copart("copart_ca", vin, size=5),
            return_exceptions=True,
        )
        for res in results:
            if isinstance(res, list):
                for lot in res:
                    if not lot.get("vin") or lot["vin"].upper() == vin.upper():
                        found = lot
                        break
            if found:
                break
    except Exception:
        logger.exception("VIN lookup failed")

    if found:
        found = await parser.enrich_lot(found)
        await asyncio.to_thread(set_lot_cache_sync, str(found["lot_number"]), found)
        await _safe_delete(wait)
        await send_lot_card(message, found, user_id)
        return

    photo = ""
    try:
        photo = await parser.fetch_bidfax_photo(vin)
    except Exception:
        logger.debug("bidfax photo failed", exc_info=True)
    await _safe_delete(wait)

    caption = (
        f"🔑 <b>VIN:</b> <code>{vin}</code>\n"
        "Активного лоту за цим VIN не знайдено — історію продажів дивіться на Bidfax."
    )
    if photo and await _try_send_photo(message, photo, caption, vin_kb(vin)):
        return
    await message.answer(caption, reply_markup=vin_kb(vin))


async def send_calc_breakdown(message: Message, lot: dict) -> None:
    calc = calculate_for_lot(lot)
    if not calc:
        await message.answer(
            "Для цього лоту ще немає ставки, тому точно порахувати не вийде. "
            "Менеджер підкаже орієнтир під ваш бюджет.",
            reply_markup=lead_manager_kb(f"Вітаю! Потрібен розрахунок по лоту {lot.get('lot_number')}."),
        )
        return
    title = str(lot.get("title") or f"Лот {lot.get('lot_number')}")
    await message.answer(
        format_calc_breakdown(title, calc),
        reply_markup=lead_manager_kb(f"Вітаю! Цікавить розрахунок по лоту {lot.get('lot_number')} ({title})."),
    )


# ------------------------------------------------------------ обробники

@router.message(Command("lot"))
async def cmd_lot(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Використання: <code>/lot 76659966</code>")
        return
    raw = parts[1].strip()
    lot_id, _ = parser.extract_lot_number(raw)
    if not lot_id:
        await message.answer("Не бачу номера лоту. Надішліть 6–10 цифр або посилання Copart.")
        return
    await lookup_lot(message, raw, message.from_user.id if message.from_user else None)


@router.callback_query(F.data.startswith("calc:lot:"))
async def cb_calc_lot(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.message:
        return
    lot_key = (callback.data or "").split(":", 2)[2]
    lot = await asyncio.to_thread(get_lot_by_number, lot_key)
    if not lot:
        lot, _, _ = await resolve_lot(lot_key)
    if not lot:
        await callback.message.answer(
            "Не вдалося отримати дані лоту для розрахунку. Менеджер порахує вручну.",
            reply_markup=lead_manager_kb(f"Вітаю! Потрібен розрахунок по лоту {lot_key}."),
        )
        return
    await send_calc_breakdown(callback.message, lot)


@router.callback_query(F.data.startswith("fav:add:"))
async def cb_fav_add(callback: CallbackQuery) -> None:
    user = callback.from_user
    if not user:
        await callback.answer()
        return
    lot_key = (callback.data or "").split(":", 2)[2]
    lot = await asyncio.to_thread(get_lot_by_number, lot_key) or {"lot_number": lot_key, "title": f"Лот {lot_key}"}
    title = str(lot.get("title") or f"Лот {lot_key}")
    await asyncio.to_thread(save_favorite, user.id, lot_key, title, lot)
    await callback.answer("Додано в обране ⭐")
    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=lot_card_kb(lot, saved=True))
        except Exception:
            pass


@router.callback_query(F.data.startswith("fav:rm:"))
async def cb_fav_remove(callback: CallbackQuery) -> None:
    user = callback.from_user
    if not user:
        await callback.answer()
        return
    lot_key = (callback.data or "").split(":", 2)[2]
    await asyncio.to_thread(remove_favorite_by_lot, user.id, lot_key)
    await callback.answer("Прибрано з обраного")
    lot = await asyncio.to_thread(get_lot_by_number, lot_key) or {"lot_number": lot_key}
    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=lot_card_kb(lot, saved=False))
        except Exception:
            pass


def _looks_like_vin(text: str) -> bool:
    return not text.startswith("/") and bool(VIN_RE.search(text))


@router.message(F.text.func(_looks_like_vin))
async def msg_vin_lookup(message: Message) -> None:
    vin = parser.extract_vin(message.text or "")
    if vin:
        await lookup_vin(message, vin, message.from_user.id if message.from_user else None)
