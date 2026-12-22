"""The window's bridge: what the page may call, with fakes in place of agents (phase E)."""

from __future__ import annotations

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
        return found[0] if found and found[0]["status"] != "running" else None

    return wait_for(done)


def test_init_and_folders(host: Host, project: Path) -> None:
    bridge = Bridge(host, lang="ru")
    first = bridge.init()
    assert first["ok"]
    assert (first["lang"], first["project"]) == ("ru", None)
    assert first["kinds"] == ["ask", "council", "review", "fix", "feature"]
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


def test_diff_and_merge_through_the_bridge(host: Host, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    with service.open_store(Settings()) as store:
        run_id = finished_run(store, repo)
    bridge = Bridge(host, project=repo)
    shown = bridge.diff(run_id)
    assert "+x = 2" in shown["diff"]
    assert shown["full"].startswith("git diff ")
    check = bridge.merge_check(run_id)
    assert (check["into"], check["clean"]) == ("main", True)
    assert check["unproven"] is False
    assert not bridge.merge(run_id, "elsewhere", check["head"])["ok"]
    assert not bridge.merge(run_id, "main", "0" * 40)["ok"], "agreed to another commit"
    with service.open_store(Settings()) as store:
        store.set_meta(run_id, "proof", "none")
    assert bridge.merge_check(run_id)["unproven"] is True
    assert bridge.run_detail(run_id)["run"]["proof"] == "none"
    refused = bridge.merge(run_id, "main", check["head"])
    assert not refused["ok"], "nothing checked it: that needs its own yes"
    with service.open_store(Settings()) as store:
        store.set_meta(run_id, "proof", "review")
    merged = bridge.merge(run_id, "main", check["head"])
    assert merged["ok"]
    assert git(repo, "rev-parse", "--short", "HEAD") == merged["commit"]


def test_errors_never_escape(host: Host) -> None:
    def explode() -> dict[str, Any]:
        raise OrchestraError("nope \x1b[2J")

    safe = bridge_module._safe(explode)
    assert safe() == {"ok": False, "error": "nope "}
