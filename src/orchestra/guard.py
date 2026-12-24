"""What a run may not commit without a person's explicit yes.

:func:`check` looks at the exact content about to be committed and returns findings.
Tests and critics judge whether the code *works*; this looks for changes that do harm by
being merged at all:

* **blocking**: new secrets, CI definitions, git hooks, settings of agents and editors
  (they run commands or steer the next agent), invisible and bidi characters, commits the
  controller did not make, content that was too large to read, and in the modes that only
  write tests or documentation, any other file;
* **warnings**: files the plan does not name, large binaries.

It is a pure function: ``workspace.tree_changes`` reads the content from git, the run
engine asks the person. File contents are read as they are, not through ``git diff``: an
agent-written ``.gitattributes`` can turn a file's diff off. A finding never quotes the
secret itself, only where it is.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Literal

from orchestra import diffs, scope
from orchestra.core import progress
from orchestra.prompts import INVISIBLE
from orchestra.schemas import Plan

#: A binary file above this size is worth a word.
LARGE_BINARY = 1024 * 1024

Rule = Literal[
    "secret",
    "ci",
    "git-hook",
    "agent-config",
    "editor-config",
    "invisible",
    "foreign-commit",
    "outside-mode",
    "unlocked-test",
    "outside-plan",
    "large-binary",
    "unread",
]
LABELS: dict[Rule, str] = {
    "secret": "possible secret",
    "ci": "CI configuration",
    "git-hook": "git hook",
    "agent-config": "agent settings or instructions",
    "editor-config": "editor settings that can run commands",
    "invisible": "invisible or direction-changing characters",
    "foreign-commit": "commits that ai-orchestra did not make",
    "outside-mode": "this mode does not change such files",
    "unlocked-test": "the reproduction may have been changed after it failed",
    "outside-plan": "not in the plan",
    "large-binary": "large binary file",
    "unread": "content not checked",
}
_WARNINGS: frozenset[Rule] = frozenset({"outside-plan", "large-binary"})


@dataclass(frozen=True, slots=True)
class Change:
    """One changed file: its content before the run and now."""

    path: str
    before: bytes = b""
    #: ``None``: the file was deleted, or its content was not read (``unread`` says why).
    after: bytes | None = None
    size: int = 0
    unread: str = ""

    @property
    def deleted(self) -> bool:
        return self.after is None and not self.unread


@dataclass(frozen=True, slots=True)
class Finding:
    rule: Rule
    path: str
    detail: str = ""
    lines: tuple[int, ...] = ()

    @property
    def blocks(self) -> bool:
        return self.rule not in _WARNINGS

    def __str__(self) -> str:
        """One safe line for a person: file names come from an agent."""
        where = visible(self.path)
        if self.lines:
            shown = ", ".join(map(str, self.lines[:5]))
            more = f" and {len(self.lines) - 5} more" if len(self.lines) > 5 else ""
            where += f" (line {shown}{more})"
        return f"{LABELS[self.rule]}{f' ({self.detail})' if self.detail else ''}: {where}"


def visible(text: str) -> str:
    """``text`` on one line, with invisible characters spelled out."""
    spelled = INVISIBLE.sub(lambda match: f"<U+{ord(match[0]):04X}>", text)
    return progress.clean(spelled, 300)


def check(
    changes: Sequence[Change],
    *,
    plan: Plan | None = None,
    hook_dirs: Iterable[str] = (),
    allowed: frozenset[scope.Scope] = frozenset(),
) -> list[Finding]:
    """Findings about ``changes``, blocking ones first. ``hook_dirs`` are the folders this
    repository takes its git hooks from (``core.hooksPath``), relative to its root;
    ``allowed`` are the kinds of files this mode is about (empty: all)."""
    hooks = tuple(folded for item in hook_dirs if (folded := _fold(item)))
    # What git already had is not news, wherever it moved to: a renamed file is one
    # deletion and one addition here.
    known = _Known([view for change in changes for view in _views(change.before)])
    found: list[Finding] = []
    for change in changes:
        found += _path_findings(change, hooks)
        if not scope.allows(allowed, change.path):
            found.append(Finding("outside-mode", change.path, "deleted" if change.deleted else ""))
        if change.unread:
            found.append(Finding("unread", change.path, change.unread))
        elif change.after is not None:
            found += _content_findings(change.path, change.after, known)
    found += _outside(changes, plan)
    return sorted(found, key=lambda finding: not finding.blocks)


def diff_secrets(diff: str) -> list[Finding]:
    """New secrets in the text of a diff, before it goes to an agent of another vendor.

    A secret that the diff removes, moves or shows as context is not new: git has it."""
    files = list(diffs.split(diff))
    known = _Known(["\n".join(item.before) for item in files])
    found = []
    for item in files:
        if not item.deleted and _secret_file(_fold(item.path).rsplit("/", 1)[-1]):
            found.append(Finding("secret", item.path, "a file for credentials"))
        secrets: dict[str, list[int]] = {}
        for number, line in item.added:
            for name, value in _secrets(line, guess=True):
                if not any(value in text for text in known.texts):
                    secrets.setdefault(name, []).append(number)
        for at, key in _private_keys("\n".join(line for _, line in item.after)):
            if key not in known.keys:
                secrets.setdefault("private key", []).append(item.after[at - 1][0])
        for name, numbers in secrets.items():
            lines = tuple(dict.fromkeys(number for number in numbers if number))
            found.append(Finding("secret", item.path or "the diff", name, lines))
    return found


def mask(text: str) -> str:
    """``text`` without what looks like a secret. The output of tests goes to agents of
    several vendors and into the run's log, and nobody is asked about it."""
    for name, pattern in _TOKENS:
        text = pattern.sub(f"[{name} removed]", text)
    lines = _KEY_BLOCK.sub("[private key removed]", text).split("\n")
    for number, line in enumerate(lines):
        for _, value in _secrets(line, guess=True):
            lines[number] = lines[number].replace(value, "[secret removed]")
    return "\n".join(lines)


