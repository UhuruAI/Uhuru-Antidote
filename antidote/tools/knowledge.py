"""Document knowledge base tools.

Exposes three tools to the LLM:
  ingest_document  — parse a file and add it to the searchable knowledge base
  search_documents — retrieve relevant passages from ingested documents
  list_documents   — show what documents have been ingested
"""

from __future__ import annotations

import os

from antidote.tools.base import BaseTool, ToolResult


class IngestDocumentTool(BaseTool):
    name = "ingest_document"
    description = (
        "Parse and index a document file so you can search it later. "
        "Supports PDF, DOCX, XLSX, TXT, and Markdown files. "
        "Provide the full file path. "
        "After ingestion you can use search_documents to find relevant content."
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Absolute path to the document file to ingest.",
            },
        },
        "required": ["path"],
    }

    def __init__(self, doc_store) -> None:
        self._store = doc_store

    async def execute(self, **kwargs) -> ToolResult:
        path = kwargs.get("path", "").strip()
        if not path:
            return ToolResult(success=False, output="", error="path is required")
        if not os.path.exists(path):
            return ToolResult(success=False, output="", error=f"File not found: {path}")

        try:
            count = await self._store.ingest(path)
            if count == 0:
                return ToolResult(
                    success=False,
                    output="",
                    error="No text could be extracted from the file. Check that it is not empty or encrypted.",
                )
            return ToolResult(
                success=True,
                output=f"Ingested '{os.path.basename(path)}' — {count} chunk(s) indexed and ready to search.",
            )
        except Exception as exc:
            return ToolResult(success=False, output="", error=str(exc))


class SearchDocumentsTool(BaseTool):
    name = "search_documents"
    description = (
        "Search the document knowledge base for passages relevant to a query. "
        "Returns the most relevant text excerpts from ingested documents. "
        "Use this when you need to find specific information from uploaded files."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "The search query — describe what you are looking for.",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum number of results to return (default 5, max 10).",
                "default": 5,
            },
        },
        "required": ["query"],
    }

    def __init__(self, doc_store) -> None:
        self._store = doc_store

    async def execute(self, **kwargs) -> ToolResult:
        query = kwargs.get("query", "").strip()
        limit = min(int(kwargs.get("limit", 5)), 10)

        if not query:
            return ToolResult(success=False, output="", error="query is required")

        try:
            results = await self._store.search(query, limit=limit)
            if not results:
                return ToolResult(
                    success=True,
                    output="No relevant passages found. Try ingesting a document first with ingest_document.",
                )

            lines = [f"Found {len(results)} relevant passage(s):\n"]
            for i, r in enumerate(results, 1):
                score_pct = int(r["score"] * 100)
                lines.append(
                    f"[{i}] {r['filename']} (chunk {r['chunk_index']}, relevance {score_pct}%)\n"
                    f"{r['content'][:600]}{'...' if len(r['content']) > 600 else ''}\n"
                )
            return ToolResult(success=True, output="\n".join(lines))
        except Exception as exc:
            return ToolResult(success=False, output="", error=str(exc))


class ListDocumentsTool(BaseTool):
    name = "list_documents"
    description = (
        "List all documents currently in the knowledge base. "
        "Shows which files have been ingested and are searchable."
    )
    parameters = {
        "type": "object",
        "properties": {},
    }

    def __init__(self, doc_store) -> None:
        self._store = doc_store

    async def execute(self, **kwargs) -> ToolResult:
        try:
            names = await self._store.list_documents()
            if not names:
                return ToolResult(
                    success=True,
                    output="No documents ingested yet. Use ingest_document to add files.",
                )
            return ToolResult(
                success=True,
                output="Ingested documents:\n" + "\n".join(f"  - {n}" for n in names),
            )
        except Exception as exc:
            return ToolResult(success=False, output="", error=str(exc))


class ScheduleTaskTool(BaseTool):
    """Manage scheduled cron jobs at runtime via conversation."""

    name = "schedule_task"
    description = (
        "Create, remove, or list scheduled recurring tasks. "
        "Tasks run automatically on a cron schedule and trigger a prompt to the AI. "
        "Use this for daily briefings, weekly summaries, reminders, etc.\n\n"
        "Actions: 'add', 'remove', 'list'\n\n"
        "Cron format: 'minute hour day month weekday' — e.g. '0 9 * * 1-5' = weekdays at 9am."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["add", "remove", "list"],
                "description": "What to do: add a new job, remove one, or list all.",
            },
            "id": {
                "type": "string",
                "description": "Unique job identifier (required for add/remove).",
            },
            "cron": {
                "type": "string",
                "description": "5-part cron expression (required for add). E.g. '0 9 * * 1-5'.",
            },
            "prompt": {
                "type": "string",
                "description": "The prompt the AI will receive when the job fires (required for add).",
            },
            "chat_id": {
                "type": "string",
                "description": "Telegram chat ID to send the response to (required for add).",
            },
        },
        "required": ["action"],
    }

    def __init__(self, scheduler) -> None:
        self._scheduler = scheduler

    async def execute(self, **kwargs) -> ToolResult:
        action = kwargs.get("action", "list")

        if action == "list":
            jobs = self._scheduler.list_jobs()
            if not jobs:
                return ToolResult(success=True, output="No scheduled tasks configured.")
            lines = [f"Scheduled tasks ({len(jobs)}):"]
            for j in jobs:
                lines.append(f"  [{j['id']}] {j['cron']} → \"{j['prompt'][:80]}\"")
            return ToolResult(success=True, output="\n".join(lines))

        elif action == "add":
            job_id = kwargs.get("id", "").strip()
            cron = kwargs.get("cron", "").strip()
            prompt = kwargs.get("prompt", "").strip()
            chat_id = kwargs.get("chat_id", "").strip()
            if not all([job_id, cron, prompt, chat_id]):
                return ToolResult(success=False, output="", error="id, cron, prompt, and chat_id are all required for add.")
            self._scheduler.add_job(job_id, cron, prompt, chat_id)
            return ToolResult(success=True, output=f"Scheduled task '{job_id}' created: [{cron}] \"{prompt}\"")

        elif action == "remove":
            job_id = kwargs.get("id", "").strip()
            if not job_id:
                return ToolResult(success=False, output="", error="id is required for remove.")
            removed = self._scheduler.remove_job(job_id)
            if removed:
                return ToolResult(success=True, output=f"Scheduled task '{job_id}' removed.")
            return ToolResult(success=False, output="", error=f"No task found with id '{job_id}'.")

        return ToolResult(success=False, output="", error=f"Unknown action: {action}")
