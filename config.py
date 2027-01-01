import os

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN в переменных окружения (Environment)!")

MANAGER_USERNAME = os.getenv("MANAGER_USERNAME", "AutoShineImport").strip().lstrip("@")
DATABASE_PATH = os.getenv("DATABASE_PATH", "bot.db").strip()
DB_PATH = DATABASE_PATH

ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or "0")

NOTIFY_IDS: set[int] = {
    int(x.strip())
    for x in os.getenv("NOTIFY_IDS", "").split(",")
    if x.strip().isdigit()
}
if ADMIN_ID:
    NOTIFY_IDS.add(ADMIN_ID)

NOTIFY_USERNAMES: set[str] = {
    x.strip().lstrip("@").lower()
    for x in os.getenv("NOTIFY_USERNAMES", MANAGER_USERNAME).split(",")
    if x.strip()
}

MIN_LOTS = int(os.getenv("MIN_LOTS", "2"))
MAX_LOTS = int(os.getenv("MAX_LOTS", "5"))

HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "10.0"))
SEARCH_TIMEOUT = float(os.getenv("SEARCH_TIMEOUT", "12.0"))
LOT_CACHE_TTL = int(os.getenv("LOT_CACHE_TTL", "900"))
PHOTO_CACHE_TTL = int(os.getenv("PHOTO_CACHE_TTL", "1800"))

CAD_TO_USD = float(os.getenv("CAD_TO_USD", "0.73"))

AUCTION_SITES: dict[str, dict[str, str]] = {
    "copart_us": {
        "label": "🇺🇸 Copart США",
        "domain": "www.copart.com",
        "source": "copart",
        "region": "US",
        "currency": "USD",
        "search_url": "https://www.copart.com/lotSearchResults/?free=true&query=",
        "lot_url": "https://www.copart.com/lot/",
    },
    "iaai_us": {
        "label": "🇺🇸 IAAI США",
        "domain": "www.iaai.com",
        "source": "iaai",
        "region": "US",
        "currency": "USD",
        "search_url": "https://www.iaai.com/Search?url=",
        "lot_url": "https://www.iaai.com/VehicleDetail/",
    },
    "copart_ca": {
        "label": "🇨🇦 Copart Канада",
        "domain": "www.copart.ca",
        "source": "copart",
        "region": "CA",
        "currency": "CAD",
        "search_url": "https://www.copart.ca/lotSearchResults/?free=true&query=",
        "lot_url": "https://www.copart.ca/lot/",
    },
    "iaai_ca": {
        "label": "🇨🇦 IAAI Канада",
        "domain": "ca.iaai.com",
        "source": "iaai",
        "region": "CA",
        "currency": "CAD",
        "search_url": "https://ca.iaai.com/Search?url=",
        "lot_url": "https://ca.iaai.com/VehicleDetail/",
    },
}
