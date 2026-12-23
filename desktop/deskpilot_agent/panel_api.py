"""JSON bridge for the desktop control panel (desktop/panel, Electron).

    python -m deskpilot_agent.panel_api <command>   (arguments as JSON on stdin, result as JSON on stdout)
    lapwing-cli.exe panel-api <command>             (the same, in the installed Windows app)

It reuses the agent's own config, keychain and pairing code, so the panel and the agent always agree. API keys
go one way only: the panel can store or delete a key, and only ever learns whether one is set.
Commands that change what the running agent uses (models, keys, phones, settings, MCP) take effect after
`restart_agent`.
"""
from __future__ import annotations

import asyncio
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

from . import config
from .config import MCPServerConfig, ProviderConfig, Settings, get_secret, set_secret

# What the panel offers to add. Claude first: it's the most capable at long tool-using tasks and screens.
PROVIDER_PRESETS: list[dict[str, Any]] = [
    {"name": "claude", "label": "Claude Opus 5.5", "model": "anthropic/claude-opus-5-5", "supports_vision": True,
     "key_page": "https://console.anthropic.com/settings/keys", "note": "Most capable. Paid: $4 / $20 per M tokens."},
    {"name": "claude", "label": "Claude Sonnet 5.5", "model": "anthropic/claude-sonnet-5-5",
     "supports_vision": True, "key_page": "https://console.anthropic.com/settings/keys",
     "note": "Faster, half the price of Opus: $2 / $10 per M tokens."},
    {"name": "gemini", "label": "Gemini 2.5 Flash", "model": "gemini/gemini-2.5-flash", "supports_vision": True,
     "key_page": "https://aistudio.google.com/apikey", "note": "Free tier. Also used to find things to click."},
    {"name": "groq", "label": "Llama 3.3 70B (Groq)", "model": "groq/llama-3.3-70b-versatile",
     "key_page": "https://console.groq.com/keys", "note": "Free tier, fast. Can't see screenshots."},
    {"name": "openrouter", "label": "OpenRouter (free models)", "model": "openrouter/openrouter/free",
     "key_page": "https://openrouter.ai/keys", "note": ("A different free model each time: weak at controlling "
                                                        "the computer. Best as a backup.")},
    {"name": "ollama", "label": "Ollama (local)", "model": "ollama_chat/qwen3:8b",
     "api_base": "http://localhost:11434", "needs_key": False, "note": "Runs on this computer. Private, slower."},
]
SETTINGS_FIELDS = ("server_url", "private_mode", "approval_timeout_s", "max_agent_steps", "context_budget_chars",
                   "stream_fps", "stream_max_width", "remote_control")
AGENT_LINE = ("deskpilot_agent", "LiteLLM Router")


def preset_for(name: str | None, model: str | None = None) -> dict:
    """The preset matching a provider: by model first (Claude Opus and Sonnet are both named "claude"),
    then by name."""
    return (next((x for x in PROVIDER_PRESETS if model and x["model"] == model), None)
            or next((x for x in PROVIDER_PRESETS if x["name"] == name), {}))


def key_name(p: ProviderConfig) -> str:
    """Keychain entry for a provider's key, the same one the agent reads (llm_key:<name>): one Anthropic key
    serves Claude Opus and Sonnet because both are named "claude"."""
    return p.name


def _has_key(p: ProviderConfig) -> bool:
    return (not p.needs_key) or bool(get_secret(f"llm_key:{key_name(p)}"))


# ---------------- commands ----------------

def overview(_: dict) -> dict:
    from . import e2ee

    s = Settings.load()
    providers = _providers(s)
    usable = [p for p in providers if p["has_key"]]
    return {
        "agent": agent_status(),
        "paired": bool(config.device_token()) and bool(s.device_id),
        "device_id": s.device_id,
        "server_url": s.server_url,
        "computer": platform.node(),
        "phones": [{"id": p.id, "name": p.name, "added": p.added, "kind": p.kind, "added_by": p.added_by_name}
                   for p in e2ee.load_phones().values()],
        "primary_model": usable[0] if usable else None,
        "providers": providers,
        "mcp_servers": len(s.mcp_servers),
        "last_activity": (read_audit({"limit": 1})["entries"] or [None])[0],
    }


