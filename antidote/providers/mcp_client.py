"""MCP (Model Context Protocol) client for Antidote.

Connects to external MCP servers (stdio or HTTP) and auto-registers their
tools into the Antidote ToolRegistry. Any MCP-compatible server works without
writing custom tool code — this future-proofs integrations.

Config (~/.antidote/config.json):
    {
        "mcp": {
            "servers": [
                {
                    "name": "filesystem",
                    "type": "stdio",
                    "command": ["npx", "-y", "@modelcontextprotocol/server-filesystem",
                                "/home/user/documents"]
                },
                {
                    "name": "brave-search",
                    "type": "stdio",
                    "command": ["npx", "-y", "@modelcontextprotocol/server-brave-search"],
                    "env": {"BRAVE_API_KEY": "your-api-key"}
                },
                {
                    "name": "memory",
                    "type": "stdio",
                    "command": ["npx", "-y", "@modelcontextprotocol/server-memory"]
                }
            ]
        }
    }

Usage (in main.py):
    mcp = MCPClient(config)
    mcp_tools = await mcp.load_tools()
    for tool in mcp_tools:
        tools.register(tool)
    # ... run bot ...
    await mcp.close()

Dependencies:
    pip install mcp

MCP tool names are prefixed with "mcp_{server_name}_" to avoid collisions.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Callable, Awaitable

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)


class _MCPProxyTool(BaseTool):
    """Wraps a single MCP server tool as an Antidote BaseTool."""

    def __init__(
        self,
        tool_name: str,
        tool_description: str,
        tool_schema: dict,
        server_name: str,
        call_fn: Callable[[str, dict], Awaitable[Any]],
    ) -> None:
        self.name = f"mcp_{server_name}_{tool_name}"
        self.description = f"[MCP:{server_name}] {tool_description}"
        self.parameters = tool_schema or {"type": "object", "properties": {}}
        self._tool_name = tool_name
        self._call_fn = call_fn

    async def execute(self, **kwargs) -> ToolResult:
        try:
            result = await self._call_fn(self._tool_name, kwargs)
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"MCP error: {exc}")

        if isinstance(result, (dict, list)):
            output = json.dumps(result, indent=2, default=str)
        else:
            output = str(result)

        if len(output) > 4_000:
            output = output[:4_000] + "\n... [truncated]"

        return ToolResult(success=True, output=output)


class MCPClient:
    """Manages persistent connections to MCP stdio servers.

    Connections are opened on load_tools() and kept alive until close().
    Each server's tools are returned as _MCPProxyTool instances.
    """

    def __init__(self, config) -> None:
        self._config = config
        # Each entry: (stdio_cm, session_cm) async context managers kept open
        self._open_cms: list[tuple] = []

    async def load_tools(self) -> list[BaseTool]:
        """Connect to all configured MCP servers and return their tools."""
        mcp_cfg = self._config.get("mcp", None)
        if mcp_cfg is None:
            return []

        if hasattr(mcp_cfg, "to_dict"):
            mcp_cfg = mcp_cfg.to_dict()

        servers = mcp_cfg.get("servers", []) if mcp_cfg else []
        if not servers:
            return []

        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            logger.warning(
                "mcp package not installed — MCP tool integration disabled. "
                "Install with: pip install mcp"
            )
            return []

        all_tools: list[BaseTool] = []

        for server_cfg in servers:
            if hasattr(server_cfg, "to_dict"):
                server_cfg = server_cfg.to_dict()

            name = server_cfg.get("name", "unknown")
            server_type = server_cfg.get("type", "stdio")

            if server_type != "stdio":
                logger.warning(
                    "MCP server '%s': only 'stdio' type is supported (got '%s')",
                    name,
                    server_type,
                )
                continue

            command = server_cfg.get("command", [])
            if not command:
                logger.warning("MCP server '%s' has no command configured — skipping", name)
                continue

            env_overrides = server_cfg.get("env", {}) or {}

            try:
                tools = await self._connect_stdio(
                    name=name,
                    command=command,
                    env_overrides=env_overrides,
                    ClientSession=ClientSession,
                    StdioServerParameters=StdioServerParameters,
                    stdio_client=stdio_client,
                )
                all_tools.extend(tools)
                logger.info("MCP server '%s': registered %d tool(s)", name, len(tools))
            except Exception as exc:
                logger.warning("MCP server '%s' failed to connect: %s", name, exc)

        return all_tools

    async def _connect_stdio(
        self,
        name: str,
        command: list[str],
        env_overrides: dict,
        ClientSession,
        StdioServerParameters,
        stdio_client,
    ) -> list[BaseTool]:
        """Open a persistent stdio connection and return wrapped tools."""
        merged_env = {**os.environ, **env_overrides}

        server_params = StdioServerParameters(
            command=command[0],
            args=command[1:],
            env=merged_env,
        )

        # Enter the stdio context manager and keep it open
        stdio_cm = stdio_client(server_params)
        read, write = await stdio_cm.__aenter__()

        session = ClientSession(read, write)
        await session.__aenter__()
        await session.initialize()

        # Track for cleanup
        self._open_cms.append((stdio_cm, session))

        # Discover tools
        tools_resp = await session.list_tools()
        mcp_tools = getattr(tools_resp, "tools", []) or []

        server_name = name
        session_ref = session

        async def call_tool(tool_name: str, params: dict) -> Any:
            result = await session_ref.call_tool(tool_name, params)
            # MCP results carry a list of content blocks
            content = getattr(result, "content", None) or []
            if content and hasattr(content[0], "text"):
                return content[0].text
            return str(result)

        proxy_tools: list[BaseTool] = []
        for mt in mcp_tools:
            proxy_tools.append(
                _MCPProxyTool(
                    tool_name=mt.name,
                    tool_description=mt.description or "",
                    tool_schema=getattr(mt, "inputSchema", None) or {},
                    server_name=server_name,
                    call_fn=call_tool,
                )
            )

        return proxy_tools

    async def close(self) -> None:
        """Close all open MCP server connections."""
        for stdio_cm, session in reversed(self._open_cms):
            try:
                await session.__aexit__(None, None, None)
            except Exception:
                pass
            try:
                await stdio_cm.__aexit__(None, None, None)
            except Exception:
                pass
        self._open_cms.clear()
        logger.info("MCP client closed")
