"""Opening the window with pywebview: the only module that imports it.

``pip install "ai-orchestra[app]"`` brings pywebview; on Windows it draws with the
WebView2 runtime that ships with Windows 11 (and Edge). The window lives as long as
the person keeps it open: closing it stops its runs (their agents are stopped and the
runs marked ``cancelled``) and ends the process. It is not a daemon (invariant 7).
"""

from __future__ import annotations

import contextlib
import importlib
import logging
import sys
import threading
import time
from collections.abc import Iterable
from importlib import resources
from pathlib import Path
from typing import Any

from orchestra import i18n, service
from orchestra.application import host as app_host
from orchestra.application import monitoring
from orchestra.application.projects import Project
from orchestra.core.errors import OrchestraError
from orchestra.gui import page
from orchestra.gui.bridge import Bridge
from orchestra.gui.host import Host

log = logging.getLogger(__name__)

#: How long ``--self-check`` waits for the page to call the bridge.
SELF_CHECK_S = 30.0


def _webview() -> Any:
    try:
        return importlib.import_module("webview")
    except ImportError as exc:
        raise OrchestraError('the window needs pywebview: pip install "ai-orchestra[app]"') from exc


def _log_to_file(profile: str | None) -> logging.Handler:
    folder = Project.at(None, profile=profile).settings().resolved_state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(folder / "app.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger("orchestra")
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    return handler


def open_window(
    *,
    project: Path | None,
    profile: str | None = None,
    lang: str = "en",
    self_check: bool = False,
    debug: bool = False,
) -> bool:
    """Show the window until the person closes it. With ``self_check`` the window
    stays hidden, closes as soon as its page has reached the bridge, and the result
    says whether it did (``orchestra app --self-check``, used by tests and doctor)."""
    webview = _webview()
    handler = _log_to_file(profile)
    app_host.become_host()
    bridge: Bridge | None = None

    def cancel_runs(run_ids: Iterable[int]) -> None:
        settings = bridge._settings() if bridge else Project.at(None).settings()
        with service.open_store(settings) as store:
            for run_id in run_ids:
                monitoring.request_cancel(store, run_id)

    host = Host(cancel_runs)
    host.start()
    ready = threading.Event()
    bridge = Bridge(host, project=project, profile=profile, lang=lang, on_ready=ready.set)
    window = webview.create_window(
        "ai-orchestra",
        html=page.build(lang),
        js_api=bridge,
        width=1240,
        height=840,
        min_size=(900, 600),
        hidden=self_check,
    )

    def pick_folder() -> str | None:
        chosen = window.create_file_dialog(webview.FileDialog.FOLDER)
        return str(chosen[0]) if chosen else None

    bridge._set_folder_picker(pick_folder)

    def watch() -> None:
        if self_check:
            ready.wait(SELF_CHECK_S)
            time.sleep(0.5)  # let the last answer reach the page before it goes
            window.destroy()

    icon = resources.files("orchestra.gui") / "assets" / "app.ico"
    try:
        webview.start(watch, private_mode=True, debug=debug, icon=str(icon))
    finally:
        host.shutdown()
        _close_leftovers(bridge)
        logging.getLogger("orchestra").removeHandler(handler)
        handler.close()
    return ready.is_set()


def _close_leftovers(bridge: Bridge) -> None:
    """Runs this process still has open after the shutdown become ``cancelled``."""
    with contextlib.suppress(Exception), service.open_store(bridge._settings()) as store:
        for run_id in store.running_here():
            store.mark_cancelled(run_id)
            log.info("run %s was still open when the window closed: cancelled", run_id)


def _show_error(text: str) -> None:
    """A message box: the ``orchestra-app`` launcher has no console to print to."""
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415 - Windows only

        ctypes.windll.user32.MessageBoxW(None, text, "ai-orchestra", 0x10)
    elif sys.stderr is not None:
        print(text, file=sys.stderr)


def main() -> int:
    """``orchestra-app``: the shortcut's target, a launcher without a console window."""
    lang = i18n.resolve(None)
    try:
        with i18n.using(lang):
            open_window(project=None, lang=lang)
    except OrchestraError as exc:
        _show_error(str(exc))
        return 2
    return 0