def _providers(s: Settings) -> list[dict]:
    from .agent.llm import DEFAULT_PROVIDERS

    current = s.providers or DEFAULT_PROVIDERS
    out = []
    for p in current:
        preset = preset_for(p.name, p.model)
        out.append({**p.model_dump(), "label": preset.get("label", p.name), "note": preset.get("note", ""),
                    "key_page": preset.get("key_page", ""), "key_name": key_name(p), "has_key": _has_key(p),
                    "skipped_private": s.private_mode and p.needs_key})
    return out


def models(_: dict) -> dict:
    s = Settings.load()
    have = {p["model"] for p in _providers(s)}
    # one entry per provider name: choosing Claude Sonnet while Claude Opus is in the list swaps it in place
    return {"providers": _providers(s), "presets": [x for x in PROVIDER_PRESETS if x["model"] not in have],
            "private_mode": s.private_mode, "using_defaults": not s.providers}


def set_providers(args: dict) -> dict:
    """Save the provider list in the given order (the first usable one is the agent's main model)."""
    s = Settings.load()
    items = args.get("providers") or []
    out = []
    for it in items:
        preset = preset_for(it.get("name"), it.get("model"))
        base = {k: v for k, v in preset.items() if k in ProviderConfig.model_fields}
        fields = {k: v for k, v in it.items() if k in ProviderConfig.model_fields}
        out.append(ProviderConfig(**{**base, **fields}))
    if not out:
        raise ValueError("keep at least one model")
    if len({p.name for p in out}) != len(out):
        raise ValueError("each provider can be in the list once (Claude Opus or Sonnet, not both)")
    s.providers = out
    s.save()
    return models({})


def set_key(args: dict) -> dict:
    name, key = str(args.get("name", "")).strip(), str(args.get("key", "")).strip()
    if not name:
        raise ValueError("which provider?")
    entry = name  # the agent reads llm_key:<provider name>
    if key:
        set_secret(f"llm_key:{entry}", key)
    else:
        import keyring

        try:
            keyring.delete_password(config.KEYRING_SERVICE, f"llm_key:{entry}")
        except keyring.errors.PasswordDeleteError:
            pass
    return {"name": name, "has_key": bool(key)}


def test_model(args: dict) -> dict:
    """One tiny request to the provider with its stored key (costs a fraction of a cent on paid ones)."""
    import litellm

    s = Settings.load()
    p = next((p for p in (s.providers or []) if p.name == args.get("name")), None)
    if p is None:
        preset = preset_for(args.get("name"), args.get("model")) or None
        if not preset:
            raise ValueError("unknown model")
        p = ProviderConfig(**{k: v for k, v in preset.items() if k in ProviderConfig.model_fields})
    kw: dict[str, Any] = {"model": p.model, "messages": [{"role": "user", "content": "Reply with just: OK"}],
                          "max_tokens": 256, "timeout": 60, "drop_params": True}
    if p.api_base:
        kw["api_base"] = p.api_base
    if p.needs_key:
        key = get_secret(f"llm_key:{key_name(p)}")
        if not key:
            return {"ok": False, "error": "no key saved"}
        kw["api_key"] = key
    t = time.monotonic()
    try:
        r = asyncio.run(litellm.acompletion(**kw))
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    return {"ok": True, "reply": (r.choices[0].message.content or "").strip()[:80],
            "seconds": round(time.monotonic() - t, 1)}


def phones(_: dict) -> dict:
    from . import e2ee

    return {"phones": [{"id": p.id, "name": p.name, "added": p.added, "kind": p.kind, "added_by": p.added_by_name}
                       for p in e2ee.load_phones().values()]}


def remove_phone(args: dict) -> dict:
    from . import e2ee

    ps = e2ee.load_phones()
    pid = str(args.get("id", ""))
    if ps.pop(pid, None) is None:
        raise ValueError("no such phone")
    e2ee.save_phones(ps)
    from . import policy

    policy.forget(pid)
    return phones({})


def policy_get(_: dict) -> dict:
    """Each paired phone's permission rules, and what to choose from."""
    from . import e2ee, policy

    out = []
    tampered = policy.load_all() is None
    for p in e2ee.load_phones().values():
        if p.kind == "guest":
            continue  # its rules come with its invite (Devices → Guests)
        rules = policy.for_phone(p.id)
        out.append({"id": p.id, "name": p.name, "kind": p.kind, "preset": rules.preset, "version": rules.version,
                    "full_access": rules.full_access, "paused": rules.paused, "paused_reason": rules.paused_reason,
                    "folders": {k: r.model_dump() for k, r in rules.folders.items()},
                    "apps": {k: r.model_dump() for k, r in rules.apps.items()}, "apps_default": rules.apps_default})
    return {"phones": out, "tampered": tampered, "presets": list(policy.presets()),
            "levels": list(policy.LEVELS), "phone_online": policy.phone_online(),
            "touch_id": _touch_id_available()}


