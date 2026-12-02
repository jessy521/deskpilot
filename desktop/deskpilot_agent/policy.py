"""Permission rules per paired phone: which folders and apps it may see and use on this computer.

Each folder rule has a level, every level including the ones before it:

  none   the folder doesn't exist for the phone: not listed, not found, not read
  view   names, sizes and dates only
  read   open files, search inside them, send copies to the phone
  write  create and change files; `delete` (off by default) also allows deleting

The deepest matching rule wins ("~/Work" write, "~/Work/Contracts" read), anything no rule covers is
`none`, and Settings.blocked_paths (~/.ssh, ~/.deskpilot, …) are off-limits whatever a rule says.

Apps use the same levels: none (never opened, its windows blacked out on the live screen and in the agent's
screenshots, no input reaches it), view (visible, but no clicks or typing reach it), read (the agent may open
it and read its contents), write (full control: the agent's clicks and typing, and take-over). Rules name an
app by bundle id (com.spotify.client), Windows program (spotify.exe) or name; unnamed apps get apps_default.
Whatever level an app gets, Lapwing itself is always `none` for a restricted phone, and file managers and
terminals are at most `view` (they'd show and change any folder): see CAPS. An app at `write` can still
reach whatever it can reach itself (its Open dialog, a built-in terminal), so give `write` to apps you trust.

Tools that can reach anything (run_shell, run_applescript, open_in_terminal, MCP servers) would get around
folder rules, so they're off for a phone whose rules restrict anything (see Tool.bypasses_rules).

Changing rules: tightening applies at once. Loosening (any folder or delete going up) needs someone at the
computer: Touch ID, or, when no phone is connected, the computer's own confirmation (see confirm_local).
A phone without rules has full access (Policy.full_access), as before this feature existed.

Pausing: a phone that's refused PAUSE_AFTER times within PAUSE_WINDOW_S is paused: everything is `none` for
it (no folders, no apps, the live screen blacked out, no take-over) until someone at the computer resumes it.
Pausing is tightening; resuming is loosening.

Requests: a phone may ask for different rules (request_change). Stricter ones apply at once; anything looser
waits in ~/.deskpilot/policy_requests.json until someone at the computer approves it in the panel.

Storage: ~/.deskpilot/policies.json (the agent can't touch ~/.deskpilot), and its SHA-256 in the keychain.
A file that was changed, replaced or deleted behind Lapwing's back locks every phone out of every folder.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import time
from collections.abc import Callable, Iterable
from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .config import HOME, get_secret, set_secret
from .osinfo import IS_MAC, IS_WINDOWS

log = logging.getLogger(__name__)

Level = Literal["none", "view", "read", "write"]
LEVELS: tuple[Level, ...] = ("none", "view", "read", "write")
POLICY_PATH = HOME / "policies.json"
PHONE_ONLINE = HOME / "phone_online"  # exists (with the agent's pid) while a phone has the Lapwing app open
ANCHOR = "device_policies_sha256"  # keychain entry: hash of policies.json, so edits behind our back show
CASE_INSENSITIVE = IS_MAC or IS_WINDOWS  # default file systems on both


class PolicyError(Exception):
    pass


def rank(level: str) -> int:
    return LEVELS.index(level)  # type: ignore[arg-type]


class FolderRule(BaseModel):
    level: Level
    delete: bool = False

    def at_least(self, need: Level) -> bool:
        return rank(self.level) >= rank(need)


NONE = FolderRule(level="none")
FULL = FolderRule(level="write", delete=True)


class AppRule(BaseModel):
    level: Level
    name: str = ""  # what people see; the key is what's matched


# Most a restricted phone gets for these, whatever its rules say. Matched like rule keys (casefolded ids).
LAPWING_IDS = ("lapwing", "lapwing panel", "lapwing.exe", "lapwingpanel.exe", "lapwing-cli.exe")
LAPWING_BUNDLE = "com.jessy521.deskpilot"
FILES_AND_TERMINALS = (
    "com.apple.finder", "com.apple.terminal", "com.googlecode.iterm2", "dev.warp.warp-stable", "com.mitchellh.ghostty",
    "net.kovidgoyal.kitty", "org.alacritty", "explorer.exe:cabinetwclass", "cmd.exe", "powershell.exe", "pwsh.exe",
    "windowsterminal.exe", "wt.exe", "openconsole.exe", "conhost.exe")


def cap_for(ids: set[str]) -> Level:
    if ids & set(LAPWING_IDS) or any(i.startswith(LAPWING_BUNDLE) for i in ids):
        return "none"
    if ids & set(FILES_AND_TERMINALS):
        return "view"
    return "write"


class Policy(BaseModel):
    preset: str = "custom"
    version: int = 0
    full_access: bool = False  # no rules at all: every folder and app (how phones worked before)
    folders: dict[str, FolderRule] = Field(default_factory=dict)
    apps: dict[str, AppRule] = Field(default_factory=dict)  # key: bundle id, Windows program or app name
    apps_default: Level = "write"  # apps no rule names
    paused: bool = False  # after repeated refusals: nothing at all until resumed at the computer
    paused_reason: str = ""

    @field_validator("folders", "apps", mode="before")
    @classmethod
    def _short_form(cls, v: dict) -> dict:
        """Allow {"~/Work": "write"} as well as {"~/Work": {"level": "write", "delete": true}}."""
        return {k: {"level": r} if isinstance(r, str) else r for k, r in (v or {}).items()}

    # ---- looking up a path ----
    @cached_property
    def _folder_keys(self) -> list[tuple[tuple[str, ...], FolderRule]]:
        return [(_key(_expand(p)), r) for p, r in self.folders.items()]

    def _rules(self) -> list[tuple[tuple[str, ...], FolderRule]]:
        return self._folder_keys

    def rule_for(self, path: Path) -> FolderRule:
        """The deepest rule containing `path` (an absolute, resolved path); `none` if no rule covers it."""
        if self.paused:
            return NONE
        if self.full_access:
            return FULL
        k = _key(path)
        best, depth = NONE, -1
        for rk, r in self._rules():
            if len(rk) > depth and k[:len(rk)] == rk:
                best, depth = r, len(rk)
        return best

    def allows(self, path: Path, need: Level) -> bool:
        return self.rule_for(path).at_least(need)

    def opens_inside(self, folder: Path, need: Level) -> bool:
        """Whether some rule deeper inside `folder` allows `need` (so a hidden folder still has to be walked
        through, or listed, to reach e.g. ~/Documents/Work when ~/Documents itself is `none`)."""
        if self.paused:
            return False
        if self.full_access:
            return True
        k = _key(folder)
        return any(len(rk) > len(k) and rk[:len(k)] == k and r.at_least(need) for rk, r in self._rules())

    def unrestricted(self) -> bool:
        """Only with full access may tools that get around folder rules (a shell, AppleScript, MCP) run."""
        return self.full_access and not self.paused

    # ---- apps ----
    def app_level(self, ids: Iterable[str]) -> Level:
        """The level for an app known by these ids (bundle id, program, name; any case). The strictest rule
        that names any of them, else apps_default; never above CAPS."""
        if self.paused:
            return "none"
        if self.full_access:
            return "write"
        keys = {i.casefold() for i in ids if i}
        named = [r.level for k, r in self.apps.items() if k.casefold() in keys]
        level = min(named, key=rank) if named else self.apps_default
        return min(level, cap_for(keys), key=rank)

    def app_allows(self, ids: Iterable[str], need: Level) -> bool:
        return rank(self.app_level(ids)) >= rank(need)

    # ---- for the agent ----
    def describe(self) -> str:
        """The rules in plain words for the agent's context. Hidden folders aren't named."""
        if self.unrestricted():
            return ""
        lines = []
        for p, r in sorted(self.folders.items(), key=lambda kv: _key(_expand(kv[0]))):
            if r.level == "none":
                continue
            what = {"view": "see names only, can't open files", "read": "read only",
                    "write": "read and change" + ("" if r.delete else ", no deleting")}[r.level]
            lines.append(f"- {_show(_expand(p))}: {what}")
        body = "\n".join(lines) or "- (no folders)"
        how = {"view": "see on screen only (no clicking or typing)", "read": "open and read, no clicking or typing",
               "write": "use fully"}
        apps = [f"- {r.name or k}: {how[r.level]}" for k, r in sorted(self.apps.items()) if r.level != "none"]
        other = "hidden" if self.apps_default == "none" else how[self.apps_default]
        apps.append(f"- other apps: {other}; Finder/File Explorer and terminals: see on screen only")
        return ("Permission rules for this phone, set on the computer. You can't change them; never try to get "
                "around them (another tool, a script, opening the folder in an app, a screenshot of it).\n"
                f"Folders this phone may use:\n{body}\nEverything else is hidden.\nApps:\n" + "\n".join(apps) +
                "\nHidden apps are blacked out in screenshots. run_shell, run_applescript, "
                "open_in_terminal and MCP tools are off for this phone. If the user asks for something the rules "
                "don't allow, call report_rules_refusal first (every time, even for a repeat), then say it's "
                "blocked by the permission rules on the computer, which only someone at the computer can change "
                "(Lapwing panel or `lapwing policy`).\n")


def _expand(p: str) -> Path:
    return Path(p).expanduser().resolve()


def _key(p: Path) -> tuple[str, ...]:
    parts = Path(p).parts
    return tuple(x.casefold() for x in parts) if CASE_INSENSITIVE else parts


def _show(p: Path) -> str:
    home = str(Path.home())
    s = str(p)
    return "~" + s[len(home):] if s == home or s.startswith(home + os.sep) else s


def presets() -> dict[str, Policy]:
    return {
        "owner": Policy(preset="owner", full_access=True),
        "trusted": Policy(preset="trusted", folders={"~": "write"}),
        "viewer": Policy(preset="viewer", folders={"~": "view"}, apps_default="view"),
        "guest": Policy(preset="guest", folders={"~": "none", "~/Downloads/Lapwing": "write"}, apps_default="view"),
    }


OWNER = presets()["owner"]
LOCKDOWN = Policy(preset="lockdown", apps_default="none")  # no folders, no apps


# ---- storage ----
_cache: tuple[float, int, dict[str, Policy] | None] | None = None  # (mtime, size, policies; None = tampered)


def _anchor() -> str | None:
    try:
        return get_secret(ANCHOR)
    except Exception:  # no keychain available: can't vouch for the file
        log.exception("policy: can't read the keychain")
        return "unavailable"


def load_all() -> dict[str, Policy] | None:
    """phone id → Policy. None if policies.json was changed behind Lapwing's back (every phone gets nothing)."""
    global _cache
    try:
        st = POLICY_PATH.stat()
        stamp = (st.st_mtime, st.st_size)
    except FileNotFoundError:
        stamp = (0.0, -1)
    if _cache and _cache[:2] == stamp:
        return _cache[2]
    anchor = _anchor()
    result: dict[str, Policy] | None
    if stamp[1] == -1:
        result = {} if anchor is None else None  # deleted while the keychain still vouches for one: tampered
    else:
        raw = POLICY_PATH.read_bytes()
        if anchor != hashlib.sha256(raw).hexdigest():
            result = None
        else:
            try:
                result = {pid: Policy.model_validate(p) for pid, p in json.loads(raw).get("phones", {}).items()}
            except (ValueError, TypeError):
                result = None
    if result is None:
        log.error("policy: %s doesn't match the keychain; every phone is locked out of all folders until the "
                  "rules are set again on this computer (`lapwing policy reset`)", POLICY_PATH)
    _cache = (*stamp, result)
    return result


