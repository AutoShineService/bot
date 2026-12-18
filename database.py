import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from config import DB_PATH

_DB_LOCK = threading.Lock()


def _connect() -> sqlite3.Connection:
    path = Path(DB_PATH)
    if path.parent and str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0, check_same_thread=False)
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
        with _connect() as conn:
            _ensure_tables(conn)
            conn.commit()


def get_lot_cache_sync(lot_key: str, ttl_seconds: int = 3600) -> dict[str, Any] | None:
    now = time.time()
    with _DB_LOCK:
        with _connect() as conn:
            _ensure_tables(conn)
            row = conn.execute(
                "SELECT payload_json, updated_at FROM lot_cache WHERE lot_key = ?",
                (lot_key,),
            ).fetchone()
    if not row:
        return None
    payload_json, updated_at = row
    if now - float(updated_at) > ttl_seconds:
        return None
    try:
        data = json.loads(payload_json)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def set_lot_cache_sync(lot_key: str, payload: dict[str, Any]) -> None:
    now = time.time()
    serialized = json.dumps(payload, ensure_ascii=False)
    with _DB_LOCK:
        with _connect() as conn:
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
