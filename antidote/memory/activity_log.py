"""Persistent activity log for Antidote.

Replaces in-memory deque logs with a SQLite-backed store.
All timestamps are in South African Standard Time (SAST = UTC+2).

Event types:
    tool_call | message | doc_upload | doc_delete |
    content_upload | content_delete |
    task_create | task_update | task_delete |
    metric_log
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import aiosqlite

logger = logging.getLogger(__name__)

# South African Standard Time = UTC+2 (no DST)
SAST = timezone(timedelta(hours=2))


def now_sast() -> str:
    """Return current time formatted as 'YYYY-MM-DD HH:MM:SS SAST'."""
    return datetime.now(SAST).strftime("%Y-%m-%d %H:%M:%S SAST")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS activity_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_sast       TEXT    NOT NULL,
    event_type    TEXT    NOT NULL,
    actor         TEXT    NOT NULL,
    action        TEXT    NOT NULL,
    resource_type TEXT    NOT NULL DEFAULT '',
    resource_id   TEXT    NOT NULL DEFAULT '',
    details       TEXT    NOT NULL DEFAULT '',
    success       INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_al_event_type ON activity_log(event_type);
CREATE INDEX IF NOT EXISTS idx_al_actor       ON activity_log(actor);
CREATE INDEX IF NOT EXISTS idx_al_ts          ON activity_log(ts_sast);
"""


class ActivityLog:
    """Persistent activity log with SAST timestamps."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._db: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        """Open database and create schema."""
        self._db = await aiosqlite.connect(self._db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.executescript(_SCHEMA)
        await self._db.commit()
        logger.debug("ActivityLog initialized at %s", self._db_path)

    async def log(
        self,
        event_type: str,
        actor: str,
        action: str,
        resource_type: str = "",
        resource_id: str = "",
        details: str = "",
        success: bool = True,
    ) -> int:
        """Insert a new log entry. Returns the new row id."""
        if self._db is None:
            return 0
        try:
            ts = now_sast()
            cursor = await self._db.execute(
                """INSERT INTO activity_log
                   (ts_sast, event_type, actor, action, resource_type, resource_id, details, success)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (ts, event_type, actor, action, resource_type, resource_id, details, 1 if success else 0),
            )
            await self._db.commit()
            return cursor.lastrowid or 0
        except Exception as exc:
            logger.warning("ActivityLog.log failed: %s", exc)
            return 0

    async def query(
        self,
        limit: int = 100,
        offset: int = 0,
        actor_filter: str | None = None,
        event_type_filter: str | None = None,
        date_filter: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query log entries with optional filters.

        Args:
            limit: Max rows to return.
            offset: Rows to skip (for pagination).
            actor_filter: If set, only rows with this actor.
            event_type_filter: If set, only rows with this event_type.
            date_filter: If set (YYYY-MM-DD), only rows starting with this date in SAST.
        """
        if self._db is None:
            return []
        conditions: list[str] = []
        params: list[Any] = []
        if actor_filter:
            conditions.append("actor = ?")
            params.append(actor_filter)
        if event_type_filter:
            conditions.append("event_type = ?")
            params.append(event_type_filter)
        if date_filter:
            conditions.append("ts_sast LIKE ?")
            params.append(f"{date_filter}%")
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        params += [limit, offset]
        try:
            async with self._db.execute(
                f"SELECT * FROM activity_log {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                params,
            ) as cur:
                rows = await cur.fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.warning("ActivityLog.query failed: %s", exc)
            return []

    async def get_recent_messages(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return recent message events (backward compat with old deque API)."""
        return await self.query(limit=limit, event_type_filter="message")

    async def get_recent_tool_calls(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return recent tool_call events (backward compat with old deque API)."""
        return await self.query(limit=limit, event_type_filter="tool_call")

    async def close(self) -> None:
        """Close the database connection."""
        if self._db is not None:
            await self._db.close()
            self._db = None
