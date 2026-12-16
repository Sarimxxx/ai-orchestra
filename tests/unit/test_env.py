from __future__ import annotations

import pytest

from orchestra.core.env import (
    BASE_EXTRAS,
    DEPTH_VAR,
    build_child_env,
    current_depth,
    find_leaks,
    is_denied,
    strip_proxy_credentials,
)

PARENT_SESSION = {
    # what a Claude Code desktop session really exports (names verified 2026-12-13)
    "ANTHROPIC_API_KEY": "sk-ant-should-never-pass",
    "ANTHROPIC_BASE_URL": "http://gateway.local",
    "CLAUDECODE": "1",
    "CLAUDE_CODE_SIMPLE": "1",
    "CLAUDE_CODE_SESSION_ID": "abc",
    "CLAUDE_CODE_OAUTH_TOKEN": "tok",
    "OPENAI_API_KEY": "sk-should-never-pass",
    "CODEX_API_KEY": "x",
    "GEMINI_API_KEY": "x",
    "GOOGLE_API_KEY": "x",
    "GOOGLE_APPLICATION_CREDENTIALS": "C:/creds.json",
    "GH_TOKEN": "ghp_x",
    "AWS_SECRET_ACCESS_KEY": "x",
    "SSH_AUTH_SOCK": "/tmp/agent",
    "MY_SERVICE_PASSWORD": "x",
}

WINDOWS_BASICS = {
    "PATH": r"C:\Windows\system32",
    "SYSTEMROOT": r"C:\Windows",
    "USERPROFILE": r"C:\Users\u",
    "APPDATA": r"C:\Users\u\AppData\Roaming",
    "LOCALAPPDATA": r"C:\Users\u\AppData\Local",
    "TEMP": r"C:\Temp",
}


def test_windows_strips_every_credential_and_session_marker() -> None:
    child = build_child_env({**WINDOWS_BASICS, **PARENT_SESSION}, windows=True)
    for name in PARENT_SESSION:
        assert name not in child, name
    for name, value in WINDOWS_BASICS.items():
        assert child[name] == value


def test_posix_keeps_home_locale_and_xdg() -> None:
    source = {
        "HOME": "/home/u",
        "PATH": "/usr/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "XDG_CONFIG_HOME": "/home/u/.config",
        "RANDOM_VAR": "dropped",
        **PARENT_SESSION,
    }
    child = build_child_env(source, windows=False)
    assert child["HOME"] == "/home/u"
    assert child["LC_ALL"] == "C.UTF-8"
    assert child["XDG_CONFIG_HOME"] == "/home/u/.config"
    assert "RANDOM_VAR" not in child
    assert not find_leaks(child)


def test_proxies_and_ca_bundles_survive_in_any_case() -> None:
    source = {"https_proxy": "http://p:8080", "NODE_EXTRA_CA_CERTS": "/ca.pem"}
    child = build_child_env(source, windows=False)
    assert child["https_proxy"] == "http://p:8080"
    assert child["NODE_EXTRA_CA_CERTS"] == "/ca.pem"


def test_cli_home_dirs_pass_but_are_never_read_by_us() -> None:
    child = build_child_env({"CODEX_HOME": "/c", "CLAUDE_CONFIG_DIR": "/d"}, windows=False)
    assert child["CODEX_HOME"] == "/c"
    assert child["CLAUDE_CONFIG_DIR"] == "/d"


def test_utf8_and_no_color_are_always_set() -> None:
    child = build_child_env({}, windows=True)
    for name, value in BASE_EXTRAS.items():
        assert child[name] == value


