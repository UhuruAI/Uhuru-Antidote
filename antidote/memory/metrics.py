"""Business KPI / metrics store for Antidote.

Two-table design:
  metric_definitions — what you're tracking (name, unit, target)
  metric_readings    — time-series values (value, recorded_at)

get_latest_all() returns stat cards with trend (up/down/flat) and
sparkline data (last 10 values as a list of floats).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

import aiosqlite

from antidote.memory.activity_log import now_sast, SAST

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS metric_definitions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    NOT NULL UNIQUE,
    category     TEXT    NOT NULL DEFAULT 'Custom',
    unit         TEXT    NOT NULL DEFAULT '',
    description  TEXT    NOT NULL DEFAULT '',
    target_value REAL,
    is_active    INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS metric_readings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    metric_id   INTEGER NOT NULL REFERENCES metric_definitions(id) ON DELETE CASCADE,
    value       REAL    NOT NULL,
    recorded_at TEXT    NOT NULL,
    recorded_by TEXT    NOT NULL DEFAULT 'agent',
    notes       TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_mr_metric_id   ON metric_readings(metric_id);
CREATE INDEX IF NOT EXISTS idx_mr_recorded_at ON metric_readings(recorded_at);

PRAGMA foreign_keys = ON;
"""

VALID_CATEGORIES = ("Revenue", "Customers", "Marketing", "Operations", "Custom")


def _trend(values: list[float]) -> str:
    """Return 'up', 'down', or 'flat' based on last two non-None values."""
    nums = [v for v in values if v is not None]
    if len(nums) < 2:
        return "flat"
    delta = nums[-1] - nums[-2]
    if delta > 0:
        return "up"
    if delta < 0:
        return "down"
    return "flat"


