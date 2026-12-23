"""Race comparison and human winner selection (``application.races``)."""

from __future__ import annotations

import asyncio
import random
from collections.abc import MutableSequence
from pathlib import Path
from typing import Any

import pytest

from orchestra import race
from orchestra.application import branches, races
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.modes.run import RunEngine
from orchestra.providers import Antigravity, ClaudeCode, Codex, Provider
from orchestra.roles import parse_roles
from tests.unit.test_run import git, make, repo, settings

__all__ = ["repo"]

RACERS = parse_roles("codex,claude")


class _InOrder(random.Random):
    def shuffle(self, x: MutableSequence[Any]) -> None:  # type: ignore[override]
        return None


def _run_race(
    tmp_path: Path,
    repo: Path,
    *,
    codex: str = "solve",
    claude: str = "solve",
    judge: str = "judge-b",
) -> tuple[race.RaceReport, Path]:
    db = tmp_path / "s.sqlite3"
    providers: dict[str, Provider] = {
        "codex": make(Codex, codex),
        "claude-code": make(ClaudeCode, claude),
        "antigravity": make(Antigravity, judge),
    }
    with StateStore(db) as store:
        engine = RunEngine(settings(tmp_path), providers, store)  # type: ignore[arg-type]
        found = asyncio.run(
            race.run_race(engine, "auto", "make f return 2", repo, RACERS, shuffle=_InOrder())
        )
    return found, db


def test_compare_fresh_race(tmp_path: Path, repo: Path) -> None:
    found, db = _run_race(tmp_path, repo, judge="judge-b")
    assert found.race_id is not None
    with StateStore(db) as store:
        view = asyncio.run(races.compare(store, found.race_id))
    assert view.race_id == found.race_id
    assert view.status == "done"
    assert view.decided_by == "judge"
    assert view.reason == "agy prefers B"
    assert view.judge is not None and view.judge.startswith("antigravity")
    assert view.merged_run_id is None
    assert len(view.racers) == 2
    winners = [r for r in view.racers if r.winner]
    losers = [r for r in view.racers if not r.winner]
    assert len(winners) == 1 and len(losers) == 1
    assert losers[0].choosable is True
    assert winners[0].choosable is False
    for r in view.racers:
        assert r.status == "done"
        assert r.proof is not None
        assert r.diff is not None and r.diff.files >= 1
        assert r.branch and r.commit
        assert r.seconds is not None
        assert r.cost is not None


def test_compare_old_race_without_extra_metadata(tmp_path: Path) -> None:
    with StateStore(tmp_path / "old.sqlite3") as store:
        race_id = store.start_run("race:auto")
        store.set_meta(race_id, "mode", "auto")
        store.set_meta(race_id, "task", "legacy race")
        r1 = store.start_run("run:auto")
        store.set_meta(r1, "parent", str(race_id))
        store.set_meta(r1, "role.worker", "codex")
        store.set_meta(r1, "branch", "orchestra/gone-1")
        store.set_meta(r1, "repo", str(tmp_path / "missing"))
        store.finish_run(r1, "done")
        store.set_meta(race_id, "winner", str(r1))
        store.set_meta(race_id, "decided_by", "tests")
        store.finish_run(race_id, "done")

        view = asyncio.run(races.compare(store, race_id))
    assert view.decided_by == "tests"
    assert view.reason is None
    assert view.judge is None
    assert view.excluded == ()
    assert view.notes == ()
    assert len(view.racers) == 1
    assert view.racers[0].diff is None
    assert view.racers[0].winner is True
    assert view.racers[0].proof is None


def test_compare_rejects_non_race_and_unknown(tmp_path: Path) -> None:
    with StateStore(tmp_path / "s.sqlite3") as store:
        run_id = store.start_run("run:fix")
        store.finish_run(run_id, "done")
        with pytest.raises(OrchestraError, match="not a race"):
            asyncio.run(races.compare(store, run_id))
        with pytest.raises(KeyError):
            asyncio.run(races.compare(store, 99999))


