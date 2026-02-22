"""Kanban task store for Antidote.

Tasks have a lifecycle: backlog → todo → in_progress → review → done.

Security model:
- Admin (via HTTP): full CRUD, approve/reject agent proposals, change any status.
- Agent (via Python tools): can CREATE tasks (always marked agent_proposed=True)
  and REQUEST a status change (stored as proposed_status, not applied until approved).
"""

from __future__ import annotations

import logging
from typing import Any

import aiosqlite

from antidote.memory.activity_log import now_sast

logger = logging.getLogger(__name__)

VALID_STATUSES = ("backlog", "todo", "in_progress", "review", "done")
VALID_PRIORITIES = ("low", "medium", "high", "urgent")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    title            TEXT    NOT NULL,
    description      TEXT    NOT NULL DEFAULT '',
    status           TEXT    NOT NULL DEFAULT 'backlog',
    priority         TEXT    NOT NULL DEFAULT 'medium',
    created_by       TEXT    NOT NULL DEFAULT 'admin',
    created_at       TEXT    NOT NULL,
    updated_at       TEXT    NOT NULL,
    due_date         TEXT,
    chat_id          TEXT    NOT NULL DEFAULT '',
    agent_proposed   INTEGER NOT NULL DEFAULT 0,
    proposed_status  TEXT,
    approved_by      TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_agent_proposed ON tasks(agent_proposed);
