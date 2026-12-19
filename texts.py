import html
from datetime import datetime, timezone
from typing import Any

from config import AUCTION_SITES
from keyboards import OPTION_LABELS

TOTAL_STEPS = 11

WELCOME_TEXT = (
    "👋 <b>Вітаємо в AutoShine Import!</b>\n\n"
    "Допоможемо знайти, перевірити та привезти авто зі <b>США 🇺🇸</b> або <b>Канади 🇨🇦</b> під ключ в Україну.\n\n"
    "<b>Що вміє бот:</b>\n"
    "• 🚗 <b>Шукати авто</b> — підбір лотів на Copart та IAAI за вашими параметрами.\n"
    "• 🧮 <b>Калькулятор розмитнення</b> — швидкий прорахунок доставки, податків та фінальної ціни в Україні.\n"
    "• 🔍 <b>Перевірка VIN / Лоту</b> — інформація по конкретному автомобілю.\n"
    "• ⭐ <b>Обране</b> — збережені варіанти, щоб не загубити.\n\n"
    "Оберіть потрібний розділ у меню нижче 👇"
)

HOW_IT_WORKS_TEXT = (
    "ℹ️ <b>Як ми працюємо — 5 простих кроків:</b>\n\n"
    "1️⃣ <b>Підбір авто:</b> обираєте марку, модель, рік та бюджет у боті або залишаєте запит менеджеру.\n"
    "2️⃣ <b>Перевірка перед торгами:</b> дивимось історію авто (Carfax / AutoCheck), реальні пошкодження та попередні продажі.\n"
    "3️⃣ <b>Викуп на аукціоні:</b> беремо участь у торгах у межах погодженої з вами максимальної ставки.\n"
    "4️⃣ <b>Доставка та розмитнення:</b> організовуємо перевезення в Україну, супровід брокера, митне оформлення та сертифікацію.\n"
    "5️⃣ <b>Передача авто:</b> отримуєте готовий автомобіль з повним пакетом документів для постановки на облік."
)

HELP_TEXT = (
    "<b>Команди бота:</b>\n"
    "/start — головне меню\n"
    "/lot <code>номер</code> — картка лоту Copart\n"
    "/watch <code>запит</code> — зберегти запит\n"
    "/unwatch <code>номер</code> — видалити збережений запит\n"
    "/cancel — скасувати поточну дію\n\n"
    "Також можна просто надіслати VIN (17 символів) — покажу посилання на історію авто."
)

GENERIC_ERROR_TEXT = "⚠️ Щось пішло не так. Спробуйте ще раз або зверніться до менеджера."

DAMAGE_UA = {
    "FRONT END": "Передня частина",
    "REAR END": "Задня частина",
    "SIDE": "Бік",
    "LEFT SIDE": "Лівий бік",
    "RIGHT SIDE": "Правий бік",
    "ALL OVER": "По всьому кузову",
    "MECHANICAL": "Механічні пошкодження",
    "MINOR DENT/SCRATCHES": "Дрібні вм'ятини / подряпини",
    "NORMAL WEAR": "Звичайний знос",
    "HAIL": "Град",
    "WATER/FLOOD": "Затоплення",
    "BURN": "Вогонь",
    "BURN - ENGINE": "Вогонь (двигун)",
    "VANDALISM": "Вандалізм",
    "ROLLOVER": "Перекидання",
    "UNDERCARRIAGE": "Днище",
    "TOP/ROOF": "Дах",
    "STRIPPED": "Роздягнене авто",
}

FUEL_LABELS = {"gasoline": "Бензин", "hybrid": "Гібрид", "diesel": "Дизель", "electric": "Електро"}
DRIVE_LABELS = {"AWD": "Повний (AWD/4WD)", "FWD": "Передній (FWD)", "RWD": "Задній (RWD)"}
TRANS_LABELS = {"AT": "Автомат", "MT": "Механіка"}


def _fmt_money(amount: int | float) -> str:
    return f"{int(round(amount)):,}".replace(",", " ")


