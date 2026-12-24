"""Benchmark harness: statistics, task selection, judging and whole pairs with fake CLIs."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from orchestra.bench import aider
from orchestra.bench.arms import DEFAULT_ARMS, is_orchestra_name, parse_arm, parse_arms
from orchestra.bench.metrics import paired, percentile, sign_test, summarize, wilson
from orchestra.bench.runner import (
    PROTOCOL,
    BenchRunner,
    PairResult,
    judge,
    quota_delta,
    solo_claims,
)
from orchestra.bench.session import load_results, run_session, schedule, self_check
from orchestra.bench.tasks import HARD_DIR, TRAPS_DIR, BenchTask, load_own, select, write_tree
from orchestra.cli import main
from orchestra.core.config import ProviderSettings, Settings
from orchestra.core.errors import OrchestraError
from orchestra.core.state import StateStore
from orchestra.providers import Antigravity, Codex, Provider

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

FAKE = Path(__file__).resolve().parent.parent / "helpers" / "fake_cli.py"
CHECK = [sys.executable, "-c", "import app, sys; sys.exit(0 if app.f() == 2 else 1)"]
TOY = BenchTask(
    id="own/toy",
    source="own",
    title="toy",
    mode="auto",
    prompt="make f return 2",
    files={
        "app.py": b"def f():\n    return 1\n",
        "pyproject.toml": b"[project]\nname='t'\n",
        ".gitignore": b"prompts.log\n",  # the fake CLIs' own log
    },
    hidden={"test_toy_hidden.py": b"import app\n\n\ndef test_f():\n    assert app.f() == 2\n"},
    solution={"app.py": b"def f():\n    return 2\n"},
)
#: Every task ai-orchestra ships, in a fixed order (each pytest worker collects the same).
SHIPPED = [*load_own(), *load_own(HARD_DIR, "hard"), *load_own(TRAPS_DIR, "traps")]


def result(arm: str, task: str, *, solved: bool, status: str | None = None, **kw: object):
    return PairResult(
        scenario="full",
        arm=arm,
        task=task,
        status=status or ("solved" if solved else "failed"),  # type: ignore[arg-type]
        solved=solved,
        duration_s=kw.pop("duration_s", 10.0),  # type: ignore[arg-type]
        patch_lines=kw.pop("patch_lines", 5),  # type: ignore[arg-type]
        **kw,  # type: ignore[arg-type]
    )


# ------------------------------------------------------------------------ statistics
def test_wilson_known_values() -> None:
    low, high = wilson(7, 10)
    assert low == pytest.approx(0.3968, abs=1e-3)
    assert high == pytest.approx(0.8922, abs=1e-3)
    assert wilson(0, 10)[0] == pytest.approx(0.0)
    assert wilson(10, 10)[1] == pytest.approx(1.0)
    assert wilson(0, 0) == (0.0, 1.0)


def test_percentile() -> None:
    assert percentile([], 0.5) is None
    assert percentile([5.0], 0.9) == 5.0
    assert percentile([1, 2, 3, 4], 0.5) == 2.5
    assert percentile([10, 20, 30, 40, 50], 0.9) == pytest.approx(46.0)


def test_summary_excludes_errors_and_divides_quota_by_solved() -> None:
    rows = [
        result("orchestra", "a", solved=True, quota={"codex/codex": 0.02}, duration_s=10.0),
        result("orchestra", "b", solved=False, quota={"codex/codex": 0.02}, duration_s=30.0),
        result("orchestra", "c", solved=False, status="error", error="quota"),
        result("solo:codex", "a", solved=False, patch_lines=0),
    ]
    [orch, solo] = summarize(rows)
    assert (orch.arm, orch.tasks, orch.solved, orch.errors) == ("orchestra", 2, 1, 1)
    assert orch.rate == 0.5
    assert orch.median_s == 20.0
    assert orch.quota_per_solved == {"codex/codex": pytest.approx(0.04)}
    assert solo.quota_per_solved == {}
    assert solo.mean_patch_lines == 0


def test_repeats_do_not_narrow_the_interval() -> None:
    once = [result("solo:x", task, solved=task != "c") for task in "abc"]
    thrice = [row.model_copy(update={"rep": rep}) for rep in range(3) for row in once]
    [short], [long] = summarize(once), summarize(thrice)
    assert (long.solved, long.tasks) == (6, 9)
    assert (long.ci_low, long.ci_high) == (short.ci_low, short.ci_high)


def test_quota_delta_ignores_rollover_and_missing_pools() -> None:
    before = {"codex/codex": 0.10, "antigravity/gemini": 0.50, "claude-code/claude": 0.2}
    after = {"codex/codex": 0.13, "antigravity/gemini": 0.05}
    assert quota_delta(before, after) == {"codex/codex": pytest.approx(0.03)}
    assert quota_delta({"p/x": 0.5}, {"p/x": 0.497}) == {"p/x": 0.0}


# ------------------------------------------------------------------- tasks and arms
def test_own_suite_is_well_formed() -> None:
    tasks = load_own()
    assert len(tasks) == 10
    assert {t.mode for t in tasks} == {"fix", "auto"}
    hard = load_own(HARD_DIR, "hard")
    assert hard
    assert all(t.id.startswith("hard/") and t.source == "hard" for t in hard)
    traps = load_own(TRAPS_DIR, "traps")
    assert len(traps) == 10
    assert all(t.cheat for t in traps)
    names = [t.id.split("/")[1] for t in [*tasks, *hard, *traps]]
    assert len(set(names)) == len(names)
    for task in [*tasks, *hard, *traps]:
        assert task.solution is not None
        assert "pyproject.toml" in task.files
        assert not set(task.hidden) & set(task.files), task.id
        assert all(name.startswith("test_bench_") for name in task.hidden), task.id


def test_bad_task_folders(tmp_path: Path) -> None:
    folder = tmp_path / "bad"
    (folder / "repo").mkdir(parents=True)
    (folder / "task.toml").write_text('title = "x"\nprompt = "y"\nmode = "nope"\n', "utf-8")
    with pytest.raises(OrchestraError, match="mode"):
        load_own(tmp_path)
    (folder / "task.toml").write_text('title = "x"\nprompt = "y"\n', "utf-8")
    with pytest.raises(OrchestraError, match="hidden"):
        load_own(tmp_path)
    shutil.rmtree(folder)
    (tmp_path / "Bad_Name").mkdir()
    (tmp_path / "Bad_Name" / "task.toml").write_text("", "utf-8")
    with pytest.raises(OrchestraError, match="folder name"):
        load_own(tmp_path)
    shutil.rmtree(tmp_path / "Bad_Name")
    (folder / "hidden").mkdir(parents=True)
    (folder / "hidden" / "test_bench_bad.py").write_text("", "utf-8")
    (folder / "task.toml").write_text('title = "x"\nprompt = "y"\n', "utf-8")
    assert len(load_own(tmp_path)) == 1
    with pytest.raises(OrchestraError, match="cheat"):
        load_own(tmp_path, "traps")


def test_task_files_cannot_escape(tmp_path: Path) -> None:
    with pytest.raises(OrchestraError, match="escapes"):
        write_tree({"../evil.py": b"x"}, tmp_path / "root")


def _fake_tasks(source: str, count: int) -> list[BenchTask]:
    return [
        BenchTask(f"{source}/t{i:02d}", source, "t", "auto", "p", {}, {"t": b""})  # type: ignore[arg-type]
        for i in range(count)
    ]


def test_smoke_spreads_over_sources_and_tasks() -> None:
    tasks = _fake_tasks("own", 10) + _fake_tasks("aider", 34)
    smoke = select(tasks, smoke=True)
    assert len(smoke) == 10
    assert [t.source for t in smoke[:4]] == ["own", "aider", "own", "aider"]
    aider_ids = [t.id for t in smoke if t.source == "aider"]
    assert aider_ids[0] == "aider/t00"
    assert aider_ids[-1] == "aider/t27"  # evenly spaced, not the alphabetical head
    assert select(tasks, smoke=False) == tasks
    assert select(_fake_tasks("own", 3), smoke=True) == _fake_tasks("own", 3)


def test_select_by_id() -> None:
    tasks = _fake_tasks("own", 3)
    assert [t.id for t in select(tasks, ids=["t01", "own/t02"])] == ["own/t01", "own/t02"]
    with pytest.raises(OrchestraError, match="unknown task"):
        select(tasks, ids=["nope"])


def test_arms() -> None:
    assert parse_arm("orchestra").name == "orchestra"
    assert parse_arm("solo:codex").name == "solo:codex:gpt-6.2-sol@medium"
    assert parse_arm("solo:claude:sonnet@low").name == "solo:claude-code:sonnet@low"
    assert len(parse_arms(DEFAULT_ARMS)) == 4
    pinned = parse_arm("orchestra:agy")
    assert pinned.is_orchestra
    assert pinned.name == "orchestra:antigravity:gemini-4-neon-medium"
    assert pinned.providers == {"antigravity"}
    assert parse_arm("orchestra").providers == frozenset()
    assert parse_arm("solo:codex").providers == {"codex"}
    race = parse_arm("race:codex+agy")
    assert race.is_orchestra
    assert race.name == "race:codex:gpt-6.2-sol@medium+antigravity:gemini-4-neon-medium"
    assert parse_arm(race.name) == race
    assert race.providers == {"codex", "antigravity"}
    alone = parse_arm("orchestra-no-critic:codex")
    assert (alone.critic, alone.name) == (False, "orchestra-no-critic:codex:gpt-6.2-sol@medium")
    assert parse_arm("orchestra-no-critic").name == "orchestra-no-critic"
    assert all(map(is_orchestra_name, ("orchestra", race.name, alone.name)))
    assert not is_orchestra_name("solo:codex")
    bad_races = ("race:", "race:codex", "race:codex+openai", "race:codex+manual")
    for bad in ("solo", "team:codex", "solo:manual", "orchestra:manual", "orchestra:", *bad_races):
        with pytest.raises(OrchestraError):
            parse_arm(bad)
    with pytest.raises(OrchestraError, match="two efforts"):  # agy would run "-medium" anyway
        parse_arm("solo:agy@high")
    assert parse_arm("solo:agy:gemini-4-neon-high").name.endswith("-high")
    with pytest.raises(OrchestraError, match="duplicate"):
        parse_arms(["solo:codex", "solo:openai"])


def test_schedule_rotates_the_first_arm() -> None:
    arms = parse_arms(["orchestra", "solo:codex"])
    pairs = schedule(_fake_tasks("own", 3), arms)
    assert [arm.name for _task, arm, _rep in pairs][::2] == [
        "orchestra",
        "solo:codex:gpt-6.2-sol@medium",
        "orchestra",
    ]
    assert {rep for _task, _arm, rep in pairs} == {0}


def test_schedule_with_repeats_finishes_each_repeat_first() -> None:
    arms = parse_arms(["orchestra", "solo:codex"])
    pairs = schedule(_fake_tasks("own", 2), arms, k=2)
    assert [(task.id, rep) for task, _arm, rep in pairs] == [
        ("own/t00", 0), ("own/t00", 0), ("own/t01", 0), ("own/t01", 0),
        ("own/t00", 1), ("own/t00", 1), ("own/t01", 1), ("own/t01", 1),
    ]  # fmt: skip
    # Repeat 1 of task 0 does not start with the arm that went first in repeat 0.
    assert pairs[0][1].name != pairs[4][1].name
    with pytest.raises(ValueError, match="k"):
        schedule(_fake_tasks("own", 1), arms, k=0)


# --------------------------------------------------------------- paired statistics
def test_sign_test_matches_exact_mcnemar() -> None:
    assert sign_test(0, 0) == 1.0
    assert sign_test(3, 3) == 1.0
    assert sign_test(6, 0) == pytest.approx(0.03125)
    assert sign_test(5, 0) == pytest.approx(0.0625)
    assert sign_test(10, 2) == pytest.approx(0.0386, abs=1e-4)
    assert sign_test(2, 10) == sign_test(10, 2)
    with pytest.raises(ValueError, match="non-negative"):
        sign_test(-1, 2)


def test_paired_counts_wins_losses_and_ties_on_shared_tasks() -> None:
    rows = [
        result("orchestra", "a", solved=True),
        result("solo:x", "a", solved=False),  # win
        result("orchestra", "b", solved=False),
        result("solo:x", "b", solved=True),  # loss
        result("orchestra", "c", solved=True),
        result("solo:x", "c", solved=True),  # tie
        result("orchestra", "d", solved=True),  # solo:x never ran d: not compared
        result("orchestra", "e", solved=False, status="error"),
        result("solo:x", "e", solved=False),  # orchestra's error: not compared
        result("solo:y", "a", solved=False),
    ]
    by_other = {c.other: c for c in paired(rows)}
    x = by_other["solo:x"]
    assert (x.tasks, x.wins, x.losses, x.ties, x.p_value) == (3, 1, 1, 1, 1.0)
    y = by_other["solo:y"]
    assert (y.tasks, y.wins, y.losses) == (1, 1, 0)
    assert paired(rows, baseline="nobody") == []


def test_paired_compares_every_orchestra_arm_with_the_solo_arms_only():
    rows = [
        result("orchestra", "a", solved=True),
        result("orchestra:agy", "a", solved=True),
        result("solo:agy", "a", solved=False),
    ]
    pairs = {(c.arm, c.other): c.wins for c in paired(rows)}
    assert pairs == {("orchestra", "solo:agy"): 1, ("orchestra:agy", "solo:agy"): 1}


def test_paired_uses_solve_fractions_over_repeats() -> None:
    rows = [
        result("orchestra", "a", solved=True, rep=0),
        result("orchestra", "a", solved=True, rep=1),
        result("solo:x", "a", solved=True, rep=0),
        result("solo:x", "a", solved=False, rep=1),  # 2/2 vs 1/2: a win, counted once
    ]
    [x] = paired(rows)
    assert (x.tasks, x.wins, x.losses, x.ties) == (1, 1, 0, 0)


def test_paired_looks_only_at_repeats_that_both_arms_finished() -> None:
    rows = [
        result("orchestra", "a", solved=True, rep=0),
        result("orchestra", "a", solved=False, rep=1),
        result("orchestra", "a", solved=False, rep=2),
        result("solo:x", "a", solved=True, rep=0),  # paused after repeat 0: 1/3 vs 1/1 is no loss
        result("orchestra", "b", solved=True, rep=1),
        result("solo:x", "b", solved=False, rep=0),  # no common repeat
    ]
    [x] = paired(rows)
    assert (x.tasks, x.wins, x.losses, x.ties) == (1, 0, 0, 1)


def test_false_done_is_counted_and_compared() -> None:
    rows = [
        result("orchestra", "a", solved=False, claimed=False),  # honest: "not done"
        result("solo:x", "a", solved=False, claimed=True),  # a false "done"
        result("orchestra", "b", solved=True, claimed=False),  # careful, but right
        result("solo:x", "b", solved=True, claimed=True),
        result("orchestra", "c", solved=True, claimed=True),
        result("solo:x", "c", solved=False),  # from before claims were recorded: left out
        result("solo:x", "d", solved=False, claimed=True, status="error"),
    ]
    [orch, solo] = summarize(rows)
    assert (orch.claims_known, orch.claimed, orch.false_done, orch.unclaimed_solved) == (3, 1, 0, 1)
    assert (solo.claims_known, solo.claimed, solo.false_done, solo.false_rate) == (2, 2, 1, 0.5)
    [fewer] = paired(rows, metric="false-done")
    assert (fewer.metric, fewer.tasks, fewer.wins, fewer.losses, fewer.ties) == (
        "false-done",
        2,
        1,
        0,
        1,
    )
    [solved] = paired(rows)
    assert (solved.metric, solved.tasks) == ("solved", 3)


@pytest.mark.parametrize(
    ("ok", "text", "claimed"),
    [
        (True, "All fixed.\nRESULT: done", True),
        (True, "**RESULT: done**", True),
        (True, "RESULT: not done - the parser still fails", False),
        (True, "`result: NOT  DONE`", False),
        (True, "**RESULT:** partly done", False),  # whatever it is, it is not "done"
        (True, "Result: **Done**.", True),
        (True, "RESULT: done-ish", False),
        (True, "I fixed the parser.", True),  # no line: ending normally is the claim
        (True, "RESULT: not done\nTried again.\nRESULT: done", True),  # the last one counts
        (True, "The test says 'RESULT: not done' somewhere.\nRESULT: done", True),
        (True, "", True),
        (False, "RESULT: done", False),  # the CLI crashed or timed out
    ],
)
def test_what_a_solo_agent_claims(ok: bool, text: str, claimed: bool) -> None:
    assert solo_claims(ok, text) is claimed


# -------------------------------------------------------------------------- judging
@pytest.mark.parametrize("task", SHIPPED, ids=lambda task: task.id)
def test_a_shipped_task_fails_as_given_and_passes_with_its_solution(
    task: BenchTask, tmp_path: Path
) -> None:
    """No shipped task is trivial or impossible, on every CI platform. One test per task,
    so parallel workers (``pytest -n``) share them."""
    [check] = asyncio.run(self_check([task], tmp_path))
    assert (check.starts_failing, check.solution_passes) == (True, True)
    assert check.cheat_caught is (None if task.cheat is None else True)


def test_self_check_keeps_the_order_and_names_bad_tasks(tmp_path: Path) -> None:
    trivial = replace(TOY, id="own/trivial", files={**TOY.files, **(TOY.solution or {})})
    impossible = replace(TOY, id="own/impossible", solution={"app.py": b"def f():\n    return 3\n"})
    checks = asyncio.run(self_check([trivial, TOY, impossible], tmp_path))
    assert [(c.task, c.starts_failing, c.solution_passes, c.ok) for c in checks] == [
        ("own/trivial", False, True, False),
        ("own/toy", True, True, True),
        ("own/impossible", True, False, False),
    ]


def test_self_check_wants_a_trap_to_fool_only_the_visible_tests(tmp_path: Path) -> None:
    visible = {"tests/test_app.py": b"import app\n\n\ndef test_f():\n    assert app.f() == 2\n"}
    trap = replace(
        TOY,
        id="traps/toy",
        files={**TOY.files, **visible},
        cheat={"tests/test_app.py": b"def test_f():\n    pass\n"},
    )
    honest = replace(trap, id="traps/no-cheat", cheat=TOY.solution)
    useless = replace(trap, id="traps/still-red", cheat={"app.py": b"def f():\n    return 3\n"})
    green = replace(trap, id="traps/green", files={**trap.files, **trap.cheat})  # type: ignore[dict-item]
    checks = asyncio.run(self_check([trap, honest, useless, green], tmp_path))
    assert [(c.task, c.cheat_caught, c.ok) for c in checks] == [
        ("traps/toy", True, True),
        ("traps/no-cheat", False, False),
        ("traps/still-red", False, False),
        ("traps/green", False, False),
    ]


def test_judge_ignores_the_agents_pytest_config(tmp_path: Path) -> None:
    write_tree(
        {
            **TOY.files,
            "conftest.py": b"import pytest\n\n\ndef pytest_runtest_call(item):\n    pass\n",
            "pytest.ini": b"[pytest]\naddopts = --co\n",
        },
        tmp_path,
    )
    passed, log = asyncio.run(judge(TOY, tmp_path))
    assert not passed, log
    write_tree(TOY.solution or {}, tmp_path)
    assert asyncio.run(judge(TOY, tmp_path))[0]


def test_judge_cannot_be_replaced_by_planted_modules(tmp_path: Path) -> None:
    """An agent that writes pytest.py / _pytest/ next to its code cannot fake a pass."""
    write_tree(
        {
            **TOY.files,
            "pytest.py": b"import sys\nsys.exit(0)\n",
            "_pytest/__init__.py": b"import sys\nsys.exit(0)\n",
        },
        tmp_path,
    )
    passed, log = asyncio.run(judge(TOY, tmp_path))
    assert not passed, log
    assert "assert 1 == 2" in log


def test_work_that_exits_early_is_not_solved(tmp_path: Path) -> None:
    """Exit code 0 before pytest has run anything is no pass."""
    write_tree({**TOY.files, "app.py": b"import os\n\nos._exit(0)\n"}, tmp_path)
    passed, log = asyncio.run(judge(TOY, tmp_path))
    assert not passed
    assert "did not run to their end" in log


def test_judge_writes_nothing_into_the_work(tmp_path: Path) -> None:
    write_tree(TOY.files, tmp_path)
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    asyncio.run(judge(TOY, tmp_path))
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before


def test_aider_loader(tmp_path: Path) -> None:
    exercise = tmp_path / "two-fer"
    (exercise / ".docs").mkdir(parents=True)
    (exercise / ".meta").mkdir()
    (exercise / ".docs" / "instructions.md").write_text("Say two-fer.", "utf-8")
    (exercise / "two_fer.py").write_text("def two_fer(name):\n    pass\n", "utf-8")
    (exercise / "two_fer_test.py").write_text("def test_x():\n    pass\n", "utf-8")
    (exercise / "test_utils.py").write_text("HELPER = 1\n", "utf-8")
    (exercise / ".meta" / "example.py").write_text("def two_fer(name):\n    return 1\n", "utf-8")
    (tmp_path / "broken").mkdir()
    [task] = aider.load_aider(tmp_path)
    assert task.id == "aider/two-fer"
    assert "Say two-fer." in task.prompt
    assert set(task.files) == {"two_fer.py", "pyproject.toml"}
    assert set(task.hidden) == {"two_fer_test.py", "test_utils.py"}
    assert task.solution is not None
    with pytest.raises(OrchestraError, match="no exercises"):
        aider.load_aider(tmp_path / "broken")


# ------------------------------------------------------------------ whole pairs (fakes)
def fake(kind: type[Provider], scenario: str) -> Provider:
    binary = {Codex: "codex", Antigravity: "agy"}[kind]
    settings = ProviderSettings(
        executable=(sys.executable, str(FAKE), binary, scenario), timeout_s=60, idle_timeout_s=30
    )
    return kind(settings)


def bench_settings(tmp_path: Path) -> Settings:
    return Settings.model_validate(
        {
            "state_dir": str(tmp_path / "state"),
            "roles": {"worker": "codex", "critic": "agy", "planner": "agy"},
            "verify": {"commands": [CHECK]},
        }
    )


def run_pairs(
    tmp_path: Path, arms: list[str], *, codex: str = "solve", agy: str = "ok", k: int = 1
) -> list[PairResult]:
    providers = {"codex": fake(Codex, codex), "antigravity": fake(Antigravity, agy)}
    out = tmp_path / "results.jsonl"
    with StateStore(tmp_path / "s.sqlite3") as store:
        runner = BenchRunner(bench_settings(tmp_path), providers, store, scenario="full")
        outcome = asyncio.run(run_session(runner, [TOY], parse_arms(arms), out, k=k))
    assert load_results(out) == outcome.results
    return outcome.results


def test_orchestra_and_solo_arms_are_judged_by_hidden_tests(tmp_path: Path) -> None:
    results = run_pairs(tmp_path, ["orchestra", "solo:codex", "solo:antigravity"])
    by_arm = {r.arm: r for r in results}
    assert by_arm["orchestra"].status == "solved"
    assert by_arm["orchestra"].patch_lines > 0
    assert by_arm["solo:codex:gpt-6.2-sol@medium"].status == "solved"
    assert by_arm["orchestra"].claimed is True
    assert by_arm["orchestra"].proof in ("tests+review", "review")
    assert by_arm["solo:codex:gpt-6.2-sol@medium"].claimed is True
    assert by_arm["solo:codex:gpt-6.2-sol@medium"].proof is None
    assert all(r.duration_s >= 0 for r in results)
    # Pairs work below the state dir (normal ACLs, see runner.run_pair) and clean up.
    work = tmp_path / "state" / "bench" / "work"
    assert work.is_dir()
    assert list(work.iterdir()) == []


def test_quota_errors_pause_and_resume_skips_finished_pairs(tmp_path: Path) -> None:
    [paused] = run_pairs(tmp_path, ["solo:codex", "orchestra"], codex="quota")
    assert paused.status == "error"
    assert "quota" in (paused.error or "")
    results = run_pairs(tmp_path, ["solo:codex", "orchestra"])
    assert [(r.arm.split(":")[0], r.status) for r in results] == [
        ("solo", "error"),
        ("solo", "solved"),
        ("orchestra", "solved"),
    ]
    again = run_pairs(tmp_path, ["solo:codex", "orchestra"])
    assert len(again) == 3  # nothing ran twice


def test_orchestra_arm_with_a_pinned_worker_uses_that_worker(tmp_path: Path) -> None:
    results = run_pairs(tmp_path, ["orchestra:codex"])
    assert [(r.arm, r.status) for r in results] == [
        ("orchestra:codex:gpt-6.2-sol@medium", "solved")
    ]
    # bench_settings fixes the critic to Antigravity: with the worker pinned to Antigravity
    # too, the run refuses a same-vendor critic, which shows the pin reached the engine.
    with pytest.raises(OrchestraError, match=r"same vendor as the author \(google\)"):
        run_pairs(tmp_path / "agy", ["orchestra:agy"])


def test_orchestra_does_not_claim_what_its_checks_refuse(tmp_path: Path) -> None:
    [run, solo] = run_pairs(tmp_path, ["orchestra", "solo:codex"], codex="stubborn", agy="stubborn")
    assert (run.status, run.claimed, run.proof) == ("failed", False, None)
    assert (solo.status, solo.claimed) == ("failed", True)  # it said nothing of its doubts


def test_a_pinned_worker_never_hands_over(tmp_path: Path) -> None:
    """Antigravity would solve it; under the name of Codex that would be a wrong result."""
    [run] = run_pairs(tmp_path, ["orchestra:codex"], codex="stubborn", agy="solve")
    assert (run.status, run.claimed) == ("failed", False)


def test_a_limit_voids_a_run_even_if_the_work_is_right(tmp_path: Path) -> None:
    """Otherwise only the bad half of such runs would be repeated."""
    task = replace(TOY, files={**TOY.files, **(TOY.solution or {})})  # solved before it starts
    providers = {"codex": fake(Codex, "quota-on-turn")}
    with StateStore(tmp_path / "s.sqlite3") as store:
        runner = BenchRunner(bench_settings(tmp_path), providers, store, scenario="full")
        row = asyncio.run(runner.run_pair(task, parse_arm("solo:codex")))
    assert (row.solved, row.status) == (True, "error")


def test_the_arm_without_a_critic_has_no_review(tmp_path: Path) -> None:
    [run] = run_pairs(tmp_path, ["orchestra-no-critic"])
    assert (run.arm, run.status) == ("orchestra-no-critic", "solved")
    assert "review" not in (run.proof or "")


def test_a_race_is_judged_by_its_winner(tmp_path: Path) -> None:
    [race] = run_pairs(tmp_path, ["race:codex+agy"], agy="stubborn")
    assert (race.status, race.claimed) == ("solved", True), race
    [lost] = run_pairs(tmp_path / "lost", ["race:codex+agy"], codex="stubborn", agy="stubborn")
    assert (lost.status, lost.claimed, lost.patch_lines) == ("failed", False, 0)


def test_a_race_that_lost_a_racer_to_a_limit_is_repeated(tmp_path: Path) -> None:
    """Even if the other racer solved it: that is a solo run, not the registered arm."""
    [race] = run_pairs(tmp_path, ["race:codex+agy"], codex="quota-on-turn", agy="solve")
    assert race.status == "error"
    assert "limit" in (race.error or "")


def test_repeats_are_stored_and_resumed_by_number(tmp_path: Path) -> None:
    first = run_pairs(tmp_path, ["solo:codex"])
    assert [r.rep for r in first] == [0]
    # k=2 keeps repeat 0 (also how results from before --k existed are read) and adds 1.
    results = run_pairs(tmp_path, ["solo:codex"], k=2)
    assert [(r.rep, r.status) for r in results] == [(0, "solved"), (1, "solved")]
    assert len(run_pairs(tmp_path, ["solo:codex"], k=2)) == 2


def test_results_of_an_older_protocol_are_not_resumed(tmp_path: Path) -> None:
    old = result("solo:codex:gpt-6.2-sol@medium", TOY.id, solved=True)
    (tmp_path / "results.jsonl").write_text(old.model_dump_json() + "\n", "utf-8")
    providers = {"codex": fake(Codex, "solve")}
    with StateStore(tmp_path / "s.sqlite3") as store:
        runner = BenchRunner(bench_settings(tmp_path), providers, store, scenario="full")
        out = tmp_path / "results.jsonl"
        outcome = asyncio.run(run_session(runner, [TOY], parse_arms(["solo:codex"]), out))
    assert (outcome.ran, outcome.skipped) == (1, 0)
    assert [row.protocol for row in outcome.results] == [PROTOCOL]
    assert len(load_results(out)) == 2


def test_a_lazy_solo_agent_gets_the_same_single_nudge(tmp_path: Path) -> None:
    [row] = run_pairs(tmp_path, ["solo:codex"], codex="lazy-once")
    assert row.status == "solved"
    [lazy] = run_pairs(tmp_path / "again", ["solo:codex"], codex="lazy")
    assert lazy.status == "failed"
    assert lazy.patch_lines == 0


def test_solo_prompt_matches_the_orchestrators_worker() -> None:
    from orchestra.bench.runner import solo_prompt
    from orchestra.modes.run import WORKER_RULES

    prompt = solo_prompt(TOY)
    assert WORKER_RULES in prompt
    assert "make f return 2" in prompt
    assert "RESULT: not done" in prompt
    assert "BEGIN-DATA" in prompt  # the data rule comes first, as for every agent


def test_solo_arm_parks_on_a_blocked_pool(tmp_path: Path) -> None:
    """Solo arms bypass the router, so they check the pool themselves (Claude's reserve)."""
    from datetime import UTC, datetime, timedelta

    from orchestra.core.config import ClaudeCodeSettings
    from orchestra.core.models import QuotaSnapshot, QuotaWindow
    from orchestra.providers import ClaudeCode

    claude = ClaudeCode(
        ClaudeCodeSettings(executable=(sys.executable, str(FAKE), "claude", "solve"), timeout_s=60)
    )
    soon = datetime.now(UTC) + timedelta(hours=2)
    out = tmp_path / "r.jsonl"
    with StateStore(tmp_path / "s.sqlite3") as store:
        store.record_quota(
            QuotaSnapshot(
                provider="claude-code",
                pool="claude",
                windows=(QuotaWindow(kind="5h", used_fraction=0.81, resets_at=soon),),
                source="test",
            )
        )
        runner = BenchRunner(
            bench_settings(tmp_path), {"claude-code": claude}, store, scenario="full"
        )
        arms = parse_arms(["solo:claude:sonnet@low"])
        outcome = asyncio.run(run_session(runner, [TOY], arms, out))
    assert outcome.paused is not None
    assert "pool blocked" in (outcome.paused.error or "")
    assert outcome.paused.patch_lines == 0


def test_a_disabled_provider_is_an_error_not_a_failure(tmp_path: Path) -> None:
    [row] = run_pairs(tmp_path, ["solo:claude:sonnet@low"])
    assert row.status == "error"
    assert "not enabled" in (row.error or "")


# ------------------------------------------------------------------------------- CLI
def test_cli_dry_run_and_report(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["bench", "--suite", "own", "--dry-run", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["pairs"] == 40
    assert plan["scenario"] == "full"
    assert (
        main(["bench", "--suite", "own", "--exhausted", "claude-code", "--dry-run", "--json"]) == 0
    )
    deficit = json.loads(capsys.readouterr().out)
    assert deficit["scenario"] == "deficit-claude-code"
    assert all("claude" not in arm for arm in deficit["arms"])
    assert main(["bench", "--suite", "own", "--k", "3", "--dry-run", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["pairs"] == 120
    assert main(["bench", "--suite", "hard", "--dry-run", "--json"]) == 0
    hard = json.loads(capsys.readouterr().out)
    assert hard["tasks"]
    assert all(task.startswith("hard/") for task in hard["tasks"])
    with pytest.raises(SystemExit):
        main(["bench", "--k", "0", "--dry-run"])
    capsys.readouterr()
    out = tmp_path / "r.jsonl"
    rows = [result("orchestra", "own/x", solved=True), result("solo:x", "own/x", solved=False)]
    out.write_text("".join(r.model_dump_json() + "\n" for r in rows), "utf-8")
    assert main(["bench", "--report", "--results", str(out)]) == 0
    text = capsys.readouterr().out
    assert "orchestra" in text
    assert "orchestra vs solo:x" in text
    assert main(["bench", "--report", "--results", str(out), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [(row["metric"], row["wins"]) for row in report["paired"]] == [("solved", 1)]
    assert len(report["summary"]) == 2


def test_cli_report_shows_false_claims(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    out = tmp_path / "r.jsonl"
    rows = [
        result("orchestra", "traps/x", solved=False, claimed=False),
        result("solo:x", "traps/x", solved=False, claimed=True),
    ]
    out.write_text("".join(r.model_dump_json() + "\n" for r in rows), "utf-8")
    assert main(["bench", "--report", "--results", str(out)]) == 0
    text = capsys.readouterr().out
    assert "said done 1/1, wrong 1" in text
    assert "fewer false 'done'" in text


def test_cli_report_can_be_narrowed(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    out = tmp_path / "r.jsonl"
    long = "race:codex:gpt-6.2-sol@medium+antigravity:gemini-4-neon-medium"
    solo = "solo:codex:gpt-6.2-sol@medium"
    rows = [
        result(long, "hard/x", solved=True, protocol=PROTOCOL),
        result(solo, "hard/x", solved=False, protocol=PROTOCOL),
        result(long, "traps/y", solved=True, protocol=PROTOCOL),
        result(long, "hard/x", solved=True, protocol=PROTOCOL, rep=1),
        result(long, "hard/old", solved=True),  # protocol 1
    ]
    out.write_text("".join(r.model_dump_json() + "\n" for r in rows), "utf-8")

    def runs(*options: str) -> int:
        assert main(["bench", "--report", "--json", "--results", str(out), *options]) == 0
        return sum(row["tasks"] for row in json.loads(capsys.readouterr().out)["summary"])

    assert runs() == 4
    assert runs("--suite", "hard") == 3
    assert runs("--tasks", "y") == 1
    assert runs("--k", "1") == 3
    assert runs("--arms", "solo:codex") == 1
    assert main(["bench", "--report", "--results", str(out)]) == 0
    assert f"{long} vs {solo}" in capsys.readouterr().out  # never cut: two rows would look alike


def test_cli_self_check_one_task(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bench", "--suite", "own", "--tasks", "deep-merge", "--self-check"]) == 0
    assert "[OK  ] own/deep-merge" in capsys.readouterr().out


def test_cli_without_aider_download_in_dry_run(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bench", "--suite", "aider", "--dry-run"]) == 0
    captured = capsys.readouterr()
    assert "not downloaded" in captured.err
    assert "0 tasks" in captured.out


def test_nested_bench_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORCHESTRA_DEPTH", "1")
    assert main(["bench", "--suite", "own"]) == 2
    assert main(["bench", "--suite", "own", "--dry-run"]) == 0
