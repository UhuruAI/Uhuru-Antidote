"""Antidote Skills System.

A skill is a self-contained Python package that adds tools to the agent.
Skills live in two places:

  Built-in skills:  antidote/skills/{skill_name}/
  User skills:      ~/.antidote/skills/{skill_name}/

Each skill package must expose a get_tools(config) function:

    # antidote/skills/my_skill/__init__.py
    from antidote.tools.base import BaseTool, ToolResult

    def get_tools(config) -> list[BaseTool]:
        return [MyTool(config)]

Skills are auto-discovered by ToolRegistry.scan_skills_dir() and enabled/disabled
via the config:

    {
        "skills": {
            "enabled": ["weather", "places"],  // only load these
            "user_skills_dir": "~/.antidote/skills"
        }
    }

If skills.enabled is empty or not set, ALL discovered skills are loaded.
"""
