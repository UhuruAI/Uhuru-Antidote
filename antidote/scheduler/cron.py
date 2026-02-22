"""Cron-based task scheduler for Antidote.

Loads scheduled jobs from ~/.antidote/schedules.json and fires them on
schedule using APScheduler. Each job creates a synthetic IncomingMessage
and feeds it through the normal agent loop — the AI processes it just like
a real user message and the response is sent via Telegram.

Schedule file format (~/.antidote/schedules.json):
    [
      {
        "id": "morning-briefing",
        "cron": "0 9 * * 1-5",
        "prompt": "Good morning! Give me a briefing: weather, calendar, top 3 tasks.",
        "chat_id": "123456789"
      },
      {
        "id": "weekly-review",
        "cron": "0 17 * * 5",
        "prompt": "It's Friday afternoon. Summarize this week and list next steps.",
        "chat_id": "123456789"
      }
    ]

The schedule_task tool (registered in main.py) lets the AI create/delete/list
schedules at runtime via conversation.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from typing import Callable, Awaitable

from antidote.channels.base import IncomingMessage

logger = logging.getLogger(__name__)

SCHEDULES_PATH = os.path.expanduser("~/.antidote/schedules.json")

# Sentinel chat_id used for scheduler-triggered messages
SCHEDULER_SENDER_ID = "scheduler"
SCHEDULER_SENDER_NAME = "Scheduled Task"


def _load_schedules() -> list[dict]:
    """Read schedules.json, returning empty list if absent or malformed."""
    if not os.path.exists(SCHEDULES_PATH):
        return []
    try:
        with open(SCHEDULES_PATH, "r") as f:
            return json.load(f)
    except Exception as exc:
        logger.warning("Could not load schedules.json: %s", exc)
        return []


def _save_schedules(schedules: list[dict]) -> None:
    """Persist schedules to disk."""
    os.makedirs(os.path.dirname(SCHEDULES_PATH), exist_ok=True)
    with open(SCHEDULES_PATH, "w") as f:
        json.dump(schedules, f, indent=2)


class CronScheduler:
    """Wraps APScheduler to fire agent prompts on a cron schedule.

    Usage (in main.py):
        scheduler = CronScheduler(on_message=agent.process_message, default_chat_id="123")
        scheduler.start()
        # ... run event loop ...
        scheduler.stop()
    """

    def __init__(
        self,
        on_message: Callable[[IncomingMessage], Awaitable[str]],
        send_response: Callable[[str, str], Awaitable[None]],
        default_chat_id: str = "",
    ) -> None:
        self._on_message = on_message
        self._send_response = send_response  # async fn(chat_id, text)
        self._default_chat_id = default_chat_id
        self._scheduler = None

    def start(self) -> None:
        """Start the APScheduler and register all saved jobs."""
        try:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler
        except ImportError:
            logger.warning(
                "APScheduler not installed — cron scheduling disabled. "
                "Install it with: pip install apscheduler"
            )
            return

        self._scheduler = AsyncIOScheduler()
        schedules = _load_schedules()
        for job in schedules:
            self._register_job(job)

        self._scheduler.start()
        logger.info("Cron scheduler started with %d job(s)", len(schedules))

    def stop(self) -> None:
        """Shut down the scheduler gracefully."""
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None

    def _register_job(self, job: dict) -> None:
        """Add a single job to the APScheduler."""
        if self._scheduler is None:
            return
        try:
            from apscheduler.triggers.cron import CronTrigger
            cron_expr = job.get("cron", "")
            parts = cron_expr.strip().split()
            if len(parts) != 5:
                logger.warning("Invalid cron expression for job '%s': %s", job.get("id"), cron_expr)
                return

            trigger = CronTrigger(
                minute=parts[0],
                hour=parts[1],
                day=parts[2],
                month=parts[3],
                day_of_week=parts[4],
            )
            self._scheduler.add_job(
                self._fire_job,
                trigger=trigger,
                args=[job],
                id=job.get("id", str(uuid.uuid4())),
                replace_existing=True,
            )
            logger.info("Registered cron job '%s' [%s]", job.get("id"), cron_expr)
        except Exception as exc:
            logger.warning("Failed to register cron job '%s': %s", job.get("id"), exc)

    async def _fire_job(self, job: dict) -> None:
        """Called by APScheduler when a cron trigger fires."""
        prompt = job.get("prompt", "")
        chat_id = job.get("chat_id", self._default_chat_id)
        job_id = job.get("id", "unknown")

        if not prompt or not chat_id:
            logger.warning("Cron job '%s' missing prompt or chat_id — skipping", job_id)
            return

        logger.info("Firing scheduled job '%s'", job_id)

        incoming = IncomingMessage(
            text=prompt,
            sender_id=SCHEDULER_SENDER_ID,
            sender_name=SCHEDULER_SENDER_NAME,
            chat_id=chat_id,
            timestamp=time.time(),
        )

        try:
            response = await self._on_message(incoming)
            if response:
                await self._send_response(chat_id, response)
        except Exception as exc:
            logger.error("Cron job '%s' failed: %s", job_id, exc)

    # --- Runtime management (used by ScheduleTaskTool) ---

    def add_job(self, job_id: str, cron: str, prompt: str, chat_id: str) -> bool:
        """Add a new scheduled job and persist it."""
        schedules = _load_schedules()
        # Remove any existing job with the same id
        schedules = [s for s in schedules if s.get("id") != job_id]
        new_job = {"id": job_id, "cron": cron, "prompt": prompt, "chat_id": chat_id}
        schedules.append(new_job)
        _save_schedules(schedules)
        self._register_job(new_job)
        return True

    def remove_job(self, job_id: str) -> bool:
        """Remove a scheduled job by ID."""
        schedules = _load_schedules()
        before = len(schedules)
        schedules = [s for s in schedules if s.get("id") != job_id]
        if len(schedules) == before:
            return False
        _save_schedules(schedules)
        if self._scheduler is not None:
            try:
                self._scheduler.remove_job(job_id)
            except Exception:
                pass
        return True

    def list_jobs(self) -> list[dict]:
        """Return all scheduled jobs."""
        return _load_schedules()