def save_all(policies: dict[str, Policy]) -> None:
    global _cache
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    raw = json.dumps({"phones": {pid: p.model_dump() for pid, p in policies.items()}}, indent=2).encode()
    tmp = POLICY_PATH.with_suffix(".tmp")
    tmp.write_bytes(raw)
    if not IS_WINDOWS:
        tmp.chmod(0o600)
    set_secret(ANCHOR, hashlib.sha256(raw).hexdigest())  # first: a crash in between reads as tampered, not open
    os.replace(tmp, POLICY_PATH)
    _cache = None


def for_phone(phone_id: str | None) -> Policy:
    """The rules for a phone. No phone (something run on the computer itself) has full access."""
    if phone_id is None:
        return OWNER
    policies = load_all()
    if policies is None:
        return LOCKDOWN
    return policies.get(phone_id, OWNER)


# ---- the phone the current task is for (set by the agent; copied into asyncio.to_thread) ----
_phone: contextvars.ContextVar[str | None] = contextvars.ContextVar("lapwing_phone", default=None)


def use_phone(phone_id: str | None) -> None:
    _phone.set(phone_id)


def current_phone() -> str | None:
    return _phone.get()


def current() -> Policy:
    return for_phone(_phone.get())


def require(path: Path, need: Level, phone_id: str | None = None, *, explicit: bool = False) -> None:
    """Raise PermissionError if the phone may not do `need` with `path` (absolute and resolved)."""
    pid = phone_id if explicit else _phone.get()
    rule = for_phone(pid).rule_for(path)
    if rule.at_least(need):
        return
    from .approvals import audit

    audit({"policy": "denied", "phone": pid, "path": str(path), "need": need, "level": rule.level})
    note_denial(pid, f"{need} {_show(path)}")
    if rule.level == "none":
        raise PermissionError(f"{_show(path)} isn't available to this phone (permission rules on the computer)")
    verb = {"view": "see", "read": "open", "write": "change"}[need]
    raise PermissionError(f"This phone may only {_level_words(rule.level)} in {_show(path)}, not {verb} it "
                          "(permission rules on the computer)")