class MetricsStore:
    """SQLite-backed business metrics store."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._db: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        self._db = await aiosqlite.connect(self._db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.execute("PRAGMA foreign_keys=ON")
        await self._db.executescript(_SCHEMA)
        await self._db.commit()
        logger.debug("MetricsStore initialized at %s", self._db_path)

    async def define_metric(
        self,
        name: str,
        category: str = "Custom",
        unit: str = "",
        description: str = "",
        target_value: float | None = None,
    ) -> int:
        """Create a new metric definition. Returns the new id."""
        if self._db is None:
            return 0
        cat = category if category in VALID_CATEGORIES else "Custom"
        try:
            cursor = await self._db.execute(
                """INSERT INTO metric_definitions (name, category, unit, description, target_value)
                   VALUES (?, ?, ?, ?, ?)""",
                (name.strip(), cat, unit, description, target_value),
            )
            await self._db.commit()
            return cursor.lastrowid or 0
        except Exception as exc:
            logger.warning("MetricsStore.define_metric failed: %s", exc)
            return 0

    async def update_definition(
        self,
        metric_id: int,
        *,
        name: str | None = None,
        category: str | None = None,
        unit: str | None = None,
        description: str | None = None,
        target_value: float | None = None,
        is_active: bool | None = None,
    ) -> bool:
        """Update fields on an existing metric definition."""
        if self._db is None:
            return False
        fields: list[str] = []
        params: list[Any] = []
        if name is not None:
            fields.append("name = ?")
            params.append(name.strip())
        if category is not None and category in VALID_CATEGORIES:
            fields.append("category = ?")
            params.append(category)
        if unit is not None:
            fields.append("unit = ?")
            params.append(unit)
        if description is not None:
            fields.append("description = ?")
            params.append(description)
        if target_value is not None:
            fields.append("target_value = ?")
            params.append(target_value)
        if is_active is not None:
            fields.append("is_active = ?")
            params.append(1 if is_active else 0)
        if not fields:
            return False
        params.append(metric_id)
        try:
            await self._db.execute(
                f"UPDATE metric_definitions SET {', '.join(fields)} WHERE id = ?", params
            )
            await self._db.commit()
            return True
        except Exception as exc:
            logger.warning("MetricsStore.update_definition failed: %s", exc)
            return False

    async def add_reading(
        self,
        metric_id: int,
        value: float,
        recorded_by: str = "agent",
        notes: str = "",
    ) -> int:
        """Add a time-series reading. Returns the new reading id."""
        if self._db is None:
            return 0
        try:
            cursor = await self._db.execute(
                "INSERT INTO metric_readings (metric_id, value, recorded_at, recorded_by, notes) VALUES (?, ?, ?, ?, ?)",
                (metric_id, value, now_sast(), recorded_by, notes),
            )
            await self._db.commit()
            return cursor.lastrowid or 0
        except Exception as exc:
            logger.warning("MetricsStore.add_reading failed: %s", exc)
            return 0

    async def get_history(self, metric_id: int, days: int = 30) -> list[dict[str, Any]]:
        """Return readings for a metric within the last N days."""
        if self._db is None:
            return []
        cutoff = (datetime.now(SAST) - timedelta(days=days)).strftime("%Y-%m-%d")
        try:
            async with self._db.execute(
                """SELECT r.*, d.name as metric_name, d.unit
                   FROM metric_readings r
                   JOIN metric_definitions d ON d.id = r.metric_id
                   WHERE r.metric_id=? AND r.recorded_at >= ?
                   ORDER BY r.recorded_at ASC""",
                (metric_id, cutoff),
            ) as cur:
                rows = await cur.fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.warning("MetricsStore.get_history failed: %s", exc)
            return []

    async def get_latest_all(self) -> list[dict[str, Any]]:
        """Return one summary dict per active metric with trend and sparkline."""
        if self._db is None:
            return []
        try:
            async with self._db.execute(
                "SELECT * FROM metric_definitions WHERE is_active=1 ORDER BY category, name"
            ) as cur:
                defs = await cur.fetchall()

            results: list[dict[str, Any]] = []
            for defn in defs:
                metric_id = defn["id"]
                # Latest value
                async with self._db.execute(
                    "SELECT value, recorded_at FROM metric_readings WHERE metric_id=? ORDER BY id DESC LIMIT 1",
                    (metric_id,),
                ) as cur:
                    latest_row = await cur.fetchone()
                # Sparkline: last 10 values (oldest first)
                async with self._db.execute(
                    "SELECT value FROM metric_readings WHERE metric_id=? ORDER BY id DESC LIMIT 10",
                    (metric_id,),
                ) as cur:
                    spark_rows = await cur.fetchall()
                sparkline = [r["value"] for r in reversed(spark_rows)]

                latest_value = latest_row["value"] if latest_row else None
                latest_at = latest_row["recorded_at"] if latest_row else None
                target = defn["target_value"]
                pct_of_target: float | None = None
                if latest_value is not None and target and target != 0:
                    pct_of_target = round((latest_value / target) * 100, 1)

                results.append({
                    "id": metric_id,
                    "name": defn["name"],
                    "category": defn["category"],
                    "unit": defn["unit"],
                    "description": defn["description"],
                    "target_value": target,
                    "is_active": bool(defn["is_active"]),
                    "latest_value": latest_value,
                    "latest_at": latest_at,
                    "trend": _trend(sparkline),
                    "pct_of_target": pct_of_target,
                    "sparkline": sparkline,
                })
            return results
        except Exception as exc:
            logger.warning("MetricsStore.get_latest_all failed: %s", exc)
            return []

    async def list_definitions(self, active_only: bool = False) -> list[dict[str, Any]]:
        """List all metric definitions."""
        if self._db is None:
            return []
        try:
            q = "SELECT * FROM metric_definitions"
            if active_only:
                q += " WHERE is_active=1"
            q += " ORDER BY category, name"
            async with self._db.execute(q) as cur:
                rows = await cur.fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.warning("MetricsStore.list_definitions failed: %s", exc)
            return []

    async def delete_reading(self, reading_id: int) -> bool:
        """Delete a single reading by id."""
        if self._db is None:
            return False
        try:
            await self._db.execute("DELETE FROM metric_readings WHERE id=?", (reading_id,))
            await self._db.commit()
            return True
        except Exception as exc:
            logger.warning("MetricsStore.delete_reading failed: %s", exc)
            return False

    async def delete_definition(self, metric_id: int) -> bool:
        """Delete a metric definition (cascades to readings)."""
        if self._db is None:
            return False
        try:
            await self._db.execute("DELETE FROM metric_definitions WHERE id=?", (metric_id,))
            await self._db.commit()
            return True
        except Exception as exc:
            logger.warning("MetricsStore.delete_definition failed: %s", exc)
            return False

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None