def _money_cur(amount: int | float, currency: str) -> str:
    return f"{_fmt_money(amount)} {'CAD' if currency == 'CAD' else '$'}"


def plural_variants(n: int) -> str:
    if 11 <= n % 100 <= 14:
        return "варіантів"
    if n % 10 == 1:
        return "варіант"
    if 2 <= n % 10 <= 4:
        return "варіанти"
    return "варіантів"


def step_text(step_number: int, text: str) -> str:
    return f"<b>Крок {step_number}/{TOTAL_STEPS}.</b> {text}"


# ------------------------------------------------------------ підсумок пошуку

def _opt(field: str, value: Any) -> str:
    value = str(value or "ANY")
    labels = OPTION_LABELS.get(field, {})
    if value in labels:
        return labels[value]
    if field == "bn" and value.isdigit():
        return f"До {_fmt_money(int(value))} $"
    return value


def car_label_from(filters: dict[str, Any]) -> str:
    parts = [str(filters.get(k) or "") for k in ("make", "model") if str(filters.get(k) or "ANY") != "ANY"]
    return " ".join(parts) or "авто"


def human_summary(filters: dict[str, Any]) -> str:
    esc = html.escape
    site_label = AUCTION_SITES.get(str(filters.get("site")), {}).get("label", "—")
    car = car_label_from(filters)
    car = "Будь-яка марка" if car == "авто" else car
    year = filters.get("year") or "ANY"
    year_text = "будь-який рік" if year == "ANY" else str(year)
    is_ev = filters.get("fuel") == "ev"
    volume = "—" if is_ev else _opt("vol", filters.get("volume"))
    mileage = _opt("mile", filters.get("mileage"))
    if mileage.startswith("До"):
        mileage = "до" + mileage[2:]

    return (
        f"• Майданчик: <b>{esc(site_label)}</b>\n"
        f"• Авто: <b>{esc(car)}</b> ({esc(year_text)})\n"
        f"• Паливо / Об'єм: <b>{_opt('fuel', filters.get('fuel'))}</b> / <b>{volume}</b>\n"
        f"• Привід / КПП: <b>{_opt('drive', filters.get('drive'))}</b> / <b>{_opt('trans', filters.get('transmission'))}</b>\n"
        f"• Пробіг: <b>{mileage}</b>\n"
        f"• День аукціону: <b>{_opt('day', filters.get('auction_day'))}</b>\n"
        f"• Бюджет: <b>{_opt('bn', filters.get('budget'))}</b>"
    )


# ------------------------------------------------------------ картка лоту