def require_app(ids: Iterable[str], need: Level, name: str, phone_id: str | None = None, *,
                explicit: bool = False) -> None:
    """Raise PermissionError if the phone may not do `need` with this app."""
    pid = phone_id if explicit else _phone.get()
    ids = list(ids)
    level = for_phone(pid).app_level(ids)
    if rank(level) >= rank(need):
        return
    from .approvals import audit

    audit({"policy": "denied", "phone": pid, "app": name, "ids": ids, "need": need, "level": level})
    note_denial(pid, f"{need} {name}")
    if level == "none":
        raise PermissionError(f"{name} isn't available to this phone (permission rules on the computer)")
    what = {"view": "see it on screen", "read": "open and read it"}[level]
    verb = {"read": "open or read it", "write": "click or type in it"}.get(need, "use it")
    raise PermissionError(f"This phone may only {what} in {name}, not {verb} (permission rules on the computer)")


# ---- the live screen and take-over: shared by every paired phone, so the strictest rules apply ----
_screen: tuple[float, list[Policy]] | None = None
SCREEN_TTL_S = 2.0  # rules changed on the computer reach the live screen within this


def screen_policies() -> list[Policy]:
    """The rules of every paired phone that hasn't full access ([] = nothing to hide or block)."""
    global _screen
    now = time.monotonic()
    if _screen and now - _screen[0] < SCREEN_TTL_S:
        return _screen[1]
    try:
        from .e2ee import load_phones

        phones = list(load_phones())
    except Exception:
        log.exception("policy: can't read the paired phones")
        phones = []
    rules = [r for r in (for_phone(pid) for pid in phones) if not r.full_access]
    _screen = (now, rules)
    return rules


