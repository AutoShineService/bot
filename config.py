import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
MANAGER_USERNAME = os.getenv("MANAGER_USERNAME", "AutoShine_service").lstrip("@").strip()
PARTNER_USERNAME = os.getenv("PARTNER_USERNAME", "an06s").lstrip("@").strip()
MY_USERNAME = os.getenv("MY_USERNAME", "codelinecreator").lstrip("@").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or "0")
CAD_TO_USD = float(os.getenv("CAD_TO_USD", "0.72") or "0.72")

NOTIFY_USERNAMES: set[str] = {
    u.lower()
    for u in (
        MANAGER_USERNAME,
        PARTNER_USERNAME,
        MY_USERNAME,
    )
    if u
}

NOTIFY_IDS: set[int] = set()
