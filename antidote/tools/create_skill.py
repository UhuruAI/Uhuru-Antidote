"""Skill creator tool for Antidote.

Lets the AI scaffold a new user skill package at runtime by generating the
boilerplate files. Once created, the skill appears in ~/.antidote/skills/
and is auto-loaded on next bot restart (or if scan_skills_dir is called again).

A skill package follows this layout:
    ~/.antidote/skills/{skill_name}/
        __init__.py   ← defines get_tools(config) → list[BaseTool]
        README.md     ← optional human-readable description
        config.json   ← optional skill-level defaults

The generated __init__.py contains a working template that the user (or AI)
can edit to add real logic.
"""

from __future__ import annotations

import json
import logging
import os
import re

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

_SKILL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,30}$")

_INIT_TEMPLATE = '''\
"""
{skill_name} skill for Antidote.

Auto-generated scaffold — edit this file to implement your skill.

Add your tool logic inside {class_name}.execute() then restart Antidote.
"""

from __future__ import annotations

from antidote.tools.base import BaseTool, ToolResult


class {class_name}(BaseTool):
    name = "{tool_name}"
    description = "{description}"
    parameters = {{
        "type": "object",
        "properties": {{
            "input": {{
                "type": "string",
                "description": "Input for the {skill_name} skill.",
            }},
        }},
        "required": ["input"],
    }}

    def __init__(self, config=None) -> None:
        self._config = config

    async def execute(self, **kwargs) -> ToolResult:
        value = kwargs.get("input", "").strip()
        if not value:
            return ToolResult(success=False, output="", error="input is required")

        # TODO: implement your skill logic here
        return ToolResult(
            success=True,
            output=f"{skill_name} skill received: {{value}}",
        )


def get_tools(config=None) -> list[BaseTool]:
    """Return the tools provided by this skill."""
    return [{class_name}(config)]
'''

_README_TEMPLATE = """\
# {skill_name} Skill

Auto-generated Antidote skill scaffold.

## What it does

TODO: describe what this skill does.

## Setup

TODO: list any API keys or config needed.
Store secrets with: `antidote secrets set MY_KEY value`

## Tools

- `{tool_name}`: TODO — describe the tool.
"""


class CreateSkillTool(BaseTool):
    """Scaffold a new user skill package in ~/.antidote/skills/."""

    name = "create_skill"
    description = (
        "Create a new skill package with boilerplate code in ~/.antidote/skills/. "
        "After creation the skill can be edited and loaded on next bot restart. "
        "Skill names must be lowercase letters, numbers, or underscores (2-30 chars)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": (
                    "Skill name — lowercase, no spaces (e.g. 'stock_price', 'currency_converter'). "
                    "Becomes the tool name prefix."
                ),
            },
            "description": {
                "type": "string",
                "description": "One-sentence description of what the skill does.",
            },
        },
        "required": ["name", "description"],
    }

    def __init__(self, user_skills_dir: str) -> None:
        self._skills_dir = os.path.expanduser(user_skills_dir)

    async def execute(self, **kwargs) -> ToolResult:
        name = kwargs.get("name", "").strip().lower().replace(" ", "_").replace("-", "_")
        description = kwargs.get("description", "").strip()

        if not name:
            return ToolResult(success=False, output="", error="name is required")
        if not _SKILL_NAME_RE.match(name):
            return ToolResult(
                success=False,
                output="",
                error=(
                    f"Invalid skill name '{name}'. "
                    "Must be 2-30 lowercase letters, numbers, or underscores."
                ),
            )
        if not description:
            return ToolResult(success=False, output="", error="description is required")

        skill_dir = os.path.join(self._skills_dir, name)
        if os.path.exists(skill_dir):
            return ToolResult(
                success=False,
                output="",
                error=f"Skill '{name}' already exists at {skill_dir}",
            )

        # Derive class and tool names from skill name
        class_name = "".join(part.capitalize() for part in name.split("_")) + "Tool"
        tool_name = name  # tool is named after the skill

        try:
            os.makedirs(skill_dir, exist_ok=True)

            init_content = _INIT_TEMPLATE.format(
                skill_name=name,
                class_name=class_name,
                tool_name=tool_name,
                description=description,
            )
            with open(os.path.join(skill_dir, "__init__.py"), "w", encoding="utf-8") as f:
                f.write(init_content)

            readme_content = _README_TEMPLATE.format(
                skill_name=name,
                tool_name=tool_name,
            )
            with open(os.path.join(skill_dir, "README.md"), "w", encoding="utf-8") as f:
                f.write(readme_content)

            with open(os.path.join(skill_dir, "config.json"), "w", encoding="utf-8") as f:
                json.dump({"skill": name, "enabled": True}, f, indent=2)

            logger.info("Skill '%s' scaffolded at %s", name, skill_dir)
            return ToolResult(
                success=True,
                output=(
                    f"Skill '{name}' created at:\n  {skill_dir}\n\n"
                    f"Files created:\n"
                    f"  __init__.py  — edit execute() to add your logic\n"
                    f"  README.md    — document your skill\n"
                    f"  config.json  — skill settings\n\n"
                    f"The skill exposes a tool named '{tool_name}'.\n"
                    f"Restart Antidote (or run scan_skills_dir) to activate it."
                ),
            )
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Failed to create skill: {exc}")
