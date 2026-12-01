"""Apps, URLs, media and scripting on macOS (layers 1-2: system actions and app scripting).

Opening things is low risk; quitting apps, raw AppleScript and Terminal commands ask first.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shlex
import time
from pathlib import Path
from urllib.parse import quote, urlparse

from .. import win
from ..config import HOME
from ..osinfo import IS_MAC, IS_WINDOWS
from . import discovery
from .base import Risk, Tool, ToolResult

log = logging.getLogger(__name__)


async def _run(*args: str, timeout: float = 30) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        return 124, "timed out"
    return proc.returncode or 0, out.decode(errors="replace").strip()


async def osascript(script: str, timeout: float = 30) -> tuple[int, str]:
    return await _run("osascript", "-e", script, timeout=timeout)


async def _suggestions(query: str) -> str:
    matches = await asyncio.to_thread(discovery.find, query)
    if not matches:
        return f"Nothing installed looks like {query!r}. It may be a website, or not installed."
    lines = [f"- {f.describe()}" + ("" if s >= 0.7 else "  [weak match]") for f, s in matches]
    return (f"No app is named exactly {query!r}. Closest installed matches:\n" + "\n".join(lines) +
            "\nAsk the user which one they meant (offer them as suggest_replies) unless one is clearly right.")


def _mac_only() -> ToolResult | None:
    return None if IS_MAC else ToolResult(False, "only implemented for macOS", "unsupported")


class FindApp(Tool):
    name = "find_app"
    description = ("Search installed apps and command-line tools by approximate name (handles typos and "
                   "half-remembered names). Use when unsure what an app is called or if it's installed.")
    parameters = {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}
    risk = "low"

    async def run(self, query: str) -> ToolResult:
        matches = await asyncio.to_thread(discovery.find, query, 8)
        if not matches:
            return ToolResult(True, f"No installed app or tool resembles {query!r}.", "no matches")
        lines = [f"- {f.describe()}" + ("" if s >= 0.7 else "  [weak match]") for f, s in matches]
        return ToolResult(True, "\n".join(lines), f"{len(matches)} matches")


class OpenApp(Tool):
    name = "open_app"
    description = ("Open (or bring to front) an installed GUI app by name. If the name doesn't exactly match, "
                   "returns the closest installed apps/tools instead of guessing.")
    parameters = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}
    risk = "low"

    async def run(self, name: str) -> ToolResult:
        if not (IS_MAC or IS_WINDOWS):
            return ToolResult(False, "only implemented for macOS and Windows", "unsupported")
        app = await asyncio.to_thread(discovery.exact_app, name)
        if app is None:
            return ToolResult(False, await _suggestions(name), "not found")
        if blocked := await _app_check(app.name, "read"):
            return blocked
        if IS_WINDOWS:  # the Start-menu shortcut launches it (or focuses it, for single-instance apps)
            try:
                await asyncio.to_thread(os.startfile, app.path)  # type: ignore[attr-defined]
            except OSError as e:
                return ToolResult(False, f"couldn't open {app.name}: {e}", "open failed")
            return ToolResult(True, f"opened {app.name}", f"open {app.name}")
        code, out = await _run("open", "-a", app.path)
        return ToolResult(code == 0, out or f"opened {app.name}", f"open {app.name}")


CHROMIUM = {"google chrome", "brave browser", "microsoft edge", "chromium", "vivaldi"}
NEW_TAB_PAGES = ('"chrome://newtab"', '"chrome://new-tab-page"', '"brave://newtab"', '"edge://newtab"',
                 '"about:blank"', '"chrome-search://"')


def _as_name(app: str) -> str:
    return app.replace("\\", "").replace('"', "")


def reuse_window_script(app: str) -> str | None:
    """AppleScript that opens argv's URL in the browser's existing front window: the current tab if it's an
    empty new-tab page, else a new tab. A new window only if the browser has none. None for browsers whose
    scripting this doesn't know (they get plain `open -a`)."""
    name = _as_name(app)
    if name.lower() in CHROMIUM:
        empty = " or ".join(f"cur starts with {p}" for p in NEW_TAB_PAGES)
        return f'''on run argv
  set u to item 1 of argv
  tell application "{name}"
    if (count of windows) is 0 then
      make new window
      set URL of active tab of front window to u
    else
      set w to front window
      try
        if minimized of w then set minimized of w to false
      end try
      set cur to URL of active tab of w
      if {empty} then
        set URL of active tab of w to u
      else
        tell w to make new tab with properties {{URL:u}}
      end if
      set index of w to 1
    end if
    activate
  end tell
  return "ok"
end run'''
    if name.lower() == "safari":
        return '''on run argv
  set u to item 1 of argv
  tell application "Safari"
    if (count of windows) is 0 then make new document
    tell front window
      set cur to URL of current tab
      if cur is missing value or cur is "" or cur starts with "favorites:" or cur is "about:blank" then
        set URL of current tab to u
      else
        set current tab to (make new tab with properties {URL:u})
      end if
    end tell
    set index of front window to 1
    activate
  end tell
  return "ok"
end run'''
    return None