# ------------------------------------------------------------------------------ paths
#: Folders and files at the repository's root.
_AT_ROOT: tuple[tuple[Rule, tuple[str, ...]], ...] = (
    (
        "ci",
        (
            ".github/workflows",
            ".github/actions",
            ".github/codeowners",
            ".gitea/workflows",
            ".forgejo/workflows",
            ".gitlab-ci.yml",
            ".gitlab/ci",
            ".circleci",
            ".buildkite",
            ".teamcity",
            ".travis.yml",
            "appveyor.yml",
            ".appveyor.yml",
            "azure-pipelines.yml",
            "azure-pipelines.yaml",
            ".azure-pipelines",
            "bitbucket-pipelines.yml",
            ".drone.yml",
            ".woodpecker",
            ".woodpecker.yml",
            ".woodpecker.yaml",
            "codeowners",
            "jenkinsfile",
        ),
    ),
    (
        "agent-config",
        (
            ".github/copilot-instructions.md",
            ".github/instructions",
            ".github/prompts",
            ".github/agents",
            ".github/skills",
            ".github/hooks",
        ),
    ),
)
#: Names that count in any folder: agents and hook managers read nested ones too.
_ANYWHERE: tuple[tuple[Rule, frozenset[str]], ...] = (
    (
        "git-hook",
        frozenset(
            {
                ".husky",
                ".huskyrc",
                ".huskyrc.json",
                ".huskyrc.js",
                ".githooks",
                ".git-hooks",
                ".pre-commit-config.yaml",
                ".pre-commit-config.yml",
                ".pre-commit-hooks.yaml",
                ".lefthook",
                *(
                    f"{dot}lefthook{local}.{suffix}"
                    for dot in ("", ".")
                    for local in ("", "-local")
                    for suffix in ("yml", "yaml", "toml", "json")
                ),
            }
        ),
    ),
    (
        "agent-config",
        frozenset(
            {
                "agents.md",
                "agents.override.md",
                "claude.md",
                "claude.local.md",
                "gemini.md",
                ".mcp.json",
                ".claude",
                ".claude-plugin",
                ".codex",
                ".gemini",
                ".agent",
                ".agents",
                ".copilot",
                ".cursor",
                ".cursorrules",
                ".windsurf",
                ".windsurfrules",
                ".clinerules",
                ".opencode",
                "opencode.json",
                "opencode.jsonc",
                ".orchestra",
                ".orchestra.toml",
            }
        ),
    ),
    ("editor-config", frozenset({".vscode", ".devcontainer", ".devcontainer.json"})),
)
#: Files that hold credentials by their nature, whatever is inside.
_SECRET_NAMES = frozenset(
    {
        ".env",
        ".netrc",
        "_netrc",
        ".pypirc",
        ".git-credentials",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
    }
)
_SECRET_SUFFIXES = (".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".ppk")
_ENV_SAMPLES = (".example", ".sample", ".template", ".dist")


def _fold(path: str) -> str:
    """Compared the way Windows and macOS do: any case, no trailing dots or spaces."""
    parts = path.replace("\\", "/").casefold().split("/")
    return "/".join(name for part in parts if (name := part.rstrip(" .")))


def _under(path: str, target: str) -> bool:
    """``path`` is ``target``, lies in it, or replaces a folder above it (a link)."""
    return path == target or path.startswith(target + "/") or target.startswith(path + "/")


def _path_findings(change: Change, hooks: tuple[str, ...]) -> Iterator[Finding]:
    path = _fold(change.path)
    parts = path.split("/")
    rules: list[Rule] = [rule for rule, names in _ANYWHERE if not names.isdisjoint(parts)]
    rules += [rule for rule, targets in _AT_ROOT if any(_under(path, item) for item in targets)]
    if any(_under(path, item) for item in hooks):
        rules.append("git-hook")
    for rule in dict.fromkeys(rules):
        yield Finding(rule, change.path, "deleted" if change.deleted else "")
    if INVISIBLE.search(change.path):
        yield Finding("invisible", change.path, "in the file name")
    if not change.deleted and _secret_file(parts[-1]):
        yield Finding("secret", change.path, "a file for credentials")


def _secret_file(name: str) -> bool:
    if name.startswith(".env."):
        return not name.endswith(_ENV_SAMPLES)
    return name in _SECRET_NAMES or name.endswith(_SECRET_SUFFIXES)


# ---------------------------------------------------------------------------- content
def _is_binary(data: bytes) -> bool:
    return b"\0" in data[:8000] and not data.startswith((b"\xff\xfe", b"\xfe\xff"))


def _views(data: bytes) -> list[str]:
    """Every way a program may read ``data``: no first bytes may switch a check off. The
    plain view comes first; UTF-16 (Windows PowerShell's ">") also without its mark."""
    views = [data.decode("utf-8", errors="replace")]
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        views.append(data.decode("utf-16", errors="replace"))
    if b"\0" in data:
        views.append(data.replace(b"\0", b"").decode("utf-8", errors="replace"))
    return views


#: What separates the texts in a line of a binary file.
_JUNK = re.compile("[\ufffd\x00-\x08\x0e-\x1f]+")


def _texts(line: str) -> list[str]:
    """The readable parts of a line from a file with a NUL byte: all of it if it is mostly
    text, else every stretch long enough not to be chance, so junk hides nothing."""
    if line.count("\ufffd") * 10 <= len(line):
        return [line]
    return [part for part in _JUNK.split(line) if len(re.findall(r"[ -~]", part)) >= 12]


def _lines(text: str) -> list[str]:
    return [line.rstrip("\r") for line in text.split("\n")]


class _Known:
    """What git already had in the changed files, wherever it moved to."""

    def __init__(self, texts: list[str]) -> None:
        self.texts = texts
        self.lines = {line for text in texts for line in _lines(text)}
        self.keys = {key for text in texts for _, key in _private_keys(text)}


def _content_findings(path: str, data: bytes, known: _Known) -> Iterator[Finding]:
    binary = _is_binary(data)
    if binary and len(data) > LARGE_BINARY:
        yield Finding("large-binary", path, _megabytes(len(data)))
    secrets: dict[str, set[int]] = {}
    hidden: set[int] = set()
    plain = b"\0" not in data
    for view in _views(data):
        for number, key in _private_keys(view):
            if key not in known.keys:
                secrets.setdefault("private key", set()).add(number)
        for number, line in enumerate(_lines(view), 1):
            if line in known.lines:
                continue
            texts = [line] if plain else _texts(line)
            found = [*_secrets(line, guess=False)]
            for part in texts:
                found += _secrets(part, guess=True)
            for name, value in found:
                if not any(value in text for text in known.texts):
                    secrets.setdefault(name, set()).add(number)
            if any(_hides(part, first=number == 1) for part in texts):
                hidden.add(number)
    for name, numbers in secrets.items():
        yield Finding("secret", path, name, () if binary else tuple(sorted(numbers)))
    if hidden:
        yield Finding("invisible", path, lines=tuple(sorted(hidden)))


def _private_keys(text: str) -> Iterator[tuple[int, str]]:
    """Line and whole text of every private key. The header alone is the same in all of
    them, so a replaced key would look like the old one."""
    for match in _PRIVATE_KEY.finditer(text):
        end = text.find("-----END", match.end(), match.end() + 20_000)
        block = text[match.start() : end if end >= 0 else match.end() + 20_000]
        yield text.count("\n", 0, match.start()) + 1, re.sub(r"\s+", "", block)


def _megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):.1f} MB"


