import os

from dotenv import load_dotenv

load_dotenv()


def _str(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_str(name) or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(_str(name) or default)
    except ValueError:
        return default


BOT_TOKEN = _str("BOT_TOKEN")
MANAGER_USERNAME = _str("MANAGER_USERNAME", "AutoShine_service").lstrip("@").strip()
PARTNER_USERNAME = _str("PARTNER_USERNAME", "an06s").lstrip("@").strip()
MY_USERNAME = _str("MY_USERNAME", "codelinecreator").lstrip("@").strip()
ADMIN_ID = _int("ADMIN_ID", 0)
CAD_TO_USD = _float("CAD_TO_USD", 0.72)

DB_PATH = _str("DB_PATH", "bot.db")
LOT_CACHE_TTL = _int("LOT_CACHE_TTL", 3600)
PHOTO_CACHE_TTL = _int("PHOTO_CACHE_TTL", 86400)
HTTP_TIMEOUT = _float("HTTP_TIMEOUT", 6.0)
SEARCH_TIMEOUT = _float("SEARCH_TIMEOUT", 12.0)

# Скільки лотів мінімум намагаємось показати і скільки максимум відправляємо
MIN_LOTS = 3
MAX_LOTS = _int("MAX_LOTS", 5)

NOTIFY_USERNAMES: set[str] = {
    u.lower()
    for u in (MANAGER_USERNAME, PARTNER_USERNAME, MY_USERNAME)
    if u
}

# Додаткові ID менеджерів: NOTIFY_IDS=12345,67890
NOTIFY_IDS: set[int] = {
    int(x)
    for x in _str("NOTIFY_IDS").replace(",", " ").split()
    if x.lstrip("-").isdigit()
}

# Єдиний довідник майданчиків (порядок = порядок кнопок: США зверху, Канада знизу)
AUCTION_SITES: dict[str, dict[str, str]] = {
    "copart_us": {
        "label": "🇺🇸 Copart США",
        "domain": "www.copart.com",
        "currency": "USD",
        "region": "US",
        "source": "copart",
        "search_url": "https://www.copart.com/lotSearchResults/?free=true&query=",
        "lot_url": "https://www.copart.com/lot/",
    },
    "iaai_us": {
        "label": "🇺🇸 IAAI США",
        "domain": "www.iaai.com",
        "currency": "USD",
        "region": "US",
        "source": "iaai",
        "search_url": "https://www.iaai.com/Search?q=",
        "lot_url": "https://www.iaai.com/VehicleDetail/",
    },
    "copart_ca": {
        "label": "🇨🇦 Copart Канада",
        "domain": "www.copart.ca",
        "currency": "CAD",
        "region": "CA",
        "source": "copart",
        "search_url": "https://www.copart.ca/lotSearchResults/?free=true&query=",
        "lot_url": "https://www.copart.ca/lot/",
    },
    "iaai_ca": {
        "label": "🇨🇦 IAAI Канада",
        "domain": "ca.iaai.com",
        "currency": "CAD",
        "region": "CA",
        "source": "iaai",
        "search_url": "https://ca.iaai.com/Search?q=",
        "lot_url": "https://ca.iaai.com/VehicleDetail/",
    },
}