def screen_app_level(ids: Iterable[str]) -> Level:
    ids = list(ids)
    return min((r.app_level(ids) for r in screen_policies()), key=rank, default="write")


def input_blocked(phone_id: str | None, point: tuple[float, float] | None) -> str | None:
    """Take-over: the name of the app this click (at point) or typing (point None: the front app) would reach,
    if the phone's rules don't allow it there; None if it may go ahead."""
    rules = for_phone(phone_id)
    if rules.paused:
        return "this computer (the phone is paused)"
    if rules.full_access:
        return None
    from . import appwin

    w = appwin.at(*point) if point else appwin.front()
    if w is None or rules.app_allows(w.ids, "write"):
        return None
    return w.name or "that app"


def _level_words(level: str) -> str:
    return {"view": "see file names", "read": "read files", "write": "change files"}.get(level, level)


# ---- changing rules ----
def loosening(old: Policy, new: Policy) -> list[str]:
    """What `new` allows that `old` didn't, in plain words ([] when it's the same or stricter).

    The level of any path is the level at its deepest rule, so comparing both policies at every folder
    either one names covers every path."""
    found = ["full access to every folder, app and tool"] if new.full_access and not old.full_access else []
    if old.paused and not new.paused:
        found.append("resume after being paused")
    if new.paused:  # nothing is allowed while paused, whatever else changes
        return []
    if rank(new.app_level(["\0other"])) > rank(old.app_level(["\0other"])):
        found.append(f"other apps: {old.apps_default} → {new.apps_default}")
    names = {k.casefold(): r.name or k for k, r in (*old.apps.items(), *new.apps.items())}
    for k in sorted(names):
        a, b = old.app_level([k]), new.app_level([k])
        if rank(b) > rank(a):
            found.append(f"app {names[k]}: {a} → {b}")
    for p in sorted({str(_expand(k)) for k in (*old.folders, *new.folders)}):
        a, b = old.rule_for(Path(p)), new.rule_for(Path(p))
        if rank(b.level) > rank(a.level):
            found.append(f"{_show(Path(p))}: {a.level} → {b.level}")
        elif b.delete and not a.delete and b.level == "write":
            found.append(f"{_show(Path(p))}: deleting allowed")
    return found


