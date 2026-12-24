"""Opening the window, with a fake pywebview in place of the real one (phase E)."""

from __future__ import annotations

import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from orchestra import cli, service
from orchestra.core import owner
from orchestra.core.config import Settings
from orchestra.core.errors import OrchestraError
from orchestra.gui import window as window_module


class FakeWindow:
    def __init__(self, picked: list[str] | None) -> None:
        self.picked = picked
        self.destroyed = False

    def create_file_dialog(self, kind: str) -> list[str] | None:
        assert kind == "folder"
        return self.picked

    def destroy(self) -> None:
        self.destroyed = True


def fake_webview(*, page_calls: bool, picked: list[str] | None = None) -> Any:
    module = types.SimpleNamespace(FileDialog=types.SimpleNamespace(FOLDER="folder"))
    seen: dict[str, Any] = {}

    def create_window(title: str, **kwargs: Any) -> FakeWindow:
        seen.update(kwargs, title=title)
        seen["window"] = FakeWindow(picked)
        return seen["window"]

    def start(func: Callable[[], None], **kwargs: Any) -> None:
        seen["start"] = kwargs
        api = seen["js_api"]
        if page_calls:  # what the page does once loaded
            api.init()
            api.poll(0)
            seen["chosen"] = api.choose_folder()
        func()

    module.create_window = create_window
    module.start = start
    module.seen = seen
    return module


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(owner, "_host", False)  # the window makes the process a host
    monkeypatch.setattr(window_module, "SELF_CHECK_S", 0.05)
    monkeypatch.setattr(window_module.time, "sleep", lambda _s: None)


def test_self_check_passes_when_the_page_reaches_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quick: None
) -> None:
    fake = fake_webview(page_calls=True, picked=[str(tmp_path)])
    monkeypatch.setattr(window_module, "_webview", lambda: fake)
    assert window_module.open_window(project=None, lang="ru", self_check=True)
    seen = fake.seen
    assert seen["hidden"] is True
    icon = Path(seen["start"].pop("icon"))
    assert icon.read_bytes().startswith(b"\x00\x00\x01\x00")  # an .ico, shipped with the page
    assert seen["start"] == {"private_mode": True, "debug": False}
    assert '<html lang="ru">' in seen["html"]
    assert seen["window"].destroyed
    assert seen["chosen"]["project"]["path"] == str(tmp_path.resolve())
    assert owner.is_host()
    assert (Settings().resolved_state_dir() / "app.log").exists()


def test_self_check_fails_when_the_page_never_calls(
    monkeypatch: pytest.MonkeyPatch, quick: None
) -> None:
    fake = fake_webview(page_calls=False)
    monkeypatch.setattr(window_module, "_webview", lambda: fake)
    assert not window_module.open_window(project=None, self_check=True)


def test_closing_the_window_cancels_runs_left_open(
    monkeypatch: pytest.MonkeyPatch, quick: None
) -> None:
    fake = fake_webview(page_calls=False)
    monkeypatch.setattr(window_module, "_webview", lambda: fake)
    with service.open_store(Settings()) as store:
        run_id = store.start_run("run:fix")  # this process's run, still open
    window_module.open_window(project=None)
    with service.open_store(Settings()) as store:
        assert store.run_status(run_id) == "cancelled"


def test_missing_pywebview_says_how_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(window_module, "importlib", types.SimpleNamespace(import_module=missing))
    with pytest.raises(OrchestraError, match=r"ai-orchestra\[app\]"):
        window_module.open_window(project=None)


@pytest.mark.parametrize(
    ("reached", "code", "text"), [(True, 0, "ok"), (False, 1, "did not reach")]
)
def test_cli_self_check(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    *,
    reached: bool,
    code: int,
    text: str,
) -> None:
    seen: dict[str, Any] = {}

    def open_window(**kwargs: Any) -> bool:
        seen.update(kwargs)
        return reached

    monkeypatch.setattr(window_module, "open_window", open_window)
    assert cli.main(["app", "--self-check", "--cwd", str(tmp_path)]) == code
    assert text in capsys.readouterr().out
    assert seen["project"] == tmp_path.resolve()
    assert seen["self_check"]
    assert cli.main(["app"]) == 0
    assert seen["project"] is None


def test_the_launcher_shows_errors_in_a_box(monkeypatch: pytest.MonkeyPatch) -> None:
    shown: list[str] = []

    def fail(**_kwargs: Any) -> bool:
        raise OrchestraError("needs pywebview")

    monkeypatch.setattr(window_module, "open_window", fail)
    monkeypatch.setattr(window_module, "_show_error", shown.append)
    assert window_module.main() == 2
    assert shown == ["needs pywebview"]
    monkeypatch.setattr(window_module, "open_window", lambda **_kwargs: True)
    assert window_module.main() == 0


def test_show_error_off_windows(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(window_module.sys, "platform", "linux")
    window_module._show_error("boom")
    assert "boom" in capsys.readouterr().err
