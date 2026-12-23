"""Comparing race participants and letting a person pick the winner (phase 18).

Reading past races never fails when older runs lack new metadata (``reason``, ``judge``,
``excluded``, ``notes``, ``diff.stat``) or when a branch was deleted. Choosing another
winner sets ``decided_by = "person"`` while keeping the previous decision separately, and
never changes the participant's ``proof``: a human choice proves nothing, so merging an
unchecked branch still asks for the second confirmation (ADR 0015).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from orchestra import history
from orchestra.application import runs as app_runs
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.workspace import git


@dataclass(frozen=True, slots=True)
class DiffSize:
    files: int
    added: int
    removed: int


@dataclass(frozen=True, slots=True)
class ExcludedRacer:
    racer: str
    reason: str
    run_id: int | None = None


@dataclass(frozen=True, slots=True)
class RacerView:
    run_id: int
    racer: str
    status: str
    proof: str | None
    repairs: int
    diff: DiffSize | None
    seconds: float | None
    cost: history.RunCost
    notes: tuple[str, ...]
    branch: str | None
    commit: str | None
    merged: str | None
    winner: bool
    choosable: bool
    resumable: bool


@dataclass(frozen=True, slots=True)
class RaceView:
    race_id: int
    mode: str
    status: str
    task: str
    winner_run_id: int | None
    winner_branch: str | None
    decided_by: str | None
    reason: str | None
    judge: str | None
    previous_winner: int | None
    previous_decided_by: str | None
    racers: tuple[RacerView, ...]
    excluded: tuple[ExcludedRacer, ...]
    notes: tuple[str, ...]
    merged_run_id: int | None


def _optional_int(value: str | None) -> int | None:
    return int(value) if value is not None and value.isdigit() else None


def _load_strings(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    try:
        data = json.loads(raw)
    except ValueError:
        return ()
    if not isinstance(data, list):
        return ()
    return tuple(str(item) for item in data)


def _load_excluded(raw: str | None) -> tuple[ExcludedRacer, ...]:
    if not raw:
        return ()
    try:
        data = json.loads(raw)
    except ValueError:
        return ()
    if not isinstance(data, list):
        return ()
    items: list[ExcludedRacer] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        racer = entry.get("racer")
        reason = entry.get("reason")
        run_id = entry.get("run_id")
        if isinstance(racer, str) and isinstance(reason, str):
            rid = run_id if isinstance(run_id, int) and not isinstance(run_id, bool) else None
            items.append(ExcludedRacer(racer, reason, rid))
    return tuple(items)


def _load_diff_stat(raw: str | None) -> DiffSize | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    files, added, removed = data.get("files"), data.get("added"), data.get("removed")
    if (
        isinstance(files, int)
        and not isinstance(files, bool)
        and files >= 0
        and isinstance(added, int)
        and not isinstance(added, bool)
        and added >= 0
        and isinstance(removed, int)
        and not isinstance(removed, bool)
        and removed >= 0
    ):
        return DiffSize(files, added, removed)
    return None


async def _branch_head(meta: Mapping[str, str]) -> str | None:
    """The commit a racer's branch is at now; ``None`` if it is gone."""
    repo, branch = meta.get("repo"), meta.get("branch")
    if not (repo and branch and Path(repo).is_dir()):
        return None
    name = f"refs/heads/{branch}"
    head = await git(Path(repo), "rev-parse", "--verify", "--quiet", name)
    return head.stdout_text.strip() if head.ok else None


async def _diff_size(meta: Mapping[str, str]) -> DiffSize | None:
    repo_raw = meta.get("repo")
    base = meta.get("base")
    target = meta.get("proof.commit") or meta.get("commit") or meta.get("branch")
    if repo_raw and base and target and Path(repo_raw).is_dir():
        result = await git(
            Path(repo_raw),
            "-c",
            "core.fsmonitor=false",
            "diff",
            "--no-color",
            "--no-ext-diff",
            "--numstat",
            base,
            target,
            "--",
        )
        if result.ok:
            files = 0
            added = 0
            removed = 0
            for line in result.stdout_text.splitlines():
                parts = line.split("\t", 2)
                if len(parts) < 3:
                    continue
                files += 1
                if parts[0].isdigit():
                    added += int(parts[0])
                if parts[1].isdigit():
                    removed += int(parts[1])
            return DiffSize(files, added, removed)
    return _load_diff_stat(meta.get("diff.stat"))


def _need_race(store: StateStore, race_id: int) -> tuple[str, str, dict[str, str]]:
    summary = store.get_run(race_id)
    if not summary.mode.startswith("race:"):
        raise OrchestraError(f"run {race_id} is not a race ({summary.mode})")
    return summary.mode, summary.status, store.meta(race_id)


