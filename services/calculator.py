from typing import Any
from urllib.parse import quote_plus

from config import CAD_TO_USD


def build_bidfax_car_search_url(lot: dict[str, Any]) -> str:
    year = str(lot.get("year") or "").strip()
    brand = str(lot.get("brand") or "").strip().upper()
    model = str(lot.get("model") or "").strip().upper()
    if brand == "NISSAN" and model == "T33":
        model = "ROGUE"
    if model == "ANY":
        model = ""
    q = " ".join(p for p in (year, brand, model) if p).strip()
    return f"https://bidfax.info/?s={quote_plus(q)}" if q else "https://bidfax.info/"


def calculate_ukraine_turnkey(
    lot_price: int,
    year: int,
    engine_type: str = "gasoline",
    volume_l: float = 2.0,
    region: str = "US",
    currency: str = "USD",
) -> dict[str, int]:
    rate = CAD_TO_USD if currency.upper() == "CAD" else 1.0
    price_usd = int(round(lot_price * rate)) if currency.upper() == "CAD" else int(lot_price)

    auction_fee = max(450, int(round(price_usd * 0.08 + 350)))
    shipping = 1650 if region.upper() == "US" else 1950
    broker_cert = 1150

    if engine_type == "electric":
        duty = 0
        excise = max(100, int(round(price_usd * 0.01)))
        vat = 0
    else:
        duty = int(round(price_usd * 0.10))
        age = max(1, min(15, 2026 - int(year)))
        base_rate = 50.0 if volume_l <= 3.0 else 100.0
        excise = int(round(base_rate * float(volume_l) * age))
        vat = int(round((price_usd + auction_fee + duty + excise) * 0.20))

    customs_total = duty + excise + vat
    total = price_usd + auction_fee + shipping + broker_cert + customs_total
    return {
        "lot_price_usd": price_usd,
        "auction_fee": auction_fee,
        "shipping": shipping,
        "broker_cert": broker_cert,
        "customs_total": customs_total,
        "duty": duty,
        "excise": excise,
        "vat": vat,
        "total": total,
    }


def estimate_turnkey_usd(lot: dict[str, Any]) -> int:
    calc = calculate_ukraine_turnkey(
        lot_price=int(lot.get("price") or 8000),
        year=int(lot.get("year") or 2021),
        engine_type=str(
            lot.get("engine_code")
            or ("electric" if str(lot.get("brand") or "").upper() == "TESLA" else "gasoline")
        ),
        volume_l=float(lot.get("volume") or 2.0),
        region=str(lot.get("region") or "US"),
        currency=str(lot.get("currency") or "USD"),
    )
    return int(calc["total"])


def estimate_bidfax_avg_sold(lot: dict[str, Any]) -> tuple[int, int, str]:
    base = int(lot.get("price") or 10000)
    low_p = max(1500, int(round(base * 0.88)))
    high_p = max(low_p + 1000, int(round(base * 1.24)))
    url = build_bidfax_car_search_url(lot)
    return low_p, high_p, url
