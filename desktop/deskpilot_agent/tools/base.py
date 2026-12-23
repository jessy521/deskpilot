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
    image: bytes | None = None  # PNG shown to the model (vision providers only), e.g. from screen_look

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
    # Can reach any file or app (a shell, AppleScript, MCP servers): folder rules can't be checked inside it,
    # so it's off for a phone whose permission rules restrict anything (see policy.py).
    bypasses_rules: ClassVar[bool] = False

    def __init__(self, settings: Settings):
        self.settings = settings

    def risk_for(self, args: dict[str, Any]) -> Risk:
        """Override to escalate risk based on arguments."""
        return self.risk

    def approval_scope(self, args: dict[str, Any]) -> str | None:
        """If set, one approval covers every call with the same scope for the rest of the chat
        (e.g. "ui:Spotify"). High-risk calls always ask regardless."""
        return None

    def approval_reason(self, args: dict[str, Any]) -> str | None:
        """Plain-language line shown on the phone's approval card."""
        return None

    # Stop loops: at most `repeat_limit` calls with the same repeat_key per task (None = no limit).
    repeat_limit: ClassVar[int | None] = None

    def repeat_key(self, args: dict[str, Any]) -> str:
        import json

        return json.dumps(args, sort_keys=True)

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

    def add(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def remove(self, name: str) -> None:
        self._tools.pop(name, None)

    def names(self) -> list[str]:
        return list(self._tools)


def default_registry(settings: Settings) -> Registry:
    from ..osinfo import IS_MAC
    from .apps import AppControl, FindApp, Media, OpenApp, OpenInTerminal, OpenURL, RunAppleScript
    from .files import EditFile, ListDir, ReadFile, WriteFile
    from .meta import HandOver, Memory, RulesRefusal, SuggestReplies, UpdatePlan, Wait
    from .screenshot import Screenshot
    from .search import FindFiles, SearchFiles
    from .shell import RunShell
    from .system import DisplayBrightness, ScreenLock
    from .ui import UIKey, UIPress, UISnapshot, UIType
    from .vision import ScreenClick, ScreenLook, ScreenScroll
    from .web import WebFetch, WebSearch

    # work on macOS and Windows
    tools: tuple[type[Tool], ...] = (RunShell, ListDir, ReadFile, WriteFile, EditFile, FindFiles, SearchFiles,
                                     WebSearch, WebFetch, UpdatePlan, Wait, Memory, RulesRefusal,
                                     FindApp, OpenApp, OpenURL, ScreenLock,
                                     DisplayBrightness, Media, Screenshot, SuggestReplies, HandOver,
                                     UISnapshot, UIPress, UIType, UIKey,  # Accessibility / UI Automation
                                     ScreenLook, ScreenClick, ScreenScroll)  # vision: see and click by position
    if IS_MAC:  # AppleScript and Terminal
        tools += (AppControl, RunAppleScript, OpenInTerminal)
    return Registry([cls(settings) for cls in tools])