async def compare(store: StateStore, race_id: int) -> RaceView:
    """Side-by-side comparison of every participant in ``race_id``.

    Raises ``KeyError`` for an unknown run and ``OrchestraError`` if it is not a race.
    """
    mode, status, meta = _need_race(store, race_id)
    children = store.children(race_id)
    winner_run_id = _optional_int(meta.get("winner"))
    child_metas = {cid: store.meta(cid) for cid in children}
    merged_run_id = next((cid for cid in children if child_metas[cid].get("merged")), None)

    racers: list[RacerView] = []
    for cid in children:
        child = store.get_run(cid)
        cmeta = child_metas[cid]
        steps = store.steps(cid)
        repairs = sum(1 for _idx, kind, _st, _detail in steps if kind.startswith("repair-"))
        diff = await _diff_size(cmeta)
        cost = history.estimate_cost(store, store.attempts(cid))
        notes = _load_strings(cmeta.get("race.notes")) + tuple(
            f"risk: {item}" for item in _load_strings(cmeta.get("race.risks"))
        )
        branch = cmeta.get("branch") or None
        commit = cmeta.get("commit") or None
        checked, head = cmeta.get("proof.commit") or None, await _branch_head(cmeta)
        proof = cmeta.get("proof") or None
        if head is not None and head != checked and commit:  # the diff shows the new commits
            proof, notes = None, (*notes, "the branch has moved since the checks")
        choosable = (
            status != "running"
            and merged_run_id is None
            and child.status == "done"
            and bool(commit)
            and cid != winner_run_id
            and head is not None
            and head == checked
        )
        racers.append(
            RacerView(
                run_id=cid,
                racer=cmeta.get("role.worker") or "unknown",
                status=child.status,
                proof=proof,
                repairs=repairs,
                diff=diff,
                seconds=history.wall_seconds(child),
                cost=cost,
                notes=notes,
                branch=branch,
                commit=commit,
                merged=cmeta.get("merged") or None,
                winner=cid == winner_run_id,
                choosable=choosable,
                resumable=app_runs.can_resume(store, cid),
            )
        )

    return RaceView(
        race_id=race_id,
        mode=mode,
        status=status,
        task=meta.get("task", ""),
        winner_run_id=winner_run_id,
        winner_branch=meta.get("winner.branch") or None,
        decided_by=meta.get("decided_by") or None,
        reason=meta.get("reason") or None,
        judge=meta.get("judge") or None,
        previous_winner=_optional_int(meta.get("winner.previous")),
        previous_decided_by=meta.get("decided_by.previous") or None,
        racers=tuple(racers),
        excluded=_load_excluded(meta.get("excluded")),
        notes=_load_strings(meta.get("notes")),
        merged_run_id=merged_run_id,
    )


async def choose(
    store: StateStore, race_id: int, run_id: int, *, reason: str | None = None
) -> RaceView:
    """Select ``run_id`` as the winner of finished race ``race_id``.

    Records ``decided_by = "person"`` and keeps the previous winner and decision in
    ``winner.previous``, ``decided_by.previous`` and ``reason.previous``. Does not alter
    the chosen participant's ``proof``.
    """
    _mode, status, meta = _need_race(store, race_id)
    if status == "running":
        raise OrchestraError(f"race {race_id} is still running; wait until it finishes")
    children = store.children(race_id)
    if run_id not in children:
        raise OrchestraError(f"run {run_id} does not belong to race {race_id}")
    merged = next((cid for cid in children if store.meta(cid).get("merged")), None)
    if merged is not None:
        raise OrchestraError(
            f"race {race_id} cannot change winner: participant #{merged} was merged already"
        )
    racer = store.get_run(run_id)
    cmeta = store.meta(run_id)
    if racer.status != "done":
        raise OrchestraError(f"run {run_id} is {racer.status}, not done")
    if not cmeta.get("commit"):
        raise OrchestraError(f"run {run_id} has no commit")
    branch = cmeta.get("branch") or ""
    checked = cmeta.get("proof.commit")
    if not (branch and checked):
        raise OrchestraError(f"run {run_id} has no checked commit to verify its branch")
    if await _branch_head(cmeta) != checked:
        raise OrchestraError(
            f"branch {branch} does not point to the checked commit of run {run_id}"
        )

    prev_winner = meta.get("winner")
    if prev_winner and prev_winner != str(run_id):
        store.set_meta(race_id, "winner.previous", prev_winner)
        if meta.get("decided_by"):
            store.set_meta(race_id, "decided_by.previous", meta["decided_by"])
        if meta.get("reason"):
            store.set_meta(race_id, "reason.previous", meta["reason"])

    note = reason.strip()[:500] if reason and reason.strip() else "chosen by person"
    store.set_meta(race_id, "winner", str(run_id))
    store.set_meta(race_id, "winner.branch", branch)
    store.set_meta(race_id, "decided_by", "person")
    store.set_meta(race_id, "reason", note)
    return await compare(store, race_id)
