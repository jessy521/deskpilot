"""What's installed: GUI apps and command-line tools, plus fuzzy matching for misremembered names.

Used so the agent can answer "there's no app called X — did you mean Y or Z?" instead of failing.
"""
from __future__ import annotations

import difflib
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

APP_DIRS = ["/Applications", "/Applications/Utilities", "/System/Applications",
            "/System/Applications/Utilities", str(Path.home() / "Applications")]
# PATH entries that hold thousands of OS binaries the user never thinks of as "apps"
SYSTEM_BIN = ("/usr/bin", "/bin", "/usr/sbin", "/sbin", "/System/", "/var/run/", "/Library/Apple/")
# Common spoken names that don't fuzzy-match their real names
ALIASES = {
    "vscode": "Visual Studio Code", "vs code": "Visual Studio Code", "chrome": "Google Chrome",
    "word": "Microsoft Word", "excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint",
    "teams": "Microsoft Teams", "outlook": "Microsoft Outlook", "settings": "System Settings",
    "terminal app": "Terminal", "app store": "App Store", "whatsapp": "WhatsApp",
}

HELPERISH = re.compile(r"url handler|helper|uninstall|updater|crash report|agent$")

_cache: dict[str, tuple[float, object]] = {}


def _cached(key: str, ttl: float, fn):
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.monotonic(), val)
    return val


def user_path() -> str:
    """The user's login-shell PATH (apps started from Finder/login get a minimal one)."""
    def load() -> str:
        shell = os.environ.get("SHELL", "/bin/zsh")
        try:
            out = subprocess.run([shell, "-ilc", 'printf "__DP_PATH__%s" "$PATH"'], capture_output=True,
                                 text=True, timeout=8).stdout
            if "__DP_PATH__" in out:
                return out.rsplit("__DP_PATH__", 1)[1].strip()
        except (OSError, subprocess.SubprocessError):
            pass
        return os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    return _cached("path", 3600, load)


@dataclass(frozen=True)
class Found:
    name: str
    kind: str   # "app" | "cli"
    path: str

    def describe(self) -> str:
        if self.kind == "app":
            return f"app: {self.name}  ({self.path})"
        return f"command-line tool: {self.name}  ({self.path}) — open it with open_in_terminal"


def installed_apps() -> list[Found]:
    def scan() -> list[Found]:
        seen: dict[str, Found] = {}
        for d in APP_DIRS:
            base = Path(d)
            if not base.is_dir():
                continue
            # apps directly inside, and one folder deeper (e.g. /Applications/Microsoft Office/...)
            for p in [*base.glob("*.app"), *base.glob("*/*.app")]:
                seen.setdefault(p.stem.lower(), Found(p.stem, "app", str(p)))
        return sorted(seen.values(), key=lambda f: f.name.lower())
    return _cached("apps", 60, scan)


def cli_tools() -> list[Found]:
    def scan() -> list[Found]:
        seen: dict[str, Found] = {}
        for d in user_path().split(":"):
            d = os.path.expanduser(d)
            if not d or d.startswith(SYSTEM_BIN) or ".app/Contents" in d or not os.path.isdir(d):
                continue
            try:
                for e in os.scandir(d):
                    if e.name not in seen and e.is_file() and os.access(e.path, os.X_OK):
                        seen[e.name] = Found(e.name, "cli", e.path)
            except OSError:
                continue
        return list(seen.values())
    return _cached("cli", 300, scan)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


def _tokens(s: str) -> set[str]:
    return set(_norm(s).split())


def score(query: str, name: str) -> float:
    q, n = _norm(query), _norm(name)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    ratio = difflib.SequenceMatcher(None, q.replace(" ", ""), n.replace(" ", "")).ratio()
    qt, nt = _tokens(query), _tokens(name)
    # a query word that is a prefix of a name word counts (e.g. "spot" ~ "spotify")
    hits = sum(1 for t in qt if any(w == t or (len(t) >= 3 and w.startswith(t)) for w in nt))
    overlap = hits / len(qt)
    s = max(0.55 * overlap + 0.45 * ratio, 0.9 * ratio)  # second term catches typos: "spotfy"
    if nt and nt <= qt:  # whole name mentioned inside the query: "claude code" ⊇ "claude"
        s += 0.15
    if HELPERISH.search(n):  # background helpers are rarely what the user means
        s *= 0.6
    return min(s, 0.99)


def find(query: str, limit: int = 6) -> list[tuple[Found, float]]:
    """Best matches across apps and command-line tools, best first."""
    query = query.strip().removesuffix(".app")
    alias = ALIASES.get(_norm(query))
    out: list[tuple[Found, float]] = []
    for f in installed_apps():
        s = 1.0 if alias and f.name.lower() == alias.lower() else score(query, f.name)
        if s >= 0.5:
            out.append((f, s))
    for f in cli_tools():
        s = score(query, f.name)
        if s >= 0.6:  # stricter: PATH holds many tools
            out.append((f, s - 0.02))  # prefer the app on ties
    out.sort(key=lambda x: -x[1])
    if out:  # drop weak tail matches far below the best one
        out = [m for m in out if m[1] >= out[0][1] - 0.25]
    return out[:limit]


def exact_app(name: str) -> Found | None:
    key = name.strip().removesuffix(".app").lower()
    alias = ALIASES.get(_norm(name))
    for f in installed_apps():
        if f.name.lower() == key or (alias and f.name.lower() == alias.lower()):
            return f
    return None
