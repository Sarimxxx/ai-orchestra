"""The window's cards against the real run engine: fake agents, real git (phase E)."""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

import pytest

from orchestra import events
from orchestra.application import branches, monitoring
from orchestra.core.state import StateStore
from orchestra.gui import views
from orchestra.gui.host import Context, Host
from orchestra.modes.run import RunEngine
from orchestra.providers import Antigravity, Codex
from tests.unit.test_run import make, repo, settings  # noqa: F401 - repo is a fixture

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def wait_for(condition: Callable[[], Any], timeout: float = 60.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("condition not met in time")


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "s.sqlite3"


@pytest.fixture
def host(db: Path) -> Iterator[Host]:
    def cancel_runs(run_ids: Iterable[int]) -> None:
        with StateStore(db) as store:
            for run_id in run_ids:
                monitoring.request_cancel(store, run_id)

    started = Host(cancel_runs)
    started.start()
    yield started
    started.shutdown(timeout=5)


def submit(
    host: Host,
    tmp_path: Path,
    db: Path,
    repo_path: Path,
    mode: str,
    *,
    worker: str = "solve",
    confirms: bool = True,
) -> str:
    decider = host.decider.scoped(confirms=confirms, plan_gate=mode == "auto")

    async def work(ctx: Context) -> dict[str, Any]:
        providers = {"codex": make(Codex, worker), "antigravity": make(Antigravity, "ok")}
        with StateStore(db) as store:
            engine = RunEngine(
                settings(tmp_path),
                providers,
                store,
                decider=decider,
                on_event=events.Operation(ctx.on_event, ctx.operation_id).publish,
            )
            engine.cancel_poll_s = 0.05
            return views.run_report(await engine.run(mode, "make f return 2", repo_path))

    return host.submit(mode, "make f return 2", work)


def test_a_feature_run_answered_from_cards(
    host: Host,
    tmp_path: Path,
    db: Path,
    repo: Path,  # noqa: F811
) -> None:
    op_id = submit(host, tmp_path, db, repo, "auto")
    answered: list[str] = []

    def answer_next() -> bool:
        if host.operation(op_id).status != "running":
            return True
        for question in host.decider.questions():
            choice = "approve" if question["kind"] == "plan" else "yes"
            if host.decider.answer(question["id"], choice):
                answered.append(question.get("action", "plan"))
        return False

    wait_for(answer_next)
    op = host.operation(op_id)
    assert op.status == "done", op.result
    assert answered == ["plan", "edit", "verify", "commit"]
    assert op.result is not None
    assert op.result["commit"]
    kinds = {item["kind"] for item in host.poll(0)["events"]}
    assert {"run", "step", "activity", "finished"} <= kinds
    with StateStore(db) as store:
        head = asyncio.run(branches.merge_target(store, op.runs[0])).head
        sha = asyncio.run(branches.merge(store, op.runs[0], into="main", head=head))
    assert sha
    assert (repo / "app.py").read_text(encoding="utf-8").endswith("return 2\n")


def test_refusing_the_edit_ends_the_run_untouched(
    host: Host,
    tmp_path: Path,
    db: Path,
    repo: Path,  # noqa: F811
) -> None:
    op_id = submit(host, tmp_path, db, repo, "fix")
    question = wait_for(host.decider.questions)[0]
    assert question["action"] == "edit"
    assert host.decider.answer(question["id"], "no")
    wait_for(lambda: host.operation(op_id).status != "running")
    op = host.operation(op_id)
    assert op.result is not None
    assert op.result["commit"] is None
    assert op.result["status"] != "done"


def test_a_risky_change_gets_a_card_even_without_confirmations(
    host: Host,
    tmp_path: Path,
    db: Path,
    repo: Path,  # noqa: F811
) -> None:
    op_id = submit(host, tmp_path, db, repo, "fix", worker="plant-ci", confirms=False)
    [question] = wait_for(host.decider.questions)
    assert question["action"] == "risky"
    assert ".github/workflows/ci.yml" in question["question"]
    assert host.decider.answer(question["id"], "no")
    wait_for(lambda: host.operation(op_id).status != "running")
    result = host.operation(op_id).result
    assert result is not None and result["commit"] is None


def test_cancel_while_a_card_waits(
    host: Host,
    tmp_path: Path,
    db: Path,
    repo: Path,  # noqa: F811
) -> None:
    op_id = submit(host, tmp_path, db, repo, "fix")
    wait_for(host.decider.questions)
    assert host.cancel(op_id)
    wait_for(lambda: host.operation(op_id).status != "running")
    assert host.operation(op_id).status == "cancelled"
    assert host.decider.questions() == []
    with StateStore(db) as store:
        assert store.run_status(host.operation(op_id).runs[0]) == "cancelled"


def test_race_batch_and_resume_through_bridge(
    host: Host,
    tmp_path: Path,
    db: Path,
    repo: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orchestra import race as race_mod
    from orchestra import service
    from orchestra.application import runs as app_runs
    from orchestra.application.projects import Project
    from orchestra.gui.bridge import Bridge
    from orchestra.providers import ClaudeCode

    cfg = settings(tmp_path)
    monkeypatch.setattr(service, "open_store", lambda _s: StateStore(db))
    monkeypatch.setattr(
        service,
        "build_providers",
        lambda _s: {
            "codex": make(Codex, "plant-ci"),
            "claude-code": make(ClaudeCode, "solve"),
            "antigravity": make(Antigravity, "ok"),
        },
    )
    monkeypatch.setattr(Project, "settings", lambda _self, *_a, **_kw: cfg)
    bridge = Bridge(host, project=repo)

    # Race with confirms=False: risky card arrives with agent role & op
    op_id = bridge.start(
        "race",
        "make f return 2",
        {"mode": "auto", "racers": ["codex", "claude"], "confirm": False, "plan": False},
    )["op"]
    question = wait_for(lambda: bridge.poll(0)["questions"])[0]
    assert question["action"] == "risky"
    assert question["op"] == op_id
    assert "codex" in question["role"]
    assert bridge.answer(question["id"], "no")["ok"]

    def finished() -> dict[str, Any] | None:
        ops = [op for op in bridge.poll(0)["operations"] if op["id"] == op_id]
        return ops[0] if ops and ops[0]["status"] != "running" else None

    wait_for(finished)
    res = bridge.result(op_id)
    assert res["ok"], res
    race_data = res["result"]
    assert race_data["type"] == "race"
    assert len(race_data["racers"]) == 2
    detail = bridge.race_detail(race_data["race_id"])
    assert detail["ok"] and detail["race"]["race_id"] == race_data["race_id"]
    assert race_mod.current_racer() is None

    # Resume a refused fix run through bridge
    monkeypatch.setattr(
        service,
        "build_providers",
        lambda _s: {"codex": make(Codex, "solve"), "antigravity": make(Antigravity, "ok")},
    )
    fix_op = bridge.start("fix", "make f return 2", {"confirm": True, "plan": False})["op"]
    edit_q = wait_for(lambda: bridge.poll(0)["questions"])[0]
    assert bridge.answer(edit_q["id"], "no")["ok"]
    wait_for(lambda: host.operation(fix_op).status != "running")
    fix_run_id = host.operation(fix_op).runs[0]
    with StateStore(db) as store:
        assert app_runs.can_resume(store, fix_run_id) is True
    assert bridge.run_detail(fix_run_id)["run"]["resumable"] is True

    res_op = bridge.resume(fix_run_id, {"confirm": True})["op"]
    while host.operation(res_op).status == "running":
        for q in bridge.poll(0)["questions"]:
            bridge.answer(q["id"], "yes")
        time.sleep(0.02)
    assert host.operation(res_op).status == "done"
    assert bridge.run_detail(fix_run_id)["run"]["resumable"] is False


def test_batch_risky_card_through_bridge(
    host: Host,
    tmp_path: Path,
    db: Path,
    repo: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orchestra import service
    from orchestra.application.projects import Project
    from orchestra.gui.bridge import Bridge

    cfg = settings(tmp_path)
    monkeypatch.setattr(service, "open_store", lambda _s: StateStore(db))
    monkeypatch.setattr(
        service,
        "build_providers",
        lambda _s: {"codex": make(Codex, "plant-ci"), "antigravity": make(Antigravity, "ok")},
    )
    monkeypatch.setattr(Project, "settings", lambda _self, *_a, **_kw: cfg)
    bridge = Bridge(host, project=repo)
    b_op = bridge.start(
        "batch",
        "update ci workflow",
        {"mode": "fix", "parallel": 1, "confirm": False},
    )["op"]
    bq = wait_for(lambda: bridge.poll(0)["questions"])[0]
    assert bq["action"] == "risky"
    assert bq["task"] == 1
    assert "update ci workflow" in bq["task_title"]
    assert bridge.answer(bq["id"], "no")["ok"]
    wait_for(lambda: host.operation(b_op).status != "running")
