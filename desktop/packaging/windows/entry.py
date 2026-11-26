"""Entry point for the bundled Windows app (see lapwing.spec).

Lapwing.exe (no console window) starts the tray app; lapwing-cli.exe is the normal command line
(`lapwing-cli run`, `pair`, `setup`…). Both are the same program; the file name picks the mode.
`lapwing-cli panel-api <command>` is the desktop panel's JSON bridge (deskpilot_agent/panel_api.py).
"""
import multiprocessing
import sys
from pathlib import Path


def run() -> None:
    multiprocessing.freeze_support()
    if sys.argv[1:2] == ["panel-api"]:
        from deskpilot_agent import panel_api

        sys.exit(panel_api.main(sys.argv[2:]))
    if Path(sys.executable).stem.lower() == "lapwing":  # the windowed tray app has no console to print to
        from deskpilot_agent.config import HOME

        HOME.mkdir(parents=True, exist_ok=True)
        out = open(HOME / "tray.log", "a", encoding="utf-8", buffering=1)  # stays open for the app's life
        sys.stdout = sys.stderr = out
        if len(sys.argv) == 1:
            sys.argv.append("tray")
    from deskpilot_agent.__main__ import main

    main()


run()
