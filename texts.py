from typing import Any
from keyboards import AUCTION_LABELS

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

MANAGER_TEXT = (
    "👨‍💼 <b>Зв'язок з менеджером AutoShine Import</b>\n\n"
    "Підкажемо по реальному стану авто, пошкодженнях, термінах доставки та точній сумі під ключ в Україні.\n"
    "Натисніть кнопку нижче або надішліть свій запит — менеджер усе перевірить та відповість."
)


def _fmt_money(amount: int | float) -> str:
    return f"{int(round(amount)):,}".replace(",", " ")


def build_filter_summary(filters: dict[str, Any]) -> str:
    auc = AUCTION_LABELS.get(filters.get("auction", ""), filters.get("auction", "США"))
    brand = filters.get("brand", "Будь-яка марка")
    model = filters.get("model")
    model_str = "" if not model or model == "ANY" else f" {model}"
    year_lbl = filters.get("year_label")
    year_str = f", {year_lbl}" if year_lbl and year_lbl != "ANY" else ""
    price_max = filters.get("price_max")
    cur = "CAD" if str(filters.get("auction", "")).endswith("_CA") else "$"
    price_str = f", до {_fmt_money(price_max)} {cur}" if price_max else ""
    return f"{brand}{model_str} ({auc}{year_str}{price_str})"


def format_rich_lot_card(lot: dict[str, Any], turnkey_usd: int) -> str:
    auc_label = AUCTION_LABELS.get(lot.get("auction", ""), lot.get("auction", "Аукціон"))
    cur_sym = "CAD" if lot.get("currency") == "CAD" else "$"
    price = _fmt_money(lot.get("price", 0))
    mileage_mi = int(lot.get("mileage") or 0)
    mileage_km = int(round(mileage_mi * 1.609))
    mileage_str = (
        f"{_fmt_money(mileage_mi)} миль (~{_fmt_money(mileage_km)} км)"
        if mileage_mi > 0
        else "Уточнюється"
    )

    drive_map = {
        "AWD": "Повний (AWD)",
        "4WD": "Повний (4WD)",
        "FWD": "Передній (FWD)",
        "RWD": "Задній (RWD)",
    }
    drive_raw = str(lot.get("drive") or "").upper()
    drive_str = drive_map.get(drive_raw, drive_raw or "Уточнюється")

    eng = lot.get("engine") or "Бензин"
    vol = float(lot.get("volume") or 0)
    eng_str = "Електро" if lot.get("engine_code") == "electric" else f"{eng} ({vol:.1f} л)"

    run_status = "✅ Заводиться і їде (Run & Drive)" if lot.get("run_and_drive") else "⚠️ Потребує перевірки ходу"
    sale_date = lot.get("auction_date") or "Найближчі торги"

    return (
        f"🚘 <b>{lot.get('year', '')} {lot.get('title', 'Автомобіль')}</b>\n"
        f"🏛 <b>Майданчик:</b> {auc_label} · Лот <code>{lot.get('lot_number', '—')}</code>\n"
        f"💵 <b>Поточна ціна на торгах:</b> <b>{price} {cur_sym}</b>\n"
        f"🇺🇦 <b>Орієнтовно «під ключ» в Україні:</b> <b>~{_fmt_money(turnkey_usd)} $</b>\n"
        f"<i>(включено доставку, розмитнення, брокера та сертифікацію; без вартості ремонту)</i>\n\n"
        f"📅 <b>Коли торги:</b> {sale_date}\n"
        f"🛣 <b>Пробіг:</b> {mileage_str}\n"
        f"⚙️ <b>Двигун та привід:</b> {eng_str} · {drive_str}\n"
        f"🔧 <b>Пошкодження:</b> {lot.get('damage') or 'Вказано в картці лоту'}\n"
        f"🚦 <b>Стан:</b> {run_status}\n"
        f"📍 <b>Локація:</b> {lot.get('location') or 'США / Канада'}\n"
        f"🔑 <b>VIN:</b> <code>{lot.get('vin') or 'За запитом'}</code>"
    )