def format_lot_card(lot: dict[str, Any], turnkey_usd: int | None = None) -> str:
    esc = html.escape
    currency = str(lot.get("currency") or "USD")
    bid = int(lot.get("bid") or 0)
    buy_now = int(lot.get("buy_now") or 0)

    if bid > 0:
        price_line = f"💵 <b>Поточна ціна на торгах:</b> <b>{_money_cur(bid, currency)}</b>"
        if buy_now > 0:
            price_line += f" · Buy Now: {_money_cur(buy_now, currency)}"
    elif buy_now > 0:
        price_line = f"💵 <b>Ціна Buy Now:</b> <b>{_money_cur(buy_now, currency)}</b>"
    else:
        price_line = "💵 <b>Ціна:</b> уточнюється (ставок ще немає)"

    if turnkey_usd:
        turnkey_line = (
            f"🇺🇦 <b>Орієнтовно «під ключ» в Україні:</b> <b>~{_fmt_money(turnkey_usd)} $</b>\n"
            "<i>(доставка, розмитнення, брокер і сертифікація; без вартості ремонту)</i>"
        )
    else:
        turnkey_line = "🇺🇦 <b>Під ключ в Україні:</b> розрахує менеджер після уточнення ціни"

    bidfax_avg = lot.get("bidfax_avg")
    bidfax_line = (
        f"\n📊 <b>Середня ціна продажу (Bidfax):</b> ~{_fmt_money(bidfax_avg)} $" if bidfax_avg else ""
    )

    ts = lot.get("sale_ts")
    if ts:
        sale_date = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%d.%m.%Y")
    else:
        sale_date = "Найближчі торги"

    miles = int(lot.get("mileage_mi") or 0)
    mileage = f"{_fmt_money(miles)} миль (~{_fmt_money(miles * 1.609)} км)" if miles > 0 else "Уточнюється"

    fuel = str(lot.get("fuel") or "")
    parts: list[str] = []
    if fuel:
        fuel_text = FUEL_LABELS.get(fuel, fuel)
        volume = lot.get("volume")
        if volume and fuel != "electric":
            fuel_text += f" ({float(volume):.1f} л)"
        parts.append(fuel_text)
    if lot.get("drive"):
        parts.append(DRIVE_LABELS.get(lot["drive"], lot["drive"]))
    if lot.get("transmission"):
        parts.append(TRANS_LABELS.get(lot["transmission"], lot["transmission"]))
    engine_line = " · ".join(parts) or "Уточнюється"

    damage_raw = str(lot.get("damage") or "").strip()
    damage = DAMAGE_UA.get(damage_raw.upper(), damage_raw.title()) if damage_raw else "Вказано в картці лоту"

    if lot.get("run_and_drive"):
        state = "✅ Заводиться і їде (Run & Drive)"
    elif lot.get("condition"):
        state = "⚠️ Потребує перевірки ходу"
    else:
        state = "Уточнюється в картці лоту"

    number = esc(str(lot.get("lot_number") or "—"))
    vin = esc(str(lot.get("vin") or "")) or "За запитом"

    return (
        f"🚘 <b>{esc(str(lot.get('title') or 'Автомобіль'))}</b>\n"
        f"🏛 <b>Майданчик:</b> {esc(str(lot.get('auction') or 'Аукціон'))} · Лот <code>{number}</code>\n"
        f"{price_line}\n"
        f"{turnkey_line}{bidfax_line}\n\n"
        f"📅 <b>Коли торги:</b> {sale_date}\n"
        f"🛣 <b>Пробіг:</b> {mileage}\n"
        f"⚙️ <b>Двигун та привід:</b> {esc(engine_line)}\n"
        f"🔧 <b>Пошкодження:</b> {esc(damage)}\n"
        f"🚦 <b>Стан:</b> {state}\n"
        f"📍 <b>Локація:</b> {esc(str(lot.get('location') or 'США / Канада'))}\n"
        f"🔑 <b>VIN:</b> <code>{vin}</code>"
    )


# ------------------------------------------------------------ детальний розрахунок

def format_calc_breakdown(title: str, calc: dict[str, Any]) -> str:
    lot_usd = calc.get("lot_price_usd", 0)
    auction_fee = calc.get("auction_fee", 0)
    shipping = calc.get("shipping", 0)
    broker = calc.get("broker_cert", 0)
    duty = calc.get("duty", 0)
    excise = calc.get("excise", 0)
    vat = calc.get("vat", 0)
    customs_total = calc.get("customs_total", duty + excise + vat)
    total = calc.get("total", 0)

    lines = [
        "🧮 <b>Детальний розрахунок «під ключ»</b>",
        f"🚘 <b>Авто:</b> {html.escape(title)}",
        "",
        f"• <b>Ставка на лот:</b> {_fmt_money(lot_usd)} $",
        f"• <b>Збір аукціону:</b> {_fmt_money(auction_fee)} $",
        f"• <b>Доставка до України:</b> {_fmt_money(shipping)} $",
        f"• <b>Брокер, сертифікація, супровід:</b> {_fmt_money(broker)} $",
        f"• <b>Розмитнення у {datetime.now().year} році:</b> {_fmt_money(customs_total)} $",
        f"  └ <i>мито {_fmt_money(duty)} $ · акциз {_fmt_money(excise)} $ · ПДВ {_fmt_money(vat)} $</i>",
        "",
        f"💰 <b>Загальна вартість (орієнтовно): ~{_fmt_money(total)} $</b>",
        "<i>Розрахунок попередній і не враховує ремонт після аукціону. "
        "Точний кошторис по лоту уточнить менеджер.</i>",
    ]
    return "\n".join(lines)