"""


class TaskStore:
    """SQLite-backed Kanban task store."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._db: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        self._db = await aiosqlite.connect(self._db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.executescript(_SCHEMA)
        await self._db.commit()
        logger.debug("TaskStore initialized at %s", self._db_path)

    async def create(
        self,
        title: str,
        description: str = "",
        status: str = "backlog",
        priority: str = "medium",
        created_by: str = "admin",
        due_date: str | None = None,
        chat_id: str = "",
        agent_proposed: bool = False,
    ) -> int:
        """Create a new task. Returns the new task id.

        If agent_proposed=True, status is forced to 'backlog' (pending admin review).
        """
        if self._db is None:
            return 0
        if agent_proposed:
            # Store the desired status in proposed_status; actual status stays backlog
            proposed_status = status if status in VALID_STATUSES else "backlog"
            actual_status = "backlog"
        else:
            proposed_status = None
            actual_status = status if status in VALID_STATUSES else "backlog"

        now = now_sast()
        try:
            cursor = await self._db.execute(
                """INSERT INTO tasks
                   (title, description, status, priority, created_by, created_at, updated_at,
                    due_date, chat_id, agent_proposed, proposed_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    title.strip(),
                    description.strip(),
                    actual_status,
                    priority if priority in VALID_PRIORITIES else "medium",
                    created_by,
                    now,
                    now,
                    due_date,
                    chat_id,
                    1 if agent_proposed else 0,
                    proposed_status,
                ),
            )
            await self._db.commit()
            return cursor.lastrowid or 0
        except Exception as exc:
            logger.warning("TaskStore.create failed: %s", exc)
            return 0

    async def update(
        self,
        task_id: int,
        *,
        title: str | None = None,
        description: str | None = None,
        priority: str | None = None,
        due_date: str | None = None,
    ) -> bool:
        """Update task metadata fields (admin only). Returns True on success."""
        if self._db is None:
            return False
        fields: list[str] = ["updated_at = ?"]
        params: list[Any] = [now_sast()]
        if title is not None:
            fields.append("title = ?")
            params.append(title.strip())
        if description is not None:
            fields.append("description = ?")
            params.append(description.strip())
        if priority is not None and priority in VALID_PRIORITIES:
            fields.append("priority = ?")
            params.append(priority)
        if due_date is not None:
            fields.append("due_date = ?")
            params.append(due_date if due_date else None)
        params.append(task_id)
        try:
            await self._db.execute(
                f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?", params
            )
            await self._db.commit()
            return True
        except Exception as exc:
            logger.warning("TaskStore.update failed: %s", exc)
            return False

    async def update_status(self, task_id: int, new_status: str, actor: str = "admin") -> bool:
        """Change task status.

        - actor='admin': applies immediately, clears agent_proposed flags.
        - actor='agent': stores in proposed_status; does NOT change status.
        """
        if self._db is None:
            return False
        if new_status not in VALID_STATUSES:
            return False
        now = now_sast()
        try:
            if actor == "agent":
                await self._db.execute(
                    "UPDATE tasks SET agent_proposed=1, proposed_status=?, updated_at=? WHERE id=?",
                    (new_status, now, task_id),
                )
            else:
                await self._db.execute(
                    """UPDATE tasks SET status=?, agent_proposed=0, proposed_status=NULL,
                       approved_by='antidote', updated_at=? WHERE id=?""",
                    (new_status, now, task_id),
                )
            await self._db.commit()
            return True
        except Exception as exc:
            logger.warning("TaskStore.update_status failed: %s", exc)
            return False

    async def approve_proposal(self, task_id: int) -> bool:
        """Admin approves agent's proposed status change."""
        if self._db is None:
            return False
        try:
            async with self._db.execute(
                "SELECT proposed_status FROM tasks WHERE id=? AND agent_proposed=1", (task_id,)
            ) as cur:
                row = await cur.fetchone()
            if not row or not row["proposed_status"]:
                return False
            now = now_sast()
            await self._db.execute(
                """UPDATE tasks SET status=?, agent_proposed=0, proposed_status=NULL,
                   approved_by='antidote', updated_at=? WHERE id=?""",
                (row["proposed_status"], now, task_id),
            )
            await self._db.commit()
            return True
        except Exception as exc:
            logger.warning("TaskStore.approve_proposal failed: %s", exc)
            return False

    async def reject_proposal(self, task_id: int) -> bool:
        """Admin rejects agent's proposed status change."""
        if self._db is None:
            return False
        try:
            now = now_sast()
            await self._db.execute(
                "UPDATE tasks SET agent_proposed=0, proposed_status=NULL, updated_at=? WHERE id=?",
                (now, task_id),
            )
            await self._db.commit()
            return True
        except Exception as exc:
            logger.warning("TaskStore.reject_proposal failed: %s", exc)
            return False

    async def delete(self, task_id: int) -> bool:
        """Delete a task by id."""
        if self._db is None:
            return False
        try:
            await self._db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
            await self._db.commit()
            return True
        except Exception as exc:
            logger.warning("TaskStore.delete failed: %s", exc)
            return False

    async def get_by_id(self, task_id: int) -> dict[str, Any] | None:
        """Return a single task dict or None."""
        if self._db is None:
            return None
        try:
            async with self._db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)) as cur:
                row = await cur.fetchone()
            return dict(row) if row else None
        except Exception as exc:
            logger.warning("TaskStore.get_by_id failed: %s", exc)
            return None

    async def list_all(
        self,
        status_filter: str | None = None,
        include_proposals: bool = True,
    ) -> list[dict[str, Any]]:
        """Return all tasks, optionally filtered by status."""
        if self._db is None:
            return []
        conditions: list[str] = []
        params: list[Any] = []
        if status_filter and status_filter in VALID_STATUSES:
            conditions.append("status = ?")
            params.append(status_filter)
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        try:
            async with self._db.execute(
                f"SELECT * FROM tasks {where} ORDER BY created_at DESC", params
            ) as cur:
                rows = await cur.fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.warning("TaskStore.list_all failed: %s", exc)
            return []

    async def list_pending_proposals(self) -> list[dict[str, Any]]:
        """Return tasks that have pending agent proposals."""
        if self._db is None:
            return []
        try:
            async with self._db.execute(
                "SELECT * FROM tasks WHERE agent_proposed=1 ORDER BY updated_at DESC"
            ) as cur:
                rows = await cur.fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.warning("TaskStore.list_pending_proposals failed: %s", exc)
            return []

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None
