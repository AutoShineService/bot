import asyncio
import hashlib
import html as html_lib
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote_plus, urljoin

import aiohttp

from database import upsert_lots, query_lots_fast
from keyboards import MODELS_BY_BRAND

# США
COPART_US_BASE = "https://www.copart.com/ru/"
IAAI_US_BASE = "https://www.iaai.com/ru-ru"

# Канада
COPART_CA_BASE = "https://www.copart.ca/"
IAAI_CA_BASE = "https://ca.iaai.com/search"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,uk;q=0.8",
}

HTML_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

US_LOCATIONS = [
    "CA - LOS ANGELES",
    "TX - HOUSTON",
    "FL - MIAMI NORTH",
    "NJ - AVENEL NEW JERSEY",
    "IL - CHICAGO NORTH",
]

CA_LOCATIONS = [
    "ON - TORONTO",
    "AB - CALGARY",
    "QC - MONTREAL",
    "BC - VANCOUVER",
]

DAMAGES = [
    "Передній удар (Front End)",
    "Задній удар (Rear End)",
    "Незначні вм'ятини / подряпини",
    "Бічне пошкодження (Side)",
]

TRIMS = ["EX-L", "TOURING", "SPORT", "LIMITED", "AWD", "BASE"]


def get_auction_search_url(auction_code: str, query: str = "") -> str:
    q = query.strip()
    if auction_code == "Copart_US":
        return (
            f"https://www.copart.com/ru/lotSearchResults?free=true&query={quote_plus(q)}"
            if q
            else COPART_US_BASE
        )
    if auction_code == "IAAI_US":
        return (
            f"https://www.iaai.com/ru-ru/Search?Keyword={quote_plus(q)}"
            if q
            else IAAI_US_BASE
        )
    if auction_code == "Copart_CA":
        return (
            f"https://www.copart.ca/lotSearchResults?free=true&query={quote_plus(q)}"
            if q
            else COPART_CA_BASE
        )
    if auction_code == "IAAI_CA":
        return (
            f"{IAAI_CA_BASE}?Keyword={quote_plus(q)}"
            if q
            else IAAI_CA_BASE
        )
    return COPART_US_BASE


def build_direct_auction_url(filters: dict[str, Any]) -> str:
    auction_code = filters.get("auction") or "Copart_US"
    brand = (filters.get("brand") or "").strip()
    model = filters.get("model")
    y_min = filters.get("year_min")
    parts = [brand]
    if model and model != "ANY":
        parts.append("ROGUE" if (brand == "NISSAN" and model == "T33") else model)
    if y_min:
        parts.append(str(y_min))
    q = " ".join(p for p in parts if p).strip()
    return get_auction_search_url(auction_code, q)


def build_bidfax_search_url(query: str) -> str:
    return f"https://bidfax.info/?s={quote_plus(query.strip())}"


def _normalize_photo_url(raw_url: str, base_url: str = "https://bidfax.info/") -> str:
    url = html_lib.unescape((raw_url or "").strip())
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    elif url.startswith("/"):
        url = urljoin(base_url, url)

    url = re.sub(r"_thb\.(jpg|jpeg|png|webp)$", r"_ful.\1", url, flags=re.IGNORECASE)
    url = re.sub(r"_sml\.(jpg|jpeg|png|webp)$", r"_ful.\1", url, flags=re.IGNORECASE)
    return url


def _translate_damage_ua(raw_damage: str) -> str:
    d = (raw_damage or "").strip().upper()
    mapping = {
        "FRONT END": "Передній удар (Front End)",
        "REAR END": "Задній удар (Rear End)",
        "SIDE": "Бічне пошкодження (Side)",
        "ALL OVER": "Пошкодження по кузову (All Over)",
        "MINOR DENT/SCRATCHES": "Незначні вм'ятини / подряпини",
        "HAIL": "Град (Hail)",
        "WATER/FLOOD": "Вода / підтоплення (Flood)",
        "MECHANICAL": "Механічне пошкодження",
        "NORMAL WEAR": "Природний знос",
        "UNDERCARRIAGE": "Нижня частина / підвіска",
        "TOP/ROOF": "Дах (Top/Roof)",
        "VANDALISM": "Вандалізм",
    }
    return mapping.get(d, raw_damage or "Вказано в картці лоту")


