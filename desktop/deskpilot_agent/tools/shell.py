from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

from .base import Risk, Tool, ToolResult
from .discovery import user_path

# Hard-blocked regardless of approval.
DENYLIST = [
    r"\brm\s+-[a-z]*r[a-z]*f?\s+(/|~|\$HOME)\s*$",
    r"\bsudo\b", r"\bmkfs\b", r"\bdd\s+if=", r":\(\)\s*\{", r"\bshutdown\b", r"\breboot\b",
    r"curl[^|]*\|\s*(ba|z)?sh", r"wget[^|]*\|\s*(ba|z)?sh",
    r"security\s+(find|dump)-", r"\.ssh/",
]
# Read-only commands that can run without approval.
SAFE_PREFIXES = ("ls", "pwd", "whoami", "date", "df", "du", "cat", "head", "tail", "wc",
                 "find", "grep", "which", "echo", "uname", "sw_vers", "ps", "top -l 1")


class RunShell(Tool):
    name = "run_shell"
    description = ("Run a shell command (zsh) on the user's Mac and return stdout/stderr. "
                   "Prefer simple, non-destructive commands. Working dir defaults to the home folder.")
    parameters = {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The shell command to run"},
            "cwd": {"type": "string", "description": "Working directory (optional)"},
            "timeout_s": {"type": "integer", "description": "Timeout in seconds (default 60, max 300)"},
        },
        "required": ["command"],
    }
    risk = "high"

    def risk_for(self, args: dict) -> Risk:
        cmd = args.get("command", "").strip()
        has_chain = any(op in cmd for op in (";", "&&", "||", "|", ">", "`", "$("))
        if not has_chain and cmd.startswith(SAFE_PREFIXES):
            return "low"
        return "high"

    async def run(self, command: str, cwd: str | None = None, timeout_s: int = 60) -> ToolResult:
        for pat in DENYLIST:
            if re.search(pat, command):
                return ToolResult(False, f"Blocked by policy: matches {pat!r}", "blocked by policy")
        workdir = Path.home() / Path(cwd).expanduser() if cwd else Path.home()  # relative cwd = from home
        path = await asyncio.to_thread(user_path)
        proc = await asyncio.create_subprocess_shell(
            command, cwd=str(workdir), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env={**os.environ, "TERM": "dumb", "PATH": path},  # user's real PATH (claude, node, …)
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=min(timeout_s, 300))
        except TimeoutError:
            proc.kill()
            return ToolResult(False, f"Timed out after {timeout_s}s", "timed out")
        text = out.decode(errors="replace")
        ok = proc.returncode == 0
        return ToolResult(ok, f"exit={proc.returncode}\n{text}", f"exit {proc.returncode}")