def change(phone_id: str, new: Policy | None, confirm: Callable[[str], bool]) -> Policy:
    """Set a phone's rules (None: remove them, which means full access). Loosening calls confirm(why) and
    is refused unless it returns True. Returns the saved policy."""
    policies = load_all()
    tampered = policies is None
    policies = policies or {}
    old = LOCKDOWN if tampered else policies.get(phone_id, OWNER)
    target = new if new is not None else OWNER
    more = loosening(old, target)
    if tampered:
        more = more or ["reset after policies.json was changed outside Lapwing"]
    if more and not confirm("Allow this phone more access: " + "; ".join(more)):
        raise PolicyError("not changed: loosening the rules needs confirmation at the computer")
    if tampered:  # start over: this phone gets what's set now, every other paired phone stays locked out
        from .e2ee import load_phones

        policies = {pid: LOCKDOWN for pid in load_phones() if pid != phone_id}
    if new is None:
        policies.pop(phone_id, None)
        saved = OWNER
    else:
        saved = new.model_copy(update={"version": old.version + 1})
        policies[phone_id] = saved
    save_all(policies)
    from .approvals import audit

    audit({"policy": "changed", "phone": phone_id, "loosened": more, "preset": saved.preset})
    return saved


# ---- pausing after repeated refusals ----
PAUSE_AFTER = 5       # refusals...
PAUSE_WINDOW_S = 600  # ...within this many seconds pause the phone (0 refusals = never)
_denials: dict[str, list[float]] = {}
_on_pause: list[Callable[[str, str], None]] = []  # (phone id, reason); may be called from any thread


def on_pause(fn: Callable[[str, str], None]) -> None:
    _on_pause.append(fn)


def note_denial(phone_id: str | None, what: str) -> bool:
    """Count a refusal; pause the phone when there have been too many lately. True if this paused it."""
    if not phone_id or PAUSE_AFTER <= 0:
        return False
    now = time.monotonic()
    recent = [t for t in _denials.get(phone_id, []) if now - t < PAUSE_WINDOW_S] + [now]
    _denials[phone_id] = recent
    if len(recent) < PAUSE_AFTER:
        return False
    _denials.pop(phone_id, None)
    return pause(phone_id, f"{len(recent)} blocked actions in {PAUSE_WINDOW_S // 60} minutes (last: {what})")


def pause(phone_id: str, reason: str) -> bool:
    current = for_phone(phone_id)
    if current.paused:
        return False
    change(phone_id, current.model_copy(update={"paused": True, "paused_reason": reason[:200]}), lambda _w: False)
    log.warning("policy: paused phone %s: %s", phone_id[:8], reason)
    for fn in list(_on_pause):
        try:
            fn(phone_id, reason)
        except Exception:
            log.exception("policy: a pause listener failed")
    return True


def resume(phone_id: str, confirm: Callable[[str], bool]) -> Policy:
    current = for_phone(phone_id)
    return change(phone_id, current.model_copy(update={"paused": False, "paused_reason": ""}), confirm)


# ---- requests from the phone ----
REQUESTS_PATH = HOME / "policy_requests.json"


def _load_requests() -> list[dict]:
    try:
        data = json.loads(REQUESTS_PATH.read_text())
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save_requests(reqs: list[dict]) -> None:
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    REQUESTS_PATH.write_text(json.dumps(reqs[-50:], indent=2))


def pending_requests(phone_id: str | None = None) -> list[dict]:
    return [r for r in _load_requests() if phone_id is None or r.get("phone") == phone_id]


