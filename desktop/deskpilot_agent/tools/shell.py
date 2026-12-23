from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

from ..osinfo import COMPUTER, IS_WINDOWS
from .base import Risk, Tool, ToolResult
from .discovery import user_path

# Hard-blocked regardless of approval.
DENYLIST = [
    r"\brm\s+-[a-z]*r[a-z]*f?\s+(/|~|\$HOME)\s*$",
    r"\bsudo\b", r"\bmkfs\b", r"\bdd\s+if=", r":\(\)\s*\{", r"\bshutdown\b", r"\breboot\b",
    r"curl[^|]*\|\s*(ba|z)?sh", r"wget[^|]*\|\s*(ba|z)?sh",
    r"security\s+(find|dump)-", r"\.ssh/",
    # Windows (PowerShell / cmd): wiping disks, boot config, shutdown, credential dumps
    r"(?i)\bformat-volume\b", r"(?i)\bclear-disk\b", r"(?i)\bdiskpart\b", r"(?i)\bbcdedit\b",
    r"(?i)\b(stop|restart)-computer\b", r"(?i)\bremove-item\b.*-recurse.*\b[a-z]:\\?\s*$",
    r"(?i)\bformat\s+[a-z]:", r"(?i)\bcipher\s+/w", r"(?i)\breg\s+delete\s+hklm",
    r"(?i)\bcmdkey\s+/list", r"(?i)\bvssadmin\s+delete", r"(?i)\bset-executionpolicy\b",
    r"(?i)(iwr|invoke-webrequest|irm|invoke-restmethod)[^|]*\|\s*(iex|invoke-expression)",
]
# Read-only commands that can run without approval.
SAFE_PREFIXES = ("ls", "pwd", "whoami", "date", "df", "du", "cat", "head", "tail", "wc",
                 "find", "grep", "which", "echo", "uname", "sw_vers", "ps", "top -l 1")
SAFE_PREFIXES_WIN = ("dir", "ls", "pwd", "whoami", "hostname", "echo", "type ", "get-childitem", "get-location",
                     "get-date", "get-content", "get-process", "get-volume", "get-computerinfo", "systeminfo",
                     "where.exe", "get-command")


# Only waiting: `sleep 3`, `sleep 3; echo done`, `sleep 3 && echo ok` (models use it to let a page load).
JUST_WAIT = re.compile(r"sleep\s+\d{1,2}(\.\d+)?\s*((;|&&)\s*echo\s+[\w .'\"-]{0,40})?\s*;?")


class RunShell(Tool):
    name = "run_shell"
    description = (f"Run a shell command ({'PowerShell' if IS_WINDOWS else 'zsh'}) on the user's {COMPUTER} and "
                   "return stdout/stderr. Prefer simple, non-destructive commands. Working dir defaults to the home "
                   "folder.")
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
    bypasses_rules = True

    def risk_for(self, args: dict) -> Risk:
        cmd = args.get("command", "").strip()
        if not IS_WINDOWS and JUST_WAIT.fullmatch(cmd):
            return "low"
        has_chain = any(op in cmd for op in (";", "&&", "||", "|", ">", "`", "$("))
        safe = SAFE_PREFIXES_WIN if IS_WINDOWS else SAFE_PREFIXES
        if not has_chain and cmd.lower().startswith(safe):
            return "low"
        return "high"

    async def run(self, command: str, cwd: str | None = None, timeout_s: int = 60) -> ToolResult:
        for pat in DENYLIST:
            if re.search(pat, command):
                return ToolResult(False, f"Blocked by policy: matches {pat!r}", "blocked by policy")
        workdir = Path.home() / Path(cwd).expanduser() if cwd else Path.home()  # relative cwd = from home
        path = await asyncio.to_thread(user_path)
        if IS_WINDOWS:
            proc = await asyncio.create_subprocess_exec(
                "powershell", "-NoProfile", "-NonInteractive", "-Command", command, cwd=str(workdir),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                creationflags=0x08000000,  # CREATE_NO_WINDOW: no console window flashing up
            )
        else:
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
