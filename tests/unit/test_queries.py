"""Read-only questions with automatic routing and the pool status (application layer)."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from typing import Any

import pytest

from orchestra import autoroute, service
from orchestra.application import queries, status
from orchestra.core.config import Settings
from orchestra.core.env import DEPTH_VAR
from orchestra.core.errors import OrchestraError
from orchestra.core.models import QuotaSnapshot, QuotaWindow
from orchestra.core.state import StateStore
from orchestra.roles import RoleSpec
from orchestra.service import QuotaView


def test_empty_text_and_nesting_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(OrchestraError, match="empty prompt"):
        asyncio.run(queries.ask(Settings(), " ", tmp_path))
    with pytest.raises(OrchestraError, match="empty question"):
        asyncio.run(queries.council(Settings(), "", tmp_path))
    monkeypatch.setenv(DEPTH_VAR, "1")
    for call in (
        queries.ask(Settings(), "q", tmp_path),
        queries.council(Settings(), "q", tmp_path),
        queries.review(Settings(), tmp_path),
    ):
        with pytest.raises(OrchestraError, match="nested runs are refused"):
            asyncio.run(call)


def test_ask_is_read_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def routed(*_args: Any, **kwargs: Any) -> str:
        seen.update(kwargs)
        return "done"

    monkeypatch.setattr(service, "build_providers", lambda _settings: {})
    monkeypatch.setattr(autoroute, "run_routed", routed)
    assert asyncio.run(queries.ask(Settings(), " why? ", tmp_path, tier="quick")) == "done"
    assert (seen["prompt"], seen["access"], seen["tier"], seen["role_name"]) == (
        "why?",
        "read-only",
        "quick",
        "worker",
    )


def test_council_picks_members_and_a_synthesizer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    async def router(*_args: Any) -> str:
        return "router"

    async def council(
        _providers: Any, _store: Any, question: str, _cwd: Path, **kwargs: Any
    ) -> str:
        seen.update(kwargs, question=question)
        return "result"

    monkeypatch.setattr(service, "build_providers", lambda _settings: {})
    monkeypatch.setattr(autoroute, "make_router", router)
    monkeypatch.setattr(autoroute, "pick_members", lambda _r, size: [RoleSpec("codex")] * size)
    monkeypatch.setattr(autoroute, "pick_one", lambda _r, _name, **_kw: RoleSpec("claude-code"))
    monkeypatch.setattr(service, "council", council)
    assert asyncio.run(queries.council(Settings(), "q", tmp_path, size=1)) == "result"
    assert len(seen["members"]) == 2  # at least two voices
    assert seen["synthesizer"] == RoleSpec("claude-code")


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_review_needs_changes_and_sends_the_diff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "init")
    with pytest.raises(OrchestraError, match="nothing to review"):
        asyncio.run(queries.review(Settings(), tmp_path))

    seen: dict[str, Any] = {}

    async def router(*_args: Any) -> str:
        return "router"

    async def review(
        _providers: Any, _store: Any, diff: str, _cwd: Path, critics: Any, **_kw: Any
    ) -> str:
        seen.update(diff=diff, critics=critics)
        return "report"

    (tmp_path / "a.py").write_text("x = 2\n", encoding="utf-8")
    monkeypatch.setattr(service, "build_providers", lambda _settings: {})
    monkeypatch.setattr(autoroute, "make_router", router)
    monkeypatch.setattr(autoroute, "pick_one", lambda _r, _name, **_kw: RoleSpec("codex"))
    monkeypatch.setattr(service, "review", review)
    outcome = asyncio.run(queries.review(Settings(), tmp_path))
    assert (outcome.report, outcome.target) == ("report", "HEAD")
    assert "+x = 2" in seen["diff"]


def test_pool_status_judges_each_known_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = QuotaSnapshot(
        provider="codex",
        pool="ChatGPT",
        windows=(QuotaWindow(kind="5h", used_fraction=0.1),),
        source="test",
    )

    async def collect(_providers: Any, _store: Any) -> list[QuotaView]:
        return [QuotaView("codex", snapshot, fresh=True), QuotaView("copilot", None, fresh=False)]

    monkeypatch.setattr(service, "build_providers", lambda _settings: {})
    monkeypatch.setattr(service, "collect_quota", collect)
    rows = asyncio.run(status.pools(Settings()))
    assert rows[0].state is not None
    assert rows[0].state.pool == "ChatGPT"
    assert rows[1].state is None


def _init_repo(root: Path) -> None:
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")


def test_prepare_review_checks_nesting_diff_ref_and_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _init_repo(tmp_path)
    with pytest.raises(OrchestraError, match="nothing to review"):
        asyncio.run(queries.prepare_review(tmp_path))
    with pytest.raises(OrchestraError, match="invalid git ref"):
        asyncio.run(queries.prepare_review(tmp_path, base="bad ref"))

    # Made-up AWS-style key matching guard.diff_secrets.
    (tmp_path / "secret.py").write_text("KEY = 'AKIA" + "Q7RT2MXNB4WZ5KVJ'\n", encoding="utf-8")
    with pytest.raises(OrchestraError, match="not reviewed, nothing was sent"):
        asyncio.run(queries.prepare_review(tmp_path))

    monkeypatch.setenv(DEPTH_VAR, "1")
    with pytest.raises(OrchestraError, match="nested runs are refused"):
        asyncio.run(queries.prepare_review(tmp_path))


def test_run_council_for_and_run_review_for_use_supplied_run_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = StateStore(tmp_path / "state.sqlite3")
    monkeypatch.setenv(DEPTH_VAR, "1")
    with pytest.raises(OrchestraError, match="nested runs are refused"):
        asyncio.run(queries.run_council_for(Settings(), store, 1, "q", tmp_path))
    with pytest.raises(OrchestraError, match="nested runs are refused"):
        asyncio.run(
            queries.run_review_for(Settings(), store, 1, diff="+x = 2", target="HEAD", cwd=tmp_path)
        )
    monkeypatch.delenv(DEPTH_VAR, raising=False)

    run_id = store.start_run("council")
    seen: dict[str, Any] = {}

    async def router(*_args: Any) -> str:
        return "router"

    async def fake_council(_providers: Any, question: str, _cwd: Path, **kwargs: Any) -> str:
        seen.update(question=question, record=kwargs["record"])
        return "council-result"

    async def fake_review(
        _providers: Any, diff: str, _cwd: Path, critics: Any, **kwargs: Any
    ) -> str:
        seen.update(diff=diff, critics=critics, record=kwargs["record"])
        return "review-report"

    monkeypatch.setattr(service, "build_providers", lambda _settings: {})
    monkeypatch.setattr(autoroute, "make_router", router)
    monkeypatch.setattr(autoroute, "pick_members", lambda _r, size: [RoleSpec("codex")] * size)
    monkeypatch.setattr(autoroute, "pick_one", lambda _r, _name, **_kw: RoleSpec("claude-code"))
    monkeypatch.setattr(queries, "run_council", fake_council)
    monkeypatch.setattr(queries, "run_review", fake_review)

    assert asyncio.run(queries.run_council_for(Settings(), store, run_id, " q ", tmp_path)) == (
        "council-result"
    )
    assert seen["question"] == "q"
    assert [r.id for r in store.list_runs(limit=10)] == [run_id]

    outcome = asyncio.run(
        queries.run_review_for(
            Settings(), store, run_id, diff="+x = 2", target="HEAD", cwd=tmp_path
        )
    )
    assert (outcome.report, outcome.target) == ("review-report", "HEAD")
    assert [r.id for r in store.list_runs(limit=10)] == [run_id]
    store.close()