def default_browser() -> str | None:
    """Path of the app that opens http links on this Mac."""
    try:
        from AppKit import NSURL, NSWorkspace

        app = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("https://example.com"))
        return str(app.path()) if app else None
    except Exception:
        return None


class OpenURL(Tool):
    name = "open_url"
    description = ("Open an http(s) URL, optionally in a specific browser (e.g. 'Google Chrome', 'Safari', "
                   "'Brave Browser'). It uses the browser's window that's already open (a new tab, or the current "
                   "tab if it's empty) and only opens a new window if there is none. For searches, build "
                   "the URL, e.g. https://www.youtube.com/results?search_query=...")
    parameters = {"type": "object",
                  "properties": {"url": {"type": "string"}, "browser": {"type": "string"}},
                  "required": ["url"]}
    risk = "low"

    async def run(self, url: str, browser: str | None = None) -> ToolResult:
        if urlparse(url).scheme not in ("http", "https"):
            return ToolResult(False, "only http(s) URLs are allowed", "blocked")
        from . import appcheck

        try:  # opening a page uses the browser
            await asyncio.to_thread(appcheck.browser, browser, "write")
        except PermissionError as e:
            return ToolResult(False, str(e), "blocked by rules")
        if IS_WINDOWS:
            if browser:
                app = await asyncio.to_thread(discovery.exact_app, browser)
                if app is None:
                    return ToolResult(False, await _suggestions(browser), "browser not found")
                # the browser's shortcut, with the URL as its argument (single quotes: no shell expansion)
                q = lambda v: "'" + v.replace("'", "''") + "'"  # noqa: E731
                code, out = await asyncio.to_thread(
                    win.powershell, f"Start-Process -FilePath {q(app.path)} -ArgumentList {q(url)}")
                return ToolResult(code == 0, out or f"opened {url}", f"opened {urlparse(url).netloc}")
            try:
                await asyncio.to_thread(os.startfile, url)  # type: ignore[attr-defined]  # default browser
            except OSError as e:
                return ToolResult(False, f"couldn't open {url}: {e}", "open failed")
            return ToolResult(True, f"opened {url}", f"opened {urlparse(url).netloc}")
        if not IS_MAC:
            code, out = await _run("xdg-open", url)
            return ToolResult(code == 0, out or f"opened {url}", "opened url")
        args = ["open", url]
        path = None
        if browser:
            app = await asyncio.to_thread(discovery.exact_app, browser)
            if app is None:
                return ToolResult(False, await _suggestions(browser), "browser not found")
            path = app.path
            args = ["open", "-a", app.path, url]
        else:
            path = await asyncio.to_thread(default_browser)
        script = reuse_window_script(os.path.basename(path or "").removesuffix(".app"))
        if script:
            # `open -a` lets the browser pick, and Chrome-family browsers open a new window when their window is
            # full screen, minimized or on another desktop. Ask for the existing window instead.
            code, out = await _run("osascript", "-e", script, url, timeout=10)
            if code == 0:
                return ToolResult(True, f"opened {url} in the open {os.path.basename(path or '')} window",
                                  f"opened {urlparse(url).netloc}")
            log.info("open_url: scripting the browser failed (%s); using open -a", out[:200])
        code, out = await _run(*args)
        return ToolResult(code == 0, out or f"opened {url}", f"opened {urlparse(url).netloc}")


async def _app_check(name: str, need: str) -> ToolResult | None:
    """None if this phone's rules allow `need` with the app, else the refusal (see policy.py)."""
    from . import appcheck

    try:
        await asyncio.to_thread(appcheck.app_named, name, need)
    except PermissionError as e:
        return ToolResult(False, str(e).replace("\0playing", "media apps"), "blocked by rules")
    return None


