import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from config import DB_PATH

_DB_LOCK = threading.RLock()


def _connect() -> sqlite3.Connection:
    path = Path(DB_PATH)
    if str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0)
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
        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            lot_key TEXT NOT NULL,
            title TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, lot_key)
        )
        """
    )
    # Міграція: стара версія створювала lot_cache з колонкою lot_number.
    # Це лише кеш, тому безпечно перестворити таблицю.
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(lot_cache)").fetchall()}
    if cols and "lot_key" not in cols:
        conn.execute("DROP TABLE lot_cache")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lot_cache (
            lot_key TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    """Потокобезпечне з'єднання: lock + commit/rollback + гарантоване закриття."""
    with _DB_LOCK:
        conn = _connect()
        try:
            _ensure_tables(conn)
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def _loads_dict(raw: Any) -> dict[str, Any] | None:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def init_db() -> None:
    with db():
        pass


# ---------------------------------------------------------------- users

def upsert_user(user_id: int, username: str | None = None, full_name: str | None = None) -> None:
    clean_username = (username or "").lstrip("@").strip() or None
    clean_name = (full_name or "").strip() or None
    with db() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, username, full_name, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, users.username),
                full_name = COALESCE(excluded.full_name, users.full_name)
            """,
            (int(user_id), clean_username, clean_name, time.time()),
        )


def get_all_user_ids() -> list[int]:
    with db() as conn:
        rows = conn.execute("SELECT user_id FROM users ORDER BY user_id ASC").fetchall()
    return [int(r["user_id"]) for r in rows if r["user_id"] is not None]


def count_users() -> int:
    with db() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
    return int(row["cnt"]) if row else 0


def get_recent_users(limit: int = 20) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT user_id, username, full_name FROM users ORDER BY created_at DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [dict(r) for r in rows]


def get_bot_stats() -> dict[str, int]:
    with db() as conn:
        users = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        watches = conn.execute("SELECT COUNT(*) AS cnt FROM watches").fetchone()["cnt"]
        lots = conn.execute("SELECT COUNT(*) AS cnt FROM lot_cache").fetchone()["cnt"]
        favs = conn.execute("SELECT COUNT(*) AS cnt FROM favorites").fetchone()["cnt"]
    return {
        "users": int(users or 0),
        "watches": int(watches or 0),
        "cached_lots": int(lots or 0),
        "favorites": int(favs or 0),
    }


# ---------------------------------------------------------------- watches (історія пошуків)

def add_watch(user_id: int, query_text: str) -> int:
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO watches (user_id, query_text, created_at) VALUES (?, ?, ?)",
            (int(user_id), (query_text or "").strip(), time.time()),
        )
        return int(cur.lastrowid or 0)


def list_watches(user_id: int) -> list[tuple[int, str]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT id, query_text FROM watches WHERE user_id = ? ORDER BY id DESC",
            (int(user_id),),
        ).fetchall()
    return [(int(r["id"]), str(r["query_text"])) for r in rows]


def remove_watch(watch_id: int, user_id: int | None = None) -> bool:
    with db() as conn:
        if user_id is None:
            cur = conn.execute("DELETE FROM watches WHERE id = ?", (int(watch_id),))
        else:
            cur = conn.execute(
                "DELETE FROM watches WHERE id = ? AND user_id = ?",
                (int(watch_id), int(user_id)),
            )
        return (cur.rowcount or 0) > 0


# ---------------------------------------------------------------- кеш лотів

def get_lot_cache_sync(lot_key: str, ttl_seconds: int = 3600) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT payload_json, updated_at FROM lot_cache WHERE lot_key = ?",
            (lot_key,),
        ).fetchone()
    if not row or time.time() - float(row["updated_at"]) > ttl_seconds:
        return None
    return _loads_dict(row["payload_json"])


def get_lot_by_number(lot_number: str, ttl_seconds: int = 86400) -> dict[str, Any] | None:
    clean = str(lot_number or "").strip()
    if not clean:
        return None
    with db() as conn:
        row = conn.execute(
            """
            SELECT payload_json, updated_at FROM lot_cache
            WHERE lot_key = ? OR lot_key LIKE ?
            ORDER BY updated_at DESC LIMIT 1
            """,
            (clean, f"%:{clean}"),
        ).fetchone()
    if not row or time.time() - float(row["updated_at"]) > ttl_seconds:
        return None
    return _loads_dict(row["payload_json"])


def set_lot_cache_sync(lot_key: str, payload: dict[str, Any]) -> None:
    serialized = json.dumps(payload, ensure_ascii=False)
    with db() as conn:
        conn.execute(
            """
            INSERT INTO lot_cache (lot_key, payload_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(lot_key) DO UPDATE SET
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (lot_key, serialized, time.time()),
        )


