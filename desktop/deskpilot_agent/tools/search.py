"""Finding files by name and searching inside them, without shelling out (works the same on macOS and Windows)."""
from __future__ import annotations

import asyncio
import fnmatch
import os
import re
import time
from collections.abc import Iterator
from pathlib import Path

from .. import policy
from .base import ToolResult
from .files import _PathTool

# Folders that are huge, generated or private; skipped unless the search starts inside one.
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".cache", ".Trash", "Library",
             "AppData", "$Recycle.Bin", ".npm", ".gradle", ".pub-cache", "Pods", "DerivedData", "build"}
TIME_LIMIT_S = 20
MAX_FILE_BYTES = 2_000_000


class _WalkTool(_PathTool):
    def _walk(self, root: Path, include_hidden: bool) -> Iterator[Path]:
        """Files under root that the phone's folder rules allow this tool to see (self.need)."""
        blocked = [Path(b).expanduser().resolve() for b in self.settings.blocked_paths]
        rules = policy.current()
        deadline = time.monotonic() + TIME_LIMIT_S
        for dirpath, dirnames, filenames in os.walk(root):
            if time.monotonic() > deadline:
                raise TimeoutError
            here = Path(dirpath)
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in SKIP_DIRS and (include_hidden or not d.startswith("."))
                and not any((here / d).is_relative_to(b) for b in blocked)
                and (rules.allows(here / d, self.need) or rules.opens_inside(here / d, self.need))
            )
            for f in sorted(filenames):
                if include_hidden or not f.startswith("."):
                    path = here / f
                    # a link inside an allowed folder may point into a hidden one: judge where it really is
                    real = path.resolve() if path.is_symlink() else path
                    if rules.allows(real, self.need) and not any(real.is_relative_to(b) for b in blocked):
                        yield path


    def _resolve_root(self, path: str) -> Path:
        """Where a search starts. A hidden folder can still be searched through when it holds an allowed one
        (searching "~" finds files in ~/Work even if ~ itself is hidden): the walk skips what isn't allowed."""
        try:
            return self._resolve(path)
        except PermissionError:
            p = self._resolve(path, need="none")
            if p.is_dir() and policy.current().opens_inside(p, self.need):
                return p
            raise


class FindFiles(_WalkTool):
    name = "find_files"
    description = ("Find files by name under a folder (default: home). pattern is a wildcard matched against the "
                   "file name, e.g. '*.pdf', 'invoice*', '*report*.xlsx'. Newest files are listed first. Skips "
                   "hidden folders, Library/AppData, node_modules and build folders unless you start inside them.")
    parameters = {"type": "object",
                  "properties": {"pattern": {"type": "string"},
                                 "path": {"type": "string", "description": "Folder to search (default: home)"},
                                 "include_hidden": {"type": "boolean"},
                                 "limit": {"type": "integer"}},
                  "required": ["pattern"]}
    risk = "low"
    need = "view"  # names only

    async def run(self, pattern: str, path: str = "~", include_hidden: bool = False, limit: int = 100) -> ToolResult:
        try:
            root = self._resolve_root(path)
        except PermissionError as e:
            return ToolResult(False, str(e), "error")
        return await asyncio.to_thread(self._find, root, pattern, include_hidden, max(1, min(limit, 500)))

    def _find(self, root: Path, pattern: str, include_hidden: bool, limit: int) -> ToolResult:
        pat = pattern.lower()
        hits: list[tuple[float, Path]] = []
        timed_out = False
        try:
            for f in self._walk(root, include_hidden):
                if fnmatch.fnmatch(f.name.lower(), pat):
                    try:
                        hits.append((f.stat().st_mtime, f))
                    except OSError:
                        continue
        except TimeoutError:
            timed_out = True
        hits.sort(reverse=True)
        lines = [str(p) for _, p in hits[:limit]]
        if len(hits) > limit:
            lines.append(f"… {len(hits) - limit} more")
        if timed_out:
            lines.append(f"(stopped after {TIME_LIMIT_S}s; search a smaller folder for complete results)")
        return ToolResult(True, "\n".join(lines) or "no matching files", f"{len(hits)} files")


class SearchFiles(_WalkTool):
    name = "search_files"
    description = ("Search inside text files for a regular expression and return 'path:line: text' matches. "
                   "Narrow it with path (a folder) and file_pattern (e.g. '*.py', '*.md'). Then use read_file "
                   "with start_line to see the surrounding lines.")
    parameters = {"type": "object",
                  "properties": {"pattern": {"type": "string", "description": "Regular expression"},
                                 "path": {"type": "string", "description": "Folder or file (default: home)"},
                                 "file_pattern": {"type": "string", "description": "Wildcard for file names"},
                                 "ignore_case": {"type": "boolean"},
                                 "limit": {"type": "integer"}},
                  "required": ["pattern"]}
    risk = "low"

    async def run(self, pattern: str, path: str = "~", file_pattern: str = "*", ignore_case: bool = True,
                  limit: int = 50) -> ToolResult:
        try:
            root = self._resolve_root(path)
            rx = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
        except PermissionError as e:
            return ToolResult(False, str(e), "error")
        except re.error as e:
            return ToolResult(False, f"bad regular expression: {e}", "error")
        return await asyncio.to_thread(self._search, root, rx, file_pattern.lower(), max(1, min(limit, 300)))

    def _search(self, root: Path, rx: re.Pattern, file_pattern: str, limit: int) -> ToolResult:
        files = [root] if root.is_file() else None
        out: list[str] = []
        note = ""
        try:
            for f in files or self._walk(root, include_hidden=False):
                if not fnmatch.fnmatch(f.name.lower(), file_pattern):
                    continue
                for n, line in self._lines(f):
                    if rx.search(line):
                        out.append(f"{f}:{n}: {line.strip()[:200]}")
                        if len(out) >= limit:
                            raise StopIteration
        except StopIteration:
            note = f"(first {limit} matches; narrow the search for more)"
        except TimeoutError:
            note = f"(stopped after {TIME_LIMIT_S}s; search a smaller folder for complete results)"
        if note:
            out.append(note)
        n = len(out) - (1 if note else 0)
        return ToolResult(True, "\n".join(out) or "no matches", f"{n} matches")

    @staticmethod
    def _lines(f: Path) -> Iterator[tuple[int, str]]:
        try:
            if f.stat().st_size > MAX_FILE_BYTES:
                return
            data = f.read_bytes()
        except OSError:
            return
        if b"\0" in data[:4096]:  # binary
            return
        yield from enumerate(data.decode(errors="replace").splitlines(), 1)