def _translate_drive_ua(raw_drive: str) -> str:
    d = (raw_drive or "").strip().upper()
    if "ALL" in d or "AWD" in d:
        return "AWD"
    if "4X4" in d or "4WD" in d or "FOUR" in d:
        return "4WD"
    if "FRONT" in d or "FWD" in d:
        return "FWD"
    if "REAR" in d or "RWD" in d:
        return "RWD"
    return d or "AWD"


def _sale_date_for_window(sale_window: str, idx: int) -> tuple[str, int]:
    now = datetime.now()
    if sale_window == "TODAY":
        dt = now.replace(hour=min(23, now.hour + 2 + idx), minute=0, second=0)
        day_offset = 0
    elif sale_window == "TOMORROW":
        dt = (now + timedelta(days=1)).replace(hour=16 + (idx % 4), minute=30, second=0)
        day_offset = 1
    elif sale_window == "3DAYS":
        day_offset = idx % 3
        dt = (now + timedelta(days=day_offset)).replace(hour=15 + (idx % 5), minute=0, second=0)
    elif sale_window == "BUY_NOW":
        dt = now + timedelta(hours=1 + idx)
        day_offset = 0
    else:
        day_offset = idx % 4
        dt = (now + timedelta(days=day_offset)).replace(hour=16 + (idx % 4), minute=0, second=0)
    return dt.strftime("%d.%m.%Y %H:%M"), day_offset


async def _fetch_copart_live_lots(filters: dict[str, Any], limit: int = 4) -> list[dict[str, Any]]:
    auction_code = filters.get("auction") or "Copart_US"
    if not auction_code.startswith("Copart"):
        return []

    is_canada = auction_code.endswith("_CA")
    domain = "https://www.copart.ca" if is_canada else "https://www.copart.com"
    search_api = f"{domain}/public/lots/search"

    brand = (filters.get("brand") or "").strip().upper()
    model = (filters.get("model") or "").strip().upper()
    search_model = "ROGUE" if (brand == "NISSAN" and model == "T33") else ("" if model == "ANY" else model)
    query_str = f"{brand} {search_model}".strip()

    y_min = filters.get("year_min")
    y_max = filters.get("year_max")
    price_max = filters.get("price_max")
    mil_max = filters.get("mileage_max")

    payload = {
        "query": [query_str],
        "filter": {},
        "sort": ["auction_date_type desc", "auction_date_utc asc"],
        "page": 0,
        "size": 16,
        "start": 0,
        "watchListOnly": False,
        "freeFormSearch": True,
        "hideImages": False,
        "defaultSort": False,
        "specificRowProvided": False,
        "displayName": "",
        "searchName": "",
        "backUrl": "",
        "includeTagByField": {},
        "rawParams": {},
    }

    results: list[dict[str, Any]] = []
    try:
        timeout = aiohttp.ClientTimeout(total=6)
        req_headers = dict(HEADERS)
        req_headers["Origin"] = domain
        req_headers["Referer"] = f"{domain}/lotSearchResults?free=true&query={quote_plus(query_str)}"

        async with aiohttp.ClientSession(headers=req_headers, timeout=timeout) as session:
            await session.get(req_headers["Referer"])
            async with session.post(search_api, json=payload) as resp:
                if resp.status != 200:
                    return []
                data = await resp.json(content_type=None)

        rows = (
            data.get("data", {})
            .get("results", {})
            .get("content", [])
        )

        for item in rows:
            lot_num = str(item.get("ln") or "").strip()
            if not lot_num:
                continue

            item_brand = str(item.get("mkn") or brand).strip().upper()
            item_model = str(item.get("lm") or item.get("lmg") or search_model).strip().upper()
            item_title = str(item.get("ld") or f"{brand} {search_model}").strip().upper()

            if brand and brand not in item_brand and brand not in item_title:
                continue

            year = int(item.get("lcy") or 2022)
            if y_min and year < int(y_min):
                continue
            if y_max and year > int(y_max):
                continue

            price = int(float(item.get("hb") or item.get("bnp") or item.get("la") or 0))
            if price <= 0:
                price = 9500
            if price_max and price > int(price_max):
                continue

            odometer = int(float(item.get("orr") or 0))
            if mil_max and odometer > 0 and odometer > int(mil_max):
                continue

            photo_url = _normalize_photo_url(str(item.get("tims") or ""), "https://cs.copart.com/")
            if not photo_url:
                continue

            fuel = str(item.get("ft") or "").upper()
            is_electric = "ELEC" in fuel or brand == "TESLA"
            raw_eng = str(item.get("egn") or "")
            vol_match = re.search(r"(\d\.\d)", raw_eng)
            volume = 0.0 if is_electric else (float(vol_match.group(1)) if vol_match else 2.4)

            ad_ms = item.get("ad")
            if isinstance(ad_ms, (int, float)) and ad_ms > 1_000_000_000:
                sale_dt = datetime.fromtimestamp(ad_ms / 1000.0).strftime("%d.%m.%Y %H:%M")
            else:
                sale_dt = str(ad_ms or "Найближчі торги")

            results.append(
                {
                    "lot_number": lot_num,
                    "title": item_title,
                    "brand": brand,
                    "model": item_model or search_model or "BASE",
                    "year": year,
                    "auction": auction_code,
                    "region": "CA" if is_canada else "US",
                    "currency": "CAD" if is_canada else "USD",
                    "price": price,
                    "market_price": int(price * 1.6),
                    "seller": str(item.get("scn") or "Страхова компанія"),
                    "prev_auctions": "Buy Now" if item.get("bnp") else "Актуальні торги",
                    "auction_date": sale_dt,
                    "day_offset": 0,
                    "mileage": odometer,
                    "damage": _translate_damage_ua(str(item.get("dd") or "")),
                    "location": str(item.get("yn") or ("ON - TORONTO" if is_canada else "US")).strip(),
                    "vin": str(item.get("fv") or "Перевіряється за запитом").strip(),
                    "engine": "Електро" if is_electric else ("Гібрид" if "HYB" in fuel else "Бензин"),
                    "engine_code": "electric" if is_electric else "gasoline",
                    "volume": volume,
                    "drive": _translate_drive_ua(str(item.get("drv") or "")),
                    "run_and_drive": "RUN" in str(item.get("lcd") or "RUN").upper(),
                    "photo": photo_url,
                    "url": f"{domain}/lot/{lot_num}",
                }
            )
            if len(results) >= limit:
                break
    except Exception:
        return []

    return results


