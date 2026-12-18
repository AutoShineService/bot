import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from config import DB_PATH

_DB_LOCK = threading.Lock()


def _get_conn() -> sqlite3.Connection:
    path = Path(DB_PATH)
    if path.parent and str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def _ensure_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS watches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            query_text TEXT NOT NULL,
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lot_cache (
            lot_key TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )


def init_db() -> None:
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            conn.commit()


def upsert_user(
    user_id: int,
    username: str | None = None,
    full_name: str | None = None,
) -> None:
    now = time.time()
    clean_username = (username or "").lstrip("@").strip() or None
    clean_name = (full_name or "").strip() or None
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            conn.execute(
                """
                INSERT INTO users (user_id, username, full_name, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = COALESCE(excluded.username, users.username),
                    full_name = COALESCE(excluded.full_name, users.full_name)
                """,
                (int(user_id), clean_username, clean_name, now),
            )
            conn.commit()


def get_all_user_ids() -> list[int]:
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            rows = conn.execute("SELECT user_id FROM users ORDER BY user_id ASC").fetchall()
    return [int(row["user_id"]) for row in rows if row["user_id"] is not None]


def count_users() -> int:
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
    return int(row["cnt"]) if row else 0


def get_bot_stats() -> dict[str, int]:
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            users_count = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
            watches_count = conn.execute("SELECT COUNT(*) AS cnt FROM watches").fetchone()["cnt"]
            cached_lots_count = conn.execute("SELECT COUNT(*) AS cnt FROM lot_cache").fetchone()["cnt"]
    return {
        "users": int(users_count or 0),
        "watches": int(watches_count or 0),
        "cached_lots": int(cached_lots_count or 0),
    }


def add_watch(user_id: int, query_text: str) -> int:
    now = time.time()
    clean_query = (query_text or "").strip()
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            cur = conn.execute(
                "INSERT INTO watches (user_id, query_text, created_at) VALUES (?, ?, ?)",
                (int(user_id), clean_query, now),
            )
            conn.commit()
            return int(cur.lastrowid or 0)


def list_watches(user_id: int) -> list[tuple[int, str]]:
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            rows = conn.execute(
                "SELECT id, query_text FROM watches WHERE user_id = ? ORDER BY id DESC",
                (int(user_id),),
            ).fetchall()
    return [(int(r["id"]), str(r["query_text"])) for r in rows]


def remove_watch(watch_id: int, user_id: int | None = None) -> bool:
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            if user_id is None:
                cur = conn.execute("DELETE FROM watches WHERE id = ?", (int(watch_id),))
            else:
                cur = conn.execute(
                    "DELETE FROM watches WHERE id = ? AND user_id = ?",
                    (int(watch_id), int(user_id)),
                )
            conn.commit()
            return (cur.rowcount or 0) > 0


def get_lot_cache_sync(lot_key: str, ttl_seconds: int = 3600) -> dict[str, Any] | None:
    now = time.time()
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            row = conn.execute(
                "SELECT payload_json, updated_at FROM lot_cache WHERE lot_key = ?",
                (lot_key,),
            ).fetchone()
    if not row:
        return None
    if now - float(row["updated_at"]) > ttl_seconds:
        return None
    try:
        data = json.loads(row["payload_json"])
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def get_lot_by_number(lot_number: str, ttl_seconds: int = 86400) -> dict[str, Any] | None:
    clean_lot = str(lot_number or "").strip()
    if not clean_lot:
        return None

    now = time.time()
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            row = conn.execute(
                """
                SELECT payload_json, updated_at
                FROM lot_cache
                WHERE lot_key = ? OR lot_key LIKE ?
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (clean_lot, f"%:{clean_lot}"),
            ).fetchone()

    if not row:
        return None
    if now - float(row["updated_at"]) > ttl_seconds:
        return None
    try:
        data = json.loads(row["payload_json"])
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def set_lot_cache_sync(lot_key: str, payload: dict[str, Any]) -> None:
    now = time.time()
    serialized = json.dumps(payload, ensure_ascii=False)
    with _DB_LOCK:
        with _get_conn() as conn:
            _ensure_tables(conn)
            conn.execute(
                """
                INSERT INTO lot_cache (lot_key, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(lot_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (lot_key, serialized, now),
            )
            conn.commit()