def _touch_id_available() -> bool:
    from .osinfo import IS_MAC

    if not IS_MAC:
        return False
    try:
        import LocalAuthentication as LA

        ok, _ = LA.LAContext.alloc().init().canEvaluatePolicy_error_(
            getattr(LA, "LAPolicyDeviceOwnerAuthenticationWithBiometricsOrWatch", 4), None)
        return bool(ok)
    except Exception:
        return False


def _confirm(why: str) -> bool:
    """Loosening from the panel: Touch ID / Windows Hello; with no phone connected, the click itself counts."""
    from . import policy

    return policy.confirm_local(why, ask=lambda _: True)


def _phone_id(args: dict) -> str:
    from . import e2ee

    pid = str(args.get("phone", ""))
    if pid not in e2ee.load_phones():
        raise ValueError("no such phone")
    return pid


def policy_set(args: dict) -> dict:
    """{"phone", "preset"} or {"phone", "folders": {path: {level, delete}}, "apps": {id: {level, name}},
    "apps_default": level}. Loosening asks for Touch ID / Windows Hello. Pausing is separate (policy_resume)."""
    from . import policy

    pid = _phone_id(args)
    now = policy.for_phone(pid)
    if preset := args.get("preset"):
        if preset not in policy.presets():
            raise ValueError(f"unknown preset {preset!r}")
        fields = policy.presets()[preset].model_dump()
    else:
        fields = {"preset": "custom", "folders": args.get("folders") or {}, "apps": args.get("apps") or {},
                  "apps_default": args.get("apps_default") or "write"}
    new = policy.Policy.model_validate({**fields, "paused": now.paused, "paused_reason": now.paused_reason})
    policy.change(pid, new, _confirm)
    return policy_get({})


def policy_resume(args: dict) -> dict:
    from . import policy

    policy.resume(_phone_id(args), _confirm)
    return policy_get({})


def policy_pause(args: dict) -> dict:
    from . import policy

    policy.pause(_phone_id(args), "paused from the Lapwing panel")
    return policy_get({})


def policy_app_search(args: dict) -> dict:
    """Installed apps matching what's typed (name starts with it first, then contains it, then look-alikes),
    each with the key a rule for it is stored under: {"apps": [{name, key}]}."""
    import difflib

    from .osinfo import IS_MAC
    from .tools import discovery

    q = str(args.get("query", "")).strip().casefold()
    if not q:
        return {"apps": []}
    q = (discovery.ALIASES.get(q) or q).casefold()  # "vscode" → Visual Studio Code
    apps = [a for a in discovery.installed_apps() if not discovery.HELPERISH.search(a.name.casefold())]
    starts = [a for a in apps if a.name.casefold().startswith(q)]
    contains = [a for a in apps if q in a.name.casefold() and a not in starts]
    names = {a.name.casefold(): a for a in apps}
    close = [] if starts or contains else [  # look-alikes only when nothing matches (a typo)
        names[n] for n in difflib.get_close_matches(q, list(names), n=5, cutoff=0.6)]
    out = []
    for a in (starts + contains + close)[:8]:
        key = discovery.bundle_id(a.path).casefold() if IS_MAC else ""
        out.append({"name": a.name, "key": key or a.name.casefold(), "path": a.path})
    return {"apps": out}


def policy_app_key(args: dict) -> dict:
    """What an app rule for this name is stored under ({key, name}), e.g. Spotify → com.spotify.client."""
    from .__main__ import _app_key

    name = str(args.get("name", "")).strip()
    if not name:
        raise ValueError("type an app's name")
    key, shown = _app_key(name)
    return {"key": key, "name": shown}


