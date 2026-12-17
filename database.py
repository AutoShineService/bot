import json
import sqlite3
from datetime import datetime
from typing import Any

DB_PATH = "autoshine.db"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                created_at TEXT,
                last_active TEXT,
                searches_count INTEGER DEFAULT 0,
                last_query TEXT
            );

            CREATE TABLE IF NOT EXISTS lots (
                lot_number TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                brand TEXT NOT NULL,
                model TEXT NOT NULL,
                year INTEGER NOT NULL,
                auction TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'US',
                currency TEXT NOT NULL DEFAULT 'USD',
                price INTEGER NOT NULL,
                market_price INTEGER NOT NULL,
                seller TEXT,
                prev_auctions TEXT,
                auction_date TEXT,
                mileage INTEGER NOT NULL,
                damage TEXT,
                location TEXT,
                vin TEXT,
                engine TEXT,
                engine_code TEXT,
                volume REAL,
                drive TEXT,
                run_and_drive INTEGER DEFAULT 1,
                photo TEXT,
                tg_file_id TEXT,
                url TEXT,
                updated_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_lots_search
            ON lots (auction, brand, model, year, price, mileage);

            CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                filters_json TEXT NOT NULL,
                summary TEXT NOT NULL,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS favorites (
                user_id INTEGER NOT NULL,
                lot_number TEXT NOT NULL,
                created_at TEXT,
                PRIMARY KEY (user_id, lot_number)
            );
            """
        )
        # Мягкая миграция колонок, если база уже существовала
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }
        if "last_active" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN last_active TEXT")
        if "searches_count" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN searches_count INTEGER DEFAULT 0")
        if "last_query" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN last_query TEXT")


def register_user(user_id: int, username: str | None, full_name: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    clean_username = (username or "").lstrip("@").strip()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, username, full_name, created_at, last_active, searches_count)
            VALUES (?, ?, ?, ?, ?, 0)
            ON CONFLICT(user_id) DO UPDATE SET
                username = CASE WHEN excluded.username != '' THEN excluded.username ELSE users.username END,
                full_name = CASE WHEN excluded.full_name != '' THEN excluded.full_name ELSE users.full_name END,
                last_active = excluded.last_active
            """,
            (user_id, clean_username, full_name, now, now),
        )


def log_user_search(user_id: int, summary: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        conn.execute(
            """
            UPDATE users
            SET searches_count = COALESCE(searches_count, 0) + 1,
                last_query = ?,
                last_active = ?
            WHERE user_id = ?
            """,
            (summary, now, user_id),
        )


def get_recipient_ids_by_usernames(usernames: set[str], extra_admin_id: int = 0) -> list[int]:
    ids: set[int] = set()
    if extra_admin_id:
        ids.add(int(extra_admin_id))
    clean = [u.lstrip("@").strip().lower() for u in usernames if u]
    if clean:
        placeholders = ",".join("?" for _ in clean)
        with _connect() as conn:
            rows = conn.execute(
                f"SELECT user_id FROM users WHERE LOWER(username) IN ({placeholders})",
                clean,
            ).fetchall()
            for r in rows:
                ids.add(int(r["user_id"]))
    return list(ids)


def get_all_user_ids() -> list[int]:
    with _connect() as conn:
        rows = conn.execute("SELECT user_id FROM users ORDER BY last_active DESC").fetchall()
    return [int(r["user_id"]) for r in rows]


def get_recent_users(limit: int = 30) -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT user_id, username, full_name, created_at, last_active, searches_count, last_query
            FROM users
            ORDER BY COALESCE(last_active, created_at) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_favorites_overview(limit_lots: int = 15) -> list[dict[str, Any]]:
    """
    Возвращает список лотов, которые есть в favorites, вместе со списком пользователей,
    которые их добавили.
    """
    with _connect() as conn:
        lot_rows = conn.execute(
            """
            SELECT
                f.lot_number,
                COUNT(f.user_id) AS fav_count,
                MAX(f.created_at) AS last_fav_at,
                l.year,
                l.title,
                l.price,
                l.currency,
                l.url
            FROM favorites f
            LEFT JOIN lots l ON l.lot_number = f.lot_number
            GROUP BY f.lot_number
            ORDER BY last_fav_at DESC
            LIMIT ?
            """,
            (limit_lots,),
        ).fetchall()

        result: list[dict[str, Any]] = []
        for lr in lot_rows:
            lot_num = str(lr["lot_number"])
            user_rows = conn.execute(
                """
                SELECT u.user_id, u.username, u.full_name, f.created_at
                FROM favorites f
                LEFT JOIN users u ON u.user_id = f.user_id
                WHERE f.lot_number = ?
                ORDER BY f.created_at DESC
                """,
                (lot_num,),
            ).fetchall()

            item = dict(lr)
            item["users"] = [dict(ur) for ur in user_rows]
            result.append(item)

    return result


def upsert_lots(lots: list[dict[str, Any]]) -> None:
    if not lots:
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        for item in lots:
            conn.execute(
                """
                INSERT INTO lots (
                    lot_number, title, brand, model, year, auction, region, currency,
                    price, market_price, seller, prev_auctions, auction_date, mileage,
                    damage, location, vin, engine, engine_code, volume, drive,
                    run_and_drive, photo, url, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(lot_number) DO UPDATE SET
                    price = excluded.price,
                    market_price = excluded.market_price,
                    auction_date = excluded.auction_date,
                    region = excluded.region,
                    currency = excluded.currency,
                    photo = COALESCE(NULLIF(excluded.photo, ''), lots.photo),
                    url = excluded.url,
                    updated_at = excluded.updated_at
                """,
                (
                    str(item["lot_number"]),
                    item["title"],
                    item["brand"].upper(),
                    item["model"].upper(),
                    int(item["year"]),
                    item["auction"],
                    item.get("region", "US"),
                    item.get("currency", "USD"),
                    int(item["price"]),
                    int(item.get("market_price") or int(item["price"] * 1.75)),
                    item.get("seller", "Страхова компанія"),
                    item.get("prev_auctions", "Вперше на торгах"),
                    item.get("auction_date", "Найближчим часом"),
                    int(item.get("mileage", 50000)),
                    item.get("damage", "FRONT END"),
                    item.get("location", "USA"),
                    item.get("vin", "За запитом"),
                    item.get("engine", "Бензин"),
                    item.get("engine_code", "gasoline"),
                    float(item.get("volume", 2.0)),
                    item.get("drive", "FWD").upper(),
                    1 if item.get("run_and_drive", True) else 0,
                    item.get("photo"),
                    item.get("url"),
                    now,
                ),
            )


def save_lot_file_id(lot_number: str, file_id: str) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE lots SET tg_file_id = ? WHERE lot_number = ?",
            (file_id, str(lot_number)),
        )


