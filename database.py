import json
import sqlite3
from datetime import datetime
from typing import Any

DB_PATH = "autoshine.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, col_type: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")


def init_db() -> None:
    with _get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                first_seen TEXT,
                last_seen TEXT,
                visits_count INTEGER DEFAULT 1
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lots (
                lot_number TEXT PRIMARY KEY,
                title TEXT,
                brand TEXT,
                model TEXT,
                year INTEGER,
                auction TEXT,
                region TEXT,
                currency TEXT,
                price INTEGER,
                market_price INTEGER,
                seller TEXT,
                prev_auctions TEXT,
                auction_date TEXT,
                day_offset INTEGER DEFAULT 0,
                mileage INTEGER,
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
                raw_json TEXT,
                updated_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS favorites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                full_name TEXT,
                lot_number TEXT NOT NULL,
                title TEXT,
                price INTEGER DEFAULT 0,
                currency TEXT DEFAULT 'USD',
                auction TEXT,
                url TEXT,
                photo TEXT,
                created_at TEXT,
                UNIQUE(user_id, lot_number)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS activity_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                username TEXT,
                full_name TEXT,
                event_type TEXT,
                lot_number TEXT,
                lot_title TEXT,
                details TEXT,
                created_at TEXT
            )
            """
        )

        _ensure_column(conn, "lots", "tg_file_id", "TEXT")
        _ensure_column(conn, "favorites", "username", "TEXT")
        _ensure_column(conn, "favorites", "full_name", "TEXT")
        _ensure_column(conn, "favorites", "title", "TEXT")
        _ensure_column(conn, "favorites", "price", "INTEGER DEFAULT 0")
        _ensure_column(conn, "favorites", "currency", "TEXT DEFAULT 'USD'")
        _ensure_column(conn, "favorites", "auction", "TEXT")
        _ensure_column(conn, "favorites", "url", "TEXT")
        _ensure_column(conn, "favorites", "photo", "TEXT")
        _ensure_column(conn, "favorites", "created_at", "TEXT")
        conn.commit()


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def track_user(user: Any) -> None:
    if not user or getattr(user, "id", None) is None:
        return
    uid = int(user.id)
    username = f"@{user.username}" if getattr(user, "username", None) else ""
    full_name = (
        getattr(user, "full_name", None)
        or " ".join(filter(None, [getattr(user, "first_name", ""), getattr(user, "last_name", "")]))
        or f"User {uid}"
    )
    now = _now_str()

    with _get_conn() as conn:
        row = conn.execute("SELECT visits_count FROM users WHERE user_id = ?", (uid,)).fetchone()
        if row:
            conn.execute(
                """
                UPDATE users
                SET username = ?, full_name = ?, last_seen = ?, visits_count = COALESCE(visits_count, 0) + 1
                WHERE user_id = ?
                """,
                (username, full_name, now, uid),
            )
        else:
            conn.execute(
                """
                INSERT INTO users (user_id, username, full_name, first_seen, last_seen, visits_count)
                VALUES (?, ?, ?, ?, ?, 1)
                """,
                (uid, username, full_name, now, now),
            )
        conn.commit()


def log_activity(
    user: Any,
    event_type: str,
    lot_number: str = "",
    lot_title: str = "",
    details: str = "",
) -> None:
    if not user or getattr(user, "id", None) is None:
        return
    track_user(user)
    uid = int(user.id)
    username = f"@{user.username}" if getattr(user, "username", None) else ""
    full_name = (
        getattr(user, "full_name", None)
        or " ".join(filter(None, [getattr(user, "first_name", ""), getattr(user, "last_name", "")]))
        or f"User {uid}"
    )
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT INTO activity_log (user_id, username, full_name, event_type, lot_number, lot_title, details, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (uid, username, full_name, event_type, str(lot_number or ""), str(lot_title or ""), str(details or ""), _now_str()),
        )
        conn.commit()


def upsert_lots(lots: list[dict[str, Any]]) -> None:
    if not lots:
        return
    now = _now_str()
    with _get_conn() as conn:
        for lot in lots:
            lot_num = str(lot.get("lot_number") or "").strip()
            if not lot_num:
                continue
            existing = conn.execute("SELECT tg_file_id, photo FROM lots WHERE lot_number = ?", (lot_num,)).fetchone()
            tg_file_id = lot.get("tg_file_id") or (existing["tg_file_id"] if existing else "")
            photo = lot.get("photo") or (existing["photo"] if existing else "")

            conn.execute(
                """
                INSERT INTO lots (
                    lot_number, title, brand, model, year, auction, region, currency,
                    price, market_price, seller, prev_auctions, auction_date, day_offset,
                    mileage, damage, location, vin, engine, engine_code, volume, drive,
                    run_and_drive, photo, tg_file_id, url, raw_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(lot_number) DO UPDATE SET
                    title = excluded.title,
                    brand = excluded.brand,
                    model = excluded.model,
                    year = excluded.year,
                    auction = excluded.auction,
                    region = excluded.region,
                    currency = excluded.currency,
                    price = excluded.price,
                    market_price = excluded.market_price,
                    seller = excluded.seller,
                    prev_auctions = excluded.prev_auctions,
                    auction_date = excluded.auction_date,
                    day_offset = excluded.day_offset,
                    mileage = excluded.mileage,
                    damage = excluded.damage,
                    location = excluded.location,
                    vin = excluded.vin,
                    engine = excluded.engine,
                    engine_code = excluded.engine_code,
                    volume = excluded.volume,
                    drive = excluded.drive,
                    run_and_drive = excluded.run_and_drive,
                    photo = CASE WHEN excluded.photo != '' THEN excluded.photo ELSE lots.photo END,
                    tg_file_id = CASE WHEN excluded.tg_file_id != '' THEN excluded.tg_file_id ELSE lots.tg_file_id END,
                    url = excluded.url,
                    raw_json = excluded.raw_json,
                    updated_at = excluded.updated_at
                """,
                (
                    lot_num,
                    lot.get("title", ""),
                    lot.get("brand", ""),
                    lot.get("model", ""),
                    int(lot.get("year") or 0),
                    lot.get("auction", ""),
                    lot.get("region", "US"),
                    lot.get("currency", "USD"),
                    int(lot.get("price") or 0),
                    int(lot.get("market_price") or 0),
                    lot.get("seller", ""),
                    lot.get("prev_auctions", ""),
                    lot.get("auction_date", ""),
                    int(lot.get("day_offset") or 0),
                    int(lot.get("mileage") or 0),
                    lot.get("damage", ""),
                    lot.get("location", ""),
                    lot.get("vin", ""),
                    lot.get("engine", ""),
                    lot.get("engine_code", "gasoline"),
                    float(lot.get("volume") or 0.0),
                    lot.get("drive", "AWD"),
                    1 if lot.get("run_and_drive", True) else 0,
                    photo,
                    tg_file_id,
                    lot.get("url", ""),
                    json.dumps(lot, ensure_ascii=False),
                    now,
                ),
            )
        conn.commit()


def save_lot_tg_file_id(lot_number: str, file_id: str) -> None:
    if not lot_number or not file_id:
        return
    with _get_conn() as conn:
        conn.execute("UPDATE lots SET tg_file_id = ? WHERE lot_number = ?", (file_id, str(lot_number)))
        conn.commit()


def save_lot_file_id(lot_number: str, file_id: str) -> None:
    save_lot_tg_file_id(lot_number, file_id)


def get_lot_by_number(lot_number: str) -> dict[str, Any] | None:
    with _get_conn() as conn:
        row = conn.execute("SELECT * FROM lots WHERE lot_number = ?", (str(lot_number).strip(),)).fetchone()
        if not row:
            return None
        d = dict(row)
        if d.get("raw_json"):
            try:
                parsed = json.loads(d["raw_json"])
                parsed["tg_file_id"] = d.get("tg_file_id") or parsed.get("tg_file_id") or ""
                if d.get("photo"):
                    parsed["photo"] = d["photo"]
                return parsed
            except Exception:
                pass
        return d


def query_lots_fast(filters: dict[str, Any]) -> list[dict[str, Any]]:
    brand = (filters.get("brand") or "").strip().upper()
    with _get_conn() as conn:
        if brand:
            rows = conn.execute(
                "SELECT * FROM lots WHERE UPPER(brand) = ? ORDER BY updated_at DESC LIMIT 30",
                (brand,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM lots ORDER BY updated_at DESC LIMIT 30").fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            if d.get("raw_json"):
                try:
                    parsed = json.loads(d["raw_json"])
                    parsed["tg_file_id"] = d.get("tg_file_id") or parsed.get("tg_file_id") or ""
                    if d.get("photo"):
                        parsed["photo"] = d["photo"]
                    result.append(parsed)
                    continue
                except Exception:
                    pass
            result.append(d)
        return result


def is_favorite(user_id: int | None, lot_number: str) -> bool:
    if not user_id or not lot_number:
        return False
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM favorites WHERE user_id = ? AND lot_number = ?",
            (int(user_id), str(lot_number).strip()),
        ).fetchone()
        return row is not None


def add_favorite(user: Any, lot: dict[str, Any]) -> bool:
    if not user or getattr(user, "id", None) is None:
        return False
    track_user(user)
    uid = int(user.id)
    username = f"@{user.username}" if getattr(user, "username", None) else ""
    full_name = (
        getattr(user, "full_name", None)
        or " ".join(filter(None, [getattr(user, "first_name", ""), getattr(user, "last_name", "")]))
        or f"User {uid}"
    )
    lot_num = str(lot.get("lot_number") or "").strip()
    if not lot_num:
        return False

    year = lot.get("year")
    title_raw = lot.get("title") or f"{lot.get('brand', '')} {lot.get('model', '')}".strip()
    title = f"{year} {title_raw}".strip() if year and not str(title_raw).startswith(str(year)) else title_raw

    with _get_conn() as conn:
        conn.execute(
            """
            INSERT INTO favorites (user_id, username, full_name, lot_number, title, price, currency, auction, url, photo, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, lot_number) DO UPDATE SET
                username = excluded.username,
                full_name = excluded.full_name,
                title = excluded.title,
                price = excluded.price,
                url = excluded.url,
                photo = excluded.photo,
                created_at = excluded.created_at
            """,
            (
                uid,
                username,
                full_name,
                lot_num,
                title,
                int(lot.get("price") or 0),
                lot.get("currency") or "USD",
                lot.get("auction") or "",
                lot.get("url") or "",
                lot.get("photo") or "",
                _now_str(),
            ),
        )
        conn.commit()

    log_activity(user, "favorite_add", lot_number=lot_num, lot_title=title, details=f"Цена: {lot.get('price', 0)}")
    return True


def remove_favorite(user: Any, lot_number: str) -> bool:
    uid = int(getattr(user, "id", user) or 0)
    lot_num = str(lot_number or "").strip()
    if not uid or not lot_num:
        return False
    with _get_conn() as conn:
        cur = conn.execute("DELETE FROM favorites WHERE user_id = ? AND lot_number = ?", (uid, lot_num))
        conn.commit()
    if hasattr(user, "id"):
        log_activity(user, "favorite_remove", lot_number=lot_num)
    return cur.rowcount > 0


def get_user_favorites(user_id: int) -> list[dict[str, Any]]:
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM favorites WHERE user_id = ? ORDER BY id DESC",
            (int(user_id),),
        ).fetchall()
        return [dict(r) for r in rows]


def get_all_favorites_with_users(limit: int = 30) -> list[dict[str, Any]]:
    with _get_conn() as conn:
        rows = conn.execute(
            """
            SELECT f.*, u.username AS u_username, u.full_name AS u_full_name
            FROM favorites f
            LEFT JOIN users u ON f.user_id = u.user_id
            ORDER BY f.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_visitors_stats(limit: int = 25) -> list[dict[str, Any]]:
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM users ORDER BY last_seen DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_recent_activity(limit: int = 30) -> list[dict[str, Any]]:
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM activity_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_db_counts() -> dict[str, int]:
    with _get_conn() as conn:
        users_cnt = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        lots_cnt = conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0]
        favs_cnt = conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0]
        acts_cnt = conn.execute("SELECT COUNT(*) FROM activity_log").fetchone()[0]
        return {
            "users": int(users_cnt),
            "lots": int(lots_cnt),
            "favorites": int(favs_cnt),
            "activities": int(acts_cnt),
        }
