from typing import Any
from urllib.parse import quote, quote_plus
from config import CAD_TO_USD

MANDATORY_INSURANCE_FEE = 450     # Обов'язкове страхування ($) — ремонт пошкоджень при доставці
DEFAULT_KLAIPEDA_STORAGE = 0      # Орієнтовна стоянка в Клайпеді ($)
DEFAULT_EXPEDITION = 250          # Експедиція ($)
DEFAULT_TOW_KLAIPEDA_LVIV = 850   # Евакуатор Клайпеда — Львів ($)
DEFAULT_LVIV_KHARKIV = 600        # Доставка авто Львів — Харків ($)
DEFAULT_CERTIFICATION = 200       # Сертифікація (середня) ($)
DEFAULT_PENSION_FUND = 0          # Плата до Пенсійного фонду ($)
DEFAULT_SERVICE_FEE = 500         # Послуги компанії ($)

BODY_TYPE_FIXED_ADDON: dict[str, int] = {
    "standard": 0,
    "crossover": 100,
    "motorcycle": 0,
    "pickup": 0,
    "non_standard": 0,
}

BODY_TYPE_DELIVERY_MULTIPLIER: dict[str, float] = {
    "standard": 1.0,
    "crossover": 1.0,
    "motorcycle": 0.75,
    "pickup": 1.5,
    "non_standard": 2.0,
}

MODEL_EXTRA_SURCHARGES: dict[tuple[str, str], int] = {
    ("HYUNDAI", "SANTA FE"): 200,
}


def get_model_extra_surcharge(brand: str | None, model: str | None) -> int:
    b = (brand or "").strip().upper()
    m = (model or "").strip().upper()
    if not b and not m:
        return 0
    if (b, m) in MODEL_EXTRA_SURCHARGES:
        return MODEL_EXTRA_SURCHARGES[(b, m)]
    for (eb, em), amount in MODEL_EXTRA_SURCHARGES.items():
        if b == eb and em and em in m:
            return amount
    return 0


