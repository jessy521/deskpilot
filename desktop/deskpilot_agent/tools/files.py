from __future__ import annotations

from pathlib import Path

from .base import Tool, ToolResult


class _PathTool(Tool):
    def _resolve(self, path: str) -> Path:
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
        return p


class ListDir(_PathTool):
    name = "list_dir"
    description = "List files in a folder with sizes. Use this before reading or changing files."
    parameters = {"type": "object",
                  "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}},
                  "required": ["path"]}
    risk = "low"

    async def run(self, path: str, limit: int = 200) -> ToolResult:
        try:
            p = self._resolve(path)
            rows = []
            for i, e in enumerate(sorted(p.iterdir(), key=lambda x: x.name.lower())):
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
    description = "Read a UTF-8 text file (first 100 KB)."
    parameters = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
    risk = "low"

    async def run(self, path: str) -> ToolResult:
        try:
            p = self._resolve(path)
            data = p.read_bytes()[:100_000].decode(errors="replace")
            return ToolResult(True, data, f"read {p.name}")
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
