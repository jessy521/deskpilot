"""Tools that talk to the phone UI rather than the computer: reply buttons and hand-over."""
from __future__ import annotations

from typing import ClassVar

from .base import Tool, ToolResult


class SuggestReplies(Tool):
    name = "suggest_replies"
    description = ("Show up to 4 tap-able reply buttons under your next message, e.g. when asking "
                   "'Did you mean A or B?'. Each option is sent back as the user's reply when tapped. "
                   "Call it right before your final message. Options are plain text (no markdown/backticks), "
                   "short and self-explanatory, e.g. 'Claude desktop app', 'Claude Code in Terminal'.")
    parameters = {"type": "object",
                  "properties": {"options": {"type": "array", "items": {"type": "string"}, "maxItems": 4}},
                  "required": ["options"]}
    risk = "low"
    ui_hidden: ClassVar[bool] = True

    async def run(self, options: list[str]) -> ToolResult:
        opts = [str(o).strip()[:60] for o in options if str(o).strip()][:4]
        return ToolResult(True, f"buttons will be shown: {opts}", "", meta={"options": opts})


class HandOver(Tool):
    name = "hand_over"
    description = ("Hand control to the user when you can't do something reliably yourself (inside an app you "
                   "can't script or read, a game, a video player, a login/captcha, a risky final click). "
                   "Shows a 'Take control' button that opens the live screen with touch control. Give a short "
                   "reason and tell the user what to tap next.")
    parameters = {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}
    risk = "low"
    ui_hidden: ClassVar[bool] = True

    async def run(self, reason: str) -> ToolResult:
        return ToolResult(True, "the user will see a Take control button", "", meta={"handover": reason[:200]})
