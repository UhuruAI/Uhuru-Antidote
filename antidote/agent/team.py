"""Agent team collaboration for Antidote.

Parses AGENTS.md for named specialist sections (## @researcher, ## @writer, etc.)
and exposes a `delegate_to_specialist` tool that lets the main agent hand off
sub-tasks to the right expert with a custom persona.

How it works:
  1. AGENTS.md is scanned for sections starting with "## @name"
  2. Each section's content becomes that specialist's system prompt
  3. The LLM calls delegate_to_specialist(agent="researcher", task="...")
  4. A one-shot LLM call is made with: specialist system prompt + task
  5. The result is returned to the main agent, who weaves it into the response

AGENTS.md format example:

    ## @researcher
    You are a meticulous research specialist. Your job is to find accurate
    information, verify facts, and summarize sources clearly. Always cite
    where information comes from and note confidence levels.

    ## @writer
    You are a professional business writer. You craft clear, concise content
    tailored to the audience. You avoid jargon, use active voice, and always
    deliver polished copy that sounds human.

    ## @analyst
    You are a data analyst. You extract insights from numbers, spot trends,
    and present findings in plain English with supporting data points.

Config:
    team.enabled: true   (set to false to disable the delegate tool)
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from antidote.providers.base import Message
from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

# Pattern: lines starting with "## @name" (case-insensitive)
_SECTION_RE = re.compile(r"^##\s+@(\w+)\s*$", re.MULTILINE | re.IGNORECASE)


def _parse_specialists(agents_md: str) -> dict[str, str]:
    """Parse AGENTS.md and return {specialist_name: system_prompt}."""
    specialists: dict[str, str] = {}
    matches = list(_SECTION_RE.finditer(agents_md))

    for i, match in enumerate(matches):
        name = match.group(1).lower()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(agents_md)
        soul = agents_md[start:end].strip()
        if soul:
            specialists[name] = soul
            logger.debug("Loaded specialist '@%s' (%d chars)", name, len(soul))

    return specialists


class AgentTeam:
    """Loads specialist agents from AGENTS.md and delegates tasks to them.

    Usage:
        team = AgentTeam(config, provider)
        team.load()
        tools.register(DelegateToSpecialistTool(team))
    """

    def __init__(self, config, provider) -> None:
        self._config = config
        self._provider = provider
        self._specialists: dict[str, str] = {}

    def load(self, agents_md_path: str | None = None) -> None:
        """Parse AGENTS.md for specialist sections."""
        if agents_md_path is None:
            identity = self._config.identity
            rel_path = identity.get("agents", "workspace/AGENTS.md")
            base = os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            )
            agents_md_path = os.path.join(base, rel_path)

        try:
            content = Path(agents_md_path).read_text(encoding="utf-8")
            self._specialists = _parse_specialists(content)
            if self._specialists:
                logger.info(
                    "Agent team loaded: %s",
                    ", ".join(f"@{n}" for n in self._specialists),
                )
            else:
                logger.info(
                    "No specialist agents found in AGENTS.md. "
                    "Add sections like '## @researcher' to define specialists."
                )
        except FileNotFoundError:
            logger.info(
                "AGENTS.md not found at %s — team delegation disabled.", agents_md_path
            )
        except Exception as exc:
            logger.warning("Failed to load AGENTS.md: %s", exc)

    def list_specialists(self) -> list[str]:
        return list(self._specialists.keys())

    async def delegate(self, agent_name: str, task: str, tools=None) -> str:
        """Run a task with a named specialist. Returns the specialist's response."""
        name = agent_name.lstrip("@").lower()
        soul = self._specialists.get(name)

        if not soul:
            available = ", ".join(f"@{n}" for n in self._specialists) or "none defined"
            return (
                f"No specialist '@{name}' found. "
                f"Available specialists: {available}. "
                "Add '## @{name}' sections to AGENTS.md to define specialists."
            )

        messages = [
            Message(role="system", content=soul),
            Message(role="user", content=task),
        ]

        tool_defs = tools.as_definitions() if tools else None

        try:
            response = await self._provider.chat(
                messages=messages,
                tools=tool_defs,
            )
            return response.content or "(no response from specialist)"
        except Exception as exc:
            logger.error("Specialist '@%s' call failed: %s", name, exc)
            return f"Specialist '@{name}' encountered an error: {exc}"


class DelegateToSpecialistTool(BaseTool):
    """Hand off a sub-task to a named specialist agent."""

    name = "delegate_to_specialist"
    description = (
        "Delegate a sub-task to a named specialist agent defined in AGENTS.md. "
        "Each specialist has a unique persona and expertise. "
        "Use list_specialists to see who is available. "
        "Examples: @researcher for fact-finding, @writer for drafting content, "
        "@analyst for data interpretation."
    )
    parameters = {
        "type": "object",
        "properties": {
            "agent": {
                "type": "string",
                "description": (
                    "Specialist name (without @), e.g. 'researcher', 'writer', 'analyst'. "
                    "Use list_specialists to see all available specialists."
                ),
            },
            "task": {
                "type": "string",
                "description": (
                    "Clear, self-contained task description for the specialist. "
                    "Include all context they need to complete the task."
                ),
            },
        },
        "required": ["agent", "task"],
    }

    def __init__(self, team: AgentTeam, tools=None) -> None:
        self._team = team
        self._tools = tools

    async def execute(self, **kwargs) -> ToolResult:
        agent = kwargs.get("agent", "").strip()
        task = kwargs.get("task", "").strip()

        if not agent:
            return ToolResult(success=False, output="", error="agent is required")
        if not task:
            return ToolResult(success=False, output="", error="task is required")

        result = await self._team.delegate(agent, task, tools=self._tools)
        return ToolResult(success=True, output=f"[@{agent}]:\n{result}")


class ListSpecialistsTool(BaseTool):
    """List all available specialist agents."""

    name = "list_specialists"
    description = (
        "List all specialist agents defined in AGENTS.md that can be delegated tasks. "
        "Use delegate_to_specialist to hand off work to one of them."
    )
    parameters = {"type": "object", "properties": {}}

    def __init__(self, team: AgentTeam) -> None:
        self._team = team

    async def execute(self, **kwargs) -> ToolResult:
        specialists = self._team.list_specialists()
        if not specialists:
            return ToolResult(
                success=True,
                output=(
                    "No specialist agents defined. "
                    "Add '## @researcher', '## @writer' etc. sections to AGENTS.md."
                ),
            )
        lines = [f"Available specialists ({len(specialists)}):"]
        for name in specialists:
            lines.append(f"  @{name}")
        lines.append("\nUse delegate_to_specialist(agent='name', task='...') to delegate work.")
        return ToolResult(success=True, output="\n".join(lines))
