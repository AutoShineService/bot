import asyncio
import hashlib
import re
import time
from typing import Any
from urllib.parse import urlparse

import aiohttp

from config import HTTP_TIMEOUT, LOT_CACHE_TTL, PHOTO_CACHE_TTL
from database import get_lot_cache_sync, set_lot_cache_sync


class LotParserService:
    def __init__(
        self,
        lot_ttl: int = LOT_CACHE_TTL,
        photo_ttl: int = PHOTO_CACHE_TTL,
        timeout: float = HTTP_TIMEOUT,
        max_photo_cache: int = 300,
    ) -> None:
        self.lot_ttl = lot_ttl
        self.photo_ttl = photo_ttl
        self.timeout = timeout
        self.max_photo_cache = max_photo_cache
        self._mem_lot_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._photo_cache: dict[str, tuple[float, bytes, str]] = {}

    def _headers(self, url: str, is_json: bool = False) -> dict[str, str]:
        host = (urlparse(url).netloc or "").lower()
        referer = "https://www.copart.ca/" if "copart.ca" in host else "https://www.copart.com/"
        return {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": referer,
            "Accept": (
                "application/json, text/plain, */*"
                if is_json
                else "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }

    def _prune_photos(self) -> None:
        if len(self._photo_cache) <= self.max_photo_cache:
            return
        oldest = sorted(self._photo_cache.items(), key=lambda x: x[1][0])
        for key, _ in oldest[: len(self._photo_cache) - self.max_photo_cache]:
            self._photo_cache.pop(key, None)

    @staticmethod
    def extract_lot_number(text: str) -> tuple[str, str]:
        raw = (text or "").strip()
        domain = "copart.ca" if "copart.ca" in raw.lower() else "copart.com"
        match = (
            re.search(r"/lot/(\d+)", raw)
            or re.search(r"/VehicleDetail/(\d+)", raw, re.I)
            or re.search(r"\b(\d{7,10})\b", raw)
        )
        return (match.group(1) if match else ""), domain

    async def get_lot_cached(self, lot_key: str) -> dict[str, Any] | None:
        now = time.monotonic()
        mem = self._mem_lot_cache.get(lot_key)
        if mem and now - mem[0] < self.lot_ttl:
            return dict(mem[1])

        db_data = await asyncio.to_thread(get_lot_cache_sync, lot_key, self.lot_ttl)
        if db_data:
            self._mem_lot_cache[lot_key] = (now, dict(db_data))
            return dict(db_data)
        return None

    async def set_lot_cached(self, lot_key: str, data: dict[str, Any]) -> None:
        self._mem_lot_cache[lot_key] = (time.monotonic(), dict(data))
        await asyncio.to_thread(set_lot_cache_sync, lot_key, data)

    async def fetch_copart_lot(self, lot_id: str, domain: str = "copart.com") -> dict[str, Any] | None:
        if not lot_id:
            return None
        lot_key = f"copart:{domain}:{lot_id}"
        cached = await self.get_lot_cached(lot_key)
        if cached:
            return {**cached, "from_cache": True}

        api_url = f"https://www.{domain}/public/data/lotdetails/solr/{lot_id}"
        lot_url = f"https://www.{domain}/lot/{lot_id}"

        timeout = aiohttp.ClientTimeout(total=self.timeout)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(api_url, headers=self._headers(api_url, is_json=True)) as resp:
                    if resp.status != 200:
                        return None
                    payload = await resp.json(content_type=None)
        except Exception:
            return None

        data = (payload.get("data") or {}).get("lotDetails") if isinstance(payload, dict) else None
        if not isinstance(data, dict) or not data:
            return None

        images: list[str] = []
        for candidate in (data.get("tims"), data.get("hfurl"), data.get("lfd")):
            if isinstance(candidate, str) and candidate.startswith("http") and candidate not in images:
                images.append(candidate)

        for key in ("images", "lotImages"):
            arr = data.get(key)
            if isinstance(arr, list):
                for item in arr:
                    u = item.get("url") or item.get("link") if isinstance(item, dict) else item
                    if isinstance(u, str) and u.startswith("http") and u not in images:
                        images.append(u)

        eng_str = str(data.get("egn") or data.get("engn") or "")
        vol_m = re.search(r"(\d\.\d)", eng_str)
        volume = float(vol_m.group(1)) if vol_m else 2.0

        result: dict[str, Any] = {
            "auction": "Copart",
            "lot_number": str(data.get("ln") or lot_id),
            "title": str(data.get("ld") or f"Lot #{lot_id}").strip(),
            "year": str(data.get("lcy") or ""),
            "vin": str(data.get("fv") or data.get("vin") or "").strip(),
            "engine": eng_str or str(data.get("ft") or ""),
            "volume": volume,
            "location": str(data.get("yn") or "").strip(),
            "damage": str(data.get("dd") or "").strip(),
            "odometer": str(data.get("orr") or "").strip(),
            "buy_now": data.get("bnp") or 0,
            "bid": data.get("hb") or data.get("la") or 0,
            "seller": str(data.get("scn") or "").strip(),
            "sale_status": str(data.get("ess") or data.get("ts") or "").strip(),
            "doc_type": str(data.get("tgd") or data.get("ts") or "").strip(),
            "url": lot_url,
            "image_url": images[0] if images else "",
            "images": images[:8],
            "from_cache": False,
        }

        await self.set_lot_cached(lot_key, result)
        return result

    async def fetch_photo_bytes(self, urls: list[str]) -> tuple[bytes, str] | None:
        candidates = [
            u.strip()
            for u in (urls or [])
            if isinstance(u, str) and u.strip().startswith(("http://", "https://"))
        ]
        if not candidates:
            return None

        now = time.monotonic()
        for url in candidates[:5]:
            key = hashlib.sha256(url.encode("utf-8")).hexdigest()
            cached = self._photo_cache.get(key)
            if cached and now - cached[0] < self.photo_ttl:
                return cached[1], cached[2]

        timeout = aiohttp.ClientTimeout(total=min(self.timeout, 5.5))
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for url in candidates[:5]:
                try:
                    async with session.get(url, headers=self._headers(url, is_json=False)) as resp:
                        body = await resp.read()
                        ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                        if resp.status == 200 and ctype.startswith("image/") and len(body) > 1024:
                            key = hashlib.sha256(url.encode("utf-8")).hexdigest()
                            self._photo_cache[key] = (now, body, ctype)
                            self._prune_photos()
                            return body, ctype
                except asyncio.TimeoutError:
                    continue
                except Exception:
                    continue
        return None
