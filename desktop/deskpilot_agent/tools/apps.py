"""App/URL launching. macOS uses `open`; add Windows/Linux branches here."""
from __future__ import annotations

import asyncio
import platform
from urllib.parse import urlparse

from .base import Tool, ToolResult


async def _run(*args: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    out, _ = await proc.communicate()
    return proc.returncode or 0, out.decode(errors="replace")


class OpenApp(Tool):
    name = "open_app"
    description = "Open an application by name, e.g. 'Safari', 'Visual Studio Code', 'Spotify'."
    parameters = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}
    risk = "medium"

    async def run(self, name: str) -> ToolResult:
        if platform.system() != "Darwin":
            return ToolResult(False, "open_app is only implemented for macOS", "unsupported")
        code, out = await _run("open", "-a", name)
        return ToolResult(code == 0, out or f"opened {name}", f"open {name}")


class OpenURL(Tool):
    name = "open_url"
    description = "Open an http(s) URL in the default browser."
    parameters = {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}
    risk = "medium"

    async def run(self, url: str) -> ToolResult:
        if urlparse(url).scheme not in ("http", "https"):
            return ToolResult(False, "only http(s) URLs are allowed", "blocked")
        cmd = "open" if platform.system() == "Darwin" else "xdg-open"
        code, out = await _run(cmd, url)
        return ToolResult(code == 0, out or f"opened {url}", "opened url")
