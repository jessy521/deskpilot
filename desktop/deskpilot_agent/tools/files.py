from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from .. import policy
from .base import Tool, ToolResult


class _PathTool(Tool):
    need: ClassVar[policy.Level] = "read"  # what the phone's folder rules must allow (see policy.py)

    def _resolve(self, path: str, need: policy.Level | None = None) -> Path:
        p = Path(path).expanduser()
        if not p.is_absolute():
            # Models often say "Desktop/x" meaning ~/Desktop/x, not relative to the agent's cwd
            p = Path.home() / p
        p = p.resolve()
        roots = [Path(r).expanduser().resolve() for r in self.settings.allowed_roots]
        blocked = [Path(b).expanduser().resolve() for b in self.settings.blocked_paths]
        if not any(p.is_relative_to(r) for r in roots):
            raise PermissionError(f"{p} is outside allowed folders")
        if any(p.is_relative_to(b) for b in blocked):
            raise PermissionError(f"{p} is in a blocked folder")
        policy.require(p, need or self.need)
        return p


class ListDir(_PathTool):
    name = "list_dir"
    description = "List files in a folder with sizes. Use this before reading or changing files."
    parameters = {"type": "object",
                  "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}},
                  "required": ["path"]}
    risk = "low"
    need = "view"

    async def run(self, path: str, limit: int = 200) -> ToolResult:
        try:
            p = self._resolve(path)
            rules = policy.current()
            # hidden entries aren't listed; a hidden folder with an allowed folder inside it still is
            entries = []
            for e in p.iterdir():
                real = e.resolve() if e.is_symlink() else e  # a link is judged by where it points
                if rules.allows(real, "view") or (real.is_dir() and rules.opens_inside(real, "view")):
                    entries.append(e)
            rows = []
            for i, e in enumerate(sorted(entries, key=lambda x: x.name.lower())):
                if i >= limit:
                    rows.append("… more entries truncated")
                    break
                kind = "dir " if e.is_dir() else "file"
                size = e.stat().st_size if e.is_file() else 0
                rows.append(f"{kind}  {size:>12}  {e.name}")
            return ToolResult(True, "\n".join(rows) or "(empty)", f"{len(rows)} entries")
        except (OSError, PermissionError) as e:
            return ToolResult(False, str(e), "error")


class ReadFile(_PathTool):
    name = "read_file"
    description = ("Read a UTF-8 text file (first 100 KB). For long files pass start_line (1-based) and max_lines "
                   "to read a numbered slice, e.g. around a line that search_files found.")
    parameters = {"type": "object",
                  "properties": {"path": {"type": "string"}, "start_line": {"type": "integer"},
                                 "max_lines": {"type": "integer"}},
                  "required": ["path"]}
    risk = "low"

    async def run(self, path: str, start_line: int | None = None, max_lines: int = 200) -> ToolResult:
        try:
            p = self._resolve(path)
            if start_line is None:
                data = p.read_bytes()[:100_000].decode(errors="replace")
                return ToolResult(True, data, f"read {p.name}")
            lines = p.read_text(errors="replace").splitlines()
            first = max(1, start_line)
            chunk = lines[first - 1:first - 1 + max(1, max_lines)]
            body = "\n".join(f"{first + i:>6}  {line}" for i, line in enumerate(chunk))
            left = len(lines) - (first - 1 + len(chunk))
            more = f"\n… {left} more lines" if left > 0 else ""
            return ToolResult(True, (body or "(no lines there)") + more, f"read {p.name}")
        except (OSError, PermissionError) as e:
            return ToolResult(False, str(e), "error")


class WriteFile(_PathTool):
    name = "write_file"
    description = "Create or overwrite a text file. Will not overwrite unless overwrite=true."
    parameters = {"type": "object",
                  "properties": {"path": {"type": "string"}, "content": {"type": "string"},
                                 "overwrite": {"type": "boolean"}},
                  "required": ["path", "content"]}
    risk = "medium"
    need = "write"

    def risk_for(self, args: dict) -> str:
        return "high" if args.get("overwrite") else "medium"

    async def run(self, path: str, content: str, overwrite: bool = False) -> ToolResult:
        try:
            p = self._resolve(path)
            if p.exists() and not overwrite:
                return ToolResult(False, f"{p} exists; set overwrite=true to replace it", "exists")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
            return ToolResult(True, f"wrote {len(content)} chars to {p}", f"wrote {p.name}")
        except (OSError, PermissionError) as e:
            return ToolResult(False, str(e), "error")


class EditFile(_PathTool):
    name = "edit_file"
    description = ("Change part of an existing text file: replaces old_text with new_text. old_text must match the "
                   "file exactly (including spaces and indentation) and appear exactly once, unless replace_all is "
                   "true. Read the file first. Use write_file only for new files or full rewrites.")
    parameters = {"type": "object",
                  "properties": {"path": {"type": "string"}, "old_text": {"type": "string"},
                                 "new_text": {"type": "string"}, "replace_all": {"type": "boolean"}},
                  "required": ["path", "old_text", "new_text"]}
    risk = "medium"
    need = "write"

    def approval_reason(self, args: dict) -> str | None:
        return f"Edit {Path(str(args.get('path', ''))).name}"

    async def run(self, path: str, old_text: str, new_text: str, replace_all: bool = False) -> ToolResult:
        try:
            p = self._resolve(path)
            text = p.read_text()
        except (OSError, PermissionError, UnicodeDecodeError) as e:
            return ToolResult(False, str(e), "error")
        if not old_text:
            return ToolResult(False, "old_text is empty; to create a file use write_file", "error")
        count = text.count(old_text)
        if count == 0:
            return ToolResult(False, "old_text not found. Read the file again and copy the text exactly.", "no match")
        if count > 1 and not replace_all:
            return ToolResult(False, f"old_text appears {count} times. Include more surrounding text so it is "
                              "unique, or set replace_all=true.", "ambiguous")
        try:
            p.write_text(text.replace(old_text, new_text) if replace_all else text.replace(old_text, new_text, 1))
        except OSError as e:
            return ToolResult(False, str(e), "error")
        n = count if replace_all else 1
        return ToolResult(True, f"replaced {n} occurrence(s) in {p}", f"edited {p.name}")


class SendFileToPhone(_PathTool):
    """Send a file from this computer to the user's phone (it appears in the chat with a Save/Share button)."""
    name = "send_file_to_phone"
    description = ("Send a file from this computer to the user's phone, e.g. when they ask \"send me the PDF on my "
                   "Desktop\". It shows up in their chat with a Save/Share button. Up to 200 MB; use list_dir or "
                   "search_files first to find the exact path.")
    parameters = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
    risk = "low"  # it goes only to the user's own paired phone, end-to-end encrypted

    def __init__(self, settings, transfers):
        super().__init__(settings)
        self.transfers = transfers

    async def run(self, path: str) -> ToolResult:
        try:
            p = self._resolve(path)
            if not p.is_file():
                return ToolResult(False, f"{p} is not a file", "not a file")
        except (OSError, PermissionError) as e:
            return ToolResult(False, str(e), "error")
        r = await self.transfers.send_file(p)
        if r.get("ok"):
            return ToolResult(True, f"Sent {p.name} to the phone.", f"sent {p.name} to phone")
        return ToolResult(False, f"Couldn't send {p.name}: {r.get('error')}", "not sent")