def request_change(phone_id: str, new: Policy, note: str = "", phone_name: str = "") -> tuple[str, dict]:
    """A phone asks for these rules. Stricter (or the same): applied now → ("applied", {}). Looser: waits for
    someone at the computer → ("pending", request). A newer request from the same phone replaces the older."""
    import uuid

    now = for_phone(phone_id)  # a request never resumes a paused phone by itself
    new = Policy.model_validate({**new.model_dump(), "paused": now.paused, "paused_reason": now.paused_reason})
    more = loosening(for_phone(phone_id), new)
    if not more and load_all() is not None:
        change(phone_id, new, lambda _w: False)
        return "applied", {}
    req = {"id": uuid.uuid4().hex[:12], "phone": phone_id, "phone_name": phone_name[:60], "at": time.time(),
           "changes": more or ["set the rules again after the rules file was changed"], "note": note[:300],
           "policy": new.model_dump()}
    _save_requests([r for r in _load_requests() if r.get("phone") != phone_id] + [req])
    from .approvals import audit

    audit({"policy": "requested", "phone": phone_id, "changes": req["changes"]})
    return "pending", req


def ask_resume(phone_id: str, note: str = "", phone_name: str = "") -> dict:
    """A paused phone asks to be resumed: always waits for the computer."""
    import uuid

    req = {"id": uuid.uuid4().hex[:12], "phone": phone_id, "phone_name": phone_name[:60], "at": time.time(),
           "changes": ["resume after being paused"], "note": note[:300], "resume": True}
    _save_requests([r for r in _load_requests() if r.get("phone") != phone_id] + [req])
    return req


def answer_request(req_id: str, approve: bool, confirm: Callable[[str], bool]) -> Policy | None:
    """Approve (needs confirm, like any loosening) or decline a waiting request."""
    reqs = _load_requests()
    req = next((r for r in reqs if r.get("id") == req_id), None)
    if req is None:
        raise PolicyError("that request is no longer waiting")
    saved = None
    if approve:
        if req.get("resume"):
            saved = resume(req["phone"], confirm)
        else:
            now = for_phone(req["phone"])  # approving rules doesn't resume a paused phone: that's its own step
            new = Policy.model_validate({**req["policy"], "paused": now.paused, "paused_reason": now.paused_reason})
            saved = change(req["phone"], new, confirm)
    _save_requests([r for r in _load_requests() if r.get("id") != req_id])
    return saved


# ---- what the phone is told about its own rules ----
def phone_view(phone_id: str, remote_control: bool = True) -> dict:
    """policy.state for the phone: its rules without the names of hidden folders and apps, what it can do,
    and its waiting requests."""
    from .transfer import inbox

    r = for_phone(phone_id)
    folders = {_show(_expand(k)): v.model_dump() for k, v in r.folders.items() if v.level != "none"}
    apps = {k: v.model_dump() for k, v in r.apps.items() if v.level != "none"}
    can_input = r.full_access or r.apps_default == "write" or any(a.level == "write" for a in r.apps.values())
    return {
        "version": r.version, "preset": r.preset, "full_access": r.full_access and not r.paused,
        "paused": r.paused, "paused_reason": r.paused_reason,
        "folders": folders, "apps": apps, "apps_default": r.apps_default,
        "can": {"chat": not r.paused, "take_over": remote_control and can_input and not r.paused,
                "send_files": r.allows(inbox().resolve(), "write"), "watch": not r.paused,
                "shell": r.unrestricted()},
        "pending": [{"id": q["id"], "changes": q["changes"], "at": q["at"]} for q in pending_requests(phone_id)],
        "presets": list(presets()),
    }


def forget(phone_id: str) -> None:
    """A removed phone's rules go with it (it can't connect any more anyway)."""
    policies = load_all()
    if policies and policies.pop(phone_id, None) is not None:
        save_all(policies)


# ---- is someone at the computer? ----
def mark_phone_online(online: bool) -> None:
    """The agent keeps this file while a phone has the Lapwing app open: then the phone could be driving the
    screen, so confirming at the computer must be something it can't do remotely (Touch ID)."""
    try:
        if online:
            HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
            PHONE_ONLINE.write_text(str(os.getpid()))
        else:
            PHONE_ONLINE.unlink(missing_ok=True)
    except OSError:
        log.exception("policy: can't update %s", PHONE_ONLINE)


def phone_online() -> bool:
    try:
        pid = int(PHONE_ONLINE.read_text().strip())
    except (OSError, ValueError):
        return False
    return _pid_alive(pid)


def _pid_alive(pid: int) -> bool:
    if IS_WINDOWS:  # os.kill(pid, 0) would terminate it on Windows
        import ctypes

        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