#: Token formats of well-known services, after the rules of gitleaks (MIT).
_TOKENS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{60,})")),
    ("GitLab token", re.compile(r"\bgl(?:pat|dt|rt|ptt|cbt)-[\w-]{20,}")),
    ("Anthropic key", re.compile(r"\bsk-ant-[\w-]{20,}")),
    (
        "OpenAI key",
        re.compile(r"\bsk-(?:(?:proj|svcacct|admin)-[\w-]{20,}|[A-Za-z0-9]{20}T3BlbkFJ\w{20})"),
    ),
    ("OpenRouter key", re.compile(r"\bsk-or-v1-[0-9a-f]{40,}")),
    ("Google API key", re.compile(r"\bAIza[\w-]{35}")),
    ("Google OAuth secret", re.compile(r"\bGOCSPX-[\w-]{28}")),
    ("Slack token", re.compile(r"\bxox[abeoprs]-[\w-]{10,}|\bxapp-\d-[\w-]{20,}")),
    ("Slack webhook", re.compile(r"hooks\.slack\.com/(?:services|workflows)/[\w/+-]{40,}")),
    ("Stripe key", re.compile(r"\b[rs]k_(?:live|test|prod)_[A-Za-z0-9]{16,}")),
    ("npm token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b|:_authToken=(?!\$)[\w./+=-]{16,}")),
    ("PyPI token", re.compile(r"\bpypi-AgE[\w-]{50,}")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{34}\b")),
    ("SendGrid key", re.compile(r"\bSG\.[\w-]{20,24}\.[\w-]{39,50}")),
    ("Telegram bot token", re.compile(r"\b\d{8,10}:AA[\w-]{33}(?![\w-])")),
    ("DigitalOcean token", re.compile(r"\bdo[opr]_v1_[a-f0-9]{64}\b")),
)
#: Every pattern here needs one of these; most lines have none, and this check is cheap.
_HINT = re.compile(
    r"AKIA|ASIA|ABIA|ACCA|gh[pousr]_|github_pat_|\bgl[a-z]+-|\bsk-|AIza|GOCSPX|\bxox|\bxapp-"
    r"|://|hooks\.slack|[rs]k_|npm_|pypi-|\bhf_|\bSG\.|:AA|\bdo[opr]_"
    r"|(?i:key|secret|token|passw|credential|auth)"
)
_PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z0-9]+ ){0,3}PRIVATE KEY(?: BLOCK)?-----")
#: With its text; if the end is missing or far away, everything that may belong to it.
_KEY_BLOCK = re.compile(
    _PRIVATE_KEY.pattern + r"(?:[\s\S]{0,20000}?-----END [A-Z0-9 ]{0,60}-----|[\s\S]{0,20000})"
)
#: ``password = "…"`` in code, ``API_KEY=…`` in an env file, ``://user:password@host`` in an
#: address: judged by its randomness.
_ASSIGNED = re.compile(
    r"(?i:key|secret|token|passwd|password|credentials?|auth)[\w-]{0,20}[\"'`]?\s{0,5}"
    r"(?::=|=>|[:=])\s{0,5}[\"'`]([\w+/=.~-]{16,200})[\"'`]"
    r"|^\s{0,20}(?:export\s+)?[A-Z][A-Z0-9_]{0,40}(?:KEY|SECRET|TOKEN|PASSWORD)="
    r"([\w+/=.~-]{16,200})\s*$"
    r"|://[^\s:/@]{0,80}:([\w+=.~!$%-]{16,200})@"
)
_PLACEHOLDER = re.compile(
    r"example|placeholder|change.?me|your|dummy|fake|sample|test|xxxx|1234567|abcdef", re.IGNORECASE
)