def get_lot_by_number(lot_number: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM lots WHERE lot_number = ?",
            (str(lot_number),),
        ).fetchone()
    return dict(row) if row else None


def get_hot_lots(limit: int = 5) -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM lots
            WHERE run_and_drive = 1
            ORDER BY (market_price - price) DESC, price ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def query_lots_fast(filters: dict[str, Any]) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    auction = filters.get("auction")
    if auction:
        clauses.append("LOWER(auction) = LOWER(?)")
        params.append(auction)

    brand = filters.get("brand")
    if brand:
        clauses.append("brand = ?")
        params.append(brand.upper())

    model = filters.get("model")
    if model and model != "ANY":
        clauses.append("model LIKE ?")
        params.append(f"%{model.upper()}%")

    y_min = filters.get("year_min")
    if y_min:
        clauses.append("year >= ?")
        params.append(int(y_min))

    y_max = filters.get("year_max")
    if y_max:
        clauses.append("year <= ?")
        params.append(int(y_max))

    eng = filters.get("engine")
    if eng and eng != "ANY":
        if eng == "ELECTRIC":
            clauses.append("engine_code = 'electric'")
        elif eng == "1.5":
            clauses.append("engine_code != 'electric' AND volume <= 1.7")
        elif eng == "2.0":
            clauses.append("engine_code != 'electric' AND volume > 1.7 AND volume <= 2.5")
        elif eng == "3.0":
            clauses.append("engine_code != 'electric' AND volume > 2.5")

    drv = filters.get("drive")
    if drv and drv != "ANY":
        clauses.append("drive = ?")
        params.append(drv.upper())

    mil = filters.get("mileage_max")
    if mil:
        clauses.append("mileage <= ?")
        params.append(int(mil))

    prc = filters.get("price_max")
    if prc:
        clauses.append("price <= ?")
        params.append(int(prc))

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT * FROM lots
        {where_sql}
        ORDER BY run_and_drive DESC, price ASC
        LIMIT 25
    """
    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def add_subscription(user_id: int, filters: dict[str, Any], summary: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        conn.execute(
            "INSERT INTO subscriptions (user_id, filters_json, summary, created_at) VALUES (?, ?, ?, ?)",
            (user_id, json.dumps(filters, ensure_ascii=False), summary, now),
        )


def get_user_subscriptions(user_id: int) -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, summary, created_at FROM subscriptions WHERE user_id = ? ORDER BY id DESC LIMIT 10",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def clear_user_subscriptions(user_id: int) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM subscriptions WHERE user_id = ?", (user_id,))


def toggle_favorite(user_id: int, lot_number: str) -> bool:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        exists = conn.execute(
            "SELECT 1 FROM favorites WHERE user_id = ? AND lot_number = ?",
            (user_id, str(lot_number)),
        ).fetchone()
        if exists:
            conn.execute(
                "DELETE FROM favorites WHERE user_id = ? AND lot_number = ?",
                (user_id, str(lot_number)),
            )
            return False
        conn.execute(
            "INSERT INTO favorites (user_id, lot_number, created_at) VALUES (?, ?, ?)",
            (user_id, str(lot_number), now),
        )
        return True


def get_user_favorites(user_id: int) -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT l.* FROM lots l
            JOIN favorites f ON f.lot_number = l.lot_number
            WHERE f.user_id = ?
            ORDER BY f.created_at DESC
            LIMIT 10
            """,
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_bot_stats() -> dict[str, int]:
    with _connect() as conn:
        users_cnt = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        lots_cnt = conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0]
        subs_cnt = conn.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0]
        favs_cnt = conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0]
        today_prefix = datetime.now().strftime("%Y-%m-%d")
        active_today = conn.execute(
            "SELECT COUNT(*) FROM users WHERE last_active LIKE ?",
            (f"{today_prefix}%",),
        ).fetchone()[0]
    return {
        "users": users_cnt,
        "active_today": active_today,
        "lots": lots_cnt,
        "subs": subs_cnt,
        "favs": favs_cnt,
    }