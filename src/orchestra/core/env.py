"""Child-process environment (ADR 0001).

Children get an environment built from an explicit allowlist. A second, deny-pattern pass
drops anything that looks like a credential or a parent-session marker even if it were
allowlisted, so a subscription CLI can never be silently switched to API billing.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterable, Mapping

_WINDOWS_ALLOW = frozenset(
    {
        "ALLUSERSPROFILE",
        "APPDATA",
        "COMMONPROGRAMFILES",
        "COMMONPROGRAMFILES(X86)",
        "COMMONPROGRAMW6432",
        "COMPUTERNAME",
        "COMSPEC",
        "HOMEDRIVE",
        "HOMEPATH",
        "LOCALAPPDATA",
        "NUMBER_OF_PROCESSORS",
        "OS",
        "PATH",
        "PATHEXT",
        "PROCESSOR_ARCHITECTURE",
        "PROCESSOR_IDENTIFIER",
        "PROCESSOR_LEVEL",
        "PROCESSOR_REVISION",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "PUBLIC",
        "SYSTEMDRIVE",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "USERDOMAIN",
        "USERNAME",
        "USERPROFILE",
        "WINDIR",
    }
)
_POSIX_ALLOW = frozenset(
    {"HOME", "USER", "LOGNAME", "SHELL", "PATH", "TMPDIR", "LANGUAGE"},
)
_COMMON_ALLOW = frozenset(
    {
        "HOME",
        "LANG",
        "TZ",
        # corporate networks: proxies and CA bundles
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "ALL_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "NODE_EXTRA_CA_CERTS",
        "REQUESTS_CA_BUNDLE",
        # where the official CLIs keep their own state (never read by us)
        "CODEX_HOME",
        "COPILOT_HOME",
        "CLAUDE_CONFIG_DIR",
    }
)
_ALLOW_PREFIXES = ("LC_", "XDG_")

_DENY = re.compile(
    r"""
    ^ANTHROPIC_ | ^CLAUDE_CODE_ | ^CLAUDECODE$ |
    ^OPENAI_ | ^CODEX_API_KEY$ | ^AZURE_ | ^AWS_ |
    ^GEMINI_ | ^GOOGLE_API_KEY$ | ^GOOGLE_GENAI_ | ^GOOGLE_APPLICATION_CREDENTIALS$ |
    ^SSH_ |
    API_?KEY | TOKEN | SECRET | PASSWORD | PASSWD | CREDENTIAL
    """,
    re.IGNORECASE | re.VERBOSE,
)

#: Always set for children: UTF-8 everywhere and no ANSI colours in machine output.
BASE_EXTRAS: Mapping[str, str] = {
    "PYTHONUTF8": "1",
    "PYTHONIOENCODING": "utf-8",
    "NO_COLOR": "1",
}


#: How many ai-orchestra runs are above this process. Every child gets ours + 1, so an
#: agent we launched that calls ``orchestra`` again (through an installed plugin) is
#: recognised and refused instead of recursing and spending quota twice.
DEPTH_VAR = "ORCHESTRA_DEPTH"


def current_depth(environ: Mapping[str, str] | None = None) -> int:
    """Nesting depth of this process; a malformed value counts as nested (fail closed)."""
    raw = (os.environ if environ is None else environ).get(DEPTH_VAR)
    if raw is None or not raw.strip():
        return 0
    try:
        depth = int(raw.strip())
    except ValueError:
        return 1
    return depth if depth >= 0 else 1


def is_denied(name: str) -> bool:
    """Whether a variable name looks like a credential or a parent-session marker."""
    return _DENY.search(name) is not None


def _is_allowed(name: str, *, windows: bool, passthrough: frozenset[str]) -> bool:
    key = name.upper() if windows else name
    allow = _WINDOWS_ALLOW if windows else _POSIX_ALLOW
    if key in allow or key in passthrough:
        return True
    upper = name.upper()
    if upper in _COMMON_ALLOW:
        return True
    return upper.startswith(_ALLOW_PREFIXES)


def build_child_env(
    source: Mapping[str, str] | None = None,
    *,
    extra: Mapping[str, str] | None = None,
    passthrough: Iterable[str] = (),
    windows: bool = sys.platform == "win32",
) -> dict[str, str]:
    """Return the environment for a provider CLI.

    ``source`` defaults to ``os.environ``. ``passthrough`` names extra variables to keep
    (still subject to the deny pass). ``extra`` adds variables; adding a denied name is a
    programming error and raises ``ValueError``.
    """
    environ = os.environ if source is None else source
    keep = frozenset(name.upper() if windows else name for name in passthrough)
    child = {
        name: value
        for name, value in environ.items()
        if _is_allowed(name, windows=windows, passthrough=keep) and not is_denied(name)
    }
    # The depth marker is computed, never taken from ``extra``, so it cannot be reset.
    additions = {**BASE_EXTRAS, **(extra or {}), DEPTH_VAR: str(current_depth(environ) + 1)}
    leaked = sorted(name for name in additions if is_denied(name))
    if leaked:
        raise ValueError(f"refusing to inject credential-like variables: {', '.join(leaked)}")
    child.update(additions)
    return child


def find_leaks(environ: Mapping[str, str]) -> list[str]:
    """Names in ``environ`` that would be dangerous to hand to a provider CLI."""
    return sorted(name for name in environ if is_denied(name))


#: Proxy variables whose value is a URL that may embed ``user:password@``.
PROXY_URL_VARS = frozenset({"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"})


def strip_proxy_credentials(environ: Mapping[str, str]) -> dict[str, str]:
    """A copy of ``environ`` with any ``userinfo@`` removed from proxy URLs.

    For children that run untrusted code (verification commands run agent-written
    tests): they keep the proxy host but never see its login. The official CLIs keep
    the full value, since an authenticated corporate proxy may be their only way out.
    Everything up to the last ``@`` goes, so a password with ``/`` or ``@`` cannot
    survive.
    """
    return {
        name: _without_userinfo(value) if name.upper() in PROXY_URL_VARS else value
        for name, value in environ.items()
    }


#: RFC 3986 scheme: anything else before "://" is part of the userinfo, not a scheme.
_URL_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*")


def _without_userinfo(value: str) -> str:
    scheme, separator, rest = value.partition("://")
    if not separator or not _URL_SCHEME.fullmatch(scheme):
        # "user:pa://ss@host" has no scheme: "user:pa" is the start of the login.
        scheme, separator, rest = "", "", value
    if "@" not in rest:
        return value
    return f"{scheme}{separator}{rest.rpartition('@')[2]}"
