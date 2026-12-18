import json
import time
from pathlib import Path
from typing import Any

import aiosqlite


class Database:
    def __init__(self, db_path: str = "bot_cache.sqlite3") -> None:
        self.db_path = db_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

    async def init(self) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS lot_cache (
                    lot_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            await db.commit()

    async def get_lot_cache(self, lot_key: str, ttl_seconds: int = 3600) -> dict[str, Any] | None:
        now = time.time()
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                "SELECT payload_json, updated_at FROM lot_cache WHERE lot_key = ?",
                (lot_key,),
            ) as cursor:
                row = await cursor.fetchone()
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

    async def set_lot_cache(self, lot_key: str, payload: dict[str, Any]) -> None:
        now = time.time()
        serialized = json.dumps(payload, ensure_ascii=False)
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO lot_cache (lot_key, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(lot_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (lot_key, serialized, now),
            )
            await db.commit()
