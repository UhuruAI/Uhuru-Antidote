"""Composio integration tool for Antidote.

Composio provides OAuth-based access to 1000+ apps (Gmail, Google Calendar,
Slack, Notion, GitHub, Linear, HubSpot, and more) through a unified API.

Setup (one-time, on the server):
    pip install composio-core
    composio login            # authenticate your Composio account
    composio add gmail        # connect Gmail via OAuth
    composio add googlecalendar
    # ... etc.

The Composio API key is stored in Antidote's SecretStore under "COMPOSIO_API_KEY".
The entity_id identifies whose connected accounts to use (default: "default").

Config (~/.antidote/config.json):
    {
        "composio": {
            "entity_id": "default"
        }
    }

Example LLM calls:
    composio_action(app="gmail", action="GMAIL_FETCH_EMAILS", params={"max_results": 5})
    composio_action(app="googlecalendar", action="GOOGLECALENDAR_LIST_EVENTS", params={})
    composio_action(app="slack", action="SLACK_SENDS_A_MESSAGE",
                    params={"channel": "#general", "text": "Hello from Antidote!"})
"""

from __future__ import annotations

import json
import logging

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)


def _get_toolset(api_key: str, entity_id: str):
    """Instantiate a Composio toolset, raising ImportError if not installed."""
    try:
        from composio_core import ComposioToolSet
    except ImportError:
        try:
            # Older package name
            from composio import ComposioToolSet  # type: ignore
        except ImportError:
            raise ImportError(
                "composio-core not installed. "
                "Install with: pip install composio-core"
            )
    return ComposioToolSet(api_key=api_key, entity_id=entity_id)


class ComposioActionTool(BaseTool):
    """Execute an action on any Composio-connected app."""

    name = "composio_action"
    description = (
        "Execute an action on a connected app via Composio. "
        "Supports Gmail, Google Calendar, Slack, Notion, GitHub, Linear, HubSpot, and 1000+ more. "
        "Use composio_list_apps to see connected apps, and composio_list_actions to find action names. "
        "Apps must be connected first: run 'composio add <app>' on the server."
    )
    parameters = {
        "type": "object",
        "properties": {
            "app": {
                "type": "string",
                "description": (
                    "The app identifier, e.g. 'gmail', 'googlecalendar', 'slack', "
                    "'notion', 'github', 'linear'."
                ),
            },
            "action": {
                "type": "string",
                "description": (
                    "The action name, e.g. 'GMAIL_FETCH_EMAILS', "
                    "'GOOGLECALENDAR_LIST_EVENTS', 'SLACK_SENDS_A_MESSAGE'. "
                    "Use composio_list_actions to discover available actions."
                ),
            },
            "params": {
                "type": "object",
                "description": "Parameters for the action (varies by action type).",
            },
        },
        "required": ["app", "action"],
    }

    def __init__(self, api_key: str, entity_id: str = "default") -> None:
        self._api_key = api_key
        self._entity_id = entity_id

    async def execute(self, **kwargs) -> ToolResult:
        app = kwargs.get("app", "").strip().lower()
        action = kwargs.get("action", "").strip()
        params = kwargs.get("params") or {}

        if not app:
            return ToolResult(success=False, output="", error="app is required")
        if not action:
            return ToolResult(success=False, output="", error="action is required")

        try:
            import asyncio

            toolset = _get_toolset(self._api_key, self._entity_id)
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(
                None,
                lambda: toolset.execute_action(
                    action=action,
                    params=params,
                    entity_id=self._entity_id,
                ),
            )
        except ImportError as exc:
            return ToolResult(success=False, output="", error=str(exc))
        except Exception as exc:
            err = str(exc)
            if "not connected" in err.lower() or "unauthorized" in err.lower():
                return ToolResult(
                    success=False,
                    output="",
                    error=(
                        f"App '{app}' is not connected. "
                        f"SSH into the server and run: composio add {app}"
                    ),
                )
            return ToolResult(success=False, output="", error=f"Composio error: {err}")

        if isinstance(result, dict):
            output = json.dumps(result, indent=2, default=str)
        else:
            output = str(result)

        if len(output) > 3000:
            output = output[:3000] + "\n... [truncated]"

        return ToolResult(success=True, output=output)


class ComposioListAppsTool(BaseTool):
    """List all apps currently connected via Composio."""

    name = "composio_list_apps"
    description = (
        "List all apps currently connected via Composio OAuth "
        "(e.g. Gmail, Slack, Notion, GitHub). "
        "Use this to check what integrations are available before calling composio_action."
    )
    parameters = {"type": "object", "properties": {}}

    def __init__(self, api_key: str, entity_id: str = "default") -> None:
        self._api_key = api_key
        self._entity_id = entity_id

    async def execute(self, **kwargs) -> ToolResult:
        try:
            import asyncio

            toolset = _get_toolset(self._api_key, self._entity_id)
            loop = asyncio.get_running_loop()
            connections = await loop.run_in_executor(
                None, lambda: toolset.get_connected_accounts()
            )
        except ImportError as exc:
            return ToolResult(success=False, output="", error=str(exc))
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Composio error: {exc}")

        if not connections:
            return ToolResult(
                success=True,
                output=(
                    "No apps connected yet. "
                    "SSH into the server and run: composio add gmail  (or any other app)"
                ),
            )

        lines = [f"Connected apps ({len(connections)}):"]
        for conn in connections:
            app_name = getattr(conn, "appUniqueId", None) or getattr(conn, "app", "unknown")
            status = getattr(conn, "status", "active")
            lines.append(f"  - {app_name}  [{status}]")
        return ToolResult(success=True, output="\n".join(lines))


class ComposioListActionsTool(BaseTool):
    """List available actions for a connected Composio app."""

    name = "composio_list_actions"
    description = (
        "List the available actions for a specific Composio-connected app. "
        "Use this to discover valid action names before calling composio_action."
    )
    parameters = {
        "type": "object",
        "properties": {
            "app": {
                "type": "string",
                "description": "The app to list actions for, e.g. 'gmail', 'slack', 'notion'.",
            },
        },
        "required": ["app"],
    }

    def __init__(self, api_key: str, entity_id: str = "default") -> None:
        self._api_key = api_key
        self._entity_id = entity_id

    async def execute(self, **kwargs) -> ToolResult:
        app = kwargs.get("app", "").strip().lower()
        if not app:
            return ToolResult(success=False, output="", error="app is required")

        try:
            import asyncio

            toolset = _get_toolset(self._api_key, self._entity_id)
            loop = asyncio.get_running_loop()
            actions = await loop.run_in_executor(
                None,
                lambda: toolset.get_tools(apps=[app.upper()]),
            )
        except ImportError as exc:
            return ToolResult(success=False, output="", error=str(exc))
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Composio error: {exc}")

        if not actions:
            return ToolResult(
                success=True,
                output=f"No actions found for '{app}'. Is it connected? Run: composio add {app}",
            )

        lines = [f"Available actions for {app} ({len(actions)}):"]
        for a in actions[:50]:  # cap output
            action_name = getattr(a, "name", str(a))
            desc = getattr(a, "description", "")
            lines.append(f"  - {action_name}" + (f": {desc[:80]}" if desc else ""))
        if len(actions) > 50:
            lines.append(f"  ... and {len(actions) - 50} more")
        return ToolResult(success=True, output="\n".join(lines))
