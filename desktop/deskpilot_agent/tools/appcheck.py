"""App permission checks for the agent's tools (see policy.py). Each raises PermissionError with a message
for the model when the current task's phone may not do that with that app; all are free with full access."""
from __future__ import annotations

from typing import Any

from .. import appwin, policy


def _restricted() -> bool:
    return not policy.current().full_access


def app_named(name: str, need: policy.Level) -> None:
    if _restricted():
        policy.require_app(appwin.ids_for_name(name), need, name)


def app_pid(pid: int, name: str, need: policy.Level) -> None:
    if _restricted():
        policy.require_app((*appwin.ids_for_pid(pid), name.casefold()), need, name or "that app")


def front(need: policy.Level) -> None:
    """The frontmost app, which gets typing and keys."""
    if not _restricted():
        return
    w = appwin.front()
    if w is not None:
        policy.require_app(w.ids, need, w.name or "the front app")


def at(x: float, y: float, need: policy.Level) -> None:
    """The app whose window is at (x, y) in global coordinates."""
    if not _restricted():
        return
    w = appwin.at(x, y)
    if w is not None:
        policy.require_app(w.ids, need, w.name or "that window")


def browser(name: str | None, need: policy.Level) -> None:
    if not _restricted():
        return
    if name:
        app_named(name, need)
        return
    ids = appwin.default_browser_ids() or ("\0unknown browser",)
    policy.require_app(ids, need, ids[-1].title() if ids[0] != "\0unknown browser" else "the web browser")


def hide(img: Any, display: tuple[float, float, float, float]) -> Any:
    """Black out the windows of apps hidden from this phone in a screenshot (an HxWxC array of `display`)."""
    if not _restricted():
        return img
    rules = policy.current()
    layers = appwin.hidden_layers(rules.app_level)
    if layers:
        img = img.copy()
        appwin.black_out(img, layers, display)
    return img