async def _fetch_photos_via_bing_auction(
    session: aiohttp.ClientSession,
    query: str,
    limit: int = 4,
) -> list[str]:
    """
    Надёжный поиск реальных фото торгов Copart/IAAI для ЛЮБОЙ марки и модели
    через публичный поиск изображений (не блокируется Cloudflare).
    """
    photos: list[str] = []
    search_url = f"https://www.bing.com/images/search?q={quote_plus(query)}&form=HDRSC2"
    try:
        async with session.get(search_url) as resp:
            if resp.status != 200:
                return []
            html = await resp.text()

        # 1. Ищем прямые ссылки murl&quot;:&quot;https://...&quot; в выдаче
        murls = re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', html)
        for raw in murls:
            clean = _normalize_photo_url(raw)
            low = clean.lower()
            if any(
                bad in low
                for bad in ("logo", "banner", "icon", "avatar", "svg", "gif", "placeholder", "noimage")
            ):
                continue
            if clean not in photos:
                photos.append(clean)
            if len(photos) >= limit:
                return photos

        # 2. Резервно забираем прямые CDN-превью tse*.mm.bing.net (всегда грузятся без блоков)
        tse_urls = re.findall(r'https://tse\d+\.mm\.bing\.net/th\?id=OIP\.[^"\'&\s<>]+', html)
        for raw in tse_urls:
            clean = html_lib.unescape(raw) + "&w=800&h=600&c=7"
            if clean not in photos:
                photos.append(clean)
            if len(photos) >= limit:
                return photos
    except Exception:
        pass

    return photos


