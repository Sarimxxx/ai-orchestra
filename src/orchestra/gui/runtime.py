"""Is the window able to open here? (``orchestra doctor``; imports no pywebview)."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import sys
from typing import Literal

#: The Evergreen WebView2 runtime's id in Edge Update's registry keys.
_WEBVIEW2 = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_KEYS = (
    ("HKLM", rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2}"),
    ("HKLM", rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2}"),
    ("HKCU", rf"Software\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2}"),
)


def pywebview_version() -> str | None:
    if importlib.util.find_spec("webview") is None:
        return None
    try:
        return importlib.metadata.version("pywebview")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def webview2_version() -> str | None:
    """The installed WebView2 runtime (Windows only), read from its public registry
    value ``pv``; ``None`` when it is missing or this is not Windows."""
    if sys.platform == "win32":
        import winreg  # noqa: PLC0415 - Windows only

        hives = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}
        for hive, path in _KEYS:
            try:
                with winreg.OpenKey(hives[hive], path) as key:
                    value, _ = winreg.QueryValueEx(key, "pv")
            except OSError:
                continue
            if isinstance(value, str) and value.strip("0."):  # "0.0.0.0": uninstalled
                return value
    return None


def check() -> tuple[Literal["ok", "fail", "info"], str] | None:
    """``(status, detail)`` for doctor, or ``None`` when the window is not installed."""
    library = pywebview_version()
    if library is None:
        return None
    if sys.platform != "win32":
        return "info", f"pywebview {library}; on this system it needs GTK or Qt to draw"
    else:
        runtime = webview2_version()
        if runtime is None:
            return (
                "fail",
                f"pywebview {library}, but no WebView2 runtime: install it from "
                "https://developer.microsoft.com/microsoft-edge/webview2/",
            )
        return "ok", f"pywebview {library}, WebView2 {runtime}; try: orchestra app --self-check"