def pair(args: dict, emit: Callable[[dict], None]) -> dict:
    """Streams {"event": "qr", "url", "svg", "expires_at"} lines, then returns the paired phone or browser.
    args: {kind: "phone" | "browser", preset: a preset name for a browser (default guest)}."""
    import segno

    from . import policy
    from .pair import pair as do_pair

    s = Settings.load()
    kind = str(args.get("kind") or "phone")
    rules = None
    if kind == "browser":
        name = str(args.get("preset") or "guest")
        if name not in policy.presets():
            raise ValueError(f"unknown preset {name}")
        rules = policy.presets()[name]

    def show(url: str, expires: float) -> None:
        # viewBox only (no width/height), so the panel scales the code to its box instead of cropping it (a browser
        # link is long: its code is bigger than a phone's). Low error correction: shown on a clean screen, so fewer,
        # bigger squares for a webcam to read; the standard 4-square quiet zone.
        svg = segno.make(url, error="l").svg_inline(scale=6, border=4, dark="#111", light="#fff", omitsize=True)
        emit({"event": "qr", "url": url, "svg": svg, "expires_at": expires})

    phone = asyncio.run(do_pair(s, show, kind=kind, rules=rules))
    return {"event": "paired", "phone": phone.name, "phone_id": phone.id, "kind": phone.kind}


def read_audit(args: dict) -> dict:
    """Newest first: every action the agent took (tool, arguments, approved, result)."""
    limit = max(1, min(int(args.get("limit", 200)), 2000))
    query = str(args.get("query", "")).lower()
    path = config.AUDIT_LOG
    if not path.exists():
        return {"entries": []}
    lines = _tail(path, 4000)
    out = []
    for line in reversed(lines):
        if query and query not in line.lower():
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        a = e.get("args") or {}
        e["args"] = {k: (v[:300] + "…" if isinstance(v, str) and len(v) > 300 else v) for k, v in a.items()}
        out.append(e)
        if len(out) >= limit:
            break
    return {"entries": out}


def read_log(args: dict) -> dict:
    """The agent's own log lines (no library noise), newest last."""
    limit = max(1, min(int(args.get("limit", 300)), 3000))
    everything = bool(args.get("all"))
    path = config.HOME / "agent.log"
    if not path.exists():
        return {"lines": []}
    lines = [ln for ln in _tail(path, 20000) if everything or any(k in ln for k in AGENT_LINE)]
    return {"lines": [ln[:600] for ln in lines[-limit:]]}


def settings(_: dict) -> dict:
    s = Settings.load()
    return {k: getattr(s, k) for k in SETTINGS_FIELDS}


def set_settings(args: dict) -> dict:
    s = Settings.load()
    data = s.model_dump()
    data.update({k: v for k, v in args.items() if k in SETTINGS_FIELDS})
    Settings.model_validate(data).save()  # validates types (numbers, booleans) before writing
    return settings({})


def mcp_list(_: dict) -> dict:
    s = Settings.load()
    return {"servers": [{"name": n, **c.model_dump()} for n, c in s.mcp_servers.items()]}


def mcp_save(args: dict) -> dict:
    s = Settings.load()
    name = str(args.get("name", "")).strip()
    if not name:
        raise ValueError("give the server a name")
    fields = {k: v for k, v in args.items() if k in MCPServerConfig.model_fields}
    cfg = MCPServerConfig(**fields)
    if not (cfg.url or cfg.command):
        raise ValueError("needs a command (local server) or a URL (remote server)")
    s.mcp_servers[name] = cfg
    s.save()
    return mcp_list({})


def mcp_remove(args: dict) -> dict:
    s = Settings.load()
    s.mcp_servers.pop(str(args.get("name", "")), None)
    s.save()
    return mcp_list({})


def mcp_check(args: dict) -> dict:
    """Connect to the server(s) and list their tools, like `lapwing mcp list`."""
    from .mcp_bridge import MCPManager
    from .tools import Registry

    s = Settings.load()
    only = {args["name"]: s.mcp_servers[args["name"]]} if args.get("name") in s.mcp_servers else s.mcp_servers

    async def run() -> dict:
        reg = Registry([])
        m = MCPManager(s.model_copy(update={"mcp_servers": only}), reg)
        m.start()
        await m.wait_ready()
        res = {n: {"status": m.status.get(n, "disabled"),
                   "tools": sorted(t for t in reg.names() if t.startswith(f"{n}__"))} for n in only}
        await m.stop()
        return res

    return {"servers": asyncio.run(run())}