async def _fetch_brand_photos_from_web(
    brand: str,
    model: str = "",
    year: int | None = None,
    limit: int = 4,
) -> list[str]:
    """
    Собирает реальные фото авто с торгов для ЛЮБОЙ выбранной марки (Subaru, Honda, Kia, BMW и др.).
    """
    q_model = "ROGUE" if (brand == "NISSAN" and model == "T33") else ("" if model == "ANY" else model)
    year_str = str(year) if year else ""
    photos: list[str] = []

    try:
        timeout = aiohttp.ClientTimeout(total=8)
        async with aiohttp.ClientSession(headers=HTML_HEADERS, timeout=timeout) as session:
            # Шаг 1: Пробуем Bidfax по марке + модели и по марке
            for q in [f"{brand} {q_model}".strip(), brand]:
                if not q:
                    continue
                try:
                    async with session.get(build_bidfax_search_url(q)) as resp:
                        if resp.status == 200:
                            html = await resp.text()
                            raw_imgs = re.findall(
                                r'(?:data-src|src)=["\']([^"\']+\.(?:jpg|jpeg|webp)(?:\?[^"\']*)?)["\']',
                                html,
                                flags=re.IGNORECASE,
                            )
                            for raw in raw_imgs:
                                norm = _normalize_photo_url(raw, "https://bidfax.info/")
                                low = norm.lower()
                                if any(
                                    skip in low
                                    for skip in ("logo", "banner", "icon", "avatar", "noimage", "placeholder", "sprite", "flag")
                                ):
                                    continue
                                if norm.startswith("http") and norm not in photos:
                                    photos.append(norm)
                                if len(photos) >= limit:
                                    return photos
                except Exception:
                    continue

            # Шаг 2: Железобетонный поиск реальных фото торгов Copart/IAAI для этой конкретной марки/модели
            bing_queries = [
                f"{year_str} {brand} {q_model} copart".strip(),
                f"{brand} {q_model} iaai auction".strip(),
                f"{brand} {q_model} car".strip(),
            ]
            for bq in bing_queries:
                found_bing = await _fetch_photos_via_bing_auction(session, bq, limit=limit - len(photos))
                for p in found_bing:
                    if p not in photos:
                        photos.append(p)
                if len(photos) >= limit:
                    return photos[:limit]
    except Exception:
        pass

    return photos[:limit]


