"""Doctor's window check: pywebview and the WebView2 runtime (phase E)."""

from __future__ import annotations

import sys

import pytest

from orchestra.gui import runtime


def test_no_check_without_the_window_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime, "pywebview_version", lambda: None)
    assert runtime.check() is None


def test_missing_webview2_fails_with_a_link(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime, "pywebview_version", lambda: "6.2.1")
    monkeypatch.setattr(runtime.sys, "platform", "win32")
    monkeypatch.setattr(runtime, "webview2_version", lambda: None)
    status, detail = runtime.check() or ("", "")
    assert status == "fail"
    assert "webview2" in detail.lower()
    monkeypatch.setattr(runtime, "webview2_version", lambda: "159.0")
    assert runtime.check() == (
        "ok",
        "pywebview 6.2.1, WebView2 159.0; try: orchestra app --self-check",
    )


def test_other_systems_get_a_note(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime, "pywebview_version", lambda: "6.2.1")
    monkeypatch.setattr(runtime.sys, "platform", "linux")
    assert runtime.webview2_version() is None
    status, _ = runtime.check() or ("", "")
    assert status == "info"


@pytest.mark.skipif(sys.platform != "win32", reason="reads the Windows registry")
def test_reads_the_registry_without_failing() -> None:
    found = runtime.webview2_version()
    assert found is None or found[0].isdigit()


def test_library_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime.importlib.util, "find_spec", lambda _name: None)
    assert runtime.pywebview_version() is None
