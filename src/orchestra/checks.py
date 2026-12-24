"""A verification command and what it found out."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

#: Characters of one failure that a worker gets to see: the test at the start, the error at
#: the end.
_TRACE_HEAD, _TRACE_TAIL = 700, 1800
_MAX_TRACES = 10
#: What is kept of a trace at all.
_KEPT_HEAD, _KEPT_TAIL = 2000, 6000
#: What differs between two runs of the same failure: addresses, durations, pytest's folders.
_NOISE = re.compile(r"\b0x[0-9a-fA-F]+\b|\b\d+(\.\d+)? ?m?s\b|\bpytest-\d+\b|\bpopen-gw\d+\b")


#: What the name of an option or a variable has in it if its value is a secret.
_WORD = r"(?:passw|passphrase|pwd|token|secret|credential|(?:api|access|private)[-_.]?key)"
#: Such a name as a whole: also ``sonar.token``, ``p:Password``, ``//host/:_authToken``.
_NAME = rf"[^\s=;,&?\"']*?{_WORD}[^\s=:\"']*"
#: The name with what stands before the value. A colon only after an option: the path of a
#: test (``test_token.py::test_x``) has them too.
_BEFORE = rf"(?i)((?<![^\s\"'=;,&?])(?:--?{_NAME}[ =:]|/[\w.-]*{_WORD}[\w.-]*:|{_NAME}=))"
_IN_TEXT = re.compile(_BEFORE + r"(?:\[[a-z ]+ removed\]\S*|\"[^\"]*\"|'[^']*'|\S+)")
_IN_ARGUMENT = re.compile(_BEFORE + r".+", re.DOTALL)
#: ``https://user:password@host``
_IN_URL = re.compile(r"(://[^\s/:@]*:)[^\s/]+(?=@)")
_OPTION = re.compile(rf"(?i)--?{_NAME}")


def hide_secrets(line: str) -> str:
    """A command line as text: no values of options that are named like a secret."""
    return _IN_TEXT.sub(r"\1[removed]", _IN_URL.sub(r"\1[removed]", line))


def without_secrets(argv: Sequence[str]) -> str:
    """The same for arguments that are still apart: a value may have spaces in it."""
    shown: list[str] = []
    hide = False
    for arg in argv:
        safe = _IN_ARGUMENT.sub(r"\1[removed]", _IN_URL.sub(r"\1[removed]", arg))
        shown.append("[removed]" if hide else safe)
        hide = not hide and _OPTION.fullmatch(arg) is not None
    return " ".join(shown)


@dataclass(frozen=True, slots=True)
class Check:
    """One command and the folder of the project where it runs (``""``: the root)."""

    argv: tuple[str, ...]
    cwd: str = ""

    @classmethod
    def of(cls, command: Check | Sequence[str]) -> Check:
        return command if isinstance(command, Check) else cls(tuple(command))

    @property
    def name(self) -> str:
        return " ".join(self.argv) + (f" (in {self.cwd})" if self.cwd else "")

    @property
    def public_name(self) -> str:
        """:attr:`name` as it may leave this machine."""
        return without_secrets(self.argv) + (f" (in {self.cwd})" if self.cwd else "")

    def dump(self) -> Any:
        """For JSON; :meth:`load` also reads the plain lists of earlier versions."""
        return {"argv": self.argv, "cwd": self.cwd} if self.cwd else list(self.argv)

    @classmethod
    def load(cls, data: Any) -> Check:
        if isinstance(data, Mapping):
            return cls(tuple(data["argv"]), data["cwd"])
        return cls(tuple(data))


@dataclass(frozen=True, slots=True)
class Failure:
    """A test that failed, as pytest reported it."""

    #: pytest's own name of the test: ``tests/test_a.py::test_x[1]``.
    test: str
    #: Its file, relative to the project, with ``/``.
    file: str
    trace: str = ""
    #: A digest of the whole trace without what differs from run to run; empty: not known.
    reason: str = ""

    @classmethod
    def of(cls, test: str, file: str, trace: str, *, whole: bool = True) -> Failure:
        """``trace`` with secrets already masked: it is shortened here. Unless it is ``whole``,
        the reason is not known."""
        plain = _NOISE.sub("#", trace).strip() if whole else ""
        reason = hashlib.sha256(plain.encode("utf-8", "replace")).hexdigest() if plain else ""
        if len(trace) > _KEPT_HEAD + _KEPT_TAIL:
            trace = f"{trace[:_KEPT_HEAD]}\n…\n{trace[-_KEPT_TAIL:]}"
        return cls(test, file, trace, reason)

    def same_as(self, other: Failure) -> bool:
        """Whether a test fails as it did in another run. If the reason has changed, the code
        under test has, too. A reason that is not known is not the same."""
        same = (self.test, self.file, self.reason) == (other.test, other.file, other.reason)
        return same and bool(self.reason)

    def asked_for(self, task: str) -> bool:
        """Whether the task names this test, its class or its file."""
        path, *names = self.test.split("[")[0].split("::")
        file = path.rsplit("/", 1)[-1]
        words = {self.file, file, file.rpartition(".")[0], *names} - {""}
        return any(re.search(rf"(?<!\w){re.escape(word)}(?!\w)", task) for word in words)


def describe(failures: Iterable[Failure]) -> str:
    """The failed tests with their traces, short enough for a prompt."""
    parts = []
    for number, failure in enumerate(failures):
        trace = failure.trace.strip()
        if len(trace) > _TRACE_HEAD + _TRACE_TAIL:
            trace = f"{trace[:_TRACE_HEAD]}\n…\n{trace[-_TRACE_TAIL:]}"
        parts.append(f"{failure.test}\n{trace}\n" if number < _MAX_TRACES else failure.test)
    return "\n".join(parts)