class AppControl(Tool):
    name = "app_control"
    description = ("Manage running apps: 'list' running apps (and which is frontmost), or 'activate', "
                   "'hide', 'quit' a named app.")
    parameters = {"type": "object",
                  "properties": {"action": {"type": "string", "enum": ["list", "activate", "hide", "quit"]},
                                 "name": {"type": "string"}},
                  "required": ["action"]}
    risk = "low"

    def risk_for(self, args: dict) -> Risk:
        return "medium" if args.get("action") == "quit" else "low"  # quitting can lose unsaved work

    async def run(self, action: str, name: str | None = None) -> ToolResult:
        if r := _mac_only():
            return r
        from AppKit import NSRunningApplication

        # live list (NSWorkspace.runningApplications goes stale in this process; see discovery.running_apps)
        apps = await asyncio.to_thread(discovery.running_apps)
        from .. import policy

        rules = policy.current()  # apps hidden from this phone aren't listed
        apps = [a for a in apps if rules.app_level((a.bundle_id, a.name)) != "none"]
        if action == "list":
            front_pid = await asyncio.to_thread(discovery.frontmost_pid)
            front = next((a.name for a in apps if a.pid == front_pid), "?")
            names = sorted(a.name for a in apps)
            return ToolResult(True, f"frontmost: {front}\nrunning: " + ", ".join(names), f"{len(names)} apps running")
        if not name:
            return ToolResult(False, "name is required", "missing name")
        found = discovery.find_running(name, apps)
        target = NSRunningApplication.runningApplicationWithProcessIdentifier_(found.pid) if found else None
        if target is None:
            running = ", ".join(sorted(a.name for a in apps))
            return ToolResult(False, f"{name!r} is not running. Running apps: {running}", "not running")
        if blocked := await _app_check(found.name, "read" if action == "activate" else "write"):
            return blocked
        ok = {"activate": lambda: target.activateWithOptions_(0),
              "hide": target.hide,
              "quit": target.terminate}[action]()
        return ToolResult(bool(ok), f"{action} {found.name}: {'ok' if ok else 'refused'}", f"{action} {found.name}")


MEDIA_ACTIONS = ["play", "pause", "playpause", "next", "previous", "now_playing", "play_uri", "search",
                 "set_volume", "get_volume", "mute", "unmute"]
VOLUME_ACTIONS = ("set_volume", "get_volume", "mute", "unmute")

_MAC_MEDIA = ("Control music in Spotify (default) or Apple Music: play, pause, playpause, next, previous, "
              "now_playing; play_uri plays a Spotify URI/link; search opens Spotify's search for `query` "
              "(the user or a UI step then picks a result). Volume: set_volume (0-100), get_volume, mute, unmute.")
_WIN_MEDIA = ("Control whatever is playing on this PC (Spotify, YouTube in a browser, Media Player…): play, "
              "pause, playpause, next, previous, now_playing. `app` picks one app (e.g. Spotify, Chrome, Edge, "
              "Media Player); leave it out for whatever is playing now. Nothing playing? open_app the player "
              "first. search opens Spotify's search for `query`; play_uri opens a Spotify link (the user may "
              "need to press Play). Volume: set_volume (0-100), get_volume, mute, unmute.")


