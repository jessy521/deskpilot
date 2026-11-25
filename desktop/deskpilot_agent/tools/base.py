"""Tool base class + registry. Each tool declares a JSON schema and a risk level."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from ..config import Settings

Risk = Literal["low", "medium", "high"]


@dataclass
class ToolResult:
    ok: bool
    output: str          # full output fed back to the LLM (truncated)
    summary: str = ""    # short line shown on the phone
    meta: dict[str, Any] = field(default_factory=dict)  # extras for the phone UI (reply buttons, hand-over)

    def for_llm(self, limit: int = 8000) -> str:
        out = self.output if len(self.output) <= limit else self.output[:limit] + "\n…[truncated]"
        # Mark tool output as untrusted data (prompt-injection hygiene)
        return f"<tool_output ok={self.ok}>\n{out}\n</tool_output>"


class Tool(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    parameters: ClassVar[dict[str, Any]]
    risk: ClassVar[Risk] = "low"
    ui_hidden: ClassVar[bool] = False  # don't show this call as a tool chip on the phone

    def __init__(self, settings: Settings):
        self.settings = settings

    def risk_for(self, args: dict[str, Any]) -> Risk:
        """Override to escalate risk based on arguments."""
        return self.risk

    def approval_scope(self, args: dict[str, Any]) -> str | None:
        """If set, one approval covers every call with the same scope for the rest of the task
        (e.g. "ui:Spotify"). High-risk calls always ask regardless."""
        return None

    def approval_reason(self, args: dict[str, Any]) -> str | None:
        """Plain-language line shown on the phone's approval card."""
        return None

    @abstractmethod
    async def run(self, **kwargs: Any) -> ToolResult: ...

    def schema(self) -> dict[str, Any]:
        return {"type": "function",
                "function": {"name": self.name, "description": self.description, "parameters": self.parameters}}


class Registry:
    def __init__(self, tools: list[Tool]):
        self._tools = {t.name: t for t in tools}

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def schemas(self) -> list[dict[str, Any]]:
        return [t.schema() for t in self._tools.values()]


def default_registry(settings: Settings) -> Registry:
    from ..osinfo import IS_MAC
    from .apps import AppControl, FindApp, Media, OpenApp, OpenInTerminal, OpenURL, RunAppleScript
    from .files import ListDir, ReadFile, WriteFile
    from .meta import HandOver, SuggestReplies
    from .screenshot import Screenshot
    from .shell import RunShell
    from .system import DisplayBrightness, ScreenLock
    from .ui import UIKey, UIPress, UISnapshot, UIType

    # work on macOS and Windows
    tools: tuple[type[Tool], ...] = (RunShell, ListDir, ReadFile, WriteFile, FindApp, OpenApp, OpenURL, ScreenLock,
                                     DisplayBrightness, Media, Screenshot, SuggestReplies, HandOver,
                                     UISnapshot, UIPress, UIType, UIKey)  # Accessibility / UI Automation
    if IS_MAC:  # AppleScript and Terminal
        tools += (AppControl, RunAppleScript, OpenInTerminal)
    return Registry([cls(settings) for cls in tools])