def agent_status() -> dict:
    running = _agent_pids()
    state = {"running": bool(running), "pids": running, "connected": None, "since": None}
    path = config.HOME / "agent.log"
    if running and path.exists():
        for line in reversed(_tail(path, 3000)):
            if "connected to wss://" in line or "connection lost" in line or "Lapwing agent running" in line:
                state["connected"] = "connected to wss://" in line
                state["since"] = line[:19]
                break
    return state


RESTART_REQUEST = "restart-agent.request"  # Windows: the tray app restarts its agent when this file appears


def restart_agent(_: dict) -> dict:
    """Quit and reopen Lapwing so it picks up new models, keys, phones and settings."""
    if platform.system() == "Darwin":
        app = os.path.expanduser("~/Applications/Lapwing.app")
        if not os.path.exists(app):
            app = "/Applications/Lapwing.app"
        if not os.path.exists(app):
            raise RuntimeError("Lapwing.app isn't installed; restart `lapwing run` yourself")
        subprocess.run(["osascript", "-e", 'quit app "Lapwing"'], timeout=20, capture_output=True)
        for _ in range(20):
            if not _agent_pids():
                break
            time.sleep(0.5)
        subprocess.run(["open", app], check=True, timeout=20)
        for _ in range(30):
            time.sleep(0.5)
            if _agent_pids():
                break
        return {"restarted": True, "agent": agent_status()}
    if platform.system() == "Windows":
        return _restart_windows()
    raise RuntimeError("restart `lapwing run` yourself")


def _restart_windows() -> dict:
    """The tray app owns the agent: ask it to restart (it also starts an agent that stopped for missing keys),
    or open Lapwing if the tray isn't running."""
    before = set(_agent_pids())
    if _tray_running():
        (config.HOME / RESTART_REQUEST).touch()
    else:
        exe = _installed_tray()
        if exe is None:
            raise RuntimeError("Lapwing isn't running: start it from the Start menu")
        subprocess.Popen([exe], creationflags=0x00000008)  # DETACHED_PROCESS: outlives this bridge
    for _ in range(40):
        time.sleep(0.5)
        now = set(_agent_pids())
        if now and now != before:
            return {"restarted": True, "agent": agent_status()}
    raise RuntimeError("asked Lapwing to restart, but no new agent started yet: check the tray icon")


def _tray_running() -> bool:
    r = subprocess.run(["tasklist", "/fi", "imagename eq Lapwing.exe", "/fo", "csv", "/nh"], capture_output=True,
                       text=True, creationflags=_NO_WINDOW)
    return "Lapwing.exe" in r.stdout


def _installed_tray() -> str | None:
    """Lapwing.exe: next to this program when it's the installed lapwing-cli.exe, else the default install."""
    for d in (os.path.dirname(sys.executable), os.path.expandvars(r"%LOCALAPPDATA%\Programs\Lapwing")):
        exe = os.path.join(d, "Lapwing.exe")
        if os.path.exists(exe):
            return exe
    return None


# ---------------- helpers ----------------

_NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: no console flashing up behind the panel


AGENT_PID = "agent.pid"  # Windows: the tray app writes its agent's process id here


def _agent_pids() -> list[int]:
    if platform.system() == "Windows":
        return _windows_agent_pids()
    r = subprocess.run(["pgrep", "-f", "lapwing run|deskpilot_agent run"], capture_output=True, text=True)
    return [int(x) for x in r.stdout.split() if x.isdigit() and int(x) != os.getpid()]


def _windows_agent_pids() -> list[int]:
    """The tray's agent from its pid file (fast), else a process search: `lapwing-cli.exe run` or
    `python -m deskpilot_agent run` started by hand."""
    try:
        pid = int((config.HOME / AGENT_PID).read_text().strip())
    except (OSError, ValueError):
        pid = 0
    if pid:
        r = subprocess.run(["tasklist", "/fi", f"PID eq {pid}", "/fo", "csv", "/nh"], capture_output=True, text=True,
                           creationflags=_NO_WINDOW)
        if "lapwing-cli.exe" in r.stdout.lower() or "python.exe" in r.stdout.lower():
            return [pid]
    # no live tray agent: look for one by command line
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='lapwing-cli.exe' or Name='python.exe'\" | "
          "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=20,
                       creationflags=_NO_WINDOW)
    pids = []
    for line in r.stdout.splitlines():
        found, _, cmd = line.partition("\t")
        if found.strip().isdigit() and _is_agent_command(cmd) and int(found) != os.getpid():
            pids.append(int(found))
    return pids


