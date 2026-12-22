"""Reading a unified diff as text: what every reviewer gets, wherever the diff came from.

A diff given by hand (``orchestra review --diff-file``) has no repository behind it, so the
checks before a critic sees a change work on the text itself.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

#: Written by package managers, thousands of lines at a time: a reviewer gets the numbers.
LOCK_FILES = frozenset(
    {
        ".terraform.lock.hcl",
        "bun.lock",
        "cargo.lock",
        "composer.lock",
        "conda-lock.yml",
        "deno.lock",
        "flake.lock",
        "gemfile.lock",
        "go.sum",
        "gradle.lockfile",
        "mix.lock",
        "npm-shrinkwrap.json",
        "package-lock.json",
        "package.resolved",
        "packages.lock.json",
        "pdm.lock",
        "pipfile.lock",
        "pixi.lock",
        "pnpm-lock.yaml",
        "podfile.lock",
        "poetry.lock",
        "pubspec.lock",
        "uv.lock",
        "yarn.lock",
    }
)
#: Changed lines of a lock file that are still shown as they are.
LOCK_LINES = 200
#: Public registries: one host serves everybody's packages, so only the host is compared.
_REGISTRIES = frozenset(
    {
        "crates.io",
        "files.pythonhosted.org",
        "index.crates.io",
        "proxy.golang.org",
        "pypi.org",
        "registry.npmjs.org",
        "registry.yarnpkg.com",
        "rubygems.org",
        "static.crates.io",
    }
)
# No pattern starts with a repeated part: a line of a million letters must stay cheap.
_URL = re.compile(r"://([^\s\"'/?#]+)([^\s\"'?#]*)")
_SCP = re.compile(r"@([\w-]+(?:\.[\w-]+)+):([\w.~/-]+)")
_SHORT = re.compile(r"\b(github|gitlab|bitbucket|gist):([\w.-]+(?:/[\w.-]+)?)", re.IGNORECASE)
_ESCAPE = re.compile(r"\\u([0-9a-f]{4})", re.IGNORECASE)
_HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(slots=True)
class FileDiff:
    """One file's part of a diff."""

    path: str = ""
    deleted: bool = False
    #: The lines before the first hunk, and everything from it on.
    head: list[str] = field(default_factory=list)
    body: list[str] = field(default_factory=list)
    #: New lines with their number in the new file (0: the diff does not say).
    added: list[tuple[int, str]] = field(default_factory=list)
    removed: int = 0
    #: What the diff shows of the file before and after, unchanged lines included.
    before: list[str] = field(default_factory=list)
    after: list[tuple[int, str]] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.path.replace("\\", "/").rsplit("/", 1)[-1]


def split(diff: str) -> Iterator[FileDiff]:
    """The files of ``diff``. Joining every ``head`` and ``body`` gives the diff again."""
    current = FileDiff()
    old = new = number = 0  # lines left in the hunk, and the next line's number
    for line in diff.split("\n"):
        # any other first character: the hunk's counts are wrong, it must not swallow a file
        if (old > 0 or new > 0) and line[:1] in ("", " ", "+", "-", "\\"):
            current.body.append(line)
            tag, text = line[:1], line[1:].removesuffix("\r")
            if tag == "+":
                current.added.append((number, text))
                current.after.append((number, text))
                new, number = new - 1, number + 1
            elif tag == "-":
                current.before.append(text)
                current.removed, old = current.removed + 1, old - 1
            elif tag != "\\":  # "\ No newline at end of file" is not a line
                current.before.append(text)
                current.after.append((number, text))
                old, new, number = old - 1, new - 1, number + 1
            continue
        old = new = 0
        if line.startswith("diff --") or (line.startswith("--- ") and current.body):
            if current.head or current.body:
                yield current
            current = FileDiff(path=_header_path(line))
        if hunk := _HUNK.match(line):
            old, number, new = int(hunk[1] or 1), int(hunk[2]), int(hunk[3] or 1)
            current.body.append(line)
        elif current.body:
            current.body.append(line)
            _stray(current, line)
        else:
            current.head.append(line)
            _read_header(current, line)
    if current.head or current.body:
        yield current


def _header_path(line: str) -> str:
    """The path in ``diff --git a/x b/x``; both sides are equal unless a later line
    (``rename to``) says otherwise."""
    names = line.removeprefix("diff --git ")
    if names == line:
        return ""
    second = names[len(names) // 2 + 1 :]
    return _strip(second)


def _strip(name: str) -> str:
    """A path without git's quotes, the tab after a name with spaces, and ``b/``."""
    name = name.partition("\t")[0].rstrip("\r").strip('"')
    return name[2:] if name.startswith(("a/", "b/")) else name


def _read_header(current: FileDiff, line: str) -> None:
    if line.startswith("deleted file"):
        current.deleted = True
    elif line.startswith("rename to "):
        current.path = line.removeprefix("rename to ").strip('"\r')
    elif line.startswith("--- ") and not current.path:
        current.path = _strip(line[4:])
    elif line.startswith("+++ "):
        name = line[4:].rstrip("\r")
        if name == "/dev/null":
            current.deleted = True
        else:
            current.path = _strip(name)
    else:
        _stray(current, line)


def _stray(current: FileDiff, line: str) -> None:
    """A new line outside a hunk (a merge's ``@@@`` diff, a hand-made one) still counts."""
    if line.startswith(("+", " +")):
        new = (0, line.lstrip(" +").removesuffix("\r"))
        current.added.append(new)
        current.after.append(new)


def condense(diff: str) -> str:
    """``diff`` with long changes of lock files replaced by their numbers and by the sources
    that are new in them: a package from another place is what a reviewer must notice."""
    parts = []
    for item in split(diff):
        body = item.body
        long = len(item.added) + item.removed > LOCK_LINES
        if long and item.name.casefold() in LOCK_FILES:
            body = [
                f"[lock file: {len(item.added)} lines added, {item.removed} removed; not shown "
                "here and not checked for other packages from the same registry: open the file]",
                f"[sources in the new lines that the old ones do not name: {_new_sources(item)}]",
            ]
        parts += [*item.head, *body]
    return "\n".join(parts)


def _new_sources(item: FileDiff) -> str:
    old = {source for line in item.before for source in _sources(line)}
    new = {source for _, line in item.added for source in _sources(line)}
    found = sorted(source[:120] for source in new - old)
    more = f" and {len(found) - 30} more" if len(found) > 30 else ""
    return (", ".join(found[:30]) or "none") + more


def _sources(line: str) -> Iterator[str]:
    """Where a line of a lock file takes packages from: a registry's host, or a host with the
    first two parts of the path, because anybody can have a repository on the same host."""
    line = _ESCAPE.sub(lambda match: chr(int(match[1], 16)), line).replace("\\/", "/")
    for host, path in (*_URL.findall(line), *_SCP.findall(line), *_SHORT.findall(line)):
        # what comes before the last "@" is a login, however much it looks like a host
        name = host.rpartition("@")[2].casefold()
        parts = [part for part in path.split("/") if part][:2]
        yield name if name in _REGISTRIES else "/".join([name, *parts])