class Media(Tool):
    name = "media"
    description = _WIN_MEDIA if IS_WINDOWS else _MAC_MEDIA
    parameters = {"type": "object",
                  "properties": {"action": {"type": "string", "enum": MEDIA_ACTIONS},
                                 "app": ({"type": "string"} if IS_WINDOWS
                                         else {"type": "string", "enum": ["Spotify", "Music"]}),
                                 "query": {"type": "string"},
                                 "uri": {"type": "string"},
                                 "volume": {"type": "integer"}},
                  "required": ["action"]}
    risk = "low"

    async def run(self, action: str, app: str = "", query: str = "", uri: str = "",
                  volume: int | None = None) -> ToolResult:
        if action not in MEDIA_ACTIONS:
            return ToolResult(False, f"unknown action {action!r}", "bad action")
        if action not in VOLUME_ACTIONS:  # the computer's volume isn't an app's; playback is
            player = app or ("\0playing" if IS_WINDOWS else "Spotify")  # Windows: whatever plays (other apps)
            if blocked := await _app_check(player, "read" if action == "now_playing" else "write"):
                return blocked
        if IS_WINDOWS:
            return await _windows_media(action, app, query, uri, volume)
        if r := _mac_only():
            return r
        app = "Music" if app == "Music" else "Spotify"
        if action in VOLUME_ACTIONS:
            if action == "set_volume":
                v = max(0, min(100, int(volume if volume is not None else 50)))
                script = f"set volume output volume {v}"
            elif action in ("mute", "unmute"):
                script = f"set volume output muted {'true' if action == 'mute' else 'false'}"
            else:
                script = "get volume settings"
            code, out = await osascript(script + '\nset s to get volume settings\n'
                                        'return "volume " & (output volume of s) & "%" & '
                                        '(item (((output muted of s) as integer) + 1) of {"", " (muted)"})')
            return ToolResult(code == 0, out, out if code == 0 else "volume failed")
        if action == "search":
            if app != "Spotify":
                return ToolResult(False, "search is only supported for Spotify", "unsupported")
            code, out = await _run("open", f"spotify:search:{quote(query)}")
            return ToolResult(code == 0, out or f"opened Spotify search for {query!r}; results are on screen",
                              f"search {query}")
        if action == "play_uri":
            if app != "Spotify" or not uri:
                return ToolResult(False, "play_uri needs a Spotify uri", "bad args")
            if uri.startswith("https://open.spotify.com/"):
                kind, ident = urlparse(uri).path.strip("/").split("/")[:2]
                uri = f"spotify:{kind}:{ident}"
            script = f'tell application "Spotify" to play track "{uri.replace(chr(34), "")}"'
        elif action == "now_playing":
            script = (f'tell application "{app}"\n'
                      f'  if player state is stopped then return "stopped"\n'
                      f'  return (player state as text) & ": " & (name of current track) & " — " & '
                      f'(artist of current track)\nend tell')
        else:
            verb = {"play": "play", "pause": "pause", "playpause": "playpause",
                    "next": "next track", "previous": "previous track"}[action]
            script = f'tell application "{app}" to {verb}'
        code, out = await osascript(script)
        if code != 0 and "-1743" in out:
            out += ("\nmacOS blocked this: the user must allow Lapwing to control "
                    f"{app} (System Settings → Privacy & Security → Automation).")
        return ToolResult(code == 0, out or f"{action} ok", f"{app} {action}")


async def _windows_media(action: str, app: str, query: str, uri: str, volume: int | None) -> ToolResult:
    from .. import winmedia

    if action in VOLUME_ACTIONS:
        level = max(0, min(100, int(volume if volume is not None else 50))) if action == "set_volume" else None
        mute = {"mute": True, "unmute": False}.get(action)
        try:
            v, muted = await asyncio.to_thread(winmedia.volume, level, mute)
        except winmedia.NoAudioDevice as e:
            return ToolResult(False, f"{e}; plug in or turn on speakers/headphones", "no sound device")
        except OSError as e:
            return ToolResult(False, f"couldn't change the volume: {e}", "volume failed")
        text = f"volume {v}%" + (" (muted)" if muted else "")
        return ToolResult(True, text, text)
    if action in ("search", "play_uri"):
        if action == "search" and not query:
            return ToolResult(False, "search needs a query", "bad args")
        if action == "play_uri" and not uri:
            return ToolResult(False, "play_uri needs a Spotify uri", "bad args")
        target = f"spotify:search:{quote(query)}" if action == "search" else uri
        if target.startswith("https://open.spotify.com/"):
            kind, ident = urlparse(target).path.strip("/").split("/")[:2]
            target = f"spotify:{kind}:{ident}"
        if not target.startswith("spotify:"):
            return ToolResult(False, "play_uri takes a spotify: URI or an open.spotify.com link", "bad args")
        if not winmedia.handles_links("spotify"):  # otherwise Windows just asks which app to use
            return ToolResult(False, "Spotify isn't installed on this PC (nothing opens spotify: links). "
                              "For YouTube, use open_url instead.", "no Spotify")
        try:
            await asyncio.to_thread(os.startfile, target)  # type: ignore[attr-defined]
        except OSError as e:
            return ToolResult(False, f"couldn't open Spotify: {e}", "no Spotify")
        what = (f"opened Spotify's search for {query!r}; results are on screen" if action == "search"
                else "opened it in Spotify; it may need a press of Play (offer hand_over if so)")
        return ToolResult(True, what, f"Spotify {action}")

    r = await asyncio.to_thread(winmedia.media_session, action, app)
    if r is None:  # PowerShell/WinRT unavailable: the media keys still work for the basics
        if action in ("playpause", "next", "previous"):
            await asyncio.to_thread(winmedia.media_key, action)
            return ToolResult(True, f"sent the {action} media key (couldn't read what's playing)", action)
        return ToolResult(False, "couldn't reach Windows' media controls", "media failed")
    if not r.get("found"):
        playing = ", ".join(sorted({winmedia.app_name(a) for a in r.get("sessions") or []}))
        if app:
            return ToolResult(False, f"{app} isn't playing anything" + (f"; media apps open: {playing}"
                              if playing else "; no app is playing media"), "not playing")
        if action in ("playpause", "next", "previous"):
            await asyncio.to_thread(winmedia.media_key, action)
            return ToolResult(True, f"no app reports media; sent the {action} media key", action)
        return ToolResult(action == "now_playing" or False,
                          "nothing is playing (no media app is open). Open one first, e.g. open_app Spotify",
                          "nothing playing")
    who = winmedia.app_name(str(r.get("app", "")))
    track = " — ".join(x for x in (r.get("title"), r.get("artist")) if x) or "unknown track"
    state = str(r.get("status") or "").lower()
    ok = bool(r.get("ok", True))
    text = f"{who}: {track} ({state})" if ok else f"{who} didn't accept {action}; it's {state}: {track}"
    return ToolResult(ok, text, f"{who} {state}")