def _is_agent_command(cmd: str) -> bool:
    import re

    return re.search(r'(lapwing-cli(\.exe)?"?|deskpilot_agent)\s+run(\s|$)', cmd.strip(), re.I) is not None


def _tail(path: os.PathLike, n: int) -> list[str]:
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - n * 400))
        data = f.read().decode(errors="replace")
    lines = data.splitlines()
    return lines[-n:] if size <= n * 400 else lines[1:][-n:]


# ---- invites (see invites.py): links for someone to watch this computer, let in here ----
def invite_create(args: dict) -> dict:
    from . import invites

    minutes = int(args.get("minutes", 60))
    apps = {str(a["key"]): str(a.get("name") or a["key"]) for a in (args.get("apps") or []) if a.get("key")}
    inv, link = invites.make(Settings.load(), minutes, apps)
    return {"id": inv.id, "link": link, "expires": inv.expires}


def invite_list(_: dict) -> dict:
    from . import invites

    return {"invites": [{"id": i.id, "expires": i.expires, "guest": i.guest_name, "apps": list(i.apps.values())}
                        for i in invites.load() if not i.expired]}


def invite_stop(args: dict) -> dict:
    from . import invites

    invites.stop(Settings.load(), str(args.get("id", "")))
    return invite_list({})


COMMANDS: dict[str, Callable[[dict], dict]] = {
    "overview": overview, "models": models, "set_providers": set_providers, "set_key": set_key,
    "test_model": test_model, "phones": phones, "remove_phone": remove_phone, "audit": read_audit,
    "log": read_log, "settings": settings, "set_settings": set_settings, "mcp_list": mcp_list,
    "mcp_save": mcp_save, "mcp_remove": mcp_remove, "mcp_check": mcp_check, "restart_agent": restart_agent,
    "policy_get": policy_get, "policy_set": policy_set, "policy_resume": policy_resume,
    "policy_pause": policy_pause, "policy_app_key": policy_app_key,
    "policy_app_search": policy_app_search,
    "invite_create": invite_create, "invite_list": invite_list, "invite_stop": invite_stop,
}


def run_command(cmd: str, args: dict, emit: Callable[[dict], None] | None = None) -> dict:
    """One command → {"ok": True, "result": …} or {"ok": False, "error": …}."""
    try:
        if cmd == "pair":
            result = pair(args, emit or (lambda ev: None))
        elif cmd in COMMANDS:
            result = COMMANDS[cmd](args)
        else:
            raise ValueError(f"unknown command {cmd!r}")
        return {"ok": True, "result": result}
    except Exception as e:
        return {"ok": False, "error": str(e) or type(e).__name__}


def serve() -> int:
    """Long-running mode for the panel: one request per stdin line ({"id", "cmd", "args"}), one answer per stdout
    line ({"id", "ok", …}). Imports and the keychain are warmed up once, so a page change costs milliseconds
    instead of a new Python process. Requests run on a few threads, so a slow one (testing a model, restarting
    the agent) doesn't hold up the others. Pairing streams events and is cancelled by killing its process, so
    it stays a one-shot command."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Lock

    out = Lock()

    def answer(msg: dict) -> None:
        line = json.dumps(msg, default=str)
        with out:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()

    def handle(req: dict) -> None:
        answer({"id": req.get("id"), **run_command(str(req.get("cmd", "")), req.get("args") or {})})

    with ThreadPoolExecutor(4, thread_name_prefix="panel") as pool:
        for raw in sys.stdin:
            if not raw.strip():
                continue
            try:
                req = json.loads(raw)
            except ValueError:
                continue
            if req.get("cmd") in ("pair", "serve"):
                answer({"id": req.get("id"), "ok": False, "error": "not available in serve mode"})
            else:
                pool.submit(handle, req)
    return 0


def main(argv: list[str] | None = None) -> int:
    import logging

    logging.disable(logging.WARNING)  # stdout is the protocol: keep library chatter out of it
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else ""
    if cmd == "serve":
        return serve()
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        args = json.loads(raw) if raw.strip() else {}
    except ValueError as e:
        args, cmd = {}, f"bad JSON: {e}"
    r = run_command(cmd, args, lambda ev: print(json.dumps(ev), flush=True))
    print(json.dumps(r, default=str), flush=True)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