def test_choose_switches_winner_and_keeps_proof_honest(tmp_path: Path, repo: Path) -> None:
    found, db = _run_race(tmp_path, repo, judge="judge-b")
    assert found.race_id is not None
    orig_winner = found.entries[1].report
    new_winner = found.entries[0].report
    assert orig_winner is not None and orig_winner.run_id is not None
    assert new_winner is not None and new_winner.run_id is not None
    with StateStore(db) as store:
        # Simulate an unproven racer: choosing it must NOT turn proof into tested/verified
        store.set_meta(new_winner.run_id, "proof", "none")
        view = asyncio.run(
            races.choose(store, found.race_id, new_winner.run_id, reason="cleaner change")
        )
        assert view.winner_run_id == new_winner.run_id
        assert view.winner_branch == new_winner.branch
        assert view.decided_by == "person"
        assert view.reason == "cleaner change"
        assert view.previous_winner == orig_winner.run_id
        assert view.previous_decided_by == "judge"
        meta = store.meta(found.race_id)
        assert meta["winner"] == str(new_winner.run_id)
        assert meta["winner.branch"] == (new_winner.branch or "")
        assert meta["decided_by"] == "person"
        assert meta["winner.previous"] == str(orig_winner.run_id)
        assert meta["decided_by.previous"] == "judge"
        assert meta["reason.previous"] == "agy prefers B"
        assert store.meta(new_winner.run_id)["proof"] == "none"

        target = asyncio.run(branches.merge_target(store, new_winner.run_id))
        assert target.unproven is True
        with pytest.raises(OrchestraError, match="nothing checked"):
            asyncio.run(branches.merge(store, new_winner.run_id, into="main", head=target.head))
        sha = asyncio.run(
            branches.merge(
                store, new_winner.run_id, into="main", head=target.head, accept_unproven=True
            )
        )
        assert sha
        # After any participant is merged, switching winner is forbidden
        with pytest.raises(OrchestraError, match="merged"):
            asyncio.run(races.choose(store, found.race_id, orig_winner.run_id))


def test_choose_rejects_invalid_requests(tmp_path: Path, repo: Path) -> None:
    found, db = _run_race(tmp_path, repo, judge="judge-b")
    assert found.race_id is not None
    r0 = found.entries[0].report
    r1 = found.entries[1].report
    assert r0 is not None and r0.run_id is not None
    assert r1 is not None and r1.run_id is not None

    with StateStore(db) as store:
        # Unknown race / non-race
        with pytest.raises(OrchestraError, match="not a race"):
            asyncio.run(races.choose(store, r0.run_id, r1.run_id))

        # Outsider run
        outsider = store.start_run("run:auto")
        store.finish_run(outsider, "done")
        with pytest.raises(OrchestraError, match="does not belong"):
            asyncio.run(races.choose(store, found.race_id, outsider))

        # Race still running
        store.claim(found.race_id)
        with pytest.raises(OrchestraError, match="still running"):
            asyncio.run(races.choose(store, found.race_id, r0.run_id))
        store.finish_run(found.race_id, "done")

        # Racer not done
        store.finish_run(r0.run_id, "failed")
        with pytest.raises(OrchestraError, match=r"not finished|done"):
            asyncio.run(races.choose(store, found.race_id, r0.run_id))
        store.finish_run(r0.run_id, "done")

        # Racer missing commit
        saved_commit = store.meta(r0.run_id)["commit"]
        store.set_meta(r0.run_id, "commit", "")
        with pytest.raises(OrchestraError, match="commit"):
            asyncio.run(races.choose(store, found.race_id, r0.run_id))
        store.set_meta(r0.run_id, "commit", saved_commit)

        # Branch moved away from checked commit
        saved_proof_commit = store.meta(r0.run_id)["proof.commit"]
        store.set_meta(r0.run_id, "proof.commit", "0" * 40)
        with pytest.raises(OrchestraError, match="checked commit"):
            asyncio.run(races.choose(store, found.race_id, r0.run_id))
        store.set_meta(r0.run_id, "proof.commit", saved_proof_commit)

        # Default reason when blank
        chosen = asyncio.run(races.choose(store, found.race_id, r0.run_id, reason="   "))
        assert chosen.reason == "chosen by person"
        assert git(repo, "rev-parse", "--verify", r0.branch or "")


def test_a_branch_that_moved_keeps_no_proof(tmp_path: Path, repo: Path) -> None:
    found, db = _run_race(tmp_path, repo)
    with StateStore(db) as store:
        view = asyncio.run(races.compare(store, found.race_id or 0))
        [winner] = [racer for racer in view.racers if racer.winner]
        worktree = Path(store.meta(winner.run_id)["worktree"])
        git(worktree, "commit", "-q", "--allow-empty", "-m", "later")
        view = asyncio.run(races.compare(store, found.race_id or 0))
    [winner] = [racer for racer in view.racers if racer.winner]
    assert winner.proof is None and "moved since the checks" in winner.notes[-1]


def test_a_possible_secret_is_not_shown_to_the_judge(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(race, "diff_secrets", lambda _diff: ["secret"])
    found, db = _run_race(tmp_path, repo)
    assert found.decided_by == "fallback" and found.judge is None
    assert any("may contain a secret" in note for note in found.notes)
    with StateStore(db) as store:
        assert "judge" not in {a.role for a in store.attempts(found.race_id or 0)}
