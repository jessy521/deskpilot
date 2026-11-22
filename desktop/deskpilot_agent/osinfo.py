"""Which OS the agent runs on, and what to call the computer in messages ("your Mac" / "your PC")."""
from __future__ import annotations

import platform

SYSTEM = platform.system()
IS_MAC = SYSTEM == "Darwin"
IS_WINDOWS = SYSTEM == "Windows"
COMPUTER = "Mac" if IS_MAC else "PC"
