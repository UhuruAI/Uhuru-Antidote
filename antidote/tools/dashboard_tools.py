"""Agent-facing dashboard tools for Antidote.

These tools are registered in the ToolRegistry and exposed to the LLM.
They provide read/write access to Kanban tasks, business metrics, and
media content — but with strict security constraints:

  - Actor identity ('agent', 'uploaded_by': 'agent') is HARDCODED and never
    exposed in the LLM-visible `parameters` JSON schema.
  - Agent CANNOT delete tasks, metrics, or content.
  - Agent CANNOT approve its own task proposals.
  - Agent CANNOT define new metric definitions (admin-only).
  - Task proposals are stored with agent_proposed=True; admin must approve
    before the status change takes effect on the Kanban board.

All constructors use dependency injection so tests can provide mock stores.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)


class LogMetricTool(BaseTool):
    """Add a reading to an existing business metric."""

    name = "log_metric"
    description = (
        "Record a new value for an existing business metric (e.g. daily revenue, "
        "number of new customers). The metric must already be defined by admin. "
        "Use read_metrics to get a list of metric IDs and names."
    )
    parameters = {
        "type": "object",
        "properties": {
            "metric_id": {
                "type": "integer",
                "description": "ID of the metric definition to log a reading for.",
            },
            "value": {
                "type": "number",
                "description": "The numeric value to record.",
            },
            "notes": {
                "type": "string",
                "description": "Optional context or explanation for this reading.",
                "default": "",
            },
        },
        "required": ["metric_id", "value"],
    }

    def __init__(self, metrics_store: Any) -> None:
        self._metrics = metrics_store

    async def execute(self, **kwargs) -> ToolResult:
        metric_id = int(kwargs.get("metric_id", 0))
        value = kwargs.get("value")
        notes = str(kwargs.get("notes", ""))

        if not metric_id:
            return ToolResult(success=False, output="", error="metric_id is required")
        if value is None:
            return ToolResult(success=False, output="", error="value is required")

        reading_id = await self._metrics.add_reading(
            metric_id, float(value), recorded_by="agent", notes=notes
        )
        if reading_id:
            return ToolResult(
                success=True,
                output=f"Logged value {value} for metric {metric_id} (reading id: {reading_id})",
            )
        return ToolResult(
            success=False, output="", error="Failed to log metric — metric_id may not exist."
        )


class ProposeTaskTool(BaseTool):
    """Propose a new task on the Kanban board for admin review."""

    name = "propose_task"
    description = (
        "Propose a new task to be added to the Kanban board. "
        "The proposal requires admin approval before appearing in the active columns. "
        "Admin will see the task with an amber border and Approve/Reject buttons."
    )
    parameters = {
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": "Short task title (displayed as card heading).",
            },
            "description": {
                "type": "string",
                "description": "Detailed description of the task.",
                "default": "",
            },
            "priority": {
                "type": "string",
                "description": "Task priority.",
                "enum": ["low", "medium", "high", "urgent"],
                "default": "medium",
            },
            "desired_status": {
                "type": "string",
                "description": "The Kanban column this task should go to if approved.",
                "enum": ["backlog", "todo", "in_progress", "review", "done"],
                "default": "todo",
            },
            "due_date": {
                "type": "string",
                "description": "Optional due date (YYYY-MM-DD).",
            },
            "chat_id": {
                "type": "string",
                "description": "Telegram chat_id context for this task (optional).",
                "default": "",
            },
        },
        "required": ["title"],
    }

    def __init__(self, task_store: Any, activity_log: Any = None) -> None:
        self._tasks = task_store
        self._activity_log = activity_log

    async def execute(self, **kwargs) -> ToolResult:
        title = str(kwargs.get("title", "")).strip()
        if not title:
            return ToolResult(success=False, output="", error="title is required")

        description = str(kwargs.get("description", ""))
        priority = str(kwargs.get("priority", "medium"))
        desired_status = str(kwargs.get("desired_status", "todo"))
        due_date = kwargs.get("due_date") or None
        chat_id = str(kwargs.get("chat_id", ""))

        task_id = await self._tasks.create(
            title=title,
            description=description,
            status=desired_status,   # stored as proposed_status; actual stays backlog
            priority=priority,
            created_by="agent",     # hardcoded — not in LLM parameters
            due_date=due_date,
            chat_id=chat_id,
            agent_proposed=True,
        )
        if not task_id:
            return ToolResult(success=False, output="", error="Failed to create task proposal.")

        if self._activity_log:
            try:
                await self._activity_log.log(
                    event_type="task_create",
                    actor="agent",
                    action="propose_task",
                    resource_type="task",
                    resource_id=str(task_id),
                    details=json.dumps({"title": title, "priority": priority}),
                )
            except Exception:
                pass

        return ToolResult(
            success=True,
            output=(
                f"Task proposal created (id: {task_id}). "
                "Admin will see it on the Kanban board with an Approve/Reject option."
            ),
        )


class UploadContentTool(BaseTool):
    """Upload a local file to the content library."""

    name = "upload_content"
    description = (
        "Upload a file from the local filesystem to the content library. "
        "Supports images, videos, audio, and documents. "
        "The file becomes visible in the Content tab of the admin dashboard."
    )
    parameters = {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Absolute path to the file to upload.",
            },
            "description": {
                "type": "string",
                "description": "Optional description of the content.",
                "default": "",
            },
            "tags": {
                "type": "string",
                "description": "Comma-separated tags for categorising the content.",
                "default": "",
            },
        },
        "required": ["file_path"],
    }

    def __init__(self, media_store: Any, activity_log: Any = None) -> None:
        self._media = media_store
        self._activity_log = activity_log

    async def execute(self, **kwargs) -> ToolResult:
        file_path = str(kwargs.get("file_path", "")).strip()
        description = str(kwargs.get("description", ""))
        tags = str(kwargs.get("tags", ""))

        if not file_path:
            return ToolResult(success=False, output="", error="file_path is required")
        if not os.path.exists(file_path):
            return ToolResult(success=False, output="", error=f"File not found: {file_path}")

        try:
            with open(file_path, "rb") as fh:
                file_bytes = fh.read()
        except OSError as exc:
            return ToolResult(success=False, output="", error=f"Cannot read file: {exc}")

        original_name = os.path.basename(file_path)
        item = await self._media.save_file(
            file_bytes=file_bytes,
            original_name=original_name,
            mime_type="",             # auto-detected from extension
            uploaded_by="agent",      # hardcoded — not in LLM parameters
            description=description,
            tags=tags,
        )

        if self._activity_log:
            try:
                await self._activity_log.log(
                    event_type="content_upload",
                    actor="agent",
                    action="upload_content",
                    resource_type="media",
                    resource_id=str(item.get("id", "")),
                    details=json.dumps({"original_name": original_name, "file_type": item.get("file_type")}),
                )
            except Exception:
                pass

        return ToolResult(
            success=True,
            output=(
                f"File '{original_name}' uploaded to content library "
                f"(id: {item['id']}, type: {item['file_type']}, "
                f"size: {item['file_size_bytes']} bytes)."
            ),
        )


class ReadTasksTool(BaseTool):
    """Read tasks from the Kanban board."""

    name = "read_tasks"
    description = (
        "Read tasks from the Kanban board. Optionally filter by status. "
        "Returns a list of tasks with their title, priority, status, due date, and description."
    )
    parameters = {
        "type": "object",
        "properties": {
            "status_filter": {
                "type": "string",
                "description": "Filter by status (leave empty for all tasks).",
                "enum": ["", "backlog", "todo", "in_progress", "review", "done"],
                "default": "",
            },
        },
        "required": [],
    }

    def __init__(self, task_store: Any) -> None:
        self._tasks = task_store

    async def execute(self, **kwargs) -> ToolResult:
        status_filter = kwargs.get("status_filter") or None
        tasks = await self._tasks.list_all(status_filter=status_filter)
        if not tasks:
            label = f" with status '{status_filter}'" if status_filter else ""
            return ToolResult(success=True, output=f"No tasks found{label}.")

        lines: list[str] = []
        for t in tasks:
            proposal = " [PENDING APPROVAL]" if t.get("agent_proposed") else ""
            due = f", due: {t['due_date']}" if t.get("due_date") else ""
            lines.append(
                f"[{t['id']}] {t['title']} | {t['priority'].upper()} | {t['status']}{proposal}{due}"
            )
            if t.get("description"):
                lines.append(f"     {t['description'][:120]}")
        return ToolResult(success=True, output="\n".join(lines))


class ReadMetricsTool(BaseTool):
    """Read the latest business metric summaries."""

    name = "read_metrics"
    description = (
        "Read the latest values for all active business metrics. "
        "Returns metric ID, name, latest value, unit, trend, and percentage of target."
    )
    parameters = {"type": "object", "properties": {}, "required": []}

    def __init__(self, metrics_store: Any) -> None:
        self._metrics = metrics_store

    async def execute(self, **kwargs) -> ToolResult:
        metrics = await self._metrics.get_latest_all()
        if not metrics:
            return ToolResult(
                success=True,
                output="No metrics defined yet. Admin can define metrics in the dashboard.",
            )

        lines: list[str] = []
        trend_symbols = {"up": "▲", "down": "▼", "flat": "—"}
        for m in metrics:
            symbol = trend_symbols.get(m.get("trend", "flat"), "—")
            value_str = (
                f"{m['latest_value']} {m['unit']}".strip()
                if m["latest_value"] is not None
                else "no data"
            )
            target_str = ""
            if m.get("pct_of_target") is not None:
                target_str = f" ({m['pct_of_target']}% of target)"
            lines.append(
                f"[{m['id']}] {m['name']} ({m['category']}): {value_str} {symbol}{target_str}"
            )
        return ToolResult(success=True, output="\n".join(lines))
