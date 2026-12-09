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
    description = ("Save a screenshot of the main display as a file in ~/.deskpilot/shots/ (for the user). To see "
                   "the screen yourself use screen_look; to read an app's controls and text use ui_snapshot.")
    parameters = {"type": "object", "properties": {}}
    risk = "low"

    async def run(self) -> ToolResult:
        out_dir = HOME / "shots"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"shot-{int(time.time())}.png"
        import numpy as np

        from .appcheck import hide

        with mss.mss() as sct:
            mon = sct.monitors[1]
            img = sct.grab(mon)
        rgb = np.frombuffer(img.rgb, np.uint8).reshape(img.height, img.width, 3)
        rgb = hide(rgb, (mon["left"], mon["top"], mon["width"], mon["height"]))  # apps hidden from this phone
        mss.tools.to_png(np.ascontiguousarray(rgb).tobytes(), img.size, output=str(path))
        return ToolResult(True, f"saved screenshot to {path} ({img.size.width}x{img.size.height})", "screenshot")
