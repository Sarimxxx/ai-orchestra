"""Which files a mode is about: tests, documentation, or everything.

``test`` and ``docs`` modes promise not to touch production code, and the test that
reproduces a bug is locked once it failed. Both need to tell a test from other code, and
only the path can say that: agents write the content. The names are those the common test
runners collect by default. A file with an unusual name is not taken for a test, so it
costs a question to a person, never a silent pass.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

Scope = Literal["tests", "docs"]

#: What each writing step may change; ``implement`` may change anything.
_STEP_SCOPE: dict[str, Scope] = {"repro": "tests", "tests": "tests", "docs": "docs"}

_TEST_DIRS = frozenset(
    {
        "test",
        "tests",
        "__tests__",
        "__mocks__",
        "__snapshots__",
        "spec",
        "specs",
        "testdata",
        "e2e",
        "androidtest",
        "integrationtest",
    }
)
#: Compared without regard to case: ``test_app.py``, ``app_test.go``, ``app.spec.ts``.
_TEST_NAME = re.compile(
    r"(test_.*|.*[_.-](test|tests)|test|tests|conftest)\.\w+"
    # a specification of something else: api_spec.py, openapi-spec.json
    r"|.*[_.-]spec\.(?!(?:py|json|ya?ml|toml|md)$)\w+"
)
#: ``AppTest.java``, ``AppTests.cs``: the capital letter tells them from ``Latest.java``.
_TEST_CLASS = re.compile(
    r".*[a-z0-9](Test|Tests|TestCase|Spec|IT)\.(java|kt|kts|groovy|scala|cs|fs|vb|swift|php)"
)
#: .NET keeps tests in a project of their own: ``App.Tests/``.
_TEST_PROJECT = re.compile(r".+[._-]tests?")

#: In these folders text, pages, pictures and data count too, but not code or settings:
#: ``docs/conf.py`` and ``docs/package.json`` run when the documentation is built.
_DOC_DIRS = frozenset({"doc", "docs", "documentation"})
_DOC_ASSETS = (
    ".txt",
    ".html",
    ".css",
    ".svg",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".csv",
    ".puml",
    ".mmd",
    ".dot",
    ".drawio",
)
#: Text files that tools act on: packages to install, build scripts.
_NOT_TEXT = re.compile(r"requirements|constraints|cmakelists\.txt$")
_DOC_SUFFIXES = (".md", ".mdx", ".markdown", ".rst", ".adoc", ".asciidoc")
_DOC_NAMES = re.compile(
    r"(readme|changelog|changes|history|news|contributing|authors|license|licence|notice|copying"
    r"|security|code_of_conduct)(\.txt)?"
)


def is_test(path: str) -> bool:
    *folders, name = _parts(path)
    if any(folder in _TEST_DIRS or _TEST_PROJECT.fullmatch(folder) for folder in folders):
        return True
    return bool(_TEST_NAME.fullmatch(name) or _TEST_CLASS.fullmatch(re.split(r"[\\/]", path)[-1]))


def is_doc(path: str) -> bool:
    *folders, name = _parts(path)
    return (
        name.endswith(_DOC_SUFFIXES)
        or bool(_DOC_NAMES.fullmatch(name))
        or (
            name.endswith(_DOC_ASSETS)
            and not _NOT_TEXT.search("/".join((*folders, name)))
            and not _DOC_DIRS.isdisjoint(folders)
        )
    )


def _parts(path: str) -> list[str]:
    return path.replace("\\", "/").casefold().split("/")


def of_steps(steps: Iterable[str]) -> frozenset[Scope]:
    """The kinds of files a mode with these steps may change; empty: no limit."""
    work = [step for step in steps if step == "implement" or step in _STEP_SCOPE]
    if "implement" in work:
        return frozenset()
    return frozenset(_STEP_SCOPE[step] for step in work)


def allows(scope: frozenset[Scope], path: str) -> bool:
    return not scope or ("tests" in scope and is_test(path)) or ("docs" in scope and is_doc(path))