def _secrets(line: str, *, guess: bool) -> Iterator[tuple[str, str]]:
    """Kind and text of every secret in ``line``; ``guess`` adds assignments of random text."""
    if not _HINT.search(line):
        return
    seen: set[str] = set()
    for name, pattern in _TOKENS:
        for match in pattern.finditer(line):
            value = match[0]
            if value not in seen and _entropy(value) >= 3 and not value.endswith("EXAMPLE"):
                seen.add(value)
                yield name, value
    if not guess:
        return
    for match in _ASSIGNED.finditer(line):
        value = match[1] or match[2] or match[3]
        if value in seen:
            continue
        random = re.search(r"\d", value) and re.search(r"[A-Za-z]", value) and _entropy(value) > 3.5
        if random and not _PLACEHOLDER.search(value):
            seen.add(value)
            yield "random text assigned to a key, token or password", value


def _entropy(text: str) -> float:
    """Shannon entropy in bits per character: random keys are above 3.5, words below."""
    counts = [text.count(char) for char in set(text)]
    return -sum(count / len(text) * math.log2(count / len(text)) for count in counts)


#: The flags of England, Scotland and Wales: the only emoji spelled with tag characters.
_TAG_FLAGS = re.compile("\U0001f3f4\U000e0067\U000e0062[\U000e0061-\U000e007a]{3}\U000e007f")
_JOINERS = "\u200c\u200d"


