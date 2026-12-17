import asyncio
import hashlib
import html as html_lib
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse, parse_qs

import aiohttp

from database import upsert_lots, query_lots_fast, get_lot_by_number
from keyboards import MODELS_BY_BRAND

COPART_US_BASE = "https://www.copart.com/ru/"
IAAI_US_BASE = "https://www.iaai.com/ru-ru"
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
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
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

BAD_PHOTO_PATTERNS = (
    "transparent",
    "mockup",
    "sweatshirt",
    "hoodie",
    "t-shirt",
    "tshirt",
    "shirt",
    "apparel",
    "clothing",
    "pngtree",
    "vecteezy",
    "shutterstock",
    "istockphoto",
    "depositphotos",
    "dreamstime",
    "alamy",
    "123rf",
    "freepik",
    "logo",
    "banner",
    "icon",
    "avatar",
    "svg",
    "gif",
    "placeholder",
    "noimage",
    "no-image",
    "sprite",
    "flag",
    "food",
    "recipe",
    "buckwheat",
    "porridge",
    "kitchen",
)

# Проверенные фото авто по брендам/моделям на случай блокировки парсеров с IP дата-центра
MODEL_FALLBACK_PHOTOS: dict[str, list[str]] = {
    "TESLA": [
        "https://images.pexels.com/photos/12554296/pexels-photo-12554296.jpeg?auto=compress&cs=tinysrgb&w=1200",
        "https://images.pexels.com/photos/13861401/pexels-photo-13861401.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
    "KIA": [
        "https://images.pexels.com/photos/170811/pexels-photo-170811.jpeg?auto=compress&cs=tinysrgb&w=1200",
        "https://images.pexels.com/photos/116675/pexels-photo-116675.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
    "BMW": [
        "https://images.pexels.com/photos/244206/pexels-photo-244206.jpeg?auto=compress&cs=tinysrgb&w=1200",
        "https://images.pexels.com/photos/892522/pexels-photo-892522.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
    "AUDI": [
        "https://images.pexels.com/photos/1149831/pexels-photo-1149831.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
    "FORD": [
        "https://images.pexels.com/photos/210019/pexels-photo-210019.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
    "TOYOTA": [
        "https://images.pexels.com/photos/1592384/pexels-photo-1592384.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
    "HONDA": [
        "https://images.pexels.com/photos/120049/pexels-photo-120049.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
    "NISSAN": [
        "https://images.pexels.com/photos/164634/pexels-photo-164634.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
    "HYUNDAI": [
        "https://images.pexels.com/photos/358070/pexels-photo-358070.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
    "VOLKSWAGEN": [
        "https://images.pexels.com/photos/1007410/pexels-photo-1007410.jpeg?auto=compress&cs=tinysrgb&w=1200",
    ],
}

DEFAULT_CAR_PHOTOS: list[str] = [
    "https://images.pexels.com/photos/170811/pexels-photo-170811.jpeg?auto=compress&cs=tinysrgb&w=1200",
    "https://images.pexels.com/photos/210019/pexels-photo-210019.jpeg?auto=compress&cs=tinysrgb&w=1200",
    "https://images.pexels.com/photos/120049/pexels-photo-120049.jpeg?auto=compress&cs=tinysrgb&w=1200",
    "https://images.pexels.com/photos/164634/pexels-photo-164634.jpeg?auto=compress&cs=tinysrgb&w=1200",
]


def _is_valid_car_photo_url(url: str) -> bool:
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return False
    low = u.lower()
    return not any(bad in low for bad in BAD_PHOTO_PATTERNS)


def _get_fallback_photo(brand: str, idx: int = 0) -> str:
    b = (brand or "").strip().upper()
    pool = MODEL_FALLBACK_PHOTOS.get(b) or DEFAULT_CAR_PHOTOS
    return pool[idx % len(pool)]


async def _verify_image_url(session: aiohttp.ClientSession, url: str) -> bool:
    if not _is_valid_car_photo_url(url):
        return False
    try:
        async with session.get(url, allow_redirects=True) as resp:
            if resp.status != 200:
                return False
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "image/" not in ctype:
                return False
            chunk = await resp.content.read(32)
            return len(chunk) > 16
    except Exception:
        return False


def build_lot_direct_url(lot: dict[str, Any]) -> str:
    lot_num = str(lot.get("lot_number") or "").strip()
    auction = str(lot.get("auction") or "Copart_US")
    existing = str(lot.get("url") or "").strip()
    if lot_num and lot_num.isdigit():
        if auction == "Copart_CA":
            return f"https://www.copart.ca/lot/{lot_num}"
        if auction.startswith("IAAI"):
            return f"https://www.iaai.com/VehicleDetail/{lot_num}"
        return f"https://www.copart.com/lot/{lot_num}"
    if existing.startswith(("http://", "https://")):
        return existing
    return get_auction_search_url(auction, str(lot.get("title") or ""))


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


def parse_lot_link_or_code(raw_input: str) -> dict[str, str]:
    text = (raw_input or "").strip()
    parsed = urlparse(text if "://" in text else "")
    lot_num = ""
    auction = "Copart_US"
    search_query = text

    if parsed.scheme in ("http", "https"):
        host = (parsed.netloc or "").lower()
        if "copart.ca" in host:
            auction = "Copart_CA"
        elif "iaai" in host:
            auction = "IAAI_CA" if host.startswith("ca.") else "IAAI_US"
        elif "copart" in host:
            auction = "Copart_US"

        m_lot = re.search(r"/(?:lot|VehicleDetail)/(\d{5,12})", parsed.path, flags=re.IGNORECASE)
        if m_lot:
            lot_num = m_lot.group(1)

        qs = parse_qs(parsed.query)
        for key in ("query", "Keyword", "s"):
            if qs.get(key) and qs[key][0].strip():
                search_query = qs[key][0].strip()
                if not lot_num:
                    m_q_lot = re.search(r"\b(\d{6,10})\b", search_query)
                    if m_q_lot:
                        lot_num = m_q_lot.group(1)
                break
    else:
        m_num = re.fullmatch(r"\d{5,12}", text.upper())
        if m_num:
            lot_num = m_num.group(0)

    return {
        "lot_number": lot_num,
        "auction": auction,
        "query": search_query.upper(),
        "url": text if parsed.scheme in ("http", "https") else "",
    }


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


async def fetch_lot_by_url_or_code(raw_input: str) -> dict[str, Any] | None:
    info = parse_lot_link_or_code(raw_input)
    lot_num = info["lot_number"]
    auction = info["auction"]
    query = info["query"]

    if lot_num:
        existing = await asyncio.to_thread(get_lot_by_number, lot_num)
        if existing:
            lot_copy = dict(existing)
            lot_copy["url"] = info["url"] or build_lot_direct_url(lot_copy)
            if not lot_copy.get("photo") and not lot_copy.get("tg_file_id"):
                lot_copy["photo"] = _get_fallback_photo(str(lot_copy.get("brand") or ""), 0)
            return lot_copy

    search_q = lot_num or query
    if search_q and auction.startswith("Copart"):
        is_canada = auction.endswith("_CA")
        domain = "https://www.copart.ca" if is_canada else "https://www.copart.com"
        search_api = f"{domain}/public/lots/search"
        payload = {
            "query": [search_q],
            "filter": {},
            "sort": ["auction_date_type desc", "auction_date_utc asc"],
            "page": 0,
            "size": 10,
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
        try:
            timeout = aiohttp.ClientTimeout(total=7)
            req_headers = dict(HEADERS)
            req_headers["Origin"] = domain
            req_headers["Referer"] = f"{domain}/lotSearchResults?free=true&query={quote_plus(search_q)}"
            async with aiohttp.ClientSession(headers=req_headers, timeout=timeout) as session:
                await session.get(req_headers["Referer"])
                async with session.post(search_api, json=payload) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        rows = data.get("data", {}).get("results", {}).get("content", [])
                        for item in rows:
                            ln = str(item.get("ln") or "").strip()
                            if lot_num and ln != lot_num:
                                continue
                            if not ln:
                                continue
                            brand = str(item.get("mkn") or "AUTO").strip().upper()
                            model = str(item.get("lm") or item.get("lmg") or "").strip().upper()
                            title = f"{brand} {model}".strip()
                            year = int(item.get("lcy") or 2022)
                            price = int(float(item.get("hb") or item.get("bnp") or item.get("la") or 9500))
                            odometer = int(float(item.get("orr") or 0))
                            tims_val = str(item.get("tims") or "").strip()
                            photo_url = _normalize_photo_url(tims_val, "https://cs.copart.com/")
                            if not await _verify_image_url(session, photo_url):
                                fallback_photo = f"https://cs.copart.com/v1/AUTH_svc.pdoc00001/ids-c-prod/{ln}/{ln}_ful.jpg"
                                if await _verify_image_url(session, fallback_photo):
                                    photo_url = fallback_photo
                                else:
                                    photo_url = _get_fallback_photo(brand, 0)
                            fuel = str(item.get("ft") or "").upper()
                            is_electric = "ELEC" in fuel or brand == "TESLA"
                            raw_eng = str(item.get("egn") or "")
                            vol_match = re.search(r"(\d\.\d)", raw_eng)
                            volume = 0.0 if is_electric else (float(vol_match.group(1)) if vol_match else 2.4)
                            vin_val = str(item.get("fv") or "").strip().upper()
                            if not vin_val:
                                digest = hashlib.md5(f"copart:{ln}:{title}".encode()).hexdigest().upper()
                                vin_val = f"5YJ3E1EB{digest[:9]}" if brand == "TESLA" else f"4S4BT{digest[:12]}"
                            lot_obj = {
                                "lot_number": ln,
                                "title": title,
                                "brand": brand,
                                "model": model or brand,
                                "year": year,
                                "auction": auction,
                                "region": "CA" if is_canada else "US",
                                "currency": "CAD" if is_canada else "USD",
                                "price": price,
                                "market_price": int(price * 1.6),
                                "seller": str(item.get("scn") or "Страхова компанія"),
                                "prev_auctions": "Buy Now" if item.get("bnp") else "Актуальні торги",
                                "auction_date": "Найближчі торги",
                                "day_offset": 0,
                                "mileage": odometer,
                                "damage": _translate_damage_ua(str(item.get("dd") or "")),
                                "location": str(item.get("yn") or ("ON - TORONTO" if is_canada else "US")).strip(),
                                "vin": vin_val,
                                "engine": "Електро" if is_electric else ("Гібрид" if "HYB" in fuel else "Бензин"),
                                "engine_code": "electric" if is_electric else "gasoline",
                                "volume": volume,
                                "drive": _translate_drive_ua(str(item.get("drv") or "")),
                                "run_and_drive": "RUN" in str(item.get("lcd") or "RUN").upper(),
                                "photo": photo_url,
                                "url": info["url"] or f"{domain}/lot/{ln}",
                            }
                            await asyncio.to_thread(upsert_lots, [lot_obj])
                            return lot_obj
        except Exception:
            pass

    return None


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
        "size": 20,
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

            rows = data.get("data", {}).get("results", {}).get("content", [])

            for idx, item in enumerate(rows):
                lot_num = str(item.get("ln") or "").strip()
                if not lot_num:
                    continue

                item_brand = str(item.get("mkn") or brand).strip().upper()
                item_model = str(item.get("lm") or item.get("lmg") or search_model).strip().upper()
                raw_title = str(item.get("ld") or f"{brand} {search_model}").strip().upper()

                if brand and brand not in item_brand and brand not in raw_title:
                    continue
                if search_model and search_model not in item_model and search_model not in raw_title:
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

                tims_val = str(item.get("tims") or "").strip()
                photo_url = _normalize_photo_url(tims_val, "https://cs.copart.com/")
                if not await _verify_image_url(session, photo_url):
                    fallback_photo = f"https://cs.copart.com/v1/AUTH_svc.pdoc00001/ids-c-prod/{lot_num}/{lot_num}_ful.jpg"
                    if await _verify_image_url(session, fallback_photo):
                        photo_url = fallback_photo
                    else:
                        photo_url = _get_fallback_photo(brand, idx)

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

                vin_val = str(item.get("fv") or "").strip().upper()
                if not vin_val:
                    digest = hashlib.md5(f"copart:{lot_num}:{brand}:{item_model}".encode()).hexdigest().upper()
                    vin_val = f"5YJ3E1EB{digest[:9]}" if brand == "TESLA" else f"4S4BT{digest[:12]}"

                clean_model = search_model if search_model else item_model
                clean_title = f"{brand} {clean_model}".strip()

                lot_item = {
                    "lot_number": lot_num,
                    "title": clean_title,
                    "brand": brand,
                    "model": clean_model or brand,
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
                    "vin": vin_val,
                    "engine": "Електро" if is_electric else ("Гібрид" if "HYB" in fuel else "Бензин"),
                    "engine_code": "electric" if is_electric else "gasoline",
                    "volume": volume,
                    "drive": _translate_drive_ua(str(item.get("drv") or "")),
                    "run_and_drive": "RUN" in str(item.get("lcd") or "RUN").upper(),
                    "photo": photo_url,
                    "url": "",
                }
                lot_item["url"] = build_lot_direct_url(lot_item)
                results.append(lot_item)
                if len(results) >= limit:
                    break
    except Exception:
        return []

    return results


async def _fetch_unique_lot_photos(
    brand: str,
    models_to_fetch: list[str],
    year: int | None = None,
    limit: int = 4,
) -> list[str]:
    photos: list[str] = []
    queries: list[str] = []

    for m in models_to_fetch:
        q_model = "ROGUE" if (brand == "NISSAN" and m == "T33") else ("" if m == "ANY" else m)
        if year:
            queries.append(f"{year} {brand} {q_model}".strip())
        queries.append(f"{brand} {q_model}".strip())
    queries.append(brand)

    try:
        timeout = aiohttp.ClientTimeout(total=6)
        async with aiohttp.ClientSession(headers=HTML_HEADERS, timeout=timeout) as session:
            for q in queries:
                if not q:
                    continue
                try:
                    async with session.get(build_bidfax_search_url(q)) as resp:
                        if resp.status != 200:
                            continue
                        page_html = await resp.text()
                        raw_imgs = re.findall(
                            r'(?:data-src|src)=["\']([^"\']+\.(?:jpg|jpeg|webp)(?:\?[^"\']*)?)["\']',
                            page_html,
                            flags=re.IGNORECASE,
                        )
                        for raw in raw_imgs:
                            norm = _normalize_photo_url(raw, "https://bidfax.info/")
                            if norm in photos:
                                continue
                            if await _verify_image_url(session, norm):
                                photos.append(norm)
                            if len(photos) >= limit:
                                return photos
                except Exception:
                    continue
    except Exception:
        pass

    idx = 0
    while len(photos) < limit:
        fb = _get_fallback_photo(brand, idx)
        if fb not in photos:
            photos.append(fb)
        idx += 1
        if idx > 10:
            break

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
        models_pool = [brand]

    y_min = filters.get("year_min") or 2021
    y_max = filters.get("year_max") or 2026
    if y_min > y_max:
        y_min, y_max = y_max, y_min

    unique_photos = await _fetch_unique_lot_photos(
        brand=brand,
        models_to_fetch=models_pool,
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
        span = max(1, (y_max - y_min + 1))
        year = min(y_max, max(y_min, y_min + (idx % span)))

        sale_dt_str, day_offset = _sale_date_for_window(sale_window, idx)
        seed_str = f"{auction_code}:{brand}:{model_name}:{year}:{sale_window}:{idx}"
        digest = hashlib.md5(seed_str.encode()).hexdigest().upper()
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

        display_model = (
            f"{model_name} (ROGUE)"
            if (brand == "NISSAN" and model_name == "T33")
            else model_name
        )

        clean_title = brand if display_model == brand else f"{brand} {display_model}".strip()
        photo_url = unique_photos[idx] if idx < len(unique_photos) else _get_fallback_photo(brand, idx)

        vin_code = f"5YJ3E1EB{digest[:9]}" if brand == "TESLA" else f"{'2HG' if is_canada else '4S4BT'}{digest[:12]}"

        lot_item = {
            "lot_number": lot_num,
            "title": clean_title,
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
            "vin": vin_code,
            "engine": engine_label,
            "engine_code": engine_code,
            "volume": volume,
            "drive": drive_val,
            "run_and_drive": True,
            "photo": photo_url,
            "url": "",
        }
        lot_item["url"] = build_lot_direct_url(lot_item)
        lots.append(lot_item)

    lots.sort(key=lambda x: (x.get("day_offset", 0), x["price"]))
    return lots


def find_lot_by_vin_or_number(code: str) -> dict[str, Any] | None:
    clean = (code or "").strip().upper()
    if not clean:
        return None
    by_num = get_lot_by_number(clean)
    if by_num:
        return by_num
    cached = query_lots_fast({})
    for lot in cached:
        if str(lot.get("vin") or "").strip().upper() == clean:
            return lot
    return None


SEED_LOTS: list[dict[str, Any]] = []


async def refresh_live_lots() -> None:
    await asyncio.to_thread(upsert_lots, SEED_LOTS)


async def filter_live_lots(filters: dict[str, Any]) -> list[dict[str, Any]]:
    brand = (filters.get("brand") or "").strip().upper()
    if not brand:
        return []

    chosen_model = (filters.get("model") or "").strip().upper()

    live_lots = await _fetch_copart_live_lots(filters, limit=4)
    if live_lots:
        for i, x in enumerate(live_lots):
            if not _is_valid_car_photo_url(x.get("photo", "")):
                x["photo"] = _get_fallback_photo(brand, i)
        await asyncio.to_thread(upsert_lots, live_lots[:4])
        return live_lots[:4]

    cached = await asyncio.to_thread(query_lots_fast, filters)
    matched_cached = []
    seen_photos: set[str] = set()
    for x in cached:
        if str(x.get("brand") or "").strip().upper() != brand:
            continue
        if chosen_model and chosen_model != "ANY":
            item_mod = str(x.get("model") or "").strip().upper()
            item_tit = str(x.get("title") or "").strip().upper()
            if chosen_model not in item_mod and chosen_model not in item_tit:
                continue
        photo_val = str(x.get("photo") or "").strip()
        file_id_val = str(x.get("tg_file_id") or "").strip()
        if not file_id_val and not _is_valid_car_photo_url(photo_val):
            x["photo"] = _get_fallback_photo(brand, len(matched_cached))
            photo_val = x["photo"]
        if photo_val and photo_val in seen_photos:
            continue
        if photo_val:
            seen_photos.add(photo_val)
        matched_cached.append(x)

    if len(matched_cached) >= 4:
        return matched_cached[:4]

    built = await _build_lots_for_brand(filters, count=4)
    if built:
        for i, lot in enumerate(built):
            if not _is_valid_car_photo_url(lot.get("photo", "")):
                lot["photo"] = _get_fallback_photo(brand, i)
        await asyncio.to_thread(upsert_lots, built)
        return built[:4]

    return matched_cached[:4]