def calculate_ukraine_turnkey(
    lot_price: int,
    year: int,
    engine_type: str = "gasoline",
    volume_l: float = 2.0,
    region: str = "US",
    currency: str = "USD",
    body_type: str = "standard",
    mandatory_insurance: bool = True,
    klaipeda_storage: int = DEFAULT_KLAIPEDA_STORAGE,
    expedition: int = DEFAULT_EXPEDITION,
    tow_klaipeda_lviv: int = DEFAULT_TOW_KLAIPEDA_LVIV,
    lviv_kharkiv_delivery: int = DEFAULT_LVIV_KHARKIV,
    certification: int = DEFAULT_CERTIFICATION,
    pension_fund: int = DEFAULT_PENSION_FUND,
    service_fee: int = DEFAULT_SERVICE_FEE,
    extra_surcharge: int = 0,
) -> dict[str, Any]:
    raw_price = max(0, int(lot_price))
    price_usd = int(round(raw_price * CAD_TO_USD)) if currency == "CAD" else raw_price

    auction_fee = int(max(450, round(price_usd * 0.085))) if price_usd > 0 else 0

    base_sea_delivery = 1780 if region == "CA" else 1650
    b_type = (body_type or "standard").strip().lower()
    if b_type not in BODY_TYPE_DELIVERY_MULTIPLIER:
        b_type = "standard"

    mult = BODY_TYPE_DELIVERY_MULTIPLIER[b_type]
    fixed_body_addon = BODY_TYPE_FIXED_ADDON.get(b_type, 0)
    extra_total = max(0, int(extra_surcharge or 0))

    scaled_delivery = int(round(base_sea_delivery * mult))
    body_surcharge = max(0, scaled_delivery - base_sea_delivery) + fixed_body_addon
    delivery_klaipeda = scaled_delivery + fixed_body_addon + extra_total

    insurance_fee = MANDATORY_INSURANCE_FEE if mandatory_insurance else 0
    storage_fee = max(0, int(klaipeda_storage or 0))
    expedition_fee = max(0, int(expedition or 0))
    tow_fee = max(0, int(tow_klaipeda_lviv or 0))
    lviv_kharkiv_fee = max(0, int(lviv_kharkiv_delivery or 0))
    cert_fee = max(0, int(certification or 0))
    pf_fee = max(0, int(pension_fund or 0))
    svc_fee = max(0, int(service_fee or 0))

    customs_value = price_usd + auction_fee + 400
    eng = (engine_type or "gasoline").strip().lower()
    vol = max(0.0, float(volume_l or 0.0))
    yr = int(year or 2021)

    if eng == "electric":
        duty = 0
        excise = 0
        vat = 0
    else:
        duty = int(round(customs_value * 0.10))
        age = max(1, min(15, 2026 - yr))
        if eng == "diesel":
            base_rate = 150 if vol > 3.5 else 75
        else:
            base_rate = 100 if vol > 3.0 else 50
        excise = int(round(base_rate * max(1.0, vol) * age))
        vat = int(round((customs_value + duty + excise) * 0.20))

    customs_total = duty + excise + vat
    cert_and_pf = cert_fee + pf_fee

    total = (
        price_usd
        + auction_fee
        + delivery_klaipeda
        + insurance_fee
        + storage_fee
        + expedition_fee
        + tow_fee
        + lviv_kharkiv_fee
        + customs_total
        + cert_and_pf
        + svc_fee
    )

    return {
        "lot_price_orig": raw_price,
        "currency": currency,
        "region": region,
        "body_type": b_type,
        "lot_price": price_usd,
        "auction_fee": auction_fee,
        "delivery": delivery_klaipeda,
        "delivery_klaipeda": delivery_klaipeda,
        "body_surcharge": body_surcharge,
        "extra_surcharge": extra_total,
        "mandatory_insurance": insurance_fee,
        "insurance_photo": insurance_fee,
        "klaipeda_storage": storage_fee,
        "expedition": expedition_fee,
        "tow_klaipeda_lviv": tow_fee,
        "lviv_kharkiv_delivery": lviv_kharkiv_fee,
        "broker": expedition_fee,
        "duty": duty,
        "excise": excise,
        "vat": vat,
        "customs_total": customs_total,
        "certification": cert_fee,
        "pension_fund": pf_fee,
        "cert_pf": cert_and_pf,
        "service_fee": svc_fee,
        "total": total,
    }


def estimate_turnkey_usd(lot: dict[str, Any]) -> int:
    extra = get_model_extra_surcharge(lot.get("brand"), lot.get("model"))
    res = calculate_ukraine_turnkey(
        lot_price=int(lot.get("price", 8000)),
        year=int(lot.get("year", 2020)),
        engine_type=str(lot.get("engine_code", "gasoline")),
        volume_l=float(lot.get("volume", 2.0)),
        region=str(lot.get("region", "US")),
        currency=str(lot.get("currency", "USD")),
        body_type=str(lot.get("body_type", "standard")),
        extra_surcharge=extra,
    )
    return int(res["total"])


def estimate_bidfax_avg_sold(lot: dict[str, Any]) -> tuple[int, int, str]:
    price = int(lot.get("price") or 7000)
    avg_price = int(round(price * 1.12))
    low_price = int(round(avg_price * 0.85))
    high_price = int(round(avg_price * 1.18))
    raw_model = str(lot.get("model") or "")
    search_model = (
        "ROGUE"
        if (str(lot.get("brand", "")).upper() == "NISSAN" and raw_model.upper() == "T33")
        else raw_model
    )
    query = f"{lot.get('brand', '')} {search_model}".strip() or str(lot.get("title", ""))
    bidfax_url = f"https://bidfax.info/?s={quote(query)}"
    return low_price, high_price, bidfax_url


def build_carspy_url(lot: dict[str, Any] | None = None) -> str:
    if not lot:
        return "https://bidfax.info/"
    brand = str(lot.get("brand") or "").strip()
    model = str(lot.get("model") or "").strip()
    if brand.upper() == "NISSAN" and model.upper() == "T33":
        model = "ROGUE"
    query = f"{brand} {model}".strip() or str(lot.get("lot_number") or "").strip()
    return f"https://bidfax.info/?s={quote_plus(query)}" if query else "https://bidfax.info/"