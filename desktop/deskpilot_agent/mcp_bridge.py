"""MCP client: tools from the user's MCP servers become agent tools, with no code per server.

Each configured server (settings.mcp_servers) runs in its own task for the life of the agent: a local
server is started as a subprocess (stdio), a remote one is reached over Streamable HTTP. Its tools are
added to the registry as `<server>__<tool>` and removed again if the server stops.

Approvals: tools a server marks read-only run without asking; others ask once per server per task, or
every time for tools marked destructive (and for servers set to approve: always).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
from typing import Any

from .config import MCPServerConfig, Settings, get_secret
from .tools.base import Registry, Risk, Tool, ToolResult

log = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 60    # first start of an `npx …` server can download packages
CALL_TIMEOUT_S = 120


def tool_name(server: str, tool: str) -> str:
    """Provider-safe function name: letters, digits, _ and -, at most 64 characters."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", f"{server}__{tool}")[:64]


def clean_schema(schema: dict[str, Any] | None) -> dict[str, Any]:
    s = {k: v for k, v in (schema or {}).items() if k not in ("$schema", "$id")}
    if s.get("type") != "object":
        s = {"type": "object", "properties": {}}
    s.setdefault("properties", {})
    return s


def resolve_secret(value: str) -> str:
    """'keychain:NAME' → the secret stored with `lapwing mcp secret NAME`."""
    if value.startswith("keychain:"):
        name = value.split(":", 1)[1]
        secret = get_secret(f"mcp:{name}")
        if secret is None:
            raise ValueError(f"no secret {name!r} in the keychain; run `lapwing mcp secret {name}`")
        return secret
    return value


def format_result(result: Any) -> tuple[bool, str]:
    parts: list[str] = []
    for block in getattr(result, "content", None) or []:
        kind = getattr(block, "type", "")
        if kind == "text":
            parts.append(block.text)
        elif kind == "image":
            parts.append("[image returned; not shown]")
        elif kind == "resource":
            res = getattr(block, "resource", None)
            parts.append(getattr(res, "text", None) or f"[resource {getattr(res, 'uri', '')}]")
        elif kind == "resource_link":
            parts.append(f"[link {getattr(block, 'name', '')}: {getattr(block, 'uri', '')}]")
        else:
            parts.append(f"[{kind or 'unknown'} content]")
    structured = getattr(result, "structured_content", None)
    if not parts and structured is not None:
        parts.append(json.dumps(structured, ensure_ascii=False, default=str))
    return not getattr(result, "is_error", False), "\n".join(parts) or "(no output)"


class MCPTool(Tool):
    bypasses_rules = True  # an MCP server can read and change anything it was built for

    def __init__(self, settings: Settings, server: str, cfg: MCPServerConfig, spec: Any, client: Any):
        super().__init__(settings)
        self.server, self.cfg, self.client = server, cfg, client
        self.remote_name = spec.name
        self.name = tool_name(server, spec.name)  # instance attributes shadow the ClassVars on Tool
        self.description = f"[{server}] {(spec.description or spec.name).strip()}"[:1000]
        self.parameters = clean_schema(spec.input_schema)
        ann = getattr(spec, "annotations", None)
        self.read_only = bool(ann and ann.read_only_hint)
        self.destructive = bool(ann and ann.destructive_hint)

    def risk_for(self, args: dict) -> Risk:
        if self.cfg.approve == "never":
            return "low"
        if self.cfg.approve == "always" or self.destructive:
            return "high"
        return "low" if self.read_only else "medium"

    def approval_scope(self, args: dict) -> str | None:
        return f"mcp:{self.server}"

    def approval_reason(self, args: dict) -> str | None:
        if self.risk_for(args) == "high":
            return f"Use {self.remote_name} in {self.server}?"
        return f"Let Lapwing use {self.server} for this chat (first: {self.remote_name})"

    async def run(self, **kwargs: Any) -> ToolResult:
        try:
            result = await asyncio.wait_for(self.client.call_tool(self.remote_name, kwargs), CALL_TIMEOUT_S + 5)
        except TimeoutError:
            return ToolResult(False, f"{self.server} didn't answer within {CALL_TIMEOUT_S}s", "timed out")
        except Exception as e:  # server crashed, connection dropped, protocol error
            return ToolResult(False, f"{self.server} failed: {type(e).__name__}: {e}", "mcp error")
        ok, text = format_result(result)
        return ToolResult(ok, text, f"{self.server}: {self.remote_name}" if ok else f"{self.server}: error")


def _client(cfg: MCPServerConfig) -> Any:
    from mcp import Client, StdioServerParameters

    if cfg.url:
        import httpx2
        from mcp.client.streamable_http import streamable_http_client

        headers = {k: resolve_secret(v) for k, v in cfg.headers.items()}
        http = httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30, read=300))
        return Client(streamable_http_client(cfg.url, http_client=http))
    if not cfg.command:
        raise ValueError("needs either command or url")
    from mcp.client.stdio import get_default_environment

    from .tools.discovery import user_path

    path = user_path()  # the user's real PATH, so npx/uvx/node are found even when started from the menu bar
    command = shutil.which(cfg.command, path=path) or cfg.command
    env = {**get_default_environment(), "PATH": path, **{k: resolve_secret(v) for k, v in cfg.env.items()}}
    return Client(StdioServerParameters(command=command, args=cfg.args, env=env, cwd=cfg.cwd))


async def list_tools(client: Any) -> list[Any]:
    tools, cursor = [], None
    while True:
        page = await client.list_tools(cursor=cursor)
        tools += page.tools
        cursor = page.next_cursor
        if not cursor:
            return tools


class MCPManager:
    def __init__(self, settings: Settings, registry: Registry):
        self.settings = settings
        self.registry = registry
        self.status: dict[str, str] = {}
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task] = []

    def start(self) -> None:
        for name, cfg in self.settings.mcp_servers.items():
            if cfg.enabled:
                self.status[name] = "starting"
                self._tasks.append(asyncio.create_task(self._serve(name, cfg), name=f"mcp:{name}"))

    async def wait_ready(self, timeout: float = CONNECT_TIMEOUT_S) -> None:
        """Until every server is connected or has failed (used by `lapwing mcp list`)."""
        async def settled() -> None:
            while any(s == "starting" for s in self.status.values()):
                await asyncio.sleep(0.1)

        try:
            await asyncio.wait_for(settled(), timeout)
        except TimeoutError:
            pass

    async def _serve(self, name: str, cfg: MCPServerConfig) -> None:
        added: list[str] = []
        try:
            client = _client(cfg)
            async with asyncio.timeout(CONNECT_TIMEOUT_S):
                await client.__aenter__()
            try:
                for spec in await list_tools(client):
                    tool = MCPTool(self.settings, name, cfg, spec, client)
                    if self.registry.get(tool.name) is None:
                        self.registry.add(tool)
                        added.append(tool.name)
                self.status[name] = f"connected ({len(added)} tools)"
                log.info("MCP %s: %d tools", name, len(added))
                await self._stop.wait()
            finally:
                for t in added:
                    self.registry.remove(t)
                await client.__aexit__(None, None, None)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # anyio wraps failures in exception groups; _reason unwraps them
            self.status[name] = f"failed: {_reason(e)}"
            log.warning("MCP server %s failed: %s", name, _reason(e))

    async def stop(self) -> None:
        self._stop.set()
        if self._tasks:
            _done, pending = await asyncio.wait(self._tasks, timeout=10)
            for t in pending:
                t.cancel()


def _reason(e: BaseException) -> str:
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return f"{type(e).__name__}: {e}"[:300]
