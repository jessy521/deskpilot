"""Config lives in ~/.deskpilot/config.yaml; secrets live in the OS keychain."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import keyring
import yaml
from pydantic import BaseModel, Field

HOME = Path.home() / ".deskpilot"
CONFIG_PATH = HOME / "config.yaml"
AUDIT_LOG = HOME / "audit.log"
KEYRING_SERVICE = "deskpilot"


class ProviderConfig(BaseModel):
    """One LiteLLM deployment. `model` uses LiteLLM's provider/model syntax."""

    name: str                      # e.g. "gemini", "groq", "ollama"
    model: str                     # e.g. "gemini/gemini-2.5-flash"
    api_base: str | None = None    # e.g. "http://localhost:11434" for Ollama
    needs_key: bool = True
    supports_vision: bool = False


PUBLIC_SERVER = "https://deskpilot.duckdns.org"


def default_server() -> str:
    """The installed app (a PyInstaller bundle) talks to the public server; a source checkout defaults to a
    backend on this machine for development. A saved server_url always wins."""
    import sys

    return PUBLIC_SERVER if getattr(sys, "frozen", False) else "http://localhost:8080"


class MCPServerConfig(BaseModel):
    """One MCP server, in the same shape as other MCP clients' "mcpServers" entries.

    Local servers: command + args (+ env, cwd). Remote servers: url (+ headers). A value written as
    "keychain:NAME" is read from the OS keychain (store it with `lapwing mcp secret NAME`), so tokens
    don't sit in config.yaml.
    """

    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = None
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True
    # once: one approval per server per task (read-only tools never ask); always: every call asks;
    # never: no approvals (only for servers you fully trust)
    approve: Literal["once", "always", "never"] = "once"


class Settings(BaseModel):
    server_url: str = Field(default_factory=default_server)
    device_id: str | None = None
    providers: list[ProviderConfig] = Field(default_factory=list)
    private_mode: bool = False     # True => only local (Ollama) providers are used
    allowed_roots: list[str] = Field(default_factory=lambda: [str(Path.home())])
    blocked_paths: list[str] = Field(
        default_factory=lambda: [str(Path.home() / p) for p in (".ssh", ".deskpilot", "Library/Keychains")]
    )
    approval_timeout_s: int = 120
    max_agent_steps: int = 60      # tool-calling rounds per task before the agent stops and reports
    context_budget_chars: int = 60_000  # history size that triggers compaction (summarizing older turns)
    stream_fps: int = 15   # while watching; 30 while the phone controls it
    stream_max_width: int = 1920   # full resolution on most laptops; needed for precise taps
    remote_control: bool = True    # allow take-over mode (phone clicks/types on this Mac)
    clipboard_sync: bool = True    # copy text between the phone and this computer's clipboard
    stream_audio: bool = True      # send the computer's sound with the live screen
    mcp_servers: dict[str, MCPServerConfig] = Field(default_factory=dict)  # extra tools; see docs/MCP.md

    # ---- persistence ----
    @classmethod
    def load(cls) -> Settings:
        if CONFIG_PATH.exists():
            return cls.model_validate(yaml.safe_load(CONFIG_PATH.read_text()) or {})
        return cls()

    def save(self) -> None:
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        CONFIG_PATH.write_text(yaml.safe_dump(self.model_dump(), sort_keys=False))
        CONFIG_PATH.chmod(0o600)


# ---- secrets (macOS Keychain / Windows Credential Locker / Secret Service) ----
def set_secret(name: str, value: str) -> None:
    keyring.set_password(KEYRING_SERVICE, name, value)


def get_secret(name: str) -> str | None:
    return keyring.get_password(KEYRING_SERVICE, name)


def device_token() -> str | None:
    return get_secret("device_token")