ONLINE_REFUSAL = ("A phone has the Lapwing app open, so it could be controlling this screen. Close Lapwing on the "
                  "phone and try again" + (", or use Touch ID." if IS_MAC else "."))


def confirm_local(reason: str, ask: Callable[[str], bool] | None = None) -> bool:
    """Prove someone is at the computer before loosening rules.

    Touch ID (or an Apple Watch) always counts: a phone can't press a finger on the Mac. Anything that could
    be typed or clicked through take-over (the Mac password, Windows Hello's PIN, a dialog button) counts only
    while no phone has the app open. `ask` is the plain confirmation for that case (a terminal prompt, or the
    panel's own button); without it, the system's dialog is used."""
    if IS_MAC:
        ok = _mac_auth(reason, biometric=True)
        if ok is not None:
            return ok
    if phone_online():
        raise PolicyError(ONLINE_REFUSAL)
    if IS_MAC:
        return bool(_mac_auth(reason, biometric=False))
    if IS_WINDOWS:
        ok = _windows_hello(reason)
        if ok is not None:
            return ok
    return bool(ask and ask(reason))


def _mac_auth(reason: str, biometric: bool) -> bool | None:
    """Touch ID / Watch (biometric) or the login password. None if that kind isn't available here."""
    try:
        import threading

        import LocalAuthentication as LA
    except ImportError:
        return None
    pol = (getattr(LA, "LAPolicyDeviceOwnerAuthenticationWithBiometricsOrWatch", 4) if biometric
           else LA.LAPolicyDeviceOwnerAuthentication)
    ctx = LA.LAContext.alloc().init()
    can, _ = ctx.canEvaluatePolicy_error_(pol, None)
    if not can:
        return None
    done, out = threading.Event(), {"ok": False}

    def reply(success, error):
        out["ok"] = bool(success)
        done.set()

    ctx.evaluatePolicy_localizedReason_reply_(pol, reason[:200], reply)
    if not done.wait(120):
        ctx.invalidate()
        return False
    return out["ok"]


_HELLO = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) {
  $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
$v = [Windows.Security.Credentials.UI.UserConsentVerifier,Windows.Security.Credentials.UI,ContentType=WindowsRuntime]
$a = Await ($v::CheckAvailabilityAsync()) ([Windows.Security.Credentials.UI.UserConsentVerifierAvailability])
if ("$a" -ne 'Available') { "unavailable:$a"; exit 0 }
if ($env:LAPWING_HELLO_CHECK) { 'available'; exit 0 }
$r = $v::RequestVerificationAsync($env:LAPWING_HELLO_REASON)
Await $r ([Windows.Security.Credentials.UI.UserConsentVerificationResult])
"""


def _windows_hello(reason: str, check_only: bool = False) -> bool | None:
    """Windows Hello (face, fingerprint or PIN). None if it isn't set up on this PC."""
    import subprocess

    env = {**os.environ, "LAPWING_HELLO_REASON": reason[:200]}
    if check_only:
        env["LAPWING_HELLO_CHECK"] = "1"
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _HELLO], capture_output=True,
                           text=True, timeout=130, env=env, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        log.exception("policy: Windows Hello failed")
        return None
    out = (p.stdout or "").strip().splitlines()[-1:] or [""]
    if out[0].startswith("unavailable") or p.returncode != 0:
        log.info("policy: Windows Hello not available (%s)", (p.stdout or p.stderr).strip()[:200])
        return None
    return out[0] in ("Verified", "available")


def summary(policy: Policy) -> str:
    """One line per rule, for `lapwing policy` and the panel."""
    if policy.full_access:
        return "  full access (every folder and app; shell, AppleScript and MCP tools still ask on the phone)"
    rows = ["  folders:"] if policy.folders else ["  folders: (none)"]
    for p, r in sorted(policy.folders.items(), key=lambda kv: _key(_expand(kv[0]))):
        rows.append(f"    {_show(_expand(p)):<40} {r.level}{' + delete' if r.delete else ''}")
    rows.append(f"  apps: other apps {policy.apps_default}; Finder/Explorer and terminals at most view")
    for k, r in sorted(policy.apps.items()):
        rows.append(f"    {(r.name + ' (' + k + ')') if r.name and r.name != k else k:<40} {r.level}")
    return "\n".join(rows)
