from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import sys

from antidote.tools.base import BaseTool, ToolResult
from antidote.providers.base import ToolDefinition
from antidote.security import leak_detector

logger = logging.getLogger(__name__)


class _SecureToolWrapper(BaseTool):
    """Wraps a BaseTool to scan inputs and outputs for secrets/PII."""

    def __init__(self, inner: BaseTool, activity_log=None) -> None:
        self._inner = inner
        self._activity_log = activity_log
        self.name = inner.name
        self.description = inner.description
        self.parameters = inner.parameters

    async def execute(self, **kwargs) -> ToolResult:
        # Scan input arguments for secrets
        args_str = json.dumps(kwargs, default=str)
        clean_args_str, _ = leak_detector.scan_and_redact(args_str, context="input")
        if clean_args_str != args_str:
            kwargs = json.loads(clean_args_str)

        result = await self._inner.execute(**kwargs)

        # Scan output for secrets
        clean_output, _ = leak_detector.scan_and_redact(result.output or "", context="output")
        if clean_output != result.output:
            result = ToolResult(
                success=result.success,
                output=clean_output,
                error=result.error,
            )

        # Log to ActivityLog (fire-and-forget; never blocks the tool result)
        if self._activity_log is not None:
            try:
                details = json.dumps({"output": (result.output or "")[:300]}, default=str)
                asyncio.get_running_loop().create_task(
                    self._activity_log.log(
                        event_type="tool_call",
                        actor="agent",
                        action=self.name,
                        resource_type="tool",
                        resource_id=self.name,
                        details=details,
                        success=result.success,
                    )
                )
            except RuntimeError:
                pass  # No running loop — ignore

        return result


class ToolRegistry:
    def __init__(self, leak_detection: bool = True, activity_log=None):
        self._tools: dict[str, BaseTool] = {}
        self._leak_detection = leak_detection
        self._activity_log = activity_log

    def register(self, tool: BaseTool) -> None:
        wrapped = (
            _SecureToolWrapper(tool, activity_log=self._activity_log)
            if self._leak_detection
            else tool
        )
        self._tools[tool.name] = wrapped

    def set_activity_log(self, activity_log) -> None:
        """Late-bind an ActivityLog instance after initial registry construction."""
        self._activity_log = activity_log
        for tool in self._tools.values():
            if isinstance(tool, _SecureToolWrapper):
                tool._activity_log = activity_log

    def get(self, name: str) -> BaseTool | None:
        return self._tools.get(name)

    def all(self) -> list[BaseTool]:
        return list(self._tools.values())

    def as_definitions(self) -> list[ToolDefinition]:
        """Convert all tools to ToolDefinition for LLM."""
        return [
            ToolDefinition(
                name=t.name,
                description=t.description,
                parameters=t.parameters,
            )
            for t in self._tools.values()
        ]

    def scan_skills_dir(
        self,
        skills_dir: str,
        config=None,
        enabled: list[str] | None = None,
    ) -> int:
        """Auto-discover and register skills from a directory.

        Each subdirectory with an ``__init__.py`` exposing a
        ``get_tools(config)`` function is treated as a skill package.

        Args:
            skills_dir: Absolute path to the skills directory.
            config:     Antidote config object forwarded to each skill.
            enabled:    Optional allowlist of skill names (lowercase).
                        If empty or None, all discovered skills are loaded.

        Returns:
            Total number of tools registered across all loaded skills.
        """
        if not os.path.isdir(skills_dir):
            return 0

        enabled_lower = [e.lower() for e in enabled] if enabled else []
        total = 0

        for entry in sorted(os.listdir(skills_dir)):
            skill_path = os.path.join(skills_dir, entry)
            init_path = os.path.join(skill_path, "__init__.py")
            if not os.path.isdir(skill_path) or not os.path.exists(init_path):
                continue

            skill_name = entry.lower()
            if enabled_lower and skill_name not in enabled_lower:
                logger.debug("Skill '%s' not in enabled list — skipped", skill_name)
                continue

            try:
                module_name = f"antidote_skill_{skill_name}"
                if module_name not in sys.modules:
                    spec = importlib.util.spec_from_file_location(module_name, init_path)
                    module = importlib.util.module_from_spec(spec)
                    sys.modules[module_name] = module
                    spec.loader.exec_module(module)
                else:
                    module = sys.modules[module_name]

                if not hasattr(module, "get_tools"):
                    logger.warning(
                        "Skill '%s' missing get_tools() — skipped", skill_name
                    )
                    continue

                skill_tools = module.get_tools(config)
                for tool in skill_tools:
                    self.register(tool)
                    total += 1
                logger.info("Skill '%s': %d tool(s) loaded", skill_name, len(skill_tools))

            except Exception as exc:
                logger.warning("Failed to load skill '%s': %s", skill_name, exc)

        return total