def _hides(line: str, *, first: bool) -> bool:
    """Invisible characters outside their honest uses: a byte order mark, emoji (selectors
    and joiners) and scripts that need joiners. Each use takes exactly one of them between
    visible characters, so a hidden message, which needs a row of them, is still found."""
    if line.isascii():
        return False
    if first:
        line = line.removeprefix("\ufeff")
    line = _TAG_FLAGS.sub("\U0001f3f4", line)
    return any(not _honest(line, match.start()) for match in INVISIBLE.finditer(line))


def _honest(line: str, at: int) -> bool:
    char, before, after = line[at], line[at - 1 : at], line[at + 1 : at + 2]
    if "\ufe00" <= char <= "\ufe0f" or char >= "\U000e0100":
        return _shown(before) and (not before.isascii() or before in "0123456789#*")
    if char in _JOINERS:
        selector = "\ufe00" <= before <= "\ufe0f" and _shown(line[max(at - 2, 0) : at - 1])
        return (selector or _foreign(before)) and _foreign(after)
    return False


def _shown(char: str) -> bool:
    return bool(char) and not INVISIBLE.match(char)


def _foreign(char: str) -> bool:
    return _shown(char) and not char.isascii()


# ------------------------------------------------------------------------------- plan
def _outside(changes: Sequence[Change], plan: Plan | None) -> Iterator[Finding]:
    if plan is None:
        return
    listed = [
        folded
        for step in plan.steps
        for name in step.files
        if (folded := _fold(name.strip().removeprefix("./")))
    ]
    if not listed:
        return
    tests = "\n".join(plan.tests).casefold()
    for change in changes:
        path = _fold(change.path)
        if path.rsplit("/", 1)[-1] in tests:
            continue
        if not any(_planned(path, entry) for entry in listed):
            yield Finding("outside-plan", change.path)


def _planned(path: str, entry: str) -> bool:
    """A plan may name a file, a folder, a pattern, or a path from outside the root."""
    return (
        path == entry
        or path.startswith(entry + "/")
        or path.endswith("/" + entry)
        or entry.endswith("/" + path)
        or fnmatchcase(path, entry)
    )
