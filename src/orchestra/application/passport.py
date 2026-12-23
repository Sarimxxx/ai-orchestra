"""``orchestra report``: what one run did and what backs its result, in one file.

For a pull request or a portfolio. Agents wrote much of what is in it, so every text that is
not ours is a :class:`Quoted`: in Markdown a code span or a fenced block, where GitHub takes
no mention, link or "closes #1" from it, and escaped in HTML, which allows no script at all.
Secrets are masked, and the folders of this machine are left out. The output of the tests is
not in it.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from orchestra import __version__, evidence, history
from orchestra.checks import Check
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.core.terminal import block
from orchestra.guard import mask, visible
from orchestra.prompts import INVISIBLE
from orchestra.schemas import Plan
from orchestra.workspace import git

Format = Literal["md", "html"]
#: Files listed one by one, and the most characters of a quoted block.
_MOST_FILES, _LONGEST = 60, 6000
#: What the proof levels of ADR 0015 mean, for a reader who does not know them.
PROOFS: Mapping[str, tuple[str, str]] = {
    "tests+review": ("✓", "Checked by tests and by a critic of another vendor"),
    "tests": ("✓", "Checked by tests; no critic reviewed it"),
    "review": ("○", "Reviewed by a critic of another vendor; no test backs it"),
    "tests-changed": (
        "⚠",
        "The tests pass only as this run changed them; the original ones do not",
    ),
    "none": ("⚠", "Nothing checked this result"),
}
_DECIDED = {
    "tests": "the tests",
    "walkover": "walkover, no other racer finished",
    "judge": "a blind judge",
    "fallback": "the fewest repair rounds and the smallest diff",
    "person": "a person",
}
_OUTCOMES = {"passed": "passed", "failed": "failed", "no-tests": "ran no test"}


_SECRET_OPTION = re.compile(
    r"(?i)(?<!\S)(--?[\w-]*(?:passw|pwd|token|secret|api-?key|credential)[\w-]*)([ =])"
    r"(\"[^\"]*\"|\S+)"
)
_FULL_PATH = re.compile(
    r"(?<![\w.~/\\])(?:[A-Za-z]:[\\/]|\\\\|/(?=\w[\w.-]*/))[^\s\"'=;,]*[^\s\"'=;,\\/]"
)


class Quoted(str):
    """Text from an agent, the project or the user: shown, never interpreted."""

    __slots__ = ()


#: One line: our own words and quoted text.
Line = tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Heading:
    text: str
    level: int = 2


@dataclass(frozen=True, slots=True)
class Paragraph:
    line: Line
    strong: bool = False


@dataclass(frozen=True, slots=True)
class Points:
    items: tuple[Line, ...]


@dataclass(frozen=True, slots=True)
class Block:
    text: Quoted


Part = Heading | Paragraph | Points | Block


# --------------------------------------------------------------------------- the content
async def build(store: StateStore, run_id: int) -> list[Part]:
    """The passport of a run; for a race or an escalation, of its winner as well. Raises
    ``KeyError`` for an unknown run."""
    summary = store.get_run(run_id)
    kind = summary.mode.partition(":")[0]
    if kind in ("race", "escalate"):
        parts = _contest(store, run_id, heading=1)
        winner = store.meta(run_id).get("winner", "")
        if winner.isdigit():
            parts += await _run(store, int(winner))
    elif kind == "run":
        parts = await _run(store, run_id)
        parent = store.meta(run_id).get("parent", "")
        if parent.isdigit():
            parts += _contest(store, int(parent), heading=2)
    else:
        raise OrchestraError(
            f"run {run_id} is a {kind}; a report needs a run, a race or an escalation"
        )
    if summary.status == "running":
        parts.insert(1, Paragraph(("This run is still going on: the report is not final.",)))
    first = parts[0]
    assert isinstance(first, Heading)  # noqa: S101 - both builders start with one
    parts[0] = Heading(first.text, 1)
    made_by = (
        f"Made by ai-orchestra {__version__}. Quoted text comes from agents, the project and "
        "the user, not from ai-orchestra."
    )
    parts.append(Paragraph((made_by,)))
    return parts


async def _run(store: StateStore, run_id: int) -> list[Part]:
    detail = history.detail(store, run_id)
    summary, meta = detail.summary, detail.meta
    hide = _Hider.of(meta)
    found = evidence.load(meta)
    wrote = meta.get("commit")
    parts: list[Part] = [
        Heading(f"Run {run_id}: result passport"),
        Paragraph(_verdict(summary.status, meta, wrote=bool(wrote)), strong=True),
        Points(tuple(_facts(detail, meta, hide))),
        Heading("Task"),
        Block(hide(meta.get("task", ""))),
    ]
    if plan := _plan(meta):
        parts += [Heading("Plan"), Block(hide(plan.summary))]
        steps = [(hide(x.title), *_listed(map(hide, x.files), " in ")) for x in plan.steps]
        parts += [Points(tuple(steps))] if steps else []
    parts += [Heading("Who worked"), Points(tuple(_workers(detail, meta, hide)))]
    if "worktree" in meta:
        parts += [Heading("Checks"), *_checks(meta, found, hide)]
        parts += [Heading("Test lock"), Points(tuple(_lock(meta, found, hide)))]
        parts += [Heading("Review"), *_review(found, hide)]
        parts += [Heading("Change"), *(await _change(meta, hide))]
    parts += _remarks(meta, found, hide)
    return parts


def _verdict(status: str, meta: Mapping[str, str], *, wrote: bool) -> Line:
    if status != "done":
        return (f"✗ Not finished: the run is {status}",)
    proof = meta.get("proof", "")
    if proof in PROOFS:
        mark, text = PROOFS[proof]
        return (f"{mark} {text}",)
    if wrote:
        return ("⚠ Nothing is known about how this result was checked (an old run)",)
    return ("This run changed no files",)


def _facts(detail: history.RunDetail, meta: Mapping[str, str], hide: _Hider) -> Iterable[Line]:
    summary = detail.summary
    yield (f"Status: {summary.status}, mode ", hide(meta.get("mode", summary.mode)))
    if repo := meta.get("repo"):
        yield ("Project: ", Quoted(Path(repo).name))
    took = history.format_seconds(history.wall_seconds(summary))
    yield (f"Started: {history.local_time(summary.created_at)}, took {took}",)
    if branch := meta.get("branch"):
        yield ("Branch: ", hide(branch))
    if commit := meta.get("commit"):
        yield ("Commit: ", Quoted(commit), ", made from ", Quoted(meta.get("base", "?")[:12]))
    if merged := meta.get("merged"):
        checked = meta.get("merged.checks")
        tail = f"; the checks of the merged code: {checked}" if checked else ""
        yield ("Merged: ", hide(merged), tail)
    yield (f"Quota, share of a 5-hour window (estimate): {detail.cost.describe()}",)


def _plan(meta: Mapping[str, str]) -> Plan | None:
    try:
        return Plan.model_validate_json(meta["plan"])
    except (KeyError, ValueError):
        return None


def _workers(detail: history.RunDetail, meta: Mapping[str, str], hide: _Hider) -> Iterable[Line]:
    names = {
        key.removeprefix("role."): value
        for key, value in meta.items()
        if key.startswith("role.") and value
    }
    for role, agent in names.items():
        yield (f"{role}: ", hide(agent))
    for key, text in (
        ("worker.before", "Earlier workers that failed: "),
        ("handoff.from", "The task was taken from a stuck worker: "),
        ("critic.replaced", "A critic that gave no answer: "),
    ):
        if meta.get(key):
            yield (text, hide(meta[key]))
    if rounds := meta.get("fixes"):
        yield ("Repair rounds: ", hide(rounds))
    calls = Counter((x.role, x.provider, x.model or "", x.outcome) for x in detail.attempts)
    seconds: Counter[tuple[str, str, str, str]] = Counter()
    for x in detail.attempts:
        seconds[(x.role, x.provider, x.model or "", x.outcome)] += round(x.duration_s)
    for call, count in calls.items():
        role, provider, model, outcome = call
        times = "1 call" if count == 1 else f"{count} calls"
        took = history.format_seconds(seconds[call])
        name = Quoted(f"{provider}:{model}" if model else provider)
        yield (f"{times} as {role} to ", name, f": {outcome}, {took}")
    if not names and not calls:
        yield ("No agent was called",)


def _round(title: str, found: evidence.Checked | None, hide: _Hider) -> Iterable[Line]:
    if found is None:
        return
    if not found.commands:
        yield (f"{title}: there was nothing to run",)
        return
    yield (f"{title}: {_OUTCOMES.get(found.outcome, 'unknown')}",)
    if found.failures:
        more = found.failure_count - len(found.failures)
        tail = f" and {more} more" if more > 0 else ""
        yield (f"{title}, failed tests: ", *_listed(map(hide, found.failures)), tail)
    elif found.failed:
        yield (f"{title}, failed commands: ", *_listed(map(hide.command, found.failed)))
    if found.flaky:
        yield (f"{title}, unstable, passed at the second try: ", *_listed(map(hide, found.flaky)))


def _checks(
    meta: Mapping[str, str], found: evidence.Evidence | None, hide: _Hider
) -> Iterable[Part]:
    ran = (found.after or found.before) if found else None  # a resumed run may use others
    commands = ran.commands if ran else tuple(check.public_name for check in _commands(meta))
    if commands:
        yield Paragraph(("Commands: ", *_listed(map(hide.command, commands))))
    else:
        yield Paragraph(("No check was configured or found in the project.",))
    if found is None:
        yield Paragraph(("This run kept no details of its checks.",))
        return
    lines = [
        *_round("Before the change", found.before, hide),
        *_round("After the change", found.after, hide),
        *_round("The original tests with the new code", found.original, hide),
    ]
    if found.failed_before:
        lines.append(("The checks failed before the change as well, so they prove nothing",))
    if found.leans_on:
        files = _listed(map(hide, found.leans_on))
        lines.append(("The checks pass only with files that are not in the commit: ", *files))
    yield Points(tuple(lines or [("The run ended before its checks",)]))


def _commands(meta: Mapping[str, str]) -> list[Check]:
    try:
        return [Check.load(item) for item in json.loads(meta.get("checks", "[]"))]
    except (KeyError, TypeError, ValueError):
        return []


def _lock(meta: Mapping[str, str], found: evidence.Evidence | None, hide: _Hider) -> Iterable[Line]:
    try:
        lock = json.loads(meta["repro.lock"])
        locked, loose = list(map(str, lock["files"])), list(map(str, lock["loose"]))
    except (KeyError, TypeError, ValueError):
        locked, loose = [], []
    if locked:
        files = _listed(map(hide, locked))
        yield ("The bug was reproduced first; this test was locked before the fix: ", *files)
    if loose:
        files = _listed(map(hide, loose))
        yield ("The reproduction is in a file with other code and could not be locked: ", *files)
    if found and found.changed_tests:
        files = _listed(map(hide, found.changed_tests))
        yield ("Older tests, or settings of the test runner, were changed: ", *files)
        yield ("With the original ones the checks do not pass",)
    elif (meta.get("proof") or "").startswith("tests"):
        yield ("The result does not depend on any edit of older tests",)
    elif not locked and not loose:
        yield ("Nothing to say: no test backs this result",)


def _review(found: evidence.Evidence | None, hide: _Hider) -> Iterable[Part]:
    if found is None or not found.critics:
        why = "no details were kept" if found is None else "no critic was asked about the result"
        yield Paragraph((f"{why[0].upper()}{why[1:]}.",))
        return
    lines: list[Line] = []
    for critic in found.critics:
        lines.append((hide(critic.role), f": {critic.verdict or 'gave no answer'}"))
        if critic.summary:
            lines.append(("Its summary: ", hide(critic.summary)))
    if found.unseen:
        files = _listed(map(hide, found.unseen))
        lines.append(("Of these long lock files the critic saw only the numbers: ", *files))
    if not found.review_is_current:
        lines.append(("This review is about an earlier version of the code",))
    yield Points(tuple(lines))
    if not found.findings:
        yield Paragraph(("No findings.",))
        return
    findings: list[Line] = []
    for item in found.findings:
        place = f"{item.file}:{item.line}" if item.line else item.file
        where = (" in ", hide(place)) if place else ()
        findings.append((f"{item.severity}: ", hide(item.title), *where))
    yield Paragraph(("Findings that stayed open:",))
    yield Points(tuple(findings))


async def _change(meta: Mapping[str, str], hide: _Hider) -> list[Part]:
    commit, base, repo = meta.get("commit"), meta.get("base"), meta.get("repo")
    if not (commit and base and repo):
        return [Paragraph(("Nothing was committed.",))]
    counted = ("diff", "--numstat", "-z", "--no-renames", "--no-ext-diff", "--no-textconv")
    listed = None
    if Path(repo).is_dir():
        listed = await git(Path(repo), "-c", "core.fsmonitor=false", *counted, base, commit, "--")
    if listed is None or not listed.ok:
        return [Paragraph(("The commit cannot be read any more (cleaned up?).",))]
    rows = [row.split("\t", 2) for row in listed.stdout_text.split("\0") if row.count("\t") >= 2]
    added = sum(int(row[0]) for row in rows if row[0].isdigit())
    removed = sum(int(row[1]) for row in rows if row[1].isdigit())
    lines: list[Line] = [
        (hide(path), " (binary)" if plus == "-" else f" +{plus} -{minus}")
        for plus, minus, path in rows[:_MOST_FILES]
    ]
    if len(rows) > _MOST_FILES:
        lines.append((f"and {len(rows) - _MOST_FILES} more",))
    files = "1 file" if len(rows) == 1 else f"{len(rows)} files"
    return [Paragraph((f"{files}, +{added} -{removed}",)), Points(tuple(lines))]


def _remarks(
    meta: Mapping[str, str], found: evidence.Evidence | None, hide: _Hider
) -> Iterable[Part]:
    if accepted := meta.get("guard.accepted"):
        yield Heading("Risks that a person accepted")
        yield Points(tuple((hide(line),) for line in accepted.splitlines()))
    if found and found.risks:
        yield Heading("Waiting for a person")
        yield Points(tuple((hide(risk),) for risk in found.risks))
    if found and found.notes:
        yield Heading("Notes of the run")
        yield Points(tuple((hide(note),) for note in found.notes))


def _contest(store: StateStore, run_id: int, *, heading: int) -> list[Part]:
    """The race or the escalation a run belongs to."""
    summary, meta = store.get_run(run_id), store.meta(run_id)
    kind = "Race" if summary.mode.startswith("race") else "Escalation"
    hide = _Hider.of(meta)
    winner = meta.get("winner", "")
    parts: list[Part] = [
        Heading(f"{kind} {run_id}", heading),
        Paragraph((f"Status: {summary.status}",)),
        Block(hide(meta.get("task", ""))),
    ]
    lines: list[Line] = []
    for child in store.children(run_id):
        own, run = store.meta(child), store.get_run(child)
        mark = "✓ " if str(child) == winner else ""
        agent = hide(own.get("role.worker", "?"))
        proof = f", proof: {own['proof']}" if own.get("proof") in PROOFS else ""
        lines.append((f"{mark}run {child}: ", agent, f", {run.status}{proof}"))
    parts.append(Points(tuple(lines or [("No agent started",)])))
    if winner.isdigit():
        by = _DECIDED.get(meta.get("decided_by", ""), "")
        chosen = f"Winner: run {winner}" + (f", decided by {by}" if by else "")
        judge = (" (", hide(meta["judge"]), ")") if meta.get("judge") else ()
        parts.append(Paragraph((chosen, *judge)))
        if reason := meta.get("reason"):
            parts.append(Paragraph(("Why: ", hide(reason))))
    else:
        parts.append(Paragraph(("No winner.",)))
    return parts


def _listed(items: Iterable[str], lead: str = "") -> Line:
    """``items`` with commas; nothing at all if there are none."""
    parts: list[str] = []
    for item in items:
        parts += [", " if parts else lead, item]
    return tuple(part for part in parts if part)


@dataclass(frozen=True, slots=True)
class _Hider:
    """Makes text fit to be shown elsewhere: no secrets and no folders of this machine."""

    pattern: re.Pattern[str] | None
    names: Mapping[str, str]

    @classmethod
    def of(cls, meta: Mapping[str, str]) -> _Hider:
        names: dict[str, str] = {}
        programs = [check.argv[0] for check in _commands(meta) if check.argv]
        for folder, name in (
            *((program, Path(program).name) for program in programs if Path(program).is_absolute()),
            (meta.get("worktree"), "."),
            (meta.get("repo"), "."),
            (meta.get("cwd"), "."),
            (str(Path.home()), "~"),
        ):
            if folder and len(folder) > 3:  # not a whole drive
                back = folder.replace("/", "\\")
                for form in (folder, folder.replace("\\", "/"), back, back.replace("\\", "\\\\")):
                    names.setdefault(form.casefold(), name)
        if not names:
            return cls(None, {})
        longest = sorted(names, key=len, reverse=True)
        joined = "|".join(map(re.escape, longest))
        return cls(re.compile(rf"(?:{joined})(?![\w-])", re.IGNORECASE), names)

    def __call__(self, text: str) -> Quoted:
        # an escape or an invisible character inside a token would hide it from the patterns,
        # and showing the text would put it together again
        bare = INVISIBLE.sub("", block(text))
        clean = self._clean(bare)
        return Quoted(clean if clean != bare else text)

    def command(self, text: str) -> Quoted:
        """A command line: no value of an option for a secret, and of full paths the name."""
        text = _SECRET_OPTION.sub(r"\1\2[removed]", self(text))
        return Quoted(_FULL_PATH.sub(lambda found: re.split(r"[\\/]", found[0])[-1], text))

    def _clean(self, text: str) -> str:
        if self.pattern is not None:
            text = self.pattern.sub(lambda found: self.names[found[0].casefold()], text)
        return mask(text)


# -------------------------------------------------------------------------- the formats
def _lines(text: str) -> str:
    """A quoted block: its lines kept, invisible characters spelled out, not too long."""
    spelled = INVISIBLE.sub(lambda match: f"<U+{ord(match[0]):04X}>", text)
    plain = block(spelled).strip("\n")
    return plain if len(plain) <= _LONGEST else plain[:_LONGEST] + "\n…(shortened)"


def _fence(text: str, least: int) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(least, longest + 1)


def _md_span(part: str) -> str:
    if not isinstance(part, Quoted):
        return part
    text = visible(part) or "—"
    fence = _fence(text, 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def to_markdown(parts: Sequence[Part]) -> str:
    out: list[str] = []
    for part in parts:
        match part:
            case Heading(text, level):
                out.append(f"{'#' * level} {text}")
            case Paragraph(line, strong):
                text = "".join(map(_md_span, line))
                out.append(f"**{text}**" if strong else text)
            case Points(items):
                out.append("\n".join("- " + "".join(map(_md_span, item)) for item in items))
            case Block(quoted):
                text = _lines(quoted) or "—"
                fence = _fence(text, 3)
                out.append(f"{fence}text\n{text}\n{fence}")
    return "\n\n".join(filter(None, out)) + "\n"


_STYLE = """
:root{color-scheme:light dark}
body{font:16px/1.55 system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.6rem}h2{font-size:1.15rem;margin-top:2rem}
code,pre{font:0.88em/1.5 ui-monospace,Consolas,monospace;background:#8882;border-radius:4px}
code{padding:.1em .3em;overflow-wrap:anywhere}
pre{padding:.8rem;white-space:pre-wrap;overflow-wrap:anywhere}
li{margin:.25rem 0}
.verdict{font-size:1.1rem;font-weight:600;padding:.7rem 1rem;border-left:4px solid;background:#8881}
"""


def _html_span(part: str) -> str:
    if isinstance(part, Quoted):
        return f"<code>{html.escape(visible(part) or '—')}</code>"
    return html.escape(part)


def to_html(parts: Sequence[Part]) -> str:
    digest = base64.b64encode(hashlib.sha256(_STYLE.encode()).digest()).decode()
    title = next((part.text for part in parts if isinstance(part, Heading)), "Report")
    body: list[str] = []
    for part in parts:
        match part:
            case Heading(text, level):
                body.append(f"<h{level}>{html.escape(text)}</h{level}>")
            case Paragraph(line, strong):
                kind = ' class="verdict"' if strong else ""
                body.append(f"<p{kind}>{''.join(map(_html_span, line))}</p>")
            case Points(items):
                rows = "".join(f"<li>{''.join(map(_html_span, item))}</li>" for item in items)
                body.append(f"<ul>{rows}</ul>")
            case Block(quoted):
                body.append(f"<pre>{html.escape(_lines(quoted) or '—')}</pre>")
    policy = f"default-src 'none'; style-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'"
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{policy}">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n"
        + "\n".join(body)
        + "\n</body>\n</html>\n"
    )


def render(parts: Sequence[Part], form: Format) -> str:
    return to_html(parts) if form == "html" else to_markdown(parts)