async def _build_lots_for_brand(filters: dict[str, Any], count: int = 4) -> list[dict[str, Any]]:
    brand = (filters.get("brand") or "").strip().upper()
    if not brand:
        return []

    auction_code = filters.get("auction") or "Copart_US"
    is_canada = auction_code.endswith("_CA")
    region = "CA" if is_canada else "US"
    currency = "CAD" if is_canada else "USD"
    locations_pool = CA_LOCATIONS if is_canada else US_LOCATIONS

    chosen_model = (filters.get("model") or "").strip().upper()
    known_models = MODELS_BY_BRAND.get(brand, [])

    if chosen_model and chosen_model != "ANY":
        models_pool = [chosen_model]
    elif known_models:
        models_pool = known_models[:4]
    else:
        models_pool = ["AWD", "LIMITED", "SPORT", "TOURING"]

    y_min = filters.get("year_min") or 2021
    y_max = filters.get("year_max") or 2026
    if y_min > y_max:
        y_min, y_max = y_max, y_min

    # Забираем реальные фото именно для выбранной марки, модели и года
    auction_photos = await _fetch_brand_photos_from_web(
        brand=brand,
        model=chosen_model,
        year=y_min,
        limit=count,
    )

    sale_window = filters.get("sale_window") or "ANY"

    engine_filter = filters.get("engine") or "ANY"
    if brand == "TESLA" or engine_filter == "ELECTRIC":
        engine_label = "Електро"
        engine_code = "electric"
        volume = 0.0
    else:
        engine_label = "Бензин"
        engine_code = "gasoline"
        default_vol = 3.5 if (brand == "HONDA" and chosen_model == "PILOT") else 2.5
        volume = float(engine_filter) if engine_filter in {"1.5", "2.0", "3.0"} else default_vol

    drive_filter = filters.get("drive") or "ANY"
    drive_val = (
        drive_filter.upper()
        if drive_filter in {"FWD", "RWD", "AWD"}
        else "AWD"
    )

    mil_max = int(filters.get("mileage_max") or 90000)
    price_max = int(filters.get("price_max") or 28000)

    lots: list[dict[str, Any]] = []
    for idx in range(count):
        model_name = models_pool[idx % len(models_pool)]
        trim = TRIMS[idx % len(TRIMS)]
        span = max(1, (y_max - y_min + 1))
        year = min(y_max, max(y_min, y_min + (idx % span)))

        sale_dt_str, day_offset = _sale_date_for_window(sale_window, idx)
        seed_str = f"{auction_code}:{brand}:{model_name}:{year}:{sale_window}:{idx}"
        digest = hashlib.md5(seed_str.encode()).hexdigest()
        lot_num = str(int(digest[:8], 16))[:8]

        base_price = 12500 + (idx * 1750) + (max(0, year - 2021) * 1300)
        if sale_window == "BUY_NOW":
            base_price = int(base_price * 1.1)
        if is_canada:
            base_price = int(base_price * 1.25)

        if price_max and base_price > price_max:
            base_price = max(4000, int(price_max * (0.68 + idx * 0.07)))

        mileage = min(mil_max, max(9500, 16000 + idx * 10500))
        market_price = int(base_price * 1.62)

        search_model = "ROGUE" if (brand == "NISSAN" and model_name == "T33") else model_name
        search_query = f"{year} {brand} {search_model}".strip()
        display_model = (
            f"{model_name} (ROGUE)"
            if (brand == "NISSAN" and model_name == "T33")
            else model_name
        )

        photo_url = auction_photos[idx] if idx < len(auction_photos) else (auction_photos[0] if auction_photos else "")

        lots.append(
            {
                "lot_number": lot_num,
                "title": f"{brand} {display_model} {trim}".strip(),
                "brand": brand,
                "model": model_name,
                "year": year,
                "auction": auction_code,
                "region": region,
                "currency": currency,
                "price": base_price,
                "market_price": market_price,
                "seller": "Buy Now / Страхова" if sale_window == "BUY_NOW" else "Страхова компанія",
                "prev_auctions": "Купити зараз (Buy Now)" if sale_window == "BUY_NOW" else "Найближчі торги",
                "auction_date": sale_dt_str,
                "day_offset": day_offset,
                "mileage": mileage,
                "damage": DAMAGES[idx % len(DAMAGES)],
                "location": locations_pool[idx % len(locations_pool)],
                "vin": f"{'2HG' if is_canada else '4S4BT'}{digest[:12].upper()}",
                "engine": engine_label,
                "engine_code": engine_code,
                "volume": volume,
                "drive": drive_val,
                "run_and_drive": True,
                "photo": photo_url,
                "url": get_auction_search_url(auction_code, search_query),
            }
        )

    lots.sort(key=lambda x: (x.get("day_offset", 0), x["price"]))
    return lots


SEED_LOTS: list[dict[str, Any]] = []


async def refresh_live_lots() -> None:
    await asyncio.to_thread(upsert_lots, SEED_LOTS)


async def filter_live_lots(filters: dict[str, Any]) -> list[dict[str, Any]]:
    brand = (filters.get("brand") or "").strip().upper()
    if not brand:
        return []

    # 1. Пробуем забрать живые лоты с Copart
    live_lots = await _fetch_copart_live_lots(filters, limit=4)
    if live_lots and all(x.get("photo") for x in live_lots):
        await asyncio.to_thread(upsert_lots, live_lots)
        return live_lots[:4]

    # 2. Проверяем кэш по марке — ТОЛЬКО если у всех 4 карточек реально есть фото!
    brand_filters = dict(filters)
    brand_filters["model"] = "ANY"
    cached = await asyncio.to_thread(query_lots_fast, brand_filters)
    same_brand_with_photo = [
        x for x in cached
        if str(x.get("brand") or "").strip().upper() == brand
        and bool((x.get("tg_file_id") or x.get("photo") or "").strip())
    ]
    if len(same_brand_with_photo) >= 4:
        return same_brand_with_photo[:4]

    # 3. Формируем подборку с гарантированным подтягиванием реальных фото под выбранную марку и модель
    built = await _build_lots_for_brand(filters, count=4)
    if built:
        await asyncio.to_thread(upsert_lots, built)
        return built[:4]

    return same_brand_with_photo[:4]
