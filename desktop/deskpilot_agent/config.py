"""Config lives in ~/.deskpilot/config.yaml; secrets live in the OS keychain."""
from __future__ import annotations

from pathlib import Path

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


class Settings(BaseModel):
    server_url: str = "http://localhost:8080"
    device_id: str | None = None
    providers: list[ProviderConfig] = Field(default_factory=list)
    private_mode: bool = False     # True => only local (Ollama) providers are used
    allowed_roots: list[str] = Field(default_factory=lambda: [str(Path.home())])
    blocked_paths: list[str] = Field(
        default_factory=lambda: [str(Path.home() / p) for p in (".ssh", ".deskpilot", "Library/Keychains")]
    )
    approval_timeout_s: int = 120
    max_agent_steps: int = 15
    stream_fps: int = 10
    stream_max_width: int = 1920   # full resolution on most laptops; needed for precise taps
    remote_control: bool = True    # allow take-over mode (phone clicks/types on this Mac)
    e2ee_enabled: bool = False     # set once a phone was approved; then only encrypted commands are accepted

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
