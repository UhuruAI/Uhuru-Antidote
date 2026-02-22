"""Background sub-agent system for Antidote.

Lets the main agent spawn long-running tasks in the background and check on
them later — without blocking the conversation. Useful for research that
takes several minutes, batch file processing, or any multi-step job that
should not make the user wait.

Three tools are exposed to the LLM:

  spawn_subagent(task, context)
      Start a background task. The sub-agent runs with a private conversation
      history (so it doesn't pollute the main chat) but shares the same
      memory store, tool set, and LLM provider as the main agent.
      Returns a short task_id (e.g. "a3f1").

  check_task(task_id)
      Poll the status of a background task.
      Returns "running", "done: <result>", or "failed: <error>".

  cancel_task(task_id)
      Cancel a running background task.

Usage pattern in the conversation:
    User:  "Research the top 5 competitors of Stripe and come back when done."
    Agent: [calls spawn_subagent] → "Started research task (id: a3f1)."
    User:  (continues chatting on other topics)
    Agent: (some time later) "Your research on a3f1 is ready — let me fetch it."
           [calls check_task] → result arrives
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum

from antidote.channels.base import IncomingMessage
from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

# Maximum concurrent background tasks per process
MAX_CONCURRENT_TASKS = 5


class _TaskStatus(str, Enum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class _TaskRecord:
    task_id: str
    prompt: str
    status: _TaskStatus = _TaskStatus.RUNNING
    result: str = ""
    error: str = ""
    started_at: float = field(default_factory=time.time)
    asyncio_task: asyncio.Task | None = field(default=None, repr=False)


class SubAgentManager:
    """Manages a pool of background agent tasks.

    Usage (in main.py after creating the AgentLoop):
        manager = SubAgentManager(agent)
        tools.register(SpawnSubAgentTool(manager))
        tools.register(CheckTaskTool(manager))
        tools.register(CancelTaskTool(manager))
    """

    def __init__(self, on_message) -> None:
        """
        Args:
            on_message: async fn(IncomingMessage) -> str — the agent's
                        process_message method (or any compatible callable).
        """
        self._on_message = on_message
        self._tasks: dict[str, _TaskRecord] = {}

    def _running_count(self) -> int:
        return sum(
            1 for r in self._tasks.values()
            if r.status == _TaskStatus.RUNNING
        )

    async def spawn(self, task_prompt: str, context_hint: str = "") -> str:
        """Start a background task. Returns a short task_id."""
        if self._running_count() >= MAX_CONCURRENT_TASKS:
            raise RuntimeError(
                f"Maximum {MAX_CONCURRENT_TASKS} concurrent background tasks reached. "
                "Cancel or wait for existing tasks to finish."
            )

        task_id = uuid.uuid4().hex[:6]
        full_prompt = task_prompt
        if context_hint:
            full_prompt = f"{context_hint}\n\n{task_prompt}"

        # Each sub-agent gets an isolated chat_id so history never leaks
        sub_chat_id = f"subagent_{task_id}"
        incoming = IncomingMessage(
            text=full_prompt,
            sender_id=sub_chat_id,
            sender_name="SubAgent",
            chat_id=sub_chat_id,
            timestamp=time.time(),
        )

        record = _TaskRecord(task_id=task_id, prompt=task_prompt)

        async def _run() -> None:
            try:
                result = await self._on_message(incoming)
                record.result = result or "(no output)"
                record.status = _TaskStatus.DONE
                logger.info("Sub-agent task '%s' completed", task_id)
            except asyncio.CancelledError:
                record.status = _TaskStatus.CANCELLED
                logger.info("Sub-agent task '%s' cancelled", task_id)
            except Exception as exc:
                record.error = str(exc)
                record.status = _TaskStatus.FAILED
                logger.warning("Sub-agent task '%s' failed: %s", task_id, exc)

        record.asyncio_task = asyncio.create_task(_run())
        self._tasks[task_id] = record
        logger.info("Sub-agent task '%s' started: %.80s", task_id, task_prompt)
        return task_id

    def check(self, task_id: str) -> str:
        """Return status string for a task."""
        record = self._tasks.get(task_id)
        if record is None:
            return f"No task found with id '{task_id}'."

        if record.status == _TaskStatus.RUNNING:
            elapsed = int(time.time() - record.started_at)
            return f"Task '{task_id}' is still running (elapsed: {elapsed}s)."

        if record.status == _TaskStatus.DONE:
            return f"Task '{task_id}' completed.\n\nResult:\n{record.result}"

        if record.status == _TaskStatus.FAILED:
            return f"Task '{task_id}' failed: {record.error}"

        if record.status == _TaskStatus.CANCELLED:
            return f"Task '{task_id}' was cancelled."

        return f"Task '{task_id}' status: {record.status}"

    def cancel(self, task_id: str) -> bool:
        """Cancel a running task. Returns True if cancelled."""
        record = self._tasks.get(task_id)
        if record is None or record.status != _TaskStatus.RUNNING:
            return False
        if record.asyncio_task and not record.asyncio_task.done():
            record.asyncio_task.cancel()
            record.status = _TaskStatus.CANCELLED
            return True
        return False

    def list_tasks(self) -> list[dict]:
        """Return a summary of all tasks."""
        return [
            {
                "id": r.task_id,
                "status": r.status.value,
                "prompt": r.prompt[:80],
                "elapsed_s": int(time.time() - r.started_at),
            }
            for r in self._tasks.values()
        ]


# --- Tools ---


class SpawnSubAgentTool(BaseTool):
    """Start a long-running task in the background."""

    name = "spawn_subagent"
    description = (
        "Start a background task that runs independently without blocking the conversation. "
        "The sub-agent has access to all the same tools (search, files, browser, etc.). "
        "Returns a task_id — use check_task to retrieve results when ready. "
        "Best for: research, batch processing, long web browsing sessions, "
        "or any task that may take more than 30 seconds."
    )
    parameters = {
        "type": "object",
        "properties": {
            "task": {
                "type": "string",
                "description": (
                    "Clear, self-contained description of what the sub-agent should do. "
                    "Include all context it needs — it has no memory of the current conversation."
                ),
            },
            "context": {
                "type": "string",
                "description": (
                    "Optional background context to prepend to the task "
                    "(e.g. user preferences, previously gathered facts)."
                ),
            },
        },
        "required": ["task"],
    }

    def __init__(self, manager: SubAgentManager) -> None:
        self._manager = manager

    async def execute(self, **kwargs) -> ToolResult:
        task = kwargs.get("task", "").strip()
        context = kwargs.get("context", "").strip()

        if not task:
            return ToolResult(success=False, output="", error="task is required")

        try:
            task_id = await self._manager.spawn(task, context_hint=context)
            return ToolResult(
                success=True,
                output=(
                    f"Background task started (id: {task_id}).\n"
                    "The sub-agent is now working independently. "
                    f"Call check_task(task_id='{task_id}') to get the result when ready."
                ),
            )
        except RuntimeError as exc:
            return ToolResult(success=False, output="", error=str(exc))
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Failed to spawn task: {exc}")


class CheckTaskTool(BaseTool):
    """Check the status or result of a background task."""

    name = "check_task"
    description = (
        "Check the status of a background task started with spawn_subagent. "
        "Returns 'running' (still in progress), 'done: <result>' (finished), "
        "or 'failed: <error>' (something went wrong)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "The task ID returned by spawn_subagent.",
            },
        },
        "required": ["task_id"],
    }

    def __init__(self, manager: SubAgentManager) -> None:
        self._manager = manager

    async def execute(self, **kwargs) -> ToolResult:
        task_id = kwargs.get("task_id", "").strip()
        if not task_id:
            return ToolResult(success=False, output="", error="task_id is required")
        return ToolResult(success=True, output=self._manager.check(task_id))


class CancelTaskTool(BaseTool):
    """Cancel a running background task."""

    name = "cancel_task"
    description = "Cancel a background task that is currently running."
    parameters = {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "The task ID to cancel.",
            },
        },
        "required": ["task_id"],
    }

    def __init__(self, manager: SubAgentManager) -> None:
        self._manager = manager

    async def execute(self, **kwargs) -> ToolResult:
        task_id = kwargs.get("task_id", "").strip()
        if not task_id:
            return ToolResult(success=False, output="", error="task_id is required")
        cancelled = self._manager.cancel(task_id)
        if cancelled:
            return ToolResult(success=True, output=f"Task '{task_id}' has been cancelled.")
        return ToolResult(
            success=False,
            output="",
            error=f"Task '{task_id}' not found or is not running.",
        )


class ListTasksTool(BaseTool):
    """List all background tasks and their statuses."""

    name = "list_tasks"
    description = "List all background tasks (running, done, failed, cancelled) with their IDs and status."
    parameters = {"type": "object", "properties": {}}

    def __init__(self, manager: SubAgentManager) -> None:
        self._manager = manager

    async def execute(self, **kwargs) -> ToolResult:
        tasks = self._manager.list_tasks()
        if not tasks:
            return ToolResult(success=True, output="No background tasks yet.")
        lines = [f"Background tasks ({len(tasks)}):"]
        for t in tasks:
            lines.append(
                f"  [{t['id']}] {t['status']:10s} {t['elapsed_s']}s — {t['prompt']}"
            )
        return ToolResult(success=True, output="\n".join(lines))
