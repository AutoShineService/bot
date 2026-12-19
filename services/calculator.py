from datetime import datetime
from typing import Any
from urllib.parse import quote_plus

from config import CAD_TO_USD


def build_bidfax_url(lot: dict[str, Any]) -> str:
    """Посилання на пошук у Bidfax: за номером лоту, а якщо його немає — за назвою авто."""
    query = str(lot.get("lot_number") or "").strip()
    if not query:
        query = " ".join(
            str(p) for p in (lot.get("year") or "", lot.get("make") or "", lot.get("model") or "") if p
        ).strip() or str(lot.get("title") or "").strip()
    if not query:
        return "https://en.bidfax.info/"
    return f"https://en.bidfax.info/?search={quote_plus(query)}"


def lot_price(lot: dict[str, Any]) -> int:
    """Ціна лоту у валюті аукціону (поточна ставка, а якщо її немає — Buy Now)."""
    for key in ("price", "bid", "buy_now"):
        try:
            value = int(lot.get(key) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    return 0


def calculate_ukraine_turnkey(
    lot_price: int,
    year: int,
    engine_type: str = "gasoline",
    volume_l: float | None = 2.0,
    region: str = "US",
    currency: str = "USD",
) -> dict[str, int]:
    is_cad = currency.upper() == "CAD"
    price_usd = int(round(lot_price * CAD_TO_USD)) if is_cad else int(lot_price)

    auction_fee = max(450, int(round(price_usd * 0.08 + 350)))
    shipping = 1650 if region.upper() == "US" else 1950
    broker_cert = 1150

    if engine_type == "electric":
        duty = 0
        excise = max(100, int(round(price_usd * 0.01)))
        vat = 0
    else:
        volume = float(volume_l or 2.0)
        duty = int(round(price_usd * 0.10))
        age = max(1, min(15, datetime.now().year - int(year or datetime.now().year - 5)))
        base_rate = 50.0 if volume <= 3.0 else 100.0
        excise = int(round(base_rate * volume * age))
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


def calculate_for_lot(lot: dict[str, Any]) -> dict[str, int] | None:
    """Повний розрахунок для лоту. None — якщо ціна невідома (ставок ще немає)."""
    price = lot_price(lot)
    if price <= 0:
        return None
    is_electric = lot.get("fuel") == "electric"
    try:
        year = int(lot.get("year") or 0)
    except (TypeError, ValueError):
        year = 0
    return calculate_ukraine_turnkey(
        lot_price=price,
        year=year or datetime.now().year - 5,
        engine_type="electric" if is_electric else "gasoline",
        volume_l=lot.get("volume") or 2.0,
        region=str(lot.get("region") or "US"),
        currency=str(lot.get("currency") or "USD"),
    )


def estimate_turnkey_usd(lot: dict[str, Any]) -> int | None:
    calc = calculate_for_lot(lot)
    return int(calc["total"]) if calc else None
