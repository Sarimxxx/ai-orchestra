"""The window's bridge: what the page may call, with fakes in place of agents (phase E)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from orchestra import events, service
from orchestra.application.status import PoolStatus
from orchestra.autoroute import AutoRun
from orchestra.core.config import Settings
from orchestra.core.errors import OrchestraError
from orchestra.core.models import QuotaSnapshot, QuotaWindow
from orchestra.gui import bridge as bridge_module
from orchestra.gui.bridge import Bridge
from orchestra.gui.host import Host
from orchestra.modes.council import CouncilResult, MemberAnswer
from orchestra.modes.decisions import Confirmation
from orchestra.modes.review import CriticOutcome, MergedFinding, ReviewReport
from orchestra.modes.run import RunReport, StepLog
from orchestra.providers.base import TaskResult
from orchestra.roles import RoleSpec
from orchestra.routing.pools import PoolView
from orchestra.schemas import Answer, Finding, Review, Synthesis
from orchestra.service import QuotaView
from tests.unit.test_branches import finished_run, git

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def wait_for(condition: Callable[[], Any], timeout: float = 5.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.01)
    raise AssertionError("condition not met in time")


@pytest.fixture
def host() -> Iterator[Host]:
    started = Host(lambda _ids: None)
    started.start()
    yield started
    started.shutdown(timeout=2)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "proj"
    folder.mkdir()
    return folder


def finish(bridge: Bridge, op_id: str) -> dict[str, Any]:
    def done() -> dict[str, Any] | None:
        state = bridge.poll(0)
        found = [op for op in state["operations"] if op["id"] == op_id]
        if found and found[0]["status"] != "running":
            assert "result" not in found[0], "poll must not send full results"
            res = bridge.result(op_id)
            assert res["ok"], res
            return {**found[0], "result": res["result"], "error": res["error"]}
        return None

    return wait_for(done)


def test_init_and_folders(host: Host, project: Path) -> None:
    bridge = Bridge(host, lang="ru")
    first = bridge.init()
    assert first["ok"]
    assert (first["lang"], first["project"]) == ("ru", None)
    assert first["kinds"] == [
        "ask",
        "council",
        "review",
        "fix",
        "feature",
        "race",
        "escalate",
        "batch",
    ]
    assert first["tiers"] == ["quick", "standard"]
    assert first["max_parallel"] == 8
    assert any(m["name"] == "fix" and m["writes"] for m in first["modes"])
    assert bridge.choose_folder() == {"ok": False, "error": "no folder dialog in this window"}
    bridge._set_folder_picker(lambda: str(project))
    chosen = bridge.choose_folder()
    assert chosen["project"]["name"] == "proj"
    assert not chosen["project"]["git"]
    missing = bridge.open_folder(str(project / "nope"))
    assert not missing["ok"]
    assert "not a folder" in missing["error"]
    assert bridge.open_folder(str(project))["project"]["path"] == str(project.resolve())


def test_a_broken_project_file_shows_at_once(host: Host, project: Path) -> None:
    (project / ".orchestra.toml").write_text("[routing\n", encoding="utf-8")
    result = Bridge(host).open_folder(str(project))
    assert not result["ok"]


def test_pools(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = QuotaSnapshot(
        provider="codex",
        pool="ChatGPT",
        windows=(
            QuotaWindow(kind="5h", used_fraction=0.25, resets_at=NOW),
            QuotaWindow(kind="weekly"),
        ),
        observed_at=NOW,
        source="test",
    )
    rows = [
        PoolStatus(
            QuotaView("codex", snapshot, fresh=True, paid=("credits",)),
            PoolView("codex", "ChatGPT", "normal", "plenty left"),
        ),
        PoolStatus(QuotaView("copilot", None, fresh=False, error="no data yet"), None),
    ]

    async def pools(_settings: Settings) -> list[PoolStatus]:
        return rows

    monkeypatch.setattr(bridge_module.status, "pools", pools)
    result = Bridge(host).pools()
    first, second = result["pools"]
    assert (first["state"], first["paid"], first["windows"][0]["used"]) == (
        "normal",
        ["credits"],
        0.25,
    )
    assert first["windows"][1]["used"] is None
    assert (second["state"], second["error"], second["windows"]) == (None, "no data yet", [])


def test_history_and_run_detail(host: Host) -> None:
    with service.open_store(Settings()) as store:
        run_id = store.start_run("run:fix")
        store.set_meta(run_id, "task", "fix \x1b[31mred\x1b[0m bug")
        store.set_step(run_id, 0, "repro", "done", "ok")
        store.add_event(run_id, "step 1")
        store.finish_run(run_id, "done")
    bridge = Bridge(host)
    rows = bridge.history(10)["runs"]
    assert rows[0]["id"] == run_id
    assert rows[0]["task"] == "fix red bug"  # no escape codes reach the page
    detail = bridge.run_detail(run_id)["run"]
    assert (detail["status"], detail["task"]) == ("done", "fix red bug")
    assert detail["steps"][0]["kind"] == "repro"
    log = bridge.run_log(run_id)
    assert [line["text"] for line in log["lines"]] == ["step 1"]
    assert log["complete"]
    missing = bridge.run_detail(999)
    assert not missing["ok"]
    assert missing["error"].startswith("not found")


def test_start_needs_a_kind_a_project_and_text(host: Host, project: Path) -> None:
    bridge = Bridge(host)
    assert "unknown action" in bridge.start("delete")["error"]
    assert "choose a project folder" in bridge.start("ask", "hi")["error"]
    bridge.open_folder(str(project))
    assert "write a question" in bridge.start("ask", " ")["error"]
    assert "describe the task" in bridge.start("fix", "")["error"]


def role(name: str) -> RoleSpec:
    return RoleSpec(name).with_defaults()  # type: ignore[arg-type]


def ok_result(text: str = "the answer") -> TaskResult:
    return TaskResult(provider="codex", ok=True, text=text, model="gpt", warnings=("slow",))


def test_ask_council_and_review(host: Host, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def ask(_settings: Settings, prompt: str, cwd: Path) -> AutoRun:
        assert (prompt, cwd) == ("why?", project.resolve())
        return AutoRun(ok_result("because\x07"), None, ())  # type: ignore[arg-type]

    async def council(_settings: Settings, question: str, _cwd: Path) -> CouncilResult:
        answer = Answer(answer="yes", confidence="high", key_points=["k"], risks=[])
        failed = TaskResult(
            provider="antigravity", ok=False, text="", model=None, error_message="quota"
        )
        synthesis = Synthesis(agreements=["a"], disagreements=[], risks=["r"], recommendation="go")
        return CouncilResult(
            question,
            (
                MemberAnswer("A", role("codex"), ok_result(), answer),
                MemberAnswer("B", role("antigravity"), failed, None),
            ),
            role("claude-code"),
            synthesis,
        )

    async def review(_settings: Settings, _cwd: Path) -> Any:
        finding = Finding(
            severity="high", file="app.py", line=3, title="bug", detail="d", suggestion="s"
        )
        report = ReviewReport(
            (
                CriticOutcome(
                    role("codex"),
                    ok_result(),
                    Review(verdict="request-changes", summary="fix", findings=[finding]),
                ),
            ),
            (MergedFinding(finding, ("codex",)),),
        )
        return bridge_module.queries.ReviewOutcome(report, "HEAD")

    monkeypatch.setattr(bridge_module.queries, "ask", ask)
    monkeypatch.setattr(bridge_module.queries, "council", council)
    monkeypatch.setattr(bridge_module.queries, "review", review)
    bridge = Bridge(host, project=project)

    asked = finish(bridge, bridge.start("ask", "why?")["op"])
    assert asked["status"] == "done"
    assert asked["result"]["text"] == "because"
    assert asked["result"]["warnings"] == ["slow"]

    council_op = finish(bridge, bridge.start("council", "ok?")["op"])
    assert council_op["error"] is None
    answered = council_op["result"]
    assert [m["answer"] for m in answered["members"]] == ["yes", None]
    assert answered["members"][1]["error"] == "quota"
    assert answered["synthesis"]["recommendation"] == "go"

    reviewed = finish(bridge, bridge.start("review")["op"])
    assert reviewed["title"] == "review"
    assert reviewed["result"]["findings"][0]["where"] == "app.py:3"
    assert reviewed["result"]["critics"][0]["verdict"] == "request-changes"


@pytest.mark.parametrize(
    ("kind", "mode", "gate"), [("fix", "fix", False), ("feature", "auto", True)]
)
def test_a_run_asks_in_the_window(
    host: Host,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    kind: str,
    mode: str,
    gate: bool,
) -> None:
    seen: dict[str, Any] = {}

    async def run(
        _settings: Settings, mode_name: str, task: str, cwd: Path, *, hooks: Any
    ) -> RunReport:
        decider = hooks.deciding()
        seen.update(mode=mode_name, gate=decider.gates_plan, confirms=decider.confirms)
        publish = hooks.publisher()
        publish(events.RunStarted(41, f"run:{mode_name}"))
        publish(events.StepChanged(41, 0, "implement", "running"))
        allowed = await decider.confirm(Confirmation(41, "edit", "codex", str(cwd), "Edit?"))
        report = RunReport(41, mode_name, task, "done" if allowed else "cancelled")
        report.steps.append(StepLog("implement", "done", "edited"))
        report.branch, report.commit = "orchestra/41-x", "abc123"
        return report

    monkeypatch.setattr(bridge_module.app_runs, "run", run)
    bridge = Bridge(host, project=project)
    op_id = bridge.start(kind, "make it so", {"confirm": True, "plan": True})["op"]
    question = wait_for(lambda: bridge.poll(0)["questions"])[0]
    assert (question["action"], question["run"]) == ("edit", 41)
    assert bridge.answer(question["id"], "yes") == {"ok": True}
    assert not bridge.answer(question["id"], "yes")["ok"]  # closed already
    op = finish(bridge, op_id)
    assert seen == {"mode": mode, "gate": gate, "confirms": True}
    assert op["runs"] == [41]
    assert op["result"]["branch"] == "orchestra/41-x"
    assert op["result"]["steps"][0]["detail"] == "edited"
    kinds = [item["kind"] for item in bridge.poll(0)["events"]]
    assert "step" in kinds


def test_cancel(host: Host) -> None:
    bridge = Bridge(host)
    assert "no operation" in bridge.cancel("op9")["error"]


def test_unexpected_errors_are_reported(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_after: int) -> dict[str, Any]:
        raise ValueError("boom")

    monkeypatch.setattr(host, "poll", broken)
    assert Bridge(host).poll(0) == {"ok": False, "error": "ValueError: boom"}


def test_ready_is_reported_on_the_first_poll(host: Host) -> None:
    calls: list[int] = []
    bridge = Bridge(host, on_ready=lambda: calls.append(1))
    bridge.init()
    assert calls == []
    bridge.poll(0)
    bridge.poll(0)
    assert calls == [1]


def merging(bridge: Bridge, host: Host, runs: list[int], *answers: str) -> dict[str, Any]:
    """Start a merge, answer its cards in turn and return its result."""
    started = bridge.merge(runs)
    assert started["ok"], started
    seen: set[str] = set()
    for answer in answers:
        wait_for(lambda: {q["id"] for q in host.decider.questions()} - seen, 60)
        [card] = [q for q in host.decider.questions() if q["id"] not in seen]
        assert card["kind"] == "merge" and card["op"] == started["op"]
        seen.add(card["id"])
        assert bridge.answer(card["id"], answer)["ok"]
    wait_for(lambda: host.operation(started["op"]).status != "running", 60)
    return bridge.result(started["op"])


def test_diff_and_merge_through_the_bridge(host: Host, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    start = git(repo, "rev-parse", "HEAD")
    with service.open_store(Settings()) as store:
        run_id = finished_run(store, repo)
        store.set_meta(run_id, "proof", "none")
    bridge = Bridge(host, project=repo)
    shown = bridge.diff(run_id)
    assert "+x = 2" in shown["diff"]
    assert shown["full"].startswith("git diff ")
    assert bridge.run_detail(run_id)["run"]["proof"] == "none"
    for wrong in ([], "7", [True], [0], ["1"], [run_id] * 51, None):
        assert not bridge.merge(wrong)["ok"]  # type: ignore[arg-type]
    assert merging(bridge, host, [run_id], "no")["status"] == "cancelled"
    refused = merging(bridge, host, [run_id], "yes", "no")
    assert refused["result"]["commit"] is None, "nothing checked it: that needs its own yes"
    assert git(repo, "rev-parse", "HEAD") == start
    with service.open_store(Settings()) as store:
        store.set_meta(run_id, "proof", "tests")
    # the run had a test, the project has none: the merged code is not proven either
    merged = merging(bridge, host, [run_id], "yes", "yes")
    assert merged["status"] == "done" and merged["result"]["into"] == "main"
    assert git(repo, "rev-parse", "--short", "HEAD") == merged["result"]["commit"]
    again = bridge.merge([run_id])
    wait_for(lambda: host.operation(again["op"]).status != "running", 60)
    assert "merged already" in (host.operation(again["op"]).error or "")


def test_stopping_a_merge_at_its_question_changes_nothing(host: Host, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    start = git(repo, "rev-parse", "HEAD")
    with service.open_store(Settings()) as store:
        run_id = finished_run(store, repo)
    bridge = Bridge(host, project=repo)
    op = bridge.merge([run_id])["op"]
    wait_for(host.decider.questions, 60)
    assert bridge.cancel(op)["stopping"]
    wait_for(lambda: host.operation(op).status == "cancelled", 60)
    assert git(repo, "rev-parse", "HEAD") == start and not host.decider.questions()
    with service.open_store(Settings()) as store:
        assert store.list_runs(limit=1)[0].status == "cancelled"


def test_errors_never_escape(host: Host) -> None:
    def explode() -> dict[str, Any]:
        raise OrchestraError("nope \x1b[2J")

    safe = bridge_module._safe(explode)
    assert safe() == {"ok": False, "error": "nope "}


def test_pools_also_lists_race_agents(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = QuotaSnapshot(
        provider="codex",
        pool="ChatGPT",
        windows=(QuotaWindow(kind="5h", used_fraction=0.1, resets_at=NOW),),
        observed_at=NOW,
        source="test",
    )
    rows = [
        PoolStatus(
            QuotaView("codex", snapshot, fresh=True),
            PoolView("codex", "ChatGPT", "blocked", "limit reached"),
        ),
    ]

    async def pools(_settings: Settings) -> list[PoolStatus]:
        return rows

    monkeypatch.setattr(bridge_module.status, "pools", pools)
    result = Bridge(host).pools()
    assert result["ok"]
    assert "agents" in result
    assert result["pools"][0]["vendor"] == "openai"
    codex_agent = [a for a in result["agents"] if a["provider"] == "codex"]
    assert codex_agent and codex_agent[0]["vendor"] == "openai"
    assert codex_agent[0]["ready"] is False
    assert "limit reached" in codex_agent[0]["reason"]


def test_estimate_via_bridge(host: Host, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from orchestra import estimate as est_mod

    sample = est_mod.Estimate(
        "test",
        [est_mod.Line(est_mod.Call("worker", role("codex"), 1, 2), "codex", 0.05, 3, False)],
        [est_mod.PoolLine("codex", "codex", 0.05, 0.1, False, False, 0.2)],
        ("note 1",),
    )

    async def est_run(*_a: Any, **_kw: Any) -> est_mod.Estimate:
        return sample

    async def est_race(*_a: Any, **_kw: Any) -> est_mod.Estimate:
        return sample

    async def est_esc(*_a: Any, **_kw: Any) -> est_mod.Estimate:
        return sample

    async def est_batch(*_a: Any, **_kw: Any) -> est_mod.Estimate:
        return sample

    monkeypatch.setattr(bridge_module.app_runs, "estimate_run", est_run)
    monkeypatch.setattr(bridge_module.app_runs, "estimate_race", est_race)
    monkeypatch.setattr(bridge_module.app_runs, "estimate_escalation", est_esc)
    monkeypatch.setattr(bridge_module.app_runs, "estimate_batch", est_batch)

    bridge = Bridge(host, project=project)
    assert bridge.estimate("fix")["ok"]
    assert bridge.estimate("feature")["ok"]
    assert bridge.estimate("run", "", {"mode": "fix"})["ok"]
    assert bridge.estimate("race", "", {"mode": "auto", "racers": ["codex", "claude"]})["ok"]
    assert bridge.estimate("escalate", "", {"mode": "auto", "start": "standard"})["ok"]
    assert bridge.estimate("batch", "task one\ntask two", {"mode": "fix", "parallel": 2})["ok"]
    assert not bridge.estimate("race", "", {"mode": "auto", "racers": ["codex", "codex"]})["ok"]
    assert not bridge.estimate("batch", "  ", {"mode": "fix"})["ok"]
    assert not bridge.estimate("batch", "a", {"mode": "fix", "parallel": 9})["ok"]
    assert not bridge.estimate("unknown")["ok"]


def test_start_race_escalate_batch_and_validation(
    host: Host, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from orchestra import batch as batch_mod
    from orchestra import escalate as esc_mod
    from orchestra import race as race_mod
    from orchestra.application import races as races_mod

    async def fake_race(_s: Any, mode: str, task: str, _cwd: Path, racers: Any, **_kw: Any) -> Any:
        assert mode == "auto" and len(racers) == 2
        return race_mod.RaceReport(10, mode, task)

    async def fake_compare(_store: Any, race_id: int) -> Any:
        from orchestra.history import RunCost

        return races_mod.RaceView(
            race_id=race_id,
            mode="race:auto",
            status="done",
            task="t",
            winner_run_id=11,
            winner_branch="orchestra/11-x",
            decided_by="tests",
            reason="only passer",
            judge=None,
            previous_winner=None,
            previous_decided_by=None,
            racers=(
                races_mod.RacerView(
                    11,
                    "codex",
                    "done",
                    "tests",
                    0,
                    None,
                    1.0,
                    RunCost(),
                    (),
                    "orchestra/11-x",
                    "abc",
                    None,
                    True,
                    False,
                    False,
                ),
            ),
            excluded=(),
            notes=(),
            merged_run_id=None,
        )

    async def fake_esc(
        _s: Any, mode: str, task: str, _cwd: Path, *, start: str = "quick", **_kw: Any
    ) -> Any:
        assert start == "standard"
        return esc_mod.EscalationReport(20, mode, task, start="standard")

    async def fake_batch(
        _s: Any, tasks: Any, mode: str, _cwd: Path, *, parallel: int = 1, **_kw: Any
    ) -> Any:
        assert parallel == 2 and len(tasks) == 2
        return batch_mod.BatchReport(
            [batch_mod.TaskOutcome(1, tasks[0], "done"), batch_mod.TaskOutcome(2, tasks[1], "done")]
        )

    monkeypatch.setattr(bridge_module.app_runs, "run_race", fake_race)
    monkeypatch.setattr(bridge_module.races, "compare", fake_compare)
    monkeypatch.setattr(bridge_module.app_runs, "run_escalation", fake_esc)
    monkeypatch.setattr(bridge_module.app_runs, "run_batch", fake_batch)

    bridge = Bridge(host, project=project)
    # Invalid inputs
    assert not bridge.start("race", "task", {"racers": ["codex"]})["ok"]
    assert not bridge.start("race", "task", {"racers": ["codex", "codex"]})["ok"]
    assert not bridge.start("escalate", "task", {"start": "deep"})["ok"]
    assert not bridge.start("batch", "task one", {"parallel": 0})["ok"]
    assert not bridge.start("batch", "task one", {"parallel": True})["ok"]
    assert not bridge.start("batch", "   ", {"parallel": 1})["ok"]
    assert not bridge.start("fix", "task", "not-a-dict")["ok"]  # type: ignore[arg-type]

    r_op = finish(
        bridge, bridge.start("race", "do it", {"mode": "auto", "racers": ["codex", "claude"]})["op"]
    )
    assert r_op["result"]["type"] == "race"
    assert r_op["result"]["winner"] == 11

    e_op = finish(
        bridge, bridge.start("escalate", "do it", {"mode": "auto", "start": "standard"})["op"]
    )
    assert e_op["result"]["type"] == "escalate"

    b_op = finish(bridge, bridge.start("batch", "one\ntwo", {"mode": "fix", "parallel": 2})["op"])
    assert b_op["result"]["type"] == "batch"
    assert b_op["result"]["counts"]["done"] == 2


def test_resume_and_input_validation(
    host: Host, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with service.open_store(Settings()) as store:
        done_id = store.start_run("run:fix")
        store.set_meta(done_id, "mode", "fix")
        store.finish_run(done_id, "done")
        stopped_id = store.start_run("run:fix")
        store.set_meta(stopped_id, "mode", "fix")
        store.set_meta(stopped_id, "task", "fix it")
        store.set_meta(stopped_id, "cwd", str(project))
        store.finish_run(stopped_id, "failed")

    async def fake_resume(_s: Any, rid: int, **_kw: Any) -> RunReport:
        assert rid == stopped_id
        return RunReport(rid, "fix", "fix it", "done")

    monkeypatch.setattr(bridge_module.app_runs, "resume", fake_resume)
    bridge = Bridge(host, project=project)

    assert not bridge.resume(done_id)["ok"]
    assert not bridge.resume(True)["ok"]  # type: ignore[arg-type]
    assert not bridge.resume(-1)["ok"]
    assert not bridge.run_detail(True)["ok"]  # type: ignore[arg-type]
    assert not bridge.result(123)["ok"]  # type: ignore[arg-type]
    assert not bridge.result("op999")["ok"]
    assert not bridge.race_detail(True)["ok"]  # type: ignore[arg-type]
    assert not bridge.race_choose(1, -2)["ok"]
    assert not bridge.poll(True)["ok"]  # type: ignore[arg-type]
    assert not bridge.poll(-5)["ok"]

    assert bridge.history(10)["runs"][0]["resumable"] is True
    assert bridge.run_detail(stopped_id)["run"]["resumable"] is True
    resumed = finish(bridge, bridge.resume(stopped_id)["op"])
    assert resumed["status"] == "done"


def test_resume_uses_the_runs_own_project_and_stop_closes_it(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine, other = tmp_path / "mine", tmp_path / "other"
    for folder in (mine, other):
        folder.mkdir()
    off = "[providers.antigravity]\nenabled = false\n"
    (mine / ".orchestra.toml").write_text(off, encoding="utf-8")
    with service.open_store(Settings()) as store:
        run_id = store.start_run("run:fix")
        for key, value in {"mode": "fix", "task": "x", "cwd": str(mine)}.items():
            store.set_meta(run_id, key, value)
        store.finish_run(run_id, "failed")
    seen: list[Settings] = []

    async def resume(settings: Settings, rid: int, **_kw: Any) -> Any:
        with service.open_store(settings) as store:
            store.claim(rid)
        seen.append(settings)
        await asyncio.sleep(60)

    monkeypatch.setattr(bridge_module.app_runs, "resume", resume)
    bridge = Bridge(host, project=other)
    op = bridge.resume(run_id)["op"]
    wait_for(lambda: seen, 20)
    assert not seen[0].providers.antigravity.enabled
    assert "already" in bridge.resume(run_id)["error"] or "cannot" in bridge.resume(run_id)["error"]
    assert bridge.cancel(op)["ok"]
    wait_for(lambda: host.operation(op).status == "cancelled", 20)
    with service.open_store(Settings()) as store:
        assert store.run_status(run_id) == "cancelled"