def test_extra_variables_are_added() -> None:
    child = build_child_env({}, extra={"AGY_CLI_DISABLE_AUTO_UPDATE": "true"}, windows=True)
    assert child["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true"


def test_injecting_a_credential_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        build_child_env({}, extra={"ANTHROPIC_API_KEY": "x"})


def test_passthrough_cannot_reopen_a_denied_name() -> None:
    child = build_child_env(
        {"ANTHROPIC_API_KEY": "x", "MY_TOOL_DIR": "/t"},
        passthrough=["ANTHROPIC_API_KEY", "MY_TOOL_DIR"],
        windows=False,
    )
    assert child == {**BASE_EXTRAS, DEPTH_VAR: "1", "MY_TOOL_DIR": "/t"}


def test_windows_matching_is_case_insensitive() -> None:
    child = build_child_env({"Path": r"C:\bin", "SystemRoot": r"C:\Windows"}, windows=True)
    assert child["Path"] == r"C:\bin"
    assert child["SystemRoot"] == r"C:\Windows"


@pytest.mark.parametrize(
    ("name", "denied"),
    [
        ("PATH", False),
        ("CLAUDE_CONFIG_DIR", False),
        ("CODEX_HOME", False),
        ("ANTHROPIC_MODEL", True),
        ("claude_code_entrypoint", True),
        ("npm_config_token", True),
        ("SERVICE_SECRET", True),
    ],
)
def test_is_denied(name: str, *, denied: bool) -> None:
    assert is_denied(name) is denied


def test_find_leaks_lists_offenders_sorted() -> None:
    assert find_leaks({"PATH": "x", "OPENAI_API_KEY": "x", "CLAUDECODE": "1"}) == [
        "CLAUDECODE",
        "OPENAI_API_KEY",
    ]


# ------------------------------------------------------------------ nesting depth
def test_children_are_one_level_deeper() -> None:
    assert build_child_env({}, windows=True)[DEPTH_VAR] == "1"
    assert build_child_env({DEPTH_VAR: "1"}, windows=True)[DEPTH_VAR] == "2"


def test_depth_cannot_be_reset_through_extra() -> None:
    child = build_child_env({DEPTH_VAR: "2"}, extra={DEPTH_VAR: "0"}, windows=False)
    assert child[DEPTH_VAR] == "3"


@pytest.mark.parametrize(
    ("raw", "depth"), [(None, 0), ("", 0), (" 0 ", 0), ("3", 3), ("x", 1), ("-4", 1)]
)
def test_current_depth_fails_closed(raw: str | None, depth: int) -> None:
    environ = {} if raw is None else {DEPTH_VAR: raw}
    assert current_depth(environ) == depth


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://user:secret@proxy.corp:8080", "http://proxy.corp:8080"),
        ("http://user:p@ss/w0rd@proxy.corp:8080/", "http://proxy.corp:8080/"),  # raw @ and /
        ("socks5h://token@10.0.0.1:1080", "socks5h://10.0.0.1:1080"),
        ("user:secret@proxy.corp:3128", "proxy.corp:3128"),  # no scheme, as curl accepts
        ("http://proxy.corp:8080", "http://proxy.corp:8080"),
        ("user:pa://ss@proxy.corp:3128", "proxy.corp:3128"),  # "://" inside the password
        ("us er://x@proxy.corp", "proxy.corp"),  # not a valid scheme
        ("http://u:p://w@proxy.corp", "http://proxy.corp"),
        ("", ""),
    ],
)
def test_proxy_logins_are_stripped(value: str, expected: str) -> None:
    assert strip_proxy_credentials({"HTTPS_PROXY": value}) == {"HTTPS_PROXY": expected}


def test_only_proxy_url_variables_change() -> None:
    environ = {
        "http_proxy": "http://u:p@proxy:1",  # lower case is honoured by curl, git, npm
        "ALL_PROXY": "socks5://u:p@proxy:2",
        "NO_PROXY": "a@b.example,localhost",  # a host list, not a URL
        "JAVA_HOME": r"C:\Users\me@corp\jdk",
    }
    assert strip_proxy_credentials(environ) == {
        "http_proxy": "http://proxy:1",
        "ALL_PROXY": "socks5://proxy:2",
        "NO_PROXY": "a@b.example,localhost",
        "JAVA_HOME": r"C:\Users\me@corp\jdk",
    }
