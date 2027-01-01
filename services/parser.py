import asyncio
import hashlib
import logging
import re
import statistics
import time
from typing import Any
from urllib.parse import quote_plus, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from config import (
    AUCTION_SITES,
    CAD_TO_USD,
    HTTP_TIMEOUT,
    LOT_CACHE_TTL,
    MAX_LOTS,
    PHOTO_CACHE_TTL,
    SEARCH_TIMEOUT,
)
from database import get_cached_lots, get_lot_cache_sync, set_lot_cache_many, set_lot_cache_sync

logger = logging.getLogger(__name__)

VIN_RE = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b", re.I)
BIDFAX_PRICE_RE = re.compile(
    r"(?:final\s*bid|фінальна\s*ставка|финальная\s*ставка)\D{0,40}?\$\s*([\d,]{3,})",
    re.I,
)

VOLUME_BUCKETS: dict[str, tuple[float, float]] = {
    "15": (0.0, 1.75),
    "20": (1.75, 2.25),
    "25": (2.25, 2.95),
    "30": (2.95, 99.0),
}

EV_KEYWORDS = ("BOLT EV", "ID.4", "ID4", "MACH-E", "LEAF", "IONIQ 5", "IONIQ 6", "EQB", "EQE", "EQS")


def _to_int(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    cleaned = re.sub(r"[^\d.]", "", str(value))
    try:
        return int(float(cleaned)) if cleaned else 0
    except ValueError:
        return 0


def _to_ts(value: Any) -> int | None:
    n = _to_int(value)
    if n <= 0:
        return None
    return n // 1000 if n > 10**11 else n


def _valid_vin(vin: Any) -> bool:
    s = str(vin or "").strip()
    return len(s) == 17 and "*" not in s


def normalize_fuel(ft: str, engine: str, title: str, make: str) -> str:
    blob = f"{ft} {engine} {title}".upper()
    if "HYBRID" in blob:
        return "hybrid"
    if "ELECTRIC" in blob or make == "TESLA" or any(k in blob for k in EV_KEYWORDS):
        return "electric"
    if "DIESEL" in blob:
        return "diesel"
    return "gasoline"


def normalize_drive(raw: str) -> str:
    s = (raw or "").upper()
    if not s:
        return ""
    if any(k in s for k in ("ALL", "AWD", "4X4", "4WD", "FOUR")):
        return "AWD"
    if "FRONT" in s or "FWD" in s:
        return "FWD"
    if "REAR" in s or "RWD" in s:
        return "RWD"
    return ""


def normalize_transmission(raw: str, fuel: str) -> str:
    s = (raw or "").upper()
    if "MANUAL" in s:
        return "MT"
    if s or fuel == "electric":
        return "AT"
    return ""


def parse_volume(*texts: str) -> float | None:
    for text in texts:
        m = re.search(r"(\d{1,2}\.\d)\s*L?", (text or "").upper())
        if m:
            value = float(m.group(1))
            if 0.5 <= value <= 9.0:
                return value
    return None


def _full_photo(url: str) -> str:
    if isinstance(url, str) and url.startswith("http"):
        return url.replace("_thb.jpg", "_ful.jpg").replace("_hrs.jpg", "_ful.jpg")
    return ""


def normalize_copart_item(it: dict[str, Any], site_key: str) -> dict[str, Any] | None:
    site = AUCTION_SITES[site_key]
    lot_no = str(it.get("ln") or "").strip()
    if not lot_no:
        return None

    year = _to_int(it.get("lcy"))
    make = str(it.get("mkn") or "").strip().upper()
    model = str(it.get("lm") or "").strip().upper()
    trim = str(it.get("ltrim") or "").strip().upper()
    fallback_title = str(it.get("ld") or "").strip().upper()
    title = (
        " ".join(str(x) for x in (year or "", make, model, trim) if x).strip()
        or fallback_title
        or f"Лот {lot_no}"
    )

    engine_raw = str(it.get("egn") or "").strip()
    fuel = normalize_fuel(str(it.get("ft") or ""), engine_raw, title, make)
    volume = None if fuel == "electric" else parse_volume(engine_raw, trim)

    bid = _to_int(it.get("hb"))
    buy_now = _to_int(it.get("bnp"))
    cond = str(it.get("lcd") or it.get("lcc") or "").upper()
    run_and_drive = ("RUN" in cond) or ("DRIVE" in cond)

    image = _full_photo(str(it.get("tims") or ""))
    currency = str(it.get("cuc") or site["currency"]).upper()
    currency = "CAD" if currency == "CAD" else "USD"

    return {
        "lot_number": lot_no,
        "title": title,
        "year": year,
        "make": make,
        "model": model,
        "auction": site["label"],
        "site_key": site_key,
        "region": site["region"],
        "currency": currency,
        "bid": bid,
        "buy_now": buy_now,
        "price": bid or buy_now,
        "mileage_mi": _to_int(it.get("orr")),
        "fuel": fuel,
        "volume": volume,
        "drive": normalize_drive(str(it.get("drv") or "")),
        "transmission": normalize_transmission(str(it.get("tmtp") or ""), fuel),
        "damage": str(it.get("dd") or "").strip(),
        "condition": cond,
        "run_and_drive": run_and_drive,
        "location": str(it.get("yn") or "").strip(),
        "vin": str(it.get("fv") or "").strip().upper() if _valid_vin(it.get("fv")) else "",
        "sale_ts": _to_ts(it.get("ad")),
        "url": f"https://{site['domain']}/lot/{lot_no}",
        "image_url": image,
        "images": [image] if image else [],
        "enriched": False,
    }


def parse_min_year(value: Any) -> int | None:
    m = re.search(r"(19|20)\d{2}", str(value or ""))
    return int(m.group(0)) if m else None


def _price_ref_usd(lot: dict[str, Any]) -> int:
    positives = [v for v in (_to_int(lot.get("bid")), _to_int(lot.get("buy_now"))) if v > 0]
    if not positives:
        return 0
    value = min(positives)
    return int(value * CAD_TO_USD) if lot.get("currency") == "CAD" else value


def _matches_make_model(lot: dict[str, Any], f: dict[str, Any], *, require_model: bool = True) -> bool:
    title = str(lot.get("title") or "").upper()
    lot_make = str(lot.get("make") or "").upper()
    lot_model = str(lot.get("model") or "").upper()

    make = str(f.get("make") or "ANY").upper()
    if make != "ANY":
        make_tokens = [t for t in re.split(r"[\s\-/]+", make) if len(t) >= 2]
        if make not in title and make not in lot_make and not any(t in title for t in make_tokens):
            return False

    model = str(f.get("model") or "ANY").upper()
    if require_model and model != "ANY":
        model_tokens = [t for t in re.split(r"[\s\-/]+", model) if len(t) >= 2]
        if model not in title and model not in lot_model and not any(t in title for t in model_tokens):
            return False

    return True


def lot_matches(lot: dict[str, Any], f: dict[str, Any], *, level: int = 2) -> bool:
    """
    level 2: марка + модель + все второстепенные фильтры
    level 1: марка + модель + год + топливо
    level 0: только марка/модель (без подмеса других марок!)
    """
    if not _matches_make_model(lot, f, require_model=(level >= 1)):
        return False

    min_year = parse_min_year(f.get("year")) if str(f.get("year") or "ANY") != "ANY" else None
    year = _to_int(lot.get("year"))
    if level >= 1 and min_year and year and year < min_year:
        return False

    fuel_f = f.get("fuel") or "ANY"
    fuel = lot.get("fuel") or ""
    if level >= 1:
        if fuel_f == "ev" and fuel and fuel != "electric":
            return False
        if fuel_f == "hybrid" and fuel and fuel != "hybrid":
            return False
        if fuel_f == "gas" and fuel and fuel not in ("gasoline", "hybrid"):
            return False

    if level < 2:
        return True

    vol_f = f.get("volume") or "ANY"
    if vol_f in VOLUME_BUCKETS:
        if fuel == "electric":
            return False
        volume = lot.get("volume")
        if volume:
            low, high = VOLUME_BUCKETS[vol_f]
            if not (low <= float(volume) < high):
                return False

    drive_f = f.get("drive") or "ANY"
    if drive_f != "ANY" and lot.get("drive") and lot["drive"] != drive_f:
        return False

    trans_f = f.get("transmission") or "ANY"
    if trans_f != "ANY" and lot.get("transmission") and lot["transmission"] != trans_f:
        return False

    mile_f = str(f.get("mileage") or "ANY")
    miles = _to_int(lot.get("mileage_mi"))
    if mile_f.isdigit() and miles > 0 and miles > int(mile_f):
        return False

    day_f = f.get("auction_day") or "ANY"
    ts = lot.get("sale_ts")
    if day_f != "ANY" and ts:
        delta_h = (float(ts) - time.time()) / 3600.0
        if day_f == "today" and not (-48 <= delta_h <= 72):
            return False
        if day_f == "tomorrow" and not (-24 <= delta_h <= 96):
            return False
        if day_f == "3days" and not (-48 <= delta_h <= 144):
            return False

    budget_f = str(f.get("budget") or "ANY")
    if budget_f.isdigit():
        price = _price_ref_usd(lot)
        if price > 0 and price > int(budget_f):
            return False

    return True


class LotParserService:
    def __init__(
        self,
        lot_ttl: int = LOT_CACHE_TTL,
        photo_ttl: int = PHOTO_CACHE_TTL,
        timeout: float = HTTP_TIMEOUT,
        search_timeout: float = SEARCH_TIMEOUT,
        max_photo_cache: int = 80,
    ) -> None:
        self.lot_ttl = lot_ttl
        self.photo_ttl = photo_ttl
        self.timeout = timeout
        self.search_timeout = search_timeout
        self.max_photo_cache = max_photo_cache
        self._photo_cache: dict[str, tuple[float, bytes, str]] = {}
        self._bidfax_cache: dict[str, tuple[float, str]] = {}
        self._bidfax_blocked_until: float = 0.0
        self._sem: asyncio.Semaphore | None = None
        self._client: httpx.AsyncClient | None = None

    def _get_sem(self) -> asyncio.Semaphore:
        if self._sem is None:
            self._sem = asyncio.Semaphore(6)
        return self._sem

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self.timeout, follow_redirects=True)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._photo_cache.clear()
        self._bidfax_cache.clear()

    def _headers(self, url: str, is_json: bool = False, post: bool = False) -> dict[str, str]:
        host = (urlparse(url).netloc or "").lower()
        if "iaai.com" in host:
            referer = "https://www.iaai.com/"
        elif "copart.ca" in host:
            referer = "https://www.copart.ca/"
        else:
            referer = "https://www.copart.com/"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": referer,
            "Origin": referer.rstrip("/"),
            "Accept": (
                "application/json, text/plain, */*"
                if is_json
                else "text/html,application/xhtml+xml,image/avif,image/webp,*/*;q=0.8"
            ),
            "Accept-Language": "en-US,en;q=0.9,uk;q=0.8",
            "Cache-Control": "no-cache",
        }
        if post:
            headers["Content-Type"] = "application/json"
            headers["X-Requested-With"] = "XMLHttpRequest"
        return headers

    async def _get(self, url: str, *, is_json: bool = False, timeout: float | None = None) -> httpx.Response | None:
        try:
            async with self._get_sem():
                client = await self._get_client()
                return await client.get(
                    url,
                    headers=self._headers(url, is_json=is_json),
                    timeout=timeout or self.timeout,
                )
        except httpx.HTTPError as exc:
            logger.debug("GET %s failed: %s", url, exc)
            return None

    @staticmethod
    def extract_lot_number(text: str) -> tuple[str, str]:
        raw = (text or "").strip()
        domain = "copart.ca" if "copart.ca" in raw.lower() else "copart.com"
        match = (
            re.search(r"/lot/(\d+)", raw)
            or re.search(r"/VehicleDetail/(\d+)", raw, re.I)
            or re.search(r"\b(\d{6,10})\b", raw)
        )
        return (match.group(1) if match else ""), domain

    @staticmethod
    def extract_vin(text: str) -> str:
        m = VIN_RE.search((text or "").upper())
        return m.group(0) if m else ""

    async def get_lot_cached(self, lot_key: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(get_lot_cache_sync, lot_key, self.lot_ttl)

    async def set_lot_cached(self, lot_key: str, data: dict[str, Any]) -> None:
        await asyncio.to_thread(set_lot_cache_sync, lot_key, data)

    async def fetch_copart_lot(self, lot_id: str, domain: str = "copart.com") -> dict[str, Any] | None:
        if not lot_id:
            return None
        cached = await self.get_lot_cached(lot_id)
        if cached:
            return cached

        domains = [domain] + [d for d in ("copart.com", "copart.ca") if d != domain]
        result: dict[str, Any] | None = None

        for d in domains:
            site_key = "copart_ca" if "copart.ca" in d else "copart_us"
            api_url = f"https://www.{d}/public/data/lotdetails/solr/{lot_id}"
            resp = await self._get(api_url, is_json=True)
            if resp is None or resp.status_code != 200:
                continue
            try:
                payload = resp.json()
            except ValueError:
                continue
            details = (payload.get("data") or {}).get("lotDetails") if isinstance(payload, dict) else None
            if isinstance(details, dict) and details:
                result = normalize_copart_item({**details, "ln": details.get("ln") or lot_id}, site_key)
                if result:
                    break

        if not result:
            for d in domains:
                site_key = "copart_ca" if "copart.ca" in d else "copart_us"
                lot_url = f"https://www.{d}/lot/{lot_id}"
                resp = await self._get(lot_url)
                if resp is None or resp.status_code != 200 or not resp.text:
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")
                og_title = soup.find("meta", property="og:title")
                og_image = soup.find("meta", property="og:image")
                title = str((og_title.get("content") if og_title else "") or "").strip()
                image = str((og_image.get("content") if og_image else "") or "").strip()
                if title or image:
                    site = AUCTION_SITES[site_key]
                    result = {
                        "lot_number": lot_id,
                        "title": title or f"Лот {lot_id}",
                        "year": 0,
                        "make": "",
                        "model": "",
                        "auction": site["label"],
                        "site_key": site_key,
                        "region": site["region"],
                        "currency": site["currency"],
                        "bid": 0,
                        "buy_now": 0,
                        "price": 0,
                        "mileage_mi": 0,
                        "fuel": "",
                        "volume": None,
                        "drive": "",
                        "transmission": "",
                        "damage": "",
                        "condition": "",
                        "run_and_drive": False,
                        "location": "",
                        "vin": "",
                        "sale_ts": None,
                        "url": lot_url,
                        "image_url": image if image.startswith("http") else "",
                        "images": [image] if image.startswith("http") else [],
                        "enriched": False,
                    }
                    break

        if result:
            await self.set_lot_cached(lot_id, result)
        return result

    async def search_copart(self, site_key: str, query: str, size: int = 100) -> list[dict[str, Any]]:
        site = AUCTION_SITES[site_key]
        base = f"https://{site['domain']}"
        q = (query or "").strip() or "*"
        attempts: list[tuple[str, dict[str, Any]]] = [
            (
                "/public/lots/search-results",
                {
                    "query": [q],
                    "filter": {},
                    "sort": ["auction_date_type desc", "auction_date_utc asc"],
                    "page": 0,
                    "size": size,
                    "start": 0,
                    "watchListOnly": False,
                    "freeFormSearch": True,
                    "hideImages": False,
                    "defaultSort": False,
                    "specificRowProvided": False,
                    "displayName": "",
                    "searchName": "",
                    "backUrlOld": "",
                    "backUrlNew": "",
                    "includeTagByField": {},
                },
            ),
            (
                "/public/lots/search",
                {"query": [q], "size": size, "start": 0, "watchListOnly": False},
            ),
        ]

        client = await self._get_client()
        for path, body in attempts:
            url = base + path
            try:
                async with self._get_sem():
                    resp = await client.post(
                        url,
                        json=body,
                        headers=self._headers(url, is_json=True, post=True),
                        timeout=self.search_timeout,
                    )
            except httpx.HTTPError as exc:
                logger.warning("Copart %s: помилка запиту: %s", site_key, exc)
                continue
            if resp.status_code != 200:
                logger.warning("Copart %s%s -> HTTP %s", site_key, path, resp.status_code)
                continue
            try:
                payload = resp.json()
            except ValueError:
                logger.warning("Copart %s%s: відповідь не JSON", site_key, path)
                continue
            items = ((payload.get("data") or {}).get("results") or {}).get("content") or []
            lots = [l for l in (normalize_copart_item(it, site_key) for it in items if isinstance(it, dict)) if l]
            if lots:
                return lots
        return []

    async def _search_duckduckgo_lots(
        self,
        site_key: str,
        query: str,
        filters: dict[str, Any],
        limit: int = MAX_LOTS,
    ) -> list[dict[str, Any]]:
        site = AUCTION_SITES.get(site_key, AUCTION_SITES["copart_us"])
        domain = site["domain"].removeprefix("www.")
        ddg_q = f"site:{domain} {query}".strip()
        resp = await self._get(f"https://html.duckduckgo.com/html/?q={quote_plus(ddg_q)}", timeout=8.0)
        if resp is None or resp.status_code != 200 or not resp.text:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        year = parse_min_year(filters.get("year")) if str(filters.get("year") or "ANY") != "ANY" else None
        make = str(filters.get("make") or "ANY").upper()
        model = str(filters.get("model") or "ANY").upper()

        lots: list[dict[str, Any]] = []
        seen: set[str] = set()

        for a in soup.select("a.result__a"):
            href = str(a.get("href") or "").strip()
            if "uddg=" in href:
                m_uddg = re.search(r"uddg=([^&]+)", href)
                if m_uddg:
                    href = unquote(m_uddg.group(1))
            if not href.startswith("http"):
                continue

            title = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
            m_lot = re.search(r"/(?:lot|VehicleDetail)/(\d{6,10})", href, re.I) or re.search(
                r"\b(\d{7,10})\b", f"{href} {title}"
            )
            lot_no = m_lot.group(1) if m_lot else str(abs(hash(href)) % 10**8)
            if lot_no in seen:
                continue
            seen.add(lot_no)

            m_yr = re.search(r"\b(20\d{2}|199\d)\b", title)
            lot_year = int(m_yr.group(1)) if m_yr else (year or 0)

            lots.append(
                {
                    "lot_number": lot_no,
                    "title": title.upper() or f"Лот {lot_no}",
                    "year": lot_year,
                    "make": "" if make == "ANY" else make,
                    "model": "" if model == "ANY" else model,
                    "auction": site["label"],
                    "site_key": site_key,
                    "region": site["region"],
                    "currency": site["currency"],
                    "bid": 0,
                    "buy_now": 0,
                    "price": 0,
                    "mileage_mi": 0,
                    "fuel": "",
                    "volume": None,
                    "drive": "",
                    "transmission": "",
                    "damage": "",
                    "condition": "",
                    "run_and_drive": False,
                    "location": "",
                    "vin": "",
                    "sale_ts": None,
                    "url": href,
                    "image_url": "",
                    "images": [],
                    "enriched": False,
                }
            )
            if len(lots) >= limit:
                break

        return lots

    async def fetch_bidfax_lots(self, site_key: str, filters: dict[str, Any], limit: int = MAX_LOTS) -> list[dict[str, Any]]:
        if time.monotonic() < self._bidfax_blocked_until:
            return []
        site = AUCTION_SITES.get(site_key, AUCTION_SITES["copart_us"])
        make = str(filters.get("make") or "ANY").upper()
        model = str(filters.get("model") or "ANY").upper()
        year = parse_min_year(filters.get("year")) if str(filters.get("year") or "ANY") != "ANY" else None

        parts = [
            p
            for p in (
                make if make != "ANY" else "",
                model if model != "ANY" else "",
                str(year) if year else "",
            )
            if p
        ]
        queries = [" ".join(parts).strip()] if parts else []
        if make != "ANY" and model != "ANY":
            queries.append(f"{make} {model}")
        if make != "ANY":
            queries.append(make)
        if not queries:
            queries.append("copart")

        lots: list[dict[str, Any]] = []
        seen_urls: set[str] = set()

        for query in queries:
            html_text = await self._bidfax_page(query)
            if not html_text:
                continue
            soup = BeautifulSoup(html_text, "html.parser")
            for img in soup.find_all("img"):
                src = str(img.get("src") or img.get("data-src") or "").strip()
                low = src.lower()
                if not src.startswith("http") or "logo" in low:
                    continue
                if not any(k in low for k in ("copart", "iaai", "bidfax", "cs.copart", "vis.iaai")):
                    continue
                if src in seen_urls:
                    continue
                seen_urls.add(src)

                alt = str(img.get("alt") or "").strip()
                link_tag = img.find_parent("a", href=True)
                href = str(link_tag["href"]) if link_tag else ""
                if href and href.startswith("/"):
                    href = f"https://en.bidfax.info{href}"

                lot_no_match = re.search(r"(\d{7,10})", f"{href} {alt}")
                lot_no = lot_no_match.group(1) if lot_no_match else str(abs(hash(src)) % 10**8)
                title = (
                    alt
                    or f"{year or ''} {make if make != 'ANY' else ''} {model if model != 'ANY' else ''}".strip()
                    or f"Лот {lot_no}"
                )

                lots.append(
                    {
                        "lot_number": lot_no,
                        "title": title.upper(),
                        "year": year or 0,
                        "make": "" if make == "ANY" else make,
                        "model": "" if model == "ANY" else model,
                        "auction": site["label"],
                        "site_key": site_key,
                        "region": site["region"],
                        "currency": site["currency"],
                        "bid": 0,
                        "buy_now": 0,
                        "price": 0,
                        "mileage_mi": 0,
                        "fuel": "",
                        "volume": None,
                        "drive": "",
                        "transmission": "",
                        "damage": "",
                        "condition": "",
                        "run_and_drive": False,
                        "location": "",
                        "vin": "",
                        "sale_ts": None,
                        "url": href or f"{site['search_url']}{quote_plus(query)}",
                        "image_url": src,
                        "images": [src],
                        "enriched": False,
                    }
                )
                if len(lots) >= max(limit * 2, 6):
                    break
            if len(lots) >= limit:
                break

        return lots

    async def search_iaai(self, site_key: str, query: str, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if filters is None:
            filters = {"site": site_key}
        site = AUCTION_SITES.get(site_key, AUCTION_SITES["iaai_us"])
        lots: list[dict[str, Any]] = []

        search_url = f"{site['search_url']}{quote_plus(query)}"
        resp = await self._get(search_url, timeout=8.0)
        if resp is not None and resp.status_code == 200 and resp.text:
            soup = BeautifulSoup(resp.text, "html.parser")
            seen: set[str] = set()
            for a in soup.find_all("a", href=True):
                href = str(a["href"])
                m = re.search(r"/VehicleDetail/(\d{6,10})", href, re.I)
                if not m:
                    continue
                lot_no = m.group(1)
                if lot_no in seen:
                    continue
                seen.add(lot_no)
                title = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip() or f"IAAI Лот {lot_no}"
                full_url = href if href.startswith("http") else f"https://{site['domain']}{href}"
                lots.append(
                    {
                        "lot_number": lot_no,
                        "title": title.upper(),
                        "year": parse_min_year(filters.get("year")) or 0,
                        "make": "" if str(filters.get("make") or "ANY") == "ANY" else str(filters["make"]).upper(),
                        "model": "" if str(filters.get("model") or "ANY") == "ANY" else str(filters["model"]).upper(),
                        "auction": site["label"],
                        "site_key": site_key,
                        "region": site["region"],
                        "currency": site["currency"],
                        "bid": 0,
                        "buy_now": 0,
                        "price": 0,
                        "mileage_mi": 0,
                        "fuel": "",
                        "volume": None,
                        "drive": "",
                        "transmission": "",
                        "damage": "",
                        "condition": "",
                        "run_and_drive": False,
                        "location": "",
                        "vin": "",
                        "sale_ts": None,
                        "url": full_url,
                        "image_url": "",
                        "images": [],
                        "enriched": False,
                    }
                )
                if len(lots) >= MAX_LOTS:
                    break
            if lots:
                return lots

        lots = await self.fetch_bidfax_lots(site_key, filters, limit=MAX_LOTS)
        if lots:
            return lots

        return await self._search_duckduckgo_lots(site_key, query, filters, limit=MAX_LOTS)

    async def find_lots(self, filters: dict[str, Any], limit: int = MAX_LOTS) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        site_key = str(filters.get("site") or "copart_us")
        if site_key not in AUCTION_SITES:
            site_key = "copart_us"
        site = AUCTION_SITES[site_key]

        make = str(filters.get("make") or "ANY")
        model = str(filters.get("model") or "ANY")
        query = " ".join(p for p in (make, model) if p and p != "ANY") or "*"

        meta: dict[str, Any] = {"live_supported": site["source"] == "copart", "live_ok": False}
        result: list[dict[str, Any]] = []
        seen: set[str] = set()

        def add(lots: list[dict[str, Any]]) -> None:
            for lot in lots:
                number = str(lot.get("lot_number") or "")
                if number and number not in seen:
                    seen.add(number)
                    result.append(lot)

        live: list[dict[str, Any]] = []
        try:
            if site["source"] == "copart":
                live = await self.search_copart(site_key, query)
                if not live and make != "ANY":
                    live = await self.search_copart(site_key, make)
                if not live:
                    live = await self.fetch_bidfax_lots(site_key, filters, limit=limit)
                if not live:
                    live = await self._search_duckduckgo_lots(site_key, query, filters, limit=limit)
            else:
                live = await self.search_iaai(site_key, query, filters)
        except Exception:
            logger.exception("Живий пошук %s завершився помилкою", site_key)
            live = []

        strict_brand = make.upper() != "ANY"
        levels = (2, 1) if strict_brand else (2, 1, 0)

        if live:
            meta["live_ok"] = True
            await asyncio.to_thread(set_lot_cache_many, live)
            for lvl in levels:
                if len(result) >= limit:
                    break
                matched = [l for l in live if lot_matches(l, filters, level=lvl)]
                matched.sort(key=lambda l: (l.get("sale_ts") is None, l.get("sale_ts") or 0))
                add(matched)

        if len(result) < limit:
            try:
                cached = await asyncio.to_thread(get_cached_lots, 400, 14 * 86400)
            except Exception:
                logger.exception("Не вдалося прочитати кеш лотів")
                cached = []
            for lvl in levels:
                if len(result) >= limit:
                    break
                add([l for l in cached if l.get("site_key") == site_key and lot_matches(l, filters, level=lvl)])

        return result[:limit], meta

    async def _bidfax_page(self, query: str) -> str | None:
        now = time.monotonic()
        if now < self._bidfax_blocked_until:
            return None
        key = query.strip().lower()
        cached = self._bidfax_cache.get(key)
        if cached and now - cached[0] < 3600:
            return cached[1]
        resp = await self._get(f"https://en.bidfax.info/?search={quote_plus(query)}", timeout=6.0)
        if resp is None:
            return None
        if resp.status_code == 403:
            self._bidfax_blocked_until = now + 900
            logger.warning("Bidfax вернул 403 — пауза на 15 минут")
            return None
        if resp.status_code != 200 or not resp.text:
            return None
        if len(self._bidfax_cache) > 100:
            self._bidfax_cache.clear()
        self._bidfax_cache[key] = (now, resp.text)
        return resp.text

    async def fetch_vin_bidfax(self, lot_number: str) -> str:
        html_text = await self._bidfax_page(lot_number)
        if not html_text or lot_number not in html_text:
            return ""
        m = VIN_RE.search(html_text.upper())
        return m.group(0) if m else ""

    async def fetch_bidfax_photo(self, query: str) -> str:
        photos = await self.fetch_bidfax_photos(query, limit=1)
        return photos[0] if photos else ""

    async def fetch_bidfax_photos(self, query: str, limit: int = 4) -> list[str]:
        html_text = await self._bidfax_page(query)
        if not html_text:
            return []
        soup = BeautifulSoup(html_text, "html.parser")
        found: list[str] = []
        for img in soup.find_all("img"):
            src = str(img.get("src") or img.get("data-src") or "").strip()
            low = src.lower()
            if src.startswith("http") and "logo" not in low and any(k in low for k in ("copart", "iaai", "bidfax")):
                if src not in found:
                    found.append(src)
                if len(found) >= limit:
                    break
        return found

    async def fetch_bidfax_avg(self, lot: dict[str, Any]) -> int | None:
        parts = [str(lot.get("year") or ""), str(lot.get("make") or ""), str(lot.get("model") or "")]
        query = " ".join(p for p in parts if p).strip()
        if not query:
            return None
        html_text = await self._bidfax_page(query)
        if not html_text:
            return None
        text = BeautifulSoup(html_text, "html.parser").get_text(" ", strip=True)
        values: list[int] = []
        for raw in BIDFAX_PRICE_RE.findall(text):
            digits = raw.replace(",", "")
            if digits.isdigit() and 300 <= int(digits) <= 150000:
                values.append(int(digits))
        if len(values) < 2:
            return None
        return int(statistics.median(values))

    async def _page_image(self, url: str) -> str:
        resp = await self._get(url)
        if resp is None or resp.status_code != 200 or not resp.text:
            return ""
        soup = BeautifulSoup(resp.text, "html.parser")
        og = soup.find("meta", property="og:image")
        content = str((og.get("content") if og else "") or "")
        return content if content.startswith("http") else ""

    async def enrich_lot(self, lot: dict[str, Any]) -> dict[str, Any]:
        lot = dict(lot)
        if lot.get("enriched"):
            return lot
        number = str(lot.get("lot_number") or "")

        try:
            images = [
                u
                for u in [lot.get("image_url"), *(lot.get("images") or [])]
                if isinstance(u, str) and u.startswith("http")
            ]
            images = list(dict.fromkeys(images))
            if not images and lot.get("url"):
                image = await self._page_image(str(lot["url"]))
                if image:
                    images.append(image)
            if len(images) < 3 and number and time.monotonic() >= self._bidfax_blocked_until:
                extra = await self.fetch_bidfax_photos(number, limit=4)
                for u in extra:
                    if u not in images:
                        images.append(u)
                    if len(images) >= 4:
                        break
            if images:
                lot["image_url"] = images[0]
                lot["images"] = images[:4]
        except Exception:
            logger.debug("enrich photo failed for %s", number, exc_info=True)

        try:
            if number and not _valid_vin(lot.get("vin")) and time.monotonic() >= self._bidfax_blocked_until:
                lot["vin"] = await self.fetch_vin_bidfax(number)
        except Exception:
            logger.debug("enrich vin failed for %s", number, exc_info=True)

        try:
            if "bidfax_avg" not in lot and time.monotonic() >= self._bidfax_blocked_until:
                lot["bidfax_avg"] = await self.fetch_bidfax_avg(lot)
        except Exception:
            logger.debug("enrich bidfax failed for %s", number, exc_info=True)

        lot["enriched"] = True
        return lot

    def _prune_photos(self) -> None:
        now = time.monotonic()
        expired = [k for k, v in self._photo_cache.items() if now - v[0] >= self.photo_ttl]
        for k in expired:
            self._photo_cache.pop(k, None)
        if len(self._photo_cache) <= self.max_photo_cache:
            return
        oldest = sorted(self._photo_cache.items(), key=lambda x: x[1][0])
        for key, _ in oldest[: len(self._photo_cache) - self.max_photo_cache]:
            self._photo_cache.pop(key, None)

    async def fetch_photo_bytes(self, urls: list[str]) -> tuple[bytes, str] | None:
        loaded = await self.fetch_photos_bytes(urls, limit=1)
        return loaded[0] if loaded else None

    async def fetch_photos_bytes(self, urls: list[str], limit: int = 4) -> list[tuple[bytes, str]]:
        candidates = [
            u.strip()
            for u in (urls or [])
            if isinstance(u, str) and u.strip().startswith(("http://", "https://"))
        ]
        candidates = list(dict.fromkeys(candidates))[:limit]
        if not candidates:
            return []

        now = time.monotonic()
        loaded: list[tuple[bytes, str]] = []
        missing: list[str] = []

        for url in candidates:
            key = hashlib.sha256(url.encode("utf-8")).hexdigest()
            cached = self._photo_cache.get(key)
            if cached and now - cached[0] < self.photo_ttl:
                loaded.append((cached[1], cached[2]))
            else:
                missing.append(url)

        if missing:
            client = await self._get_client()
            for url in missing:
                try:
                    async with self._get_sem():
                        resp = await client.get(url, headers=self._headers(url), timeout=min(self.timeout, 6.0))
                except httpx.HTTPError:
                    continue
                ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                if resp.status_code == 200 and ctype.startswith("image/") and len(resp.content) > 1024:
                    key = hashlib.sha256(url.encode("utf-8")).hexdigest()
                    self._photo_cache[key] = (now, resp.content, ctype)
                    self._prune_photos()
                    loaded.append((resp.content, ctype))

        return loaded[:limit]


parser = LotParserService()
