"""Screenshot tool: saves a PNG and, if the active model supports vision,
the agent loop can attach it as an image (phase 4)."""
from __future__ import annotations

import time

import mss
import mss.tools

from ..config import HOME
from .base import Tool, ToolResult


class Screenshot(Tool):
    name = "screenshot"
    description = ("Save a screenshot of the main display to ~/.deskpilot/shots/ (for the user). You can't view "
                   "the image yourself: to read what's on screen, use ui_snapshot (add a query for the text you "
                   "expect, e.g. an error or a result).")
    parameters = {"type": "object", "properties": {}}
    risk = "low"

    async def run(self) -> ToolResult:
        out_dir = HOME / "shots"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"shot-{int(time.time())}.png"
        with mss.mss() as sct:
            img = sct.grab(sct.monitors[1])
            mss.tools.to_png(img.rgb, img.size, output=str(path))
        return ToolResult(True, f"saved screenshot to {path} ({img.size.width}x{img.size.height})", "screenshot")
