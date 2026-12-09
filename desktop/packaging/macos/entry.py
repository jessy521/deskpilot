"""Entry point for the bundled Mac agent (see lapwing.spec), run by Lapwing.app's menu bar app.

Lapwing.app/Contents/Resources/agent/lapwing is the normal command line (`lapwing run`, `pair`…);
the menu bar app starts `lapwing run` and reads its output. `lapwing panel-api <command>` is the
desktop panel's JSON bridge (deskpilot_agent/panel_api.py), and `lapwing screen-worker` the live
screen's own process.
"""
import multiprocessing
import os
import sys


def run() -> None:
    multiprocessing.freeze_support()
    # The bundled Python's OpenSSL doesn't know where macOS keeps its root certificates: use certifi's.
    # A value the user has set is left alone.
    if not os.environ.get("SSL_CERT_FILE"):
        try:
            import certifi

            os.environ["SSL_CERT_FILE"] = certifi.where()
        except ImportError:
            pass
    if sys.argv[1:2] == ["panel-api"]:
        from deskpilot_agent import panel_api

        sys.exit(panel_api.main(sys.argv[2:]))
    from deskpilot_agent.__main__ import main

    main()


run()