def format_calc_breakdown(title: str, calc: dict[str, Any]) -> str:
    lot_usd = calc.get("lot_price_usd", calc.get("lot_price", calc.get("lot_usd", 0)))
    auction_fee = calc.get("auction_fee", 0)
    delivery_klaipeda = calc.get("delivery_klaipeda", calc.get("delivery", calc.get("shipping", 0)))
    body_surcharge = calc.get("body_surcharge", 0)
    extra_surcharge = calc.get("extra_surcharge", 0)
    mandatory_insurance = calc.get("mandatory_insurance", calc.get("insurance_photo", 0))
    klaipeda_storage = calc.get("klaipeda_storage", 0)
    expedition = calc.get("expedition", calc.get("broker", calc.get("broker_cert", 0)))
    tow_klaipeda_lviv = calc.get("tow_klaipeda_lviv", 0)
    lviv_kharkiv_delivery = calc.get("lviv_kharkiv_delivery", 0)
    customs_total = calc.get("customs_total", calc.get("customs", 0))
    duty = calc.get("duty", 0)
    excise = calc.get("excise", 0)
    vat = calc.get("vat", 0)
    certification = calc.get("certification", 0)
    pension_fund = calc.get("pension_fund", 0)
    service_fee = calc.get("service_fee", 0)
    total = calc.get("total", 0)

    lines = [
        "🧮 <b>Детальний розрахунок «під ключ»</b>",
        f"🚘 <b>Авто:</b> {title}",
        "",
        f"• <b>Фінальна ставка:</b> {_fmt_money(lot_usd)} $",
        f"• <b>Збір аукціону:</b> {_fmt_money(auction_fee)} $",
        f"• <b>Доставка до Klaipėda:</b> {_fmt_money(delivery_klaipeda)} $",
    ]
    if body_surcharge:
        lines.append(f"  └ <i>доплата за габарити:</i> {_fmt_money(body_surcharge)} $")
    if extra_surcharge:
        lines.append(f"  └ <i>додаткові платежі:</i> {_fmt_money(extra_surcharge)} $")
    if mandatory_insurance:
        lines.append(f"• <b>Обов'язкове страхування:</b> {_fmt_money(mandatory_insurance)} $")
        lines.append("  └ <i>ремонт пошкоджень при доставці за рахунок страхування</i>")
    if klaipeda_storage:
        lines.append(f"• <b>Орієнтовна стоянка в Клайпеді:</b> {_fmt_money(klaipeda_storage)} $")
    if expedition:
        lines.append(f"• <b>Експедиція та супровід:</b> {_fmt_money(expedition)} $")
    if tow_klaipeda_lviv:
        lines.append(f"• <b>Евакуатор Клайпеда — Львів:</b> {_fmt_money(tow_klaipeda_lviv)} $")
    if lviv_kharkiv_delivery:
        lines.append(f"• <b>Доставка авто Львів — Харків:</b> {_fmt_money(lviv_kharkiv_delivery)} $")
    if customs_total or duty or excise or vat:
        lines.append(f"• <b>Розмитнення у 2026 році:</b> {_fmt_money(customs_total or (duty + excise + vat))} $")
        lines.append(
            f"  └ <i>мито {_fmt_money(duty)} $ · акциз {_fmt_money(excise)} $ · ПДВ {_fmt_money(vat)} $</i>"
        )
    if certification:
        lines.append(f"• <b>Сертифікація (середня):</b> {_fmt_money(certification)} $")
    if pension_fund:
        lines.append(f"• <b>Плата до Пенсійного фонду:</b> {_fmt_money(pension_fund)} $")
    if service_fee:
        lines.append(f"• <b>Послуги компанії:</b> {_fmt_money(service_fee)} $")
    lines.extend(
        [
            "",
            f"💰 <b>Загальна вартість (орієнтовно): ~{_fmt_money(total)} $</b>",
            "<i>Примітка: розрахунок попередній і не враховує поточний ремонт після аукціону. Точний кошторис під конкретний лот уточнить менеджер.</i>",
        ]
    )
    return "\n".join(lines)