def set_lot_cache_many(lots: list[dict[str, Any]]) -> None:
    """Зберігає пачку лотів (ключ = номер лоту) однією транзакцією."""
    now = time.time()
    rows = [
        (str(l["lot_number"]), json.dumps(l, ensure_ascii=False), now)
        for l in lots
        if l.get("lot_number")
    ]
    if not rows:
        return
    with db() as conn:
        conn.executemany(
            """
            INSERT INTO lot_cache (lot_key, payload_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(lot_key) DO UPDATE SET
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            rows,
        )


def get_cached_lots(limit: int = 400, ttl_seconds: int = 86400) -> list[dict[str, Any]]:
    cutoff = time.time() - ttl_seconds
    with db() as conn:
        rows = conn.execute(
            "SELECT payload_json FROM lot_cache WHERE updated_at >= ? ORDER BY updated_at DESC LIMIT ?",
            (cutoff, int(limit)),
        ).fetchall()
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        data = _loads_dict(row["payload_json"])
        if not data:
            continue
        number = str(data.get("lot_number") or "")
        if number:
            if number in seen:
                continue
            seen.add(number)
        result.append(data)
    return result


# ---------------------------------------------------------------- обране

def save_favorite(user_id: int, lot_key: str, title: str, payload: dict[str, Any]) -> None:
    with db() as conn:
        conn.execute(
            """
            INSERT INTO favorites (user_id, lot_key, title, payload_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, lot_key) DO UPDATE SET
                title = excluded.title,
                payload_json = excluded.payload_json
            """,
            (int(user_id), lot_key, title, json.dumps(payload, ensure_ascii=False)),
        )


def is_favorite(user_id: int, lot_key: str) -> bool:
    with db() as conn:
        row = conn.execute(
            "SELECT 1 FROM favorites WHERE user_id = ? AND lot_key = ? LIMIT 1",
            (int(user_id), str(lot_key)),
        ).fetchone()
    return row is not None


def remove_favorite_by_lot(user_id: int, lot_key: str) -> bool:
    with db() as conn:
        cur = conn.execute(
            "DELETE FROM favorites WHERE user_id = ? AND lot_key = ?",
            (int(user_id), str(lot_key)),
        )
        return (cur.rowcount or 0) > 0


def remove_favorite(fav_id: int, user_id: int) -> bool:
    with db() as conn:
        cur = conn.execute(
            "DELETE FROM favorites WHERE id = ? AND user_id = ?",
            (int(fav_id), int(user_id)),
        )
        return (cur.rowcount or 0) > 0


def list_favorites(user_id: int, limit: int = 20) -> list[tuple[int, str, str, dict[str, Any]]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT id, lot_key, title, payload_json FROM favorites WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (int(user_id), int(limit)),
        ).fetchall()
    return [
        (int(r["id"]), str(r["lot_key"]), str(r["title"]), _loads_dict(r["payload_json"]) or {})
        for r in rows
    ]


def get_favorites_overview(limit: int = 30) -> list[dict[str, Any]]:
    """Які лоти додавали в обране і хто саме (для панелі менеджера)."""
    with db() as conn:
        rows = conn.execute(
            """
            SELECT f.lot_key AS lot_key,
                   MAX(f.title) AS title,
                   COUNT(*) AS cnt,
                   GROUP_CONCAT(COALESCE('@' || u.username, u.full_name, CAST(f.user_id AS TEXT)), ', ') AS users
            FROM favorites f
            LEFT JOIN users u ON u.user_id = f.user_id
            WHERE f.lot_key NOT LIKE 'filter:%'
            GROUP BY f.lot_key
            ORDER BY MAX(f.id) DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
    return [dict(r) for r in rows]