# Scripts that can destroy, send, or escape the target app always need their own approval.
SCRIPT_RISKY = re.compile(
    r"do shell script|system events|keystroke|key code|\bdelete\b|\bsend\b|empty (the )?trash|\bquit\b|"
    r"restart|shut ?down|log ?out|\bremove\b|\berase\b|\bmove\b[^\n]*\btrash\b|replacing yes|"
    r"do javascript|execute javascript|run script|\bpay\b|\bbuy\b|\bpurchase\b", re.I)
TELL_APP = re.compile(r'tell application (?:id )?"([^"]+)"', re.I)


def script_targets(script: str) -> list[str]:
    return sorted({m.strip() for m in TELL_APP.findall(script)}, key=str.lower)


class RunAppleScript(Tool):
    name = "run_applescript"
    description = ("Run an AppleScript to control a scriptable app (Chrome/Safari tabs, Finder, Mail, Calendar, "
                   "Notes, Reminders, Music…). Prefer dedicated tools when they exist. Returns the result. "
                   "Notes: a note's body is HTML — put each line/list item in its own <div>…</div> (or use "
                   "<ul><li>…</li></ul>); plain \\n does not make new lines. To change an existing note, find it "
                   "by name/id and set its body instead of making a new note.")
    parameters = {"type": "object", "properties": {"script": {"type": "string"}}, "required": ["script"]}
    risk = "high"
    bypasses_rules = True

    def risk_for(self, args: dict) -> Risk:
        script = str(args.get("script", ""))
        # one app, nothing destructive → shares that app's approval for the task (like ui_* tools)
        return "medium" if len(script_targets(script)) == 1 and not SCRIPT_RISKY.search(script) else "high"

    def approval_scope(self, args: dict) -> str | None:
        if self.risk_for(args) == "high":
            return None
        return f"app:{script_targets(str(args.get('script', '')))[0].lower()}"

    def approval_reason(self, args: dict) -> str:
        targets = script_targets(str(args.get("script", "")))
        if self.risk_for(args) == "medium":
            return f"Let Lapwing use {targets[0]} for this task (via AppleScript)"
        where = f" on {', '.join(targets)}" if targets else ""
        return f"Run this AppleScript{where}? It may delete, send, quit apps or run commands — check it below."

    async def run(self, script: str) -> ToolResult:
        if r := _mac_only():
            return r
        code, out = await osascript(script, timeout=60)
        if code != 0 and "-1743" in out:
            out += "\nmacOS blocked this: the user must allow Lapwing under Privacy & Security → Automation."
        return ToolResult(code == 0, out or "ok", f"applescript exit {code}")


class OpenInTerminal(Tool):
    name = "open_in_terminal"
    description = ("Open a visible Terminal window running a command-line program for the user to use "
                   "(e.g. 'claude' for Claude Code, 'htop'). For commands whose output you need, use run_shell.")
    parameters = {"type": "object",
                  "properties": {"command": {"type": "string"},
                                 "cwd": {"type": "string", "description": "folder to start in (default home)"}},
                  "required": ["command"]}
    risk = "high"
    bypasses_rules = True

    async def run(self, command: str, cwd: str | None = None) -> ToolResult:
        if r := _mac_only():
            return r
        folder = HOME / "tmp"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        script = folder / f"run-{int(time.time() * 1000)}.command"
        home = Path.home()
        start = shlex.quote(str(home / Path(cwd).expanduser()) if cwd else str(home))  # relative = from home
        # A .command file opens in Terminal without needing Automation permission for Terminal.
        script.write_text(f"#!/bin/zsh -il\ncd {start}\nrm -f {shlex.quote(str(script))}\n{command}\n")
        script.chmod(0o700)
        code, out = await _run("open", "-a", "Terminal", str(script))
        return ToolResult(code == 0, out or f"opened Terminal running: {command}", f"terminal: {command[:40]}")
