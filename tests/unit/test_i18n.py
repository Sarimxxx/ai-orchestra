from __future__ import annotations

from pathlib import Path

import pytest

from orchestra import hints, i18n
from orchestra.cli import main
from orchestra.core.errors import (
    ConfigError,
    ExecutableNotFoundError,
    NoAgentError,
    OrchestraError,
)
from orchestra.providers.base import ErrorKind, TaskResult


def failed(kind: ErrorKind | None, provider: str = "claude-code") -> TaskResult:
    return TaskResult(provider=provider, ok=False, text="", model=None, error=kind)


def test_catalog_is_complete() -> None:
    assert i18n.check_catalog() == []


def test_catalog_check_finds_gaps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(i18n.MESSAGES, "x", {"en": "{a}", "ru": "{b}"})
    monkeypatch.setitem(i18n.MESSAGES, "y", {"en": "only"})
    assert i18n.check_catalog() == ["x: fields differ between languages", "y: no ru"]


@pytest.mark.parametrize(
    ("value", "lang"),
    [
        ("ru", "ru"),
        ("ru_RU.UTF-8", "ru"),
        ("Russian_Russia", "ru"),
        ("EN", "en"),
        ("en_US", "en"),
        ("auto", None),
        ("de_DE", None),
        ("", None),
        (None, None),
    ],
)
def test_parse(value: str | None, lang: str | None) -> None:
    assert i18n.parse(value) == lang


def test_detect_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(i18n, "_windows_ui_lang", lambda: "ru")
    assert i18n.detect({"ORCHESTRA_LANG": "en", "LANG": "ru_RU"}) == "en"
    assert i18n.detect({"ORCHESTRA_LANG": "auto", "LC_ALL": "ru_RU.UTF-8"}) == "ru"
    assert i18n.detect({"LANG": "C.UTF-8"}) == "ru"  # falls through to the system
    monkeypatch.setattr(i18n, "_windows_ui_lang", lambda: None)
    monkeypatch.setattr(i18n.locale, "getlocale", lambda: (None, None))
    assert i18n.detect({}) == "en"
    monkeypatch.setattr(i18n.locale, "getlocale", lambda: ("Russian_Russia", "1251"))
    assert i18n.detect({}) == "ru"


def test_resolve_explicit_wins() -> None:
    assert i18n.resolve("ru", {"ORCHESTRA_LANG": "en"}) == "ru"
    assert i18n.resolve("auto", {"ORCHESTRA_LANG": "ru"}) == "ru"
    assert i18n.resolve(None, {"ORCHESTRA_LANG": "en"}) == "en"


def test_windows_ui_lang_is_a_known_language_or_none() -> None:
    assert i18n._windows_ui_lang() in (None, *i18n.LANGS)


def test_translate_and_default_english() -> None:
    assert i18n.current() == "en"
    assert i18n.t("error", message="x") == "orchestra: error: x"
    with i18n.using("ru"):
        assert i18n.t("error", message="x") == "orchestra: ошибка: x"
        assert i18n.t("routing").startswith("проверяю")
    assert i18n.current() == "en"


def test_missing_translation_falls_back_to_english(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(i18n.MESSAGES, "only_en", {"en": "hello"})
    with i18n.using("ru"):
        assert i18n.t("only_en") == "hello"


def test_result_hints() -> None:
    auth = hints.for_result(failed("auth"))
    assert auth is not None
    assert "claude auth login" in auth
    assert "Claude Code" in (hints.for_result(failed("quota")) or "")
    assert "orchestra status" in (hints.for_result(failed("quota")) or "")
    assert "[providers.claude_code]" in (hints.for_result(failed("timeout")) or "")
    assert hints.for_result(failed("policy"))
    assert hints.for_result(failed("invalid-output"))
    assert hints.for_result(failed("failed")) is None
    assert hints.for_result(failed(None)) is None
    ok = TaskResult(provider="codex", ok=True, text="hi", model=None)
    assert hints.for_result(ok) is None


def test_result_hint_without_login_hint() -> None:
    text = hints.for_result(failed("auth", provider="no-such-agent"))
    assert text is not None
    assert "no-such-agent" in text
    assert "orchestra doctor" in text


def test_error_hints() -> None:
    codex = hints.for_error(ExecutableNotFoundError("codex"))
    assert codex is not None
    assert "npm install -g @openai/codex" in codex
    assert "'odd-tool'" in (hints.for_error(ExecutableNotFoundError("odd-tool")) or "")
    assert "orchestra paths" in (hints.for_error(ConfigError("bad")) or "")
    assert "orchestra status" in (hints.for_error(NoAgentError("none", parked=True)) or "")
    assert "orchestra doctor" in (hints.for_error(NoAgentError("none")) or "")
    assert hints.for_error(OrchestraError("plain")) is None


def test_cli_error_in_russian_with_hint(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".orchestra.toml").write_text("bogus = 1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["--lang", "ru", "paths"]) == 2
    err = capsys.readouterr().err
    assert "orchestra: ошибка: invalid configuration" in err
    assert "что сделать:" in err
    assert i18n.current() == "en"  # the CLI does not leak its language


def test_cli_language_from_environment(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".orchestra.toml").write_text("bogus = 1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORCHESTRA_LANG", "ru")
    assert main(["paths"]) == 2
    assert "ошибка" in capsys.readouterr().err
    assert main(["--lang", "en", "paths"]) == 2
    err = capsys.readouterr().err
    assert "orchestra: error:" in err
    assert "what to do:" in err
