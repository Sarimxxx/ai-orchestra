"""Command-line entry point: ``orchestra``."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import shlex
import signal
import sys
import tempfile
from collections.abc import Callable, Generator, Sequence
from contextvars import ContextVar
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from typing import Any

from orchestra import (
    __version__,
    autoroute,
    batch,
    cleanup,
    escalate,
    estimate,
    guard,
    hints,
    history,
    i18n,
    race,
    roles,
    rules,
    runctl,
    service,
)
from orchestra.application import mergequeue, passport
from orchestra.application import runs as app_runs
from orchestra.application import status as app_status
from orchestra.application.projects import Project
from orchestra.bench import aider
from orchestra.bench.arms import DEFAULT_ARMS, Arm, parse_arms
from orchestra.bench.metrics import ArmSummary, PairedComparison, paired, summarize
from orchestra.bench.runner import BenchRunner, PairResult
from orchestra.bench.session import load_results, run_session, self_check
from orchestra.bench.tasks import HARD_DIR, TRAPS_DIR, BenchTask, load_own, select
from orchestra.core import config, owner, paths, progress, terminal
from orchestra.core.env import current_depth
from orchestra.core.errors import OrchestraError
from orchestra.core.state import RunSummary as StateRunSummary
from orchestra.core.state import StateStore
from orchestra.modes.council import CouncilResult
from orchestra.modes.pipelines import all_modes, get_mode
from orchestra.modes.review import ReviewReport, git_diff
from orchestra.modes.run import PlanDecision, RunReport
from orchestra.project import suggest as suggest_project
from orchestra.providers import ModelInfo, Provider, TaskRequest
from orchestra.providers.base import Access, as_dict
from orchestra.providers.claude_code import write_usage
from orchestra.providers.registry import PROVIDER_TYPES
from orchestra.routing.router import Router
from orchestra.routing.weights import model_weight
from orchestra.schemas import Plan
from orchestra.workspace import repo_root

_STATUS_MARK = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL", "info": "INFO"}


def _force_utf8(*streams: object) -> None:
    """Pipes on Windows default to the ANSI code page; we always speak UTF-8."""
    for stream in streams:
        if isinstance(stream, io.TextIOWrapper) and stream.encoding.lower() != "utf-8":
            stream.reconfigure(encoding="utf-8", errors="replace")


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError(f"expected a whole number of at least 1, got {text!r}")
    return value


def _build_parser() -> argparse.ArgumentParser:  # noqa: PLR0915 - one flat argparse spec
    parser = argparse.ArgumentParser(
        prog="orchestra",
        description="Use free or paid plans, local models or keys held by your agent CLI.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--profile", help="apply a profile (cheap, fast, max-quality, night-burn, …)"
    )
    parser.add_argument(
        "--strategy",
        choices=["balanced", "quality", "economy", "speed", "burn", "free-first"],
        help="routing strategy for this command",
    )
    parser.add_argument(
        "--lang",
        choices=["auto", *i18n.LANGS],
        default="auto",
        help=f"language of messages (default: auto from {i18n.LANG_VAR} or the system)",
    )
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    show_paths = commands.add_parser("paths", help="show configuration and state locations")
    show_paths.add_argument("--json", action="store_true", help="machine-readable output")

    doctor = commands.add_parser("doctor", help="check binaries, logins, quota and safety")
    doctor.add_argument(
        "--deep", action="store_true", help="also run the read-only canary (spends a little quota)"
    )
    doctor.add_argument(
        "--contracts",
        action="store_true",
        help="check zero-cost CLI output shapes against fixtures",
    )
    doctor.add_argument("--provider", action="append", choices=sorted(PROVIDER_TYPES))
    doctor.add_argument("--json", action="store_true")

    commands.add_parser("statusline", help="save Claude Code rate_limits from stdin")
    status = commands.add_parser("status", help="show quota of every pool")
    status.add_argument("--json", action="store_true")

    ask = commands.add_parser("ask", help="run one task (routed automatically by default)")
    ask.add_argument("--provider", default="auto", choices=["auto", *sorted(PROVIDER_TYPES)])
    ask.add_argument("--tier", choices=["quick", "standard", "deep"], help="task difficulty")
    ask.add_argument("--model")
    ask.add_argument("--effort")
    ask.add_argument(
        "--write", action="store_true", help="allow edits in --cwd (default: read-only)"
    )
    ask.add_argument("--cwd", type=Path, default=None, help="working directory (default: .)")
    ask.add_argument("--timeout", type=float, default=None, help="seconds")
    ask.add_argument("--json", action="store_true")
    ask.add_argument(
        "--estimate",
        action="store_true",
        help="show the agents it would call and their likely quota cost; call none",
    )
    ask.add_argument("prompt", nargs="*", help="the task; '-' or nothing reads stdin")

    council = commands.add_parser(
        "council", help="ask several agents independently, then synthesize (no debate)"
    )
    council.add_argument(
        "--members",
        default="auto",
        help="'auto' (distinct vendors chosen by the router) or roles provider[:model][@effort]",
    )
    council.add_argument(
        "--synthesizer", default="auto", help="role that compares the answers, 'auto' or 'none'"
    )
    council.add_argument("--size", type=int, default=2, help="members when --members auto")
    council.add_argument("--cwd", type=Path, default=None)
    council.add_argument("--json", action="store_true")
    council.add_argument(
        "--estimate",
        action="store_true",
        help="show the agents it would call and their likely quota cost; call none",
    )
    council.add_argument("question", nargs="*", help="'-' or nothing reads stdin")

    review = commands.add_parser("review", help="blind review of a diff by another vendor")
    source = review.add_mutually_exclusive_group()
    source.add_argument("--base", help="review <base>...HEAD (default: uncommitted vs HEAD)")
    source.add_argument("--staged", action="store_true", help="review staged changes")
    source.add_argument("--diff-file", type=Path, help="review a saved diff")
    review.add_argument("--critics", help="comma-separated roles (default: routed, other vendor)")
    review.add_argument(
        "--author",
        help="who wrote the change (claude/codex/agy); critics must be another vendor",
    )
    review.add_argument("--spec", help="what the change should do (text or @file)")
    review.add_argument("--test-log", type=Path, help="test output to give the critic")
    review.add_argument(
        "--fail-on",
        default="high",
        choices=["critical", "high", "medium", "low", "info"],
        help="exit 1 if a finding is at least this severe (default: high)",
    )
    review.add_argument("--cwd", type=Path, default=None)
    review.add_argument("--json", action="store_true")
    route = commands.add_parser("route", help="explain which agent the router would pick")
    route.add_argument(
        "--role",
        default="worker",
        choices=["planner", "worker", "critic", "scout", "synthesizer", "member"],
    )
    route.add_argument("--tier", choices=["quick", "standard", "deep"])
    route.add_argument("--author", help="exclude this vendor (as for critics)")
    route.add_argument("--json", action="store_true")

    models = commands.add_parser("models", help="live model catalogs with pools and weights")
    models.add_argument("--json", action="store_true")

    cfg = commands.add_parser("config", help="show the effective configuration")
    cfg.add_argument("--sources", action="store_true", help="show where each value came from")
    cfg.add_argument("--json", action="store_true")

    commands.add_parser("profiles", help="list built-in and user profiles")

    run = commands.add_parser("run", help="verify-first workflow in an isolated git worktree")
    _add_run_options(run)
    run.add_argument(
        "--confirm", action="store_true", help="ask before every edit and before the commit"
    )
    run.add_argument(
        "--approve-plan",
        action="store_true",
        help="show the plan and wait for yes, an edit or cancel before any file is changed; "
        "before each repair round you may add a note for the worker",
    )
    run.add_argument("--resume", type=int, metavar="RUN_ID", help="continue a stopped run")
    run.add_argument(
        "-t",
        "--task",
        dest="tasks",
        action="append",
        metavar="TEXT",
        help="one of several tasks (repeatable); each gets its own worktree and branch",
    )
    run.add_argument(
        "--parallel",
        type=_positive_int,
        metavar="N",
        help=f"run up to N tasks at once (1-{batch.MAX_PARALLEL}); use with --task",
    )
    run.add_argument(
        "--race",
        metavar="AGENTS",
        help="agents of different vendors solve the task at once, e.g. codex,claude-code; "
        "tests pick the winner, a blind judge breaks ties",
    )
    run.add_argument(
        "--escalate",
        action="store_true",
        help="start on a cheap tier and climb to standard, then deep, only when the tests "
        "fail; the next agent sees the failure log",
    )
    run.add_argument(
        "--escalate-from",
        choices=["quick", "standard"],
        default="quick",
        help="the tier --escalate starts on (default quick)",
    )
    run.add_argument(
        "--estimate",
        action="store_true",
        help="show the agents it would call and their likely quota cost; call none",
    )
    run.add_argument("task", nargs="*", help="what to do; '-' or nothing reads stdin")

    many = commands.add_parser(
        "batch", help="run every task of a file, each in its own worktree, N at a time"
    )
    many.add_argument(
        "file", type=Path, help="tasks: .toml with [[task]] tables, or one task per line"
    )
    _add_run_options(many)
    many.add_argument(
        "--estimate", action="store_true", help="estimate all tasks without running them"
    )
    many.add_argument(
        "--parallel",
        type=_positive_int,
        default=1,
        metavar="N",
        help=f"tasks at once (1-{batch.MAX_PARALLEL}, default 1)",
    )

    commands.add_parser("modes", help="list built-in and custom workflows")

    shared = commands.add_parser("rules", help="one set of project rules for every agent")
    rule_commands = shared.add_subparsers(dest="rules_command", metavar="<action>", required=True)
    sync = rule_commands.add_parser(
        "sync", help="keep AGENTS.md the source and make CLAUDE.md import it"
    )
    sync.add_argument("--cwd", type=Path, default=None, help="project (default: its git root)")
    sync.add_argument(
        "--check", action="store_true", help="change nothing; exit 1 if a sync is needed"
    )
    sync.add_argument(
        "--adopt", action="store_true", help="no AGENTS.md yet: move CLAUDE.md's text into it"
    )

    window = commands.add_parser(
        "app", help='open the window (needs: pip install "ai-orchestra[app]")'
    )
    window.add_argument("--cwd", type=Path, help="project folder to open (default: none)")
    window.add_argument(
        "--self-check",
        action="store_true",
        help="open the window hidden, check that its page reaches Python, and close it",
    )
    window.add_argument("--debug", action="store_true", help="allow the browser dev tools")

    server = commands.add_parser(
        "mcp",
        help='serve the MCP tools over stdio for a client (needs: pip install "ai-orchestra[mcp]")',
    )
    server.add_argument(
        "--cwd", type=Path, default=None, help="default project folder (default: current)"
    )

    past = commands.add_parser("history", help="past runs: status, agents, cost and branches")
    past.add_argument("run_id", nargs="?", type=_positive_int, help="show one run in detail")
    past.add_argument("--limit", type=_positive_int, default=20, help="runs to list")
    past.add_argument("--mode", help="only modes starting with this, e.g. run, ask, bench")
    past.add_argument("--json", action="store_true")

    passport_of = commands.add_parser(
        "report", help="a run's result passport in one file, for a pull request or a portfolio"
    )
    passport_of.add_argument("run_id", type=_positive_int, help="a run, a race or an escalation")
    passport_of.add_argument(
        "--format", choices=["md", "html"], help="default: by the name of --out, else md"
    )
    passport_of.add_argument(
        "--out", type=Path, metavar="FILE", help="write it here, not to stdout"
    )
    passport_of.add_argument("--force", action="store_true", help="overwrite an existing file")

    merging = commands.add_parser(
        "merge",
        help="merge finished runs one after another; the checks run on the merged code first",
    )
    merging.add_argument(
        "run_ids", nargs="+", type=_positive_int, metavar="RUN_ID", help="in this order"
    )
    merging.add_argument(
        "--check", action="store_true", help="only try the merges and the checks; merge nothing"
    )
    merging.add_argument(
        "--yes", action="store_true", help="merge without a question if the result is proven"
    )
    merging.add_argument(
        "--accept-unproven", action="store_true", help="with --yes: also a result nothing proves"
    )
    merging.add_argument(
        "--verify",
        action="append",
        metavar="CMD",
        help="verification command (repeatable), as for run",
    )
    merging.add_argument("--json", action="store_true", help="needs --check or --yes")

    logs = commands.add_parser("logs", help="a run's progress log (agents' steps included)")
    logs.add_argument("run_id", type=_positive_int)
    logs.add_argument(
        "-f", "--follow", action="store_true", help="keep printing new lines until the run ends"
    )
    logs.add_argument("--json", action="store_true", help="the log as JSON (not with --follow)")

    tidy = commands.add_parser(
        "clean", help="remove worktrees and branches of runs that finished long ago"
    )
    tidy.add_argument(
        "--older-than",
        type=float,
        default=7.0,
        metavar="DAYS",
        help="only runs that finished at least this many days ago (default 7)",
    )
    tidy.add_argument(
        "--branches",
        action="store_true",
        help="also delete branches of successful runs (they hold results you may still merge)",
    )
    tidy.add_argument("--yes", action="store_true", help="remove them; without it, only list")
    tidy.add_argument("--json", action="store_true")

    stop = commands.add_parser(
        "cancel", help="stop a running run and its agents; the worktree stays for --resume"
    )
    stop.add_argument("run_id", type=_positive_int)
    stop.add_argument(
        "--wait",
        type=float,
        default=runctl.DEFAULT_WAIT_S,
        metavar="S",
        help="seconds it may take to stop by itself before its process is killed "
        f"(default {runctl.DEFAULT_WAIT_S:g})",
    )
    stop.add_argument(
        "--force",
        action="store_true",
        help="kill the owner process even when it also runs other tasks (a batch)",
    )
    stop.add_argument("--json", action="store_true")

    bench = commands.add_parser(
        "bench", help="orchestrator vs single agents on tasks judged by hidden tests"
    )
    size = bench.add_mutually_exclusive_group()
    size.add_argument("--smoke", action="store_true", help="10 tasks, k=1 (the default)")
    size.add_argument("--full", action="store_true", help="every task of the suite")
    size.add_argument("--tasks", help="comma-separated task ids (own/x, aider/y or bare names)")
    bench.add_argument(
        "--suite", choices=["own", "hard", "traps", "aider", "all"], help="default: all"
    )
    bench.add_argument("--k", type=_positive_int, help="runs per task and arm (default 1)")
    bench.add_argument(
        "--arms",
        help="comma-separated: orchestra[:<role>], orchestra-no-critic[:<role>], "
        "race:<role>+<role>, solo:<role>; a role is <provider>[:model][@effort]",
    )
    bench.add_argument(
        "--exhausted",
        action="append",
        default=[],
        choices=sorted(set(PROVIDER_TYPES) - {"manual"}),
        help="deficit scenario: pretend this provider's quota is gone (repeatable)",
    )
    bench.add_argument("--results", type=Path, help="JSONL file (default: in the state dir)")
    bench.add_argument("--fresh", action="store_true", help="discard earlier results first")
    bench.add_argument("--dry-run", action="store_true", help="list the pairs; run nothing")
    bench.add_argument(
        "--self-check",
        action="store_true",
        help="no agents: each task must fail as given and pass with its reference solution; "
        "the fake solution of a trap must fail",
    )
    bench.add_argument(
        "--report",
        action="store_true",
        help="summarize existing results only; --suite, --tasks, --arms and --k narrow them",
    )
    bench.add_argument("--json", action="store_true")

    init = commands.add_parser("init", help="write a commented user config to start from")
    init.add_argument("--force", action="store_true", help="overwrite an existing config")
    init.add_argument(
        "--project",
        nargs="?",
        const=".",
        type=Path,
        metavar="FOLDER",
        help="show a [projects] table for a repository instead (checks, setup, files to copy)",
    )

    commands.add_parser(
        "setup",
        help="first-run wizard: config, checks, and what to install or sign in to",
    )
    return parser


def _add_run_options(parser: argparse.ArgumentParser) -> None:
    """Options shared by ``run`` and ``batch``."""
    parser.add_argument(
        "--mode",
        default="auto",
        help="auto, fix, refactor, test, docs, plan, research or a custom mode",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show steps, routed roles and checks; run nothing"
    )
    parser.add_argument(
        "--verify",
        action="append",
        metavar="CMD",
        help='verification command (repeatable), e.g. --verify "python -m pytest -q"',
    )
    parser.add_argument("--max-fixes", type=int, help="repair rounds after a failed check")
    parser.add_argument("--critic", choices=["always", "on-failure", "never"])
    parser.add_argument(
        "--no-handoff",
        action="store_true",
        help="keep a stuck worker; do not hand the task to an agent of another vendor",
    )
    parser.add_argument("--cwd", type=Path, default=None)
    parser.add_argument("--json", action="store_true")


def _project_dir(args: argparse.Namespace) -> Path | None:
    """Where the project file ``.orchestra.toml`` is read: ``--cwd`` when given, so the
    project the agents work in is also the project whose settings apply."""
    cwd: Path | None = getattr(args, "cwd", None)
    return cwd.resolve() if cwd is not None else None


def _loaded(args: argparse.Namespace) -> config.LoadedConfig:
    overrides = {"routing": {"strategy": args.strategy}} if args.strategy else None
    return config.load_config(profile=args.profile, overrides=overrides, cwd=_project_dir(args))


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _cmd_paths(args: argparse.Namespace) -> int:
    as_json = args.json
    settings = _loaded(args).settings
    info = {
        "config_files": [str(path) for path in config.config_files()],
        "state_dir": str(settings.resolved_state_dir()),
        "config_dir": str(paths.config_dir()),
    }
    if as_json:
        _print_json(info)
    else:
        print(f"config dir : {info['config_dir']}")
        print(f"state dir  : {info['state_dir']}")
        print("config files (applied in order):")
        for path in info["config_files"]:
            print(f"  - {path}")
    return 0


def _cmd_statusline(args: argparse.Namespace) -> int:
    path = _loaded(args).settings.providers.claude_code.usage_file
    if path is None:
        raise OrchestraError("set [providers.claude_code] usage_file in your user config")
    try:
        data = as_dict(json.load(sys.stdin))
        print(write_usage(path, as_dict(data.get("rate_limits"))))
    except (ValueError, OSError, OverflowError, RecursionError) as exc:
        raise OrchestraError(f"cannot update Claude usage_file: {exc}") from exc
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    providers = service.build_providers(_loaded(args).settings, only=args.provider)
    if not args.json:
        # The checks print only at the end; --deep runs a small task on every CLI and can
        # take minutes, so say that something is happening (stderr keeps stdout clean).
        names = ", ".join(providers) or "no providers"
        extra = " and a short read-only task on each (1-3 minutes)" if args.deep else ""
        print(f"checking {names}: binaries, versions, logins{extra}...", file=sys.stderr)
    checks = asyncio.run(service.doctor(providers, deep=args.deep, contracts=args.contracts))
    if args.json:
        _print_json([asdict(check) for check in checks])
    else:
        for check in checks:
            print(
                f"[{_STATUS_MARK[check.status]}] {check.provider:<12} {check.name:<10} "
                f"{check.detail}"
            )
        if not args.deep and not args.contracts:
            print("\nRun 'orchestra doctor --deep' to verify read-only mode with a canary.")
    return 1 if any(check.status == "fail" for check in checks) else 0


def _cmd_status(args: argparse.Namespace) -> int:
    found = asyncio.run(app_status.pools(_loaded(args).settings))
    if args.json:
        rows = []
        for v, state in ((row.view, row.state) for row in found):
            rows.append(
                {
                    "provider": v.provider,
                    "fresh": v.fresh,
                    "error": v.error,
                    "state": state.state if state else None,
                    "reason": state.reason if state else None,
                    "snapshot": v.snapshot.model_dump(mode="json") if v.snapshot else None,
                }
            )
        _print_json(rows)
        return 0
    for row in found:
        view, state = row.view, row.state
        if view.snapshot is None or state is None:
            print(f"{view.provider:<12} {view.error}")
            continue
        age = "" if view.fresh else f" (as of {service.humanize_ago(view.snapshot.observed_at)})"
        print(f"{view.provider:<12} [{state.state:<7}] {service.describe(view.snapshot)}{age}")
    return 0


def _read_prompt(words: Sequence[str]) -> str:
    if words and list(words) != ["-"]:
        return " ".join(words)
    if sys.stdin is None or sys.stdin.isatty():
        raise OrchestraError("no prompt: pass it as arguments or pipe it on stdin")
    return sys.stdin.read()


def _live_progress(args: argparse.Namespace) -> contextlib.AbstractContextManager[None]:
    """Agent steps on stderr while the CLIs work; ``--json`` runs stay quiet."""
    return progress.reporting(None if args.json else progress.StderrReporter())


def _say_routing(args: argparse.Namespace) -> None:
    """Quota checks before routing take seconds; say so instead of sitting silent."""
    if not args.json:
        print(i18n.t("routing"), file=sys.stderr)


def _hint(text: str | None, *, file: Any = None) -> None:
    """Print a "what to do" line after a failure (stdout unless ``file`` says otherwise)."""
    if text:
        print(i18n.t("hint", text=text), file=file or sys.stdout)


def _show_estimate(args: argparse.Namespace, found: estimate.Estimate) -> int:
    if args.json:
        _print_json(found.as_json())
    else:
        print("\n".join(estimate.render(found)))
        print(estimate.NOT_COUNTED)
    return 0


def _estimate_ask(args: argparse.Namespace) -> int:
    settings = _loaded(args).settings
    providers = service.build_providers(settings)
    _say_routing(args)
    with service.open_store(settings) as store:
        router = asyncio.run(autoroute.make_router(settings, providers, store, args.strategy))
        if args.provider == "auto":
            if args.model or args.effort:
                raise OrchestraError("--model/--effort need an explicit --provider")
            decision = router.decide("worker", args.tier)
            chosen = decision.chosen
            if chosen is None:
                raise autoroute.no_agent(decision)
            calls = [estimate.Call("worker", chosen.role, 1, 1)]
            # run_routed fails over once, to the best candidate on another pool
            backup = next(
                (
                    r
                    for r in decision.ranked
                    if (r.role.provider, r.pool) != (chosen.role.provider, chosen.pool)
                ),
                None,
            )
            if backup is not None:
                calls.append(estimate.Call("fallback", backup.role, 0, 1))
        else:
            role = roles.RoleSpec(args.provider, args.model, args.effort).with_defaults()
            calls = [estimate.Call("worker", role, 1, 1)]
        found = estimate.build("ask", calls, store, router.pools)
    return _show_estimate(args, found)


def _cmd_ask(args: argparse.Namespace) -> int:
    if args.estimate:
        return _estimate_ask(args)
    prompt = _read_prompt(args.prompt).strip()
    if not prompt:
        raise OrchestraError("empty prompt")
    settings = _loaded(args).settings
    cwd = (args.cwd or Path.cwd()).resolve()
    access: Access = "workspace-write" if args.write else "read-only"
    route_info: dict[str, Any] | None = None
    if args.provider == "auto":
        if args.model or args.effort:
            raise OrchestraError("--model/--effort need an explicit --provider")
        providers = service.build_providers(settings)
        _say_routing(args)
        with service.open_store(settings) as store, _live_progress(args):
            run = asyncio.run(
                autoroute.run_routed(
                    settings,
                    providers,
                    store,
                    prompt=prompt,
                    cwd=cwd,
                    role_name="worker",
                    tier=args.tier,
                    access=access,
                    timeout_s=args.timeout,
                    strategy=args.strategy,
                )
            )
        result = run.result
        route_info = {
            "tried": [str(choice.role) for choice in run.attempts],
            "strategy": run.decision.strategy,
            "tier": run.decision.tier,
        }
        if not args.json:
            print(
                i18n.t(
                    "routed",
                    tried=" -> ".join(route_info["tried"]),
                    tier=run.decision.tier,
                    strategy=run.decision.strategy,
                ),
                file=sys.stderr,
            )
    else:
        provider = service.build_providers(settings, only=[args.provider])[args.provider]
        request = TaskRequest(
            prompt=prompt,
            cwd=cwd,
            model=args.model,
            effort=args.effort,
            access=access,
            timeout_s=args.timeout,
        )
        with service.open_store(settings) as store, _live_progress(args):
            result = asyncio.run(service.ask(provider, request, store))
    if args.json:
        payload = asdict(result)
        payload["quota"] = [s.model_dump(mode="json") for s in result.quota]
        payload["route"] = route_info
        _print_json(payload)
    else:
        for warning in result.warnings:
            print(i18n.t("warning", text=warning), file=sys.stderr)
        if result.ok:
            print(result.text)
        else:
            print(
                i18n.t(
                    "agent_failed",
                    provider=result.provider,
                    kind=result.error,
                    message=result.error_message,
                ),
                file=sys.stderr,
            )
            _hint(hints.for_result(result), file=sys.stderr)
    return 0 if result.ok else 1


def _council_roles(
    router: Router, args: argparse.Namespace
) -> tuple[list[roles.RoleSpec], roles.RoleSpec | None, list[roles.RoleSpec]]:
    """Members, synthesizer, and who takes the place of a member that fails: nobody if the
    user named the members."""
    reserves: list[roles.RoleSpec] = []
    if args.members.strip().lower() == "auto":
        members, reserves = autoroute.pick_council(router, max(2, args.size))
    else:
        members = [member.with_defaults() for member in roles.parse_roles(args.members)]
    choice = args.synthesizer.strip().lower()
    if choice == "none":
        return members, None, reserves
    if choice == "auto":
        return members, autoroute.pick_one(router, "synthesizer"), reserves
    return members, roles.parse_role(args.synthesizer).with_defaults(), reserves


def _estimate_council(args: argparse.Namespace) -> int:
    settings = _loaded(args).settings
    providers = service.build_providers(settings)
    _say_routing(args)
    with service.open_store(settings) as store:
        router = asyncio.run(autoroute.make_router(settings, providers, store, args.strategy))
        members, synthesizer, _ = _council_roles(router, args)
        calls = [
            estimate.Call(f"member {number}", member, 1, 1)
            for number, member in enumerate(members, 1)
        ]
        if synthesizer is not None:
            calls.append(estimate.Call("synthesizer", synthesizer, 1, 1))
        found = estimate.build("council", calls, store, router.pools)
    return _show_estimate(args, found)


def _cmd_council(args: argparse.Namespace) -> int:
    if args.estimate:
        return _estimate_council(args)
    question = _read_prompt(args.question).strip()
    if not question:
        raise OrchestraError("empty question")
    settings = _loaded(args).settings
    providers = service.build_providers(settings)
    cwd = (args.cwd or Path.cwd()).resolve()

    async def go(store: StateStore) -> CouncilResult:
        router = await autoroute.make_router(settings, providers, store, args.strategy)
        members, synthesizer, reserves = _council_roles(router, args)
        return await service.council(
            providers,
            store,
            question,
            cwd,
            members=members,
            synthesizer=synthesizer,
            reserves=reserves,
        )

    _say_routing(args)
    with service.open_store(settings) as store, _live_progress(args):
        result = asyncio.run(go(store))
    if args.json:
        _print_json(
            {
                "question": result.question,
                "members": [
                    {
                        "label": m.label,
                        "role": str(m.role),
                        "ok": m.result.ok,
                        "error": m.result.error_message,
                        "answer": m.answer.model_dump() if m.answer else None,
                    }
                    for m in result.members
                ],
                "synthesizer": str(result.synthesizer) if result.synthesizer else None,
                "synthesis": result.synthesis.model_dump() if result.synthesis else None,
                "synthesis_error": result.synthesis_error,
            }
        )
    else:
        _print_council(result)
    return 0 if result.answered else 1


def _print_council(result: CouncilResult) -> None:
    for member in result.members:
        print(f"\n=== Answer {member.label} — {member.role}")
        if member.answer is None:
            print(
                i18n.t(
                    "member_failed",
                    kind=member.result.error,
                    message=member.result.error_message,
                )
            )
            _hint(hints.for_result(member.result))
            continue
        print(f"  confidence: {member.answer.confidence}")
        print(f"  {member.answer.answer}")
        for point in member.answer.key_points:
            print(f"   • {point}")
    if result.synthesis is not None:
        synthesis = result.synthesis
        print(f"\n=== Synthesis — {result.synthesizer}")
        for title, items in (
            ("Agreements", synthesis.agreements),
            ("Disagreements", synthesis.disagreements),
            ("Risks", synthesis.risks),
        ):
            print(f"{title}:")
            for item in items or ["—"]:
                print(f"   • {item}")
        print(f"Recommendation: {synthesis.recommendation}")
    elif result.synthesis_error:
        print(f"\n(synthesis skipped: {result.synthesis_error})")


def _read_spec(value: str | None) -> str | None:
    if value is None:
        return None
    if value.startswith("@"):
        return Path(value[1:]).read_text(encoding="utf-8")
    return value


def _cmd_review(args: argparse.Namespace) -> int:
    cwd = (args.cwd or Path.cwd()).resolve()
    if args.diff_file is not None:
        diff = args.diff_file.read_text(encoding="utf-8")
    else:
        diff = asyncio.run(git_diff(cwd, base=args.base, staged=args.staged))
    author_vendor = roles.parse_role(args.author).vendor if args.author else None
    settings = _loaded(args).settings
    providers = service.build_providers(settings)
    if args.critics:
        critics = [critic.with_defaults() for critic in roles.parse_roles(args.critics)]
    else:
        excluded = {author_vendor} if author_vendor else set()
        with service.open_store(settings) as store:
            router = asyncio.run(autoroute.make_router(settings, providers, store, args.strategy))
            critics = [autoroute.pick_one(router, "critic", exclude_vendors=excluded)]
    test_log = args.test_log.read_text(encoding="utf-8") if args.test_log else None
    with service.open_store(settings) as store:
        report = asyncio.run(
            service.review(
                providers,
                store,
                diff,
                cwd,
                critics,
                spec=_read_spec(args.spec),
                test_log=test_log,
                author_vendor=author_vendor,
                ask=None if args.json else _ask_yes,
            )
        )
    if args.json:
        _print_json(
            {
                "critics": [
                    {
                        "role": str(o.critic),
                        "ok": o.review is not None,
                        "error": o.result.error_message if o.review is None else None,
                        "verdict": o.review.verdict if o.review else None,
                        "summary": o.review.summary if o.review else None,
                    }
                    for o in report.outcomes
                ],
                "findings": [
                    {**item.finding.model_dump(), "critics": list(item.critics)}
                    for item in report.findings
                ],
                "unseen": list(report.unseen),
            }
        )
    else:
        _print_review(report)
    if not any(outcome.review is not None for outcome in report.outcomes):
        return 2
    return 1 if report.blocks_at(args.fail_on) else 0


def _print_review(report: ReviewReport) -> None:
    for outcome in report.outcomes:
        if outcome.review is None:
            failed = i18n.t(
                "member_failed", kind=outcome.result.error, message=outcome.result.error_message
            )
            print(f"[{outcome.critic}] {failed.strip()}")
            _hint(hints.for_result(outcome.result))
        else:
            print(f"[{outcome.critic}] {outcome.review.verdict}: {outcome.review.summary}")
    if report.unseen:
        print(i18n.t("lock_files_unseen", names=", ".join(map(guard.visible, report.unseen))))
    if not report.findings:
        print("\nNo findings.")
        return
    print()
    for item in report.findings:
        finding = item.finding
        where = f"{finding.file}:{finding.line}" if finding.file else "(general)"
        agreed = f"  [agreed by {len(item.critics)}]" if len(item.critics) > 1 else ""
        print(f"{finding.severity.upper():<8} {where}  {finding.title}{agreed}")
        print(f"         {finding.detail}")
        print(f"         fix: {finding.suggestion}")


def _cmd_route(args: argparse.Namespace) -> int:
    settings = _loaded(args).settings
    providers = service.build_providers(settings)
    exclude = {roles.parse_role(args.author).vendor} if args.author else set()
    with service.open_store(settings) as store:
        router = asyncio.run(autoroute.make_router(settings, providers, store, args.strategy))
        decision = router.decide(args.role, args.tier, exclude_vendors=exclude)
    if args.json:
        _print_json(
            {
                "role": decision.role_name,
                "tier": decision.tier,
                "strategy": decision.strategy,
                "explicit": decision.explicit,
                "ranked": [
                    {
                        "role": str(r.role),
                        "pool": r.pool,
                        "state": r.state,
                        "score": r.score,
                        "reasons": list(r.reasons),
                    }
                    for r in decision.ranked
                ],
                "excluded": [{"role": str(role), "reason": why} for role, why in decision.excluded],
            }
        )
        return 0 if decision.chosen else 1
    print(
        f"role {decision.role_name} · tier {decision.tier} · strategy {decision.strategy}"
        + (" · fixed by [roles]" if decision.explicit else "")
    )
    for index, ranked in enumerate(decision.ranked):
        mark = "→" if index == 0 else " "
        print(f" {mark} {ranked.score:>6.2f}  {ranked.role}  [{ranked.pool}: {ranked.state}]")
        print(f"            {'; '.join(ranked.reasons)}")
    for role, why in decision.excluded:
        print(f"   ✗ {role}: {why}")
    return 0 if decision.chosen else 1


def _cmd_models(args: argparse.Namespace) -> int:
    settings = _loaded(args).settings
    providers = service.build_providers(settings)

    async def gather() -> list[tuple[str, list[ModelInfo] | str]]:
        async def one(provider: Provider) -> tuple[str, list[ModelInfo] | str]:
            try:
                return provider.name, await provider.catalog()
            except OrchestraError as exc:
                return provider.name, str(exc)

        return list(await asyncio.gather(*(one(p) for p in providers.values())))

    catalogs = asyncio.run(gather())
    rows: list[dict[str, Any]] = []
    for name, models in catalogs:
        if isinstance(models, str):
            rows.append({"provider": name, "error": models})
            continue
        for model in models:
            effort = model.default_effort or (model.efforts[0] if model.efforts else None)
            rows.append(
                {
                    "provider": name,
                    "model": model.id,
                    "label": model.label,
                    "pool": model.pool,
                    "efforts": list(model.efforts),
                    "weight": round(model_weight(model.id, effort, settings.routing.weights), 3),
                }
            )
    if args.json:
        _print_json(rows)
        return 0
    for row in rows:
        if "error" in row:
            print(f"{row['provider']:<12} error: {row['error']}")
        else:
            efforts = ",".join(row["efforts"]) or "-"
            print(
                f"{row['provider']:<12} {row['model']:<32} pool={row['pool']:<22} "
                f"weight={row['weight']:<6} efforts={efforts}"
            )
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    loaded = _loaded(args)
    data = loaded.settings.model_dump(mode="json")
    if args.json:
        _print_json(
            {
                "profile": loaded.profile,
                "files": [str(f) for f in loaded.files],
                "settings": data,
                "sources": loaded.sources if args.sources else None,
            }
        )
        return 0
    print(f"profile: {loaded.profile or '(none)'}")
    print("files:   " + (", ".join(str(f) for f in loaded.files) or "(defaults only)"))
    for key, value in sorted(config.flatten(data).items()):
        source = f"   [{loaded.sources.get(key, 'default')}]" if args.sources else ""
        print(f"  {key} = {json.dumps(value, ensure_ascii=False)}{source}")
    return 0


def _cmd_profiles(args: argparse.Namespace) -> int:
    loaded = _loaded(args)
    for name, layer in config.BUILTIN_PROFILES.items():
        print(f"  {name:<12} (built-in)  {json.dumps(layer)}")
    for name, layer in loaded.settings.profiles.items():
        print(f"  {name:<12} (user)      {json.dumps(layer)}")
    return 0


INIT_TEMPLATE = """\
# ai-orchestra user configuration — see `orchestra config --sources` for what is active.
# Everything is optional; delete what you do not need.

# profile = "cheap"            # default profile: cheap | fast | max-quality | night-burn | yours

[routing]
strategy = "balanced"          # balanced | quality | economy | speed | burn | free-first
claude_reserve = 0.40          # share of Claude's 5-hour window kept for you
codex_reserve = 0.40           # the same for Codex (shared with your ChatGPT)
# block_at = 0.95              # pool counts as exhausted at this used fraction
# save_at = 0.75               # ... and is spared from this fraction on
# measure_cost = true          # learn real cost per model from quota deltas

[routing.role_tiers]           # difficulty used when a role is "auto"
planner = "deep"
worker = "standard"
critic = "standard"
scout = "quick"
synthesizer = "standard"

# [routing.tiers]              # candidates per tier, best first: provider[:model][@effort]
# standard = ["codex:gpt-6.2-sol@medium", "agy:gemini-4-neon-medium", "claude:sonnet@medium"]

# [routing.weights]            # relative cost overrides per model id
# "gpt-6.3-astra" = 1.0

[roles]                        # "auto" or a fixed provider[:model][@effort]
planner = "auto"
worker = "auto"
critic = "auto"                # always from a different vendor than the author
scout = "auto"
synthesizer = "auto"

# [profiles.exam-week]         # your own profile: any of the tables above
# routing = { strategy = "economy", claude_reserve = 0.6 }

# [providers.claude_code]
# blocked_models = ["fable"]   # models billed outside your plan (user file only)
# allow_paid = false           # true lets this CLI spend paid credits (any provider)

# [providers.copilot]
# max_ai_credits = 3           # hard ceiling per task; counts the plan's credits too

# [providers.antigravity]
# plan = "free"                # free | paid | local | key — agy cannot report it (user file only)
# budget = 0.5                 # share of each quota window ai-orchestra may use (user file only)
"""


def _run_overrides(args: argparse.Namespace) -> dict[str, Any]:
    verify: dict[str, Any] = {}
    if args.verify:
        verify["commands"] = [split_command(command) for command in args.verify]
    if args.max_fixes is not None:
        verify["max_fixes"] = args.max_fixes
    if args.critic:
        verify["critic"] = args.critic
    if args.no_handoff:
        verify["handoff"] = False
    overrides: dict[str, Any] = {"verify": verify} if verify else {}
    if args.strategy:
        overrides["routing"] = {"strategy": args.strategy}
    return overrides


def split_command(command: str, *, windows: bool = sys.platform == "win32") -> list[str]:
    """Split a command line the way the user typed it on this platform (quotes removed)."""
    if not windows:
        return shlex.split(command)
    parts = shlex.split(command, posix=False)
    return [part[1:-1] if len(part) > 1 and part[0] == part[-1] == '"' else part for part in parts]


def _ask_yes(question: str) -> bool:
    if sys.stdin is None or not sys.stdin.isatty():
        print(i18n.t("yes_no", question=question) + i18n.t("no_terminal"), file=sys.stderr)
        return False
    print(i18n.t("yes_no", question=question), end="", file=sys.stderr, flush=True)
    answer = input("").strip().lower()
    return answer in ("y", "yes", "д", "да")


#: No cut: the person approves exactly what the worker will get, so nothing is hidden.
_WHOLE = 1_000_000


def _render_plan(plan: Plan) -> list[str]:
    """The whole plan as the gate shows it. An agent wrote it after reading the
    repository, so every field is cleaned (no escape sequences, control or bidi
    characters that could hide a step or fake the prompt) but never shortened: the
    worker gets the full plan, so the person must see all of it."""

    def safe(text: str) -> str:
        return progress.clean(text, _WHOLE)

    lines = [i18n.t("plan_title", summary=safe(plan.summary))]
    for number, step in enumerate(plan.steps, 1):
        files = ", ".join(safe(name) for name in step.files) or "—"
        lines.append(f"  {number}. {safe(step.title)} ({files})")
        # only real line breaks: a bare \r must not start a fake line
        details = [safe(line) for line in step.details.strip().split("\n")]
        lines += [f"     {line}" for line in details if line]
    if plan.tests:
        lines.append(i18n.t("plan_tests", items=safe("; ".join(plan.tests))))
    if plan.risks:
        lines.append(i18n.t("plan_risks", items=safe("; ".join(plan.risks))))
    return lines


def _ask_plan(plan: Plan) -> PlanDecision:
    """The ``--approve-plan`` gate on the terminal; no terminal means no approval."""
    print("\n" + "\n".join(_render_plan(plan)), file=sys.stderr)
    if sys.stdin is None or not sys.stdin.isatty():
        print(i18n.t("plan_no_terminal"), file=sys.stderr)
        return PlanDecision("cancel")
    while True:
        answer = input(i18n.t("plan_ask")).strip().lower()
        if answer in ("y", "yes", "д", "да"):
            return PlanDecision("approve")
        if answer in ("n", "no", "н", "нет", "c", "cancel", "отмена"):
            return PlanDecision("cancel")
        note = input(i18n.t("plan_edit")).strip() if answer in ("e", "edit", "п", "правка") else ""
        if note:
            return PlanDecision("revise", note)


def _ask_repair_note(round_no: int, limit: int) -> str:
    if sys.stdin is None or not sys.stdin.isatty():
        return ""
    return input(i18n.t("repair_note", round=round_no, limit=limit)).strip()


def _estimate_run(args: argparse.Namespace, settings: config.Settings) -> int:
    if args.resume is not None:
        raise OrchestraError("--estimate plans a new run; it cannot be combined with --resume")
    get_mode(settings, args.mode)
    _say_routing(args)
    found = asyncio.run(app_runs.estimate_run(settings, args.mode, strategy=args.strategy))
    return _show_estimate(args, found)


def _estimate_multi(
    args: argparse.Namespace, settings: config.Settings, racers: Sequence[roles.RoleSpec] = ()
) -> int:
    _say_routing(args)
    if racers:
        work = app_runs.estimate_race(settings, args.mode, racers, strategy=args.strategy)
    else:
        work = app_runs.estimate_escalation(
            settings, args.mode, start=args.escalate_from, strategy=args.strategy
        )
    return _show_estimate(args, asyncio.run(work))


def _project(args: argparse.Namespace) -> Project:
    """The project of a run-like command: ``--cwd`` or the current directory."""
    return Project.at(args.cwd, profile=args.profile)


def _hooks(
    args: argparse.Namespace, emit: Callable[[str], None], *, alone: bool = True
) -> app_runs.Hooks:
    """How a person takes part on this terminal (``--confirm``, ``--approve-plan``).

    Risky changes are asked about even without those flags, but only by a run that is
    ``alone`` (racers would ask over each other) and not into ``--json`` output."""
    asks_risky = alone and not getattr(args, "json", False)
    return app_runs.Hooks(
        emit=emit,
        confirm=_ask_yes if getattr(args, "confirm", False) else None,
        risky=_ask_yes if asks_risky else None,
        approve_plan=_ask_plan if getattr(args, "approve_plan", False) else None,
        repair_note=_ask_repair_note if getattr(args, "approve_plan", False) else None,
        task_scope=_tagged,
    )


def _cmd_run(args: argparse.Namespace) -> int:
    project = _project(args)
    settings = project.settings(_run_overrides(args))
    if args.race and args.escalate:
        raise OrchestraError("--race cannot be combined with --escalate")
    if args.race:
        return _run_race(args, settings, project)
    if args.escalate:
        return _run_escalate(args, settings, project)
    if args.tasks or args.parallel is not None:
        return _run_many(args, settings, _run_tasks(args), project)
    if args.estimate:
        return _estimate_run(args, settings)
    if args.approve_plan and args.resume is None:
        app_runs.check_plan_step(settings, args.mode)

    def emit(line: str) -> None:
        if not args.json:
            print(line, file=sys.stderr)

    hooks = _hooks(args, emit)
    with _live_progress(args):
        if args.resume is not None:
            report = asyncio.run(
                app_runs.resume(settings, args.resume, hooks=hooks, strategy=args.strategy)
            )
        else:
            task = _read_prompt(args.task)
            report = asyncio.run(
                app_runs.run(
                    settings,
                    args.mode,
                    task,
                    project.root,
                    hooks=hooks,
                    strategy=args.strategy,
                    dry_run=args.dry_run,
                )
            )
    if args.json:
        _print_json(
            {
                "run_id": report.run_id,
                "mode": report.mode,
                "status": report.status,
                "roles": report.roles,
                "branch": report.branch,
                "worktree": report.worktree,
                "commit": report.commit,
                "proof": report.proof,
                "risks": report.risks,
                "held": report.held,
                "notes": report.notes,
                "steps": [asdict(step) for step in report.steps],
                "plan": report.plan.model_dump() if report.plan else None,
                "research": report.research.model_dump() if report.research else None,
                "verification": {
                    "passed": report.verification.proven,
                    "outcome": report.verification.outcome,
                    "commands": list(report.verification.commands),
                }
                if report.verification
                else None,
                "findings": [item.finding.model_dump() for item in report.review.findings]
                if report.review
                else [],
            }
        )
    else:
        _print_run(report)
    return 0 if report.status in ("done", "dry-run") else 1


def _run_tasks(args: argparse.Namespace) -> list[batch.BatchTask]:
    """``run --task A --task B [--parallel N]``: the tasks, each one a separate run."""
    for flag, used in (
        ("--resume", args.resume is not None),
        ("--confirm", args.confirm),
        ("--approve-plan", args.approve_plan),
    ):
        if used:
            raise OrchestraError(f"{flag} works with one task; it cannot be combined with --task")
    texts = [text.strip() for text in args.tasks or []]
    if args.task:
        texts.append(" ".join(args.task).strip())
    tasks = [batch.BatchTask(text) for text in texts if text]
    if not tasks:
        raise OrchestraError('--parallel needs tasks: --task "first" --task "second"')
    return tasks


def _run_race(args: argparse.Namespace, settings: config.Settings, project: Project) -> int:
    for flag, used in (
        ("--resume", args.resume is not None),
        ("--confirm", args.confirm),
        ("--task/--parallel", bool(args.tasks) or args.parallel is not None),
    ):
        if used:
            raise OrchestraError(f"--race cannot be combined with {flag}")
    racers = roles.parse_roles(args.race)
    race.check_racers(racers)
    if args.estimate:
        return _estimate_multi(args, settings, racers)
    if args.approve_plan:
        app_runs.check_plan_step(settings, args.mode)
    task = _read_prompt(args.task)

    def emit(line: str) -> None:
        if not args.json:
            print(_task_tag.get() + line, file=sys.stderr)

    with _live_progress(args):
        found = asyncio.run(
            app_runs.run_race(
                settings,
                args.mode,
                task,
                project.root,
                racers,
                hooks=_hooks(args, emit, alone=False),
                strategy=args.strategy,
                dry_run=args.dry_run,
            )
        )
    if args.json:
        _print_json(_race_json(found))
    else:
        _print_race(found)
    return 0 if found.status in ("done", "dry-run") else 1


def _run_escalate(args: argparse.Namespace, settings: config.Settings, project: Project) -> int:
    for flag, used in (
        ("--resume", args.resume is not None),
        ("--confirm", args.confirm),
        ("--task/--parallel", bool(args.tasks) or args.parallel is not None),
    ):
        if used:
            raise OrchestraError(f"--escalate cannot be combined with {flag}")
    if args.estimate:
        return _estimate_multi(args, settings)
    if args.approve_plan:
        app_runs.check_plan_step(settings, args.mode)
    task = _read_prompt(args.task)

    def emit(line: str) -> None:
        if not args.json:
            print(line, file=sys.stderr)

    with _live_progress(args):
        found = asyncio.run(
            app_runs.run_escalation(
                settings,
                args.mode,
                task,
                project.root,
                start=args.escalate_from,
                hooks=_hooks(args, emit),
                strategy=args.strategy,
                dry_run=args.dry_run,
            )
        )
    if args.json:
        _print_json(_escalation_json(found))
    else:
        _print_escalation(found)
    return 0 if found.status in ("done", "dry-run") else 1


def _escalation_json(found: escalate.EscalationReport) -> dict[str, Any]:
    winner = found.winner
    return {
        "escalation_id": found.escalation_id,
        "mode": found.mode,
        "start": found.start,
        "status": found.status,
        "winner": winner.report.run_id if winner and winner.report else None,
        "tier": winner.tier if winner else None,
        "notes": found.notes,
        "rungs": [
            {
                "tier": rung.tier,
                "worker": str(rung.worker) if rung.worker else None,
                "status": rung.status,
                "run_id": rung.report.run_id if rung.report else None,
                "branch": rung.report.branch if rung.report else None,
                "commit": rung.report.commit if rung.report else None,
                "proof": rung.report.proof if rung.report else None,
                "skipped": rung.skipped or None,
                "error": rung.error or None,
            }
            for rung in found.rungs
        ],
    }


def _print_escalation(found: escalate.EscalationReport) -> None:
    title = (
        f"escalation {found.escalation_id}" if found.escalation_id is not None else "dry escalation"
    )
    print(f"\n=== {title} · mode {found.mode} · from {found.start} · {found.status.upper()}")
    for rung in found.rungs:
        mark = "OK  " if rung.passed else "    "
        worker = str(rung.worker) if rung.worker else "—"
        print(f"  {mark}{rung.tier:<9} {worker:<32} {rung.status}")
        if rung.report and rung.report.branch:
            print(f"       branch {rung.report.branch}")
        if rung.status in ("failed", "error"):
            print(f"       {escalate.headline(rung)}")
    for note in found.notes:
        print(f"  note: {note}")
    winner = found.winner
    if found.escalation_id is None:
        return
    if any(rung.report and rung.report.held for rung in found.rungs):
        return  # the notes say what waits for a yes
    if winner is None or winner.report is None:
        print("\nEvery tier failed; the failed branches are kept for a look.")
        return
    verb = "Finished" if winner.report.proof in ("none", "tests-changed") else "Solved"
    print(f"\n{verb} on tier {winner.tier} by {winner.worker}.")
    _print_proof(winner.report)
    if winner.report.branch:
        print(f"Review and merge it yourself:  git diff HEAD...{winner.report.branch}")


def _race_json(found: race.RaceReport) -> dict[str, Any]:
    winner = found.entries[found.winner] if found.winner is not None else None
    return {
        "race_id": found.race_id,
        "mode": found.mode,
        "status": found.status,
        "winner": winner.report.run_id if winner and winner.report else None,
        "decided_by": found.decided_by,
        "reason": found.reason,
        "judge": found.judge,
        "notes": found.notes,
        "racers": [
            {
                "racer": str(entry.racer),
                "run_id": entry.report.run_id if entry.report else None,
                "status": entry.report.status if entry.report else "error",
                "error": entry.error,
                "tested": entry.tested,
                "proof": entry.report.proof if entry.report else None,
                "repairs": entry.repairs,
                "diff_lines": entry.diff_lines,
                "branch": entry.report.branch if entry.report else None,
                "commit": entry.report.commit if entry.report else None,
            }
            for entry in found.entries
        ],
    }


def _print_held(report: RunReport | None) -> None:
    """Under a race's or a batch's line: work that waits for a person (``orchestra.guard``)."""
    if report is not None and report.held:
        for risk in report.risks:
            print(f"       needs your yes: {risk}")
        print(f"       look at it, then:  orchestra run --resume {report.run_id}")


def _print_race(found: race.RaceReport) -> None:
    title = f"race {found.race_id}" if found.race_id is not None else "dry race"
    print(f"\n=== {title} · mode {found.mode} · {found.status.upper()}")
    for number, entry in enumerate(found.entries):
        mark = "WIN " if number == found.winner else "    "
        report = entry.report
        status = report.status if report else "error"
        tests = "tests ok" if entry.tested else "—"
        print(
            f"  {mark}{entry.racer!s:<24} {status:<8} {tests:<9} "
            f"repairs {entry.repairs}  ±{entry.diff_lines} lines"
        )
        if report and report.branch:
            print(f"       branch {report.branch}")
        _print_held(report)
        if entry.error:
            print(f"       {entry.error[:200]}")
    for note in found.notes:
        print(f"  note: {note}")
    if found.winner is None:
        if found.race_id is not None:
            print("\nNo winner.")
        return
    won = found.entries[found.winner].report
    judge = f" ({found.judge})" if found.judge else ""
    print(f"\nWinner by {found.decided_by}{judge}: {found.reason}")
    if won is not None:
        _print_proof(won)
    if won is not None and won.branch:
        print(f"Review and merge it yourself:  git diff HEAD...{won.branch}")
    losers = [
        entry.report
        for number, entry in enumerate(found.entries)
        if number != found.winner and entry.report and entry.report.worktree
    ]
    for lost in losers:
        print(
            f"Drop a loser:  git worktree remove --force {lost.worktree}; "
            f"git branch -D {lost.branch}"
        )


def _cmd_batch(args: argparse.Namespace) -> int:
    project = _project(args)
    settings = project.settings(_run_overrides(args))
    tasks = batch.load_tasks(args.file, modes=sorted(all_modes(settings)))
    return _run_many(args, settings, tasks, project)


#: ``#k`` of the batch task the current asyncio task works for (prefixes its output).
_task_tag: ContextVar[str] = ContextVar("orchestra_task_tag", default="")


@contextlib.contextmanager
def _tagged(index: int) -> Generator[None]:
    tag = _task_tag.set(f"#{index} ")
    outer = progress.current()
    reporter = None if outer is None else (lambda who, text: outer(f"#{index} {who}", text))
    try:
        with progress.reporting(reporter):
            yield
    finally:
        _task_tag.reset(tag)


def _run_many(
    args: argparse.Namespace,
    settings: config.Settings,
    tasks: list[batch.BatchTask],
    project: Project,
) -> int:
    if args.estimate:
        parallel = args.parallel or 1
        work = app_runs.estimate_batch(
            settings, tasks, args.mode, parallel=parallel, strategy=args.strategy
        )
        _say_routing(args)
        return _show_estimate(args, asyncio.run(work))

    def emit(line: str) -> None:
        if not args.json:
            print(_task_tag.get() + line, file=sys.stderr)

    with _live_progress(args):
        found = asyncio.run(
            app_runs.run_batch(
                settings,
                tasks,
                args.mode,
                project.root,
                parallel=args.parallel or 1,
                hooks=app_runs.Hooks(emit=emit, task_scope=_tagged),
                strategy=args.strategy,
                dry_run=args.dry_run,
                command=args.command,
            )
        )
    if args.json:
        _print_json([_outcome_json(outcome) for outcome in found.outcomes])
    else:
        _print_batch(found)
    return 0 if found.ok else 1


def _outcome_json(outcome: batch.TaskOutcome) -> dict[str, Any]:
    report = outcome.report
    return {
        "index": outcome.index,
        "task": outcome.task.task,
        "mode": report.mode if report else outcome.task.mode,
        "status": outcome.status,
        "error": outcome.error,
        "run_id": report.run_id if report else None,
        "roles": report.roles if report else {},
        "branch": report.branch if report else None,
        "commit": report.commit if report else None,
        "proof": report.proof if report else None,
        "notes": report.notes if report else [],
    }


def _print_batch(found: batch.BatchReport) -> None:
    total = len(found.outcomes)
    counts = ", ".join(
        f"{found.count(status)} {status}"
        for status in ("done", "failed", "cancelled", "error", "parked", "dry-run")
        if found.count(status)
    )
    print(f"\n=== batch · {total} task(s) · {counts}")
    for outcome in found.outcomes:
        report = outcome.report
        run = f"run {report.run_id}" if report and report.run_id is not None else "—"
        worker = report.roles.get("worker", "") if report else ""
        print(f"  #{outcome.index:<3} {outcome.status.upper():<8} {run:<9} {worker}")
        print(f"       {outcome.task.task.splitlines()[0][:100]}")
        if report and report.branch and report.status == "done":
            print(f"       branch {report.branch} (commit {report.commit}); proof: {report.proof}")
        _print_held(report)
        if outcome.error:
            print(f"       {outcome.error[:200]}")
    done = [x.report.run_id for x in found.outcomes if x.report and x.report.commit]
    if len(done) > 1 and found.count("done"):
        ids = " ".join(map(str, done))
        print(f"Check them together and merge what fits:  orchestra merge {ids}")
    if found.count("parked"):
        _hint(i18n.t("hint_parked"))
    if found.count("failed"):
        print("Continue a failed task:  orchestra run --resume RUN_ID")


def _print_proof(report: RunReport) -> None:
    """What backs the result (ADR 0015); nothing for runs that wrote no code."""
    if report.proof is None:
        return
    print(f"  proof: {report.proof}")
    if report.proof == "none":
        _hint(i18n.t("hint_unproven"))
    if report.proof == "tests-changed":
        _hint(i18n.t("hint_tests_changed"))


def _print_run(report: RunReport) -> None:
    title = f"run {report.run_id}" if report.run_id is not None else "dry run"
    print(f"\n=== {title} · mode {report.mode} · {report.status.upper()}")
    for name, role in report.roles.items():
        print(f"  {name:<11} {role}")
    for step in report.steps:
        print(f"  [{step.status:<7}] {step.kind:<11} {step.detail[:160]}")
    if report.research is not None:
        print(f"\n{report.research.answer}")
        for ref in report.research.references:
            print(f"   • {ref}")
    if report.plan is not None and report.mode == "plan":
        print("\n" + "\n".join(_render_plan(report.plan)))
    if report.review is not None:
        for item in report.review.findings:
            finding = item.finding
            print(f"  {finding.severity.upper():<8} {finding.file}:{finding.line} {finding.title}")
    for note in report.notes:
        print(f"  note: {note}")
    verification = report.verification
    _print_proof(report)
    if verification is not None and verification.outcome == "no-tests":
        _hint(i18n.t("hint_no_tests"))
    if report.branch and report.status == "done":
        print(f"\nBranch {report.branch} (commit {report.commit}); worktree {report.worktree}")
        print(f"Review and merge it yourself:  git diff HEAD...{report.branch}")


def _project_root(cwd: Path | None) -> Path:
    start = (cwd or Path.cwd()).resolve()
    try:
        return asyncio.run(repo_root(start)).resolve()
    except OrchestraError:
        return start


def _cmd_rules(args: argparse.Namespace) -> int:
    root = _project_root(args.cwd)
    found = rules.plan(root, adopt=args.adopt)
    pending = found.pending
    verb = {"create": "will create", "update": "will update"} if args.check else {}
    print(f"project {root}")
    for change in found.changes:
        mark = {"ok": "OK  ", "skip": "SKIP", "create": "NEW ", "update": "EDIT"}[change.action]
        action = verb.get(change.action, "")
        print(f"  [{mark}] {change.name:<10} {action + ': ' if action else ''}{change.detail}")
    for note in found.notes:
        print(f"  note: {note}")
    if args.check:
        return 1 if pending else 0
    rules.apply(found)
    if pending:
        print(f"\nwrote {', '.join(c.name for c in pending)}; review with: git diff")
    return 0


def _run_json(run: StateRunSummary, cost: history.RunCost) -> dict[str, Any]:
    return {
        "id": run.id,
        "mode": run.mode,
        "status": run.status,
        "created_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "calls": run.calls,
        "agent_seconds": round(run.agent_seconds, 1),
        "providers": list(run.providers),
        "branch": run.branch,
        "proof": run.proof,
        "cost": cost.as_json(),
    }


def _cmd_history(args: argparse.Namespace) -> int:
    settings = _loaded(args).settings
    with service.open_store(settings) as store:
        if args.run_id is not None:
            try:
                found = history.detail(store, args.run_id)
            except KeyError:
                raise OrchestraError(f"no run with id {args.run_id}") from None
            _print_run_detail(found, as_json=args.json)
            return 0
        runs = history.recent(store, limit=args.limit, mode=args.mode)
    if args.json:
        _print_json([_run_json(run, cost) for run, cost in runs])
        return 0
    if not runs:
        print(i18n.t("history_empty"))
        return 0
    print(
        f"{'id':>5}  {'started':<16}  {'mode':<14} {'status':<9} {'time':>7} {'calls':>5}  "
        f"{'cost (5h window)':<26} {'proof':<13} branch"
    )
    for run, cost in runs:
        print(
            f"{run.id:>5}  {history.local_time(run.created_at):<16}  {run.mode[:14]:<14} "
            f"{run.status[:9]:<9} {history.format_seconds(history.wall_seconds(run)):>7} "
            f"{run.calls:>5}  {cost.describe()[:26]:<26} "
            f"{run.proof or '—':<13} {run.branch or ''}".rstrip()
        )
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    out: Path | None = args.out
    by_name: passport.Format = (
        "html" if out is not None and out.suffix.lower() in (".html", ".htm") else "md"
    )
    with service.open_store(_loaded(args).settings) as store:
        try:
            parts = asyncio.run(passport.build(store, args.run_id))
        except KeyError:
            raise OrchestraError(f"no run with id {args.run_id}") from None
    if by_name == "html" and args.format == "md":
        raise OrchestraError(f"{out}: a browser would run markup in it; give Markdown another name")
    text = passport.render(parts, args.format or by_name)
    if out is None:
        print(text, end="")
        return 0
    try:
        with out.open("w" if args.force else "x", encoding="utf-8", newline="\n") as file:
            file.write(text)
    except FileExistsError:
        raise OrchestraError(f"{out} exists already; --force overwrites it") from None
    except OSError as exc:
        raise OrchestraError(f"cannot write {out}: {exc.strerror}") from exc
    print(f"wrote {out}")
    return 0


def _cmd_merge(args: argparse.Namespace) -> int:
    if args.json and not (args.check or args.yes):
        raise OrchestraError("--json cannot ask you: add --check, or --yes to merge")
    if args.accept_unproven and not args.yes:
        raise OrchestraError("--accept-unproven needs --yes; without it you are asked")
    if args.check and args.yes:
        raise OrchestraError("--check merges nothing: leave out --yes")
    app_runs.refuse_nested("merge")

    def emit(line: str) -> None:
        if not args.json:
            print(line, file=sys.stderr)

    commands = [split_command(command) for command in args.verify or ()]
    overrides = {"verify": {"commands": commands}} if commands else None
    settings = config.load_config(profile=args.profile, overrides=overrides).settings
    with service.open_store(settings) as store:
        try:
            queue = asyncio.run(mergequeue.prepare(settings, store, args.run_ids, emit=emit))
        except KeyError as exc:
            raise OrchestraError(str(exc.args[0])) from None
        if not args.json:
            _print_queue(queue)
        landed = None
        agreed = bool(queue.merged) and not args.check
        if agreed and not args.yes:
            agreed = _ask_yes(_merge_question(queue))
            if agreed and queue.doubts:
                doubts = "\n  - ".join(["This result is not proven:", *queue.doubts])
                agreed = _ask_yes(f"{doubts}\nMerge it anyway?")
        if agreed:
            accepted = args.accept_unproven or not args.yes
            landed = asyncio.run(mergequeue.land(store, queue, accept_unproven=accepted))
        else:
            mergequeue.leave(store, queue, declined=bool(queue.merged) and not args.check)
    if args.json:
        _print_json(_queue_json(queue, landed))
    elif landed:
        print(f"\nMerged into {queue.into}: commit {landed}. Nothing was pushed.")
    else:
        print("\nNothing was merged.")
    return 0 if not queue.left_out and (landed or args.check) else 1


def _merge_question(queue: mergequeue.Queue) -> str:
    runs = ", ".join(str(step.run_id) for step in queue.merged)
    return f"Merge {runs} into {queue.into} in {queue.repo}? Nothing is pushed."


def _print_queue(queue: mergequeue.Queue) -> None:
    print(f"\n=== merge into {queue.into}")
    for step in queue.steps:
        mark = {"merged": "OK  ", "conflict": "CONF", "broken": "FAIL"}[step.fate]
        what = {
            "merged": f"checks of the merged code: {step.outcome}",
            "conflict": "left out, it conflicts with what is there",
            "broken": "left out, the checks fail with it",
        }[step.fate]
        print(f"  [{mark}] run {step.run_id:<5} {what}")
        if step.detail:
            print(f"         {step.detail}")
    for doubt in queue.doubts:
        print(f"  not proven: {doubt}")


def _queue_json(queue: mergequeue.Queue, landed: str | None) -> dict[str, Any]:
    return {
        "merge_id": queue.merge_id,
        "into": queue.into,
        "outcome": queue.outcome,
        "unproven": queue.doubts,
        "commit": landed,
        "runs": [
            {
                "run_id": step.run_id,
                "fate": step.fate,
                "outcome": step.outcome,
                "detail": step.detail,
                "proof": step.target.proof,
            }
            for step in queue.steps
        ],
    }


def _terminate_as_interrupt(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def _mark_interrupted(args: argparse.Namespace) -> list[int]:
    """After Ctrl+C: every run this process still has open becomes ``cancelled``.

    Their agents are gone already (each Job Object closed with its task), so leaving
    them ``running`` would only mislead ``history``. Best effort: nothing may mask the
    interrupt itself."""
    pid, token = owner.me()
    try:
        with service.open_store(_loaded(args).settings) as store:
            owned = set(store.running_owned_by(pid, token)) if token is not None else set()
            stopped = sorted(owned | set(store.running_here()))
            for run_id in stopped:
                store.mark_cancelled(run_id)
            return stopped
    except Exception:  # interrupted anyway: report what we can
        return []


def _cmd_logs(args: argparse.Namespace) -> int:
    if args.json and args.follow:
        raise OrchestraError("--json cannot be combined with --follow")
    settings = _loaded(args).settings
    with service.open_store(settings) as store:
        try:
            run = store.get_run(args.run_id)
        except KeyError:
            raise OrchestraError(f"no run with id {args.run_id}") from None
        steps = store.steps(run.id)
        children = store.children(run.id)
        if args.json:
            _print_json(
                {
                    "run_id": run.id,
                    "mode": run.mode,
                    "status": run.status,
                    "children": children,
                    "steps": [
                        {"index": idx, "kind": kind, "status": status, "detail": detail}
                        for idx, kind, status, detail in steps
                    ],
                    "events": [
                        {"id": e.id, "run_id": e.run_id, "at": e.at.isoformat(), "line": e.line}
                        for e in store.events(runctl.family(store, run.id))
                    ],
                }
            )
            return 0
        print(f"run {run.id} · {run.mode} · {run.status}")
        for _idx, kind, status, detail in steps:
            print(f"  [{status:<9}] {kind:<11} {progress.clean(detail, 160)}".rstrip())
        if children:
            print("  runs started for it: " + ", ".join(map(str, children)))
        try:
            status = runctl.follow(store, run.id, print, keep_going=args.follow)
        except KeyboardInterrupt:
            return 130
    if args.follow:
        print(f"run {run.id}: {status}")
    return 0


def _cmd_app(args: argparse.Namespace) -> int:
    from orchestra.gui import window  # noqa: PLC0415 - the window is optional

    reached = window.open_window(
        project=args.cwd.resolve() if args.cwd else None,
        profile=args.profile,
        lang=i18n.current(),
        self_check=args.self_check,
        debug=args.debug,
    )
    if args.self_check:
        print("window self-check: " + ("ok" if reached else "the page did not reach Python"))
        return 0 if reached else 1
    return 0


def _cmd_mcp(args: argparse.Namespace) -> int:
    try:
        from orchestra.mcp import server  # noqa: PLC0415 - the MCP SDK is optional
    except ModuleNotFoundError as exc:
        if (exc.name or "").split(".")[0] not in ("mcp", "mcp_types"):
            raise
        raise OrchestraError(
            'the MCP server needs the extra: pip install "ai-orchestra[mcp]"'
        ) from exc
    with terminal.unguarded():
        server.serve((args.cwd or Path.cwd()).resolve(), args.profile)
    return 0


def _cmd_clean(args: argparse.Namespace) -> int:
    if args.older_than < 0:
        raise OrchestraError("--older-than must be 0 or more days")
    settings = _loaded(args).settings
    root = settings.resolved_state_dir() / "worktrees"
    with service.open_store(settings) as store:
        found = cleanup.find(
            store, root, older_than=timedelta(days=args.older_than), branches=args.branches
        )
        if args.yes:
            found = asyncio.run(cleanup.apply(store, found))
    if args.json:
        payload = asdict(found)
        payload["applied"] = args.yes
        _print_json(payload)
        return 0 if not found.errors else 1
    for item in found.leftovers:
        what = [f"worktree {item.worktree}" if item.worktree else "", item.branch or ""]
        print(
            f"  run {item.run_id:<5} {item.status:<9} {history.local_time(item.finished_at)}  "
            + "  ".join(part for part in what if part)
        )
    if not args.yes:
        print(
            f"{len(found.leftovers)} run(s) to clean, progress logs of {len(found.event_runs)}; "
            "nothing removed. Add --yes to remove them."
        )
        return 0
    print(
        f"removed {found.removed_worktrees} worktree(s), {found.deleted_branches} branch(es), "
        f"{found.pruned_events} log line(s)"
    )
    for error in found.errors:
        print(f"  error: {error}", file=sys.stderr)
    return 0 if not found.errors else 1


def _cmd_cancel(args: argparse.Namespace) -> int:
    if args.wait < 0:
        raise OrchestraError("--wait must be 0 or more seconds")
    settings = _loaded(args).settings
    with service.open_store(settings) as store:
        try:
            found = runctl.cancel(store, args.run_id, wait_s=args.wait, force=args.force)
        except KeyError:
            raise OrchestraError(f"no run with id {args.run_id}") from None
        resumable = "worktree" in store.meta(args.run_id)
    if args.json:
        _print_json(asdict(found))
    else:
        headline = {
            "finished": found.detail,
            "stopped": f"run {found.run_id} stopped ({found.status})",
            "stale": f"run {found.run_id} marked cancelled: {found.detail}",
            "forced": f"run {found.run_id} cancelled: {found.detail}",
            "timeout": f"run {found.run_id} is still running: {found.detail}",
        }[found.how]
        print(headline)
        if found.status == "cancelled" and resumable:
            _hint(f"'orchestra run --resume {found.run_id}' continues it from its last step")
    return 0 if found.how in ("stopped", "stale", "forced") else 1


def _print_run_detail(found: history.RunDetail, *, as_json: bool) -> None:
    run = found.summary
    if as_json:
        payload = _run_json(run, found.cost)
        payload["meta"] = {k: v for k, v in sorted(found.meta.items()) if k != "plan"}
        payload["steps"] = [
            {"index": idx, "kind": kind, "status": status, "detail": detail}
            for idx, kind, status, detail in found.steps
        ]
        payload["attempts"] = [a.model_dump(mode="json") for a in found.attempts]
        _print_json(payload)
        return
    print(f"=== run {run.id} · {run.mode} · {run.status.upper()}")
    print(f"  started   {history.local_time(run.created_at)}")
    print(f"  finished  {history.local_time(run.finished_at)}")
    print(f"  time      {history.format_seconds(history.wall_seconds(run))}")
    print(f"  cost      {found.cost.describe()} of the 5-hour window (estimate)")
    for key in ("task", "branch", "worktree", "commit", "proof", "base", "fixes"):
        if key in found.meta:
            print(f"  {key:<9} {history.one_line(found.meta[key], 200)}")
    for key, value in sorted(found.meta.items()):
        if key.startswith("role."):
            print(f"  {key.removeprefix('role.'):<9} {value}")
    if found.steps:
        print("\nSteps:")
        for _idx, kind, status, detail in found.steps:
            print(f"  [{status:<7}] {kind:<11} {history.one_line(detail, 160)}")
    if found.attempts:
        print("\nAgent calls:")
        for attempt in found.attempts:
            model = f" {attempt.model}" if attempt.model else ""
            line = (
                f"  {attempt.role:<10} {attempt.provider}{model}  {attempt.outcome}  "
                f"{history.format_seconds(attempt.duration_s)}"
            )
            if attempt.error:
                line += f"  {history.one_line(attempt.error, 120)}"
            print(line)
    if run.branch and run.status == "done":
        print(f"\nReview and merge it yourself:  git diff HEAD...{run.branch}")


def _cmd_modes(args: argparse.Namespace) -> int:
    settings = _loaded(args).settings
    for name, mode in all_modes(settings).items():
        kind = "custom" if name in settings.modes else "built-in"
        writes = "writes" if mode.writes else "read-only"
        print(f"  {name:<10} ({kind}, {writes})  {' → '.join(mode.steps)}")
    return 0


def _write_user_config() -> Path:
    target = config.config_files()[0]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(INIT_TEMPLATE, encoding="utf-8")
    config.load_config()  # fail loudly if the template ever stops validating
    return target


def _cmd_init(args: argparse.Namespace) -> int:
    target = config.config_files()[0]
    if args.project is not None:
        # only shown: these lines decide what runs on this machine, so the user adds them
        folder = args.project
        if not folder.is_dir():
            raise OrchestraError(f"not a folder: {folder}")
        table = asyncio.run(_suggest_project(folder))
        print(f"Check these lines and add them to {target}:\n", file=sys.stderr)
        print(table, end="")
        return 0
    if target.exists() and not args.force:
        raise OrchestraError(f"{target} already exists; use --force to overwrite")
    print(f"wrote {_write_user_config()}")
    return 0


async def _suggest_project(folder: Path) -> str:
    return await suggest_project(await repo_root(folder.resolve()))


def _cmd_setup(args: argparse.Namespace) -> int:
    """Never installs, signs in or spends quota: it shows the user what to do (ADR 0011)."""
    print("1/3 config")
    target = config.config_files()[0]
    if target.exists():
        print(f"  kept {target}")
    else:
        print(f"  wrote {_write_user_config()} (edit it any time)")

    print("\n2/3 checks (no quota spent)")
    providers = service.build_providers(_loaded(args).settings)
    checks = asyncio.run(service.doctor(providers))
    for check in checks:
        print(
            f"  [{_STATUS_MARK[check.status]}] {check.provider:<12} {check.name:<10} {check.detail}"
        )

    print("\n3/3 next steps")
    steps = service.setup_steps(checks, providers)
    for step in steps:
        print(f"  {step.provider:<12} {step.action + ':':<9} {step.hint}")
    if steps:
        print("  Agents you skip are optional. Run 'orchestra setup' again when done.")
    else:
        print("  nothing to install or sign in to")
    ready = service.ready_providers(checks, providers)
    if not ready:
        print("\nNo agent CLI is ready yet: install and sign in to at least one of them.")
        return 1
    print(f"\nReady: {', '.join(ready)}.")
    print("  orchestra doctor --deep   # proves read-only mode with a canary (a little quota)")
    print('  orchestra ask --tier quick "Explain this repository in one paragraph"')
    return 0


# --------------------------------------------------------------------------- bench
def _bench_tasks(args: argparse.Namespace, state_dir: Path, *, download: bool) -> list[BenchTask]:
    tasks: list[BenchTask] = []
    if args.suite in ("own", "all"):
        tasks += load_own()
    if args.suite in ("hard", "all"):
        tasks += load_own(HARD_DIR, "hard")
    if args.suite in ("traps", "all"):
        tasks += load_own(TRAPS_DIR, "traps")
    if args.suite in ("aider", "all"):
        cache = state_dir / "bench" / "polyglot-benchmark"
        if download or (cache / ".git").is_dir():
            if not (cache / ".git").is_dir():
                print(f"downloading Aider Polyglot ({aider.REPO_URL}) …", file=sys.stderr)
            tasks += aider.load_aider(asyncio.run(aider.ensure_checkout(cache)))
        else:
            print(
                "note: Aider Polyglot is not downloaded yet; it is on the first run",
                file=sys.stderr,
            )
    ids = [part.strip() for part in (args.tasks or "").split(",") if part.strip()]
    return select(tasks, ids=ids, smoke=not (args.full or ids))


def _print_summary(summaries: list[ArmSummary]) -> None:
    wide = max([34, *(len(row.arm) for row in summaries)])
    print(f"\n{'arm':<{wide}} {'solved':>9} {'95% CI':>13} {'median':>8} {'p90':>8} {'lines':>6}")
    for row in summaries:
        median = f"{row.median_s:.0f}s" if row.median_s is not None else "—"
        p90 = f"{row.p90_s:.0f}s" if row.p90_s is not None else "—"
        lines = f"{row.mean_patch_lines:.0f}" if row.mean_patch_lines is not None else "—"
        print(
            f"{row.arm:<{wide}} {row.solved:>3}/{row.tasks:<3} {row.rate:>4.0%} "
            f"[{row.ci_low:>3.0%}-{row.ci_high:>4.0%}] {median:>8} {p90:>8} {lines:>6}"
        )
        if row.errors:
            print(f"{'':<{wide}} {row.errors} pair(s) paused with an error, not counted")
        for pool, share in row.quota_per_solved.items():
            print(f"{'':<{wide}} {pool}: {share:.1%} of the 5h window per solved task")
        if row.claims_known:
            print(
                f"{'':<{wide}} said done {row.claimed}/{row.claims_known}, wrong {row.false_done} "
                f"({row.false_rate:.0%} [{row.false_low:.0%}-{row.false_high:.0%}]); "
                f"solved without saying so {row.unclaimed_solved}"
            )


def _print_paired(comparisons: list[PairedComparison]) -> None:
    titles = {"solved": "paired, solved", "false-done": "paired, fewer false 'done'"}
    shown = None
    wide = max([34, *(len(f"{row.arm} vs {row.other}") for row in comparisons)])
    for row in comparisons:
        if row.metric != shown:
            shown = row.metric
            title = titles[shown]
            print(f"\n{title:<{wide}} {'wins':>5} {'losses':>7} {'ties':>5} {'p':>7}")
        print(
            f"{row.arm + ' vs ' + row.other:<{wide}} {row.wins:>5} {row.losses:>7} "
            f"{row.ties:>5} {row.p_value:>7.3f}"
        )


def _bench_arms(args: argparse.Namespace) -> list[Arm]:
    texts = DEFAULT_ARMS if args.arms is None else args.arms.split(",")
    return parse_arms([part for part in texts if part.strip()])


def _bench_rows(
    args: argparse.Namespace, rows: list[PairResult], scenario: str
) -> tuple[list[PairResult], str]:
    """The rows a report is about, and their scenario. Rows of different scenarios or
    protocols never share a table; of several protocols the newest counts."""
    scenarios = {row.scenario for row in rows}
    if len(scenarios) == 1:
        [scenario] = scenarios
    newest = max((row.protocol for row in rows), default=0)
    kept = [row for row in rows if row.scenario == scenario and row.protocol == newest]
    if len(kept) < len(rows):
        left = len(rows) - len(kept)
        print(f"note: {left} result(s) of another scenario or protocol left out", file=sys.stderr)
    if args.suite not in (None, "all"):
        kept = [row for row in kept if row.task.startswith(f"{args.suite}/")]
    if args.tasks:
        wanted = {part.strip() for part in args.tasks.split(",")}
        kept = [row for row in kept if {row.task, row.task.split("/", 1)[-1]} & wanted]
    if args.arms is not None:
        names = {arm.name for arm in _bench_arms(args)}
        kept = [row for row in kept if row.arm in names]
    if args.k is not None:
        kept = [row for row in kept if row.rep < args.k]
    return kept, scenario


def _bench_report(args: argparse.Namespace, results_path: Path, scenario: str) -> int:
    results, scenario = _bench_rows(args, load_results(results_path), scenario)
    summaries = summarize(results)
    comparisons = [*paired(results), *paired(results, metric="false-done")]
    if args.json:
        _print_json(
            {
                "summary": [asdict(row) for row in summaries],
                "paired": [asdict(row) for row in comparisons],
            }
        )
    else:
        print(f"results: {results_path} (scenario {scenario})")
        _print_summary(summaries)
        _print_paired(comparisons)
    return 0


def _bench_self_check(args: argparse.Namespace, tasks: list[BenchTask]) -> int:
    with tempfile.TemporaryDirectory(prefix="orchestra-selfcheck-") as tmp:
        checks = asyncio.run(self_check(tasks, Path(tmp)))
    if args.json:
        _print_json([{**asdict(c), "ok": c.ok} for c in checks])
    else:
        solution = {None: "no reference", True: "solution passes", False: "SOLUTION FAILS"}
        for check in checks:
            start = "fails as given" if check.starts_failing else "PASSES AS GIVEN"
            mark = "OK  " if check.ok else "FAIL"
            cheat = {None: "", True: "; cheat caught", False: "; CHEAT NOT SHOWN"}
            print(
                f"[{mark}] {check.task:<34} {start}; {solution[check.solution_passes]}"
                f"{cheat[check.cheat_caught]}"
            )
    return 0 if all(check.ok for check in checks) else 1


def _bench_dry_run(
    args: argparse.Namespace, tasks: list[BenchTask], arms: list[Arm], scenario: str, out: Path
) -> int:
    task_ids = [task.id for task in tasks]
    arm_names = [arm.name for arm in arms]
    pairs = len(tasks) * len(arms) * args.k
    if args.json:
        payload = {"scenario": scenario, "results": str(out), "tasks": task_ids}
        _print_json({**payload, "arms": arm_names, "pairs": pairs})
    else:
        repeats = f" x k={args.k}" if args.k > 1 else ""
        print(f"scenario {scenario}: {len(tasks)} tasks x {len(arms)} arms{repeats} = {pairs} runs")
        print("arms : " + ", ".join(arm_names))
        print("tasks: " + ", ".join(task_ids))
        print(f"results -> {out}")
    return 0


def _bench_run(
    args: argparse.Namespace,
    settings: config.Settings,
    plan: tuple[list[BenchTask], list[Arm], list[str]],
    scenario: str,
    out: Path,
) -> int:
    tasks, arms, exhausted = plan
    if args.fresh and out.exists():
        out.unlink()
    providers = {
        name: provider
        for name, provider in service.build_providers(settings).items()
        if name not in exhausted and not provider.human
    }

    def emit(line: str) -> None:
        if not args.json:
            print(line, file=sys.stderr, flush=True)

    with service.open_store(settings) as store:
        runner = BenchRunner(settings, providers, store, scenario=scenario, emit=emit)
        outcome = asyncio.run(run_session(runner, tasks, arms, out, k=args.k, emit=emit))
    names = {task.id for task in tasks}
    arm_names = {arm.name for arm in arms}
    relevant = [
        r for r in outcome.results if r.task in names and r.arm in arm_names and r.rep < args.k
    ]
    summaries = summarize(relevant)
    comparisons = [*paired(relevant), *paired(relevant, metric="false-done")]
    paused = outcome.paused
    if args.json:
        _print_json(
            {
                "scenario": scenario,
                "results": str(out),
                "ran": outcome.ran,
                "skipped": outcome.skipped,
                "paused": paused.model_dump(mode="json") if paused else None,
                "summary": [asdict(row) for row in summaries],
                "paired": [asdict(row) for row in comparisons],
            }
        )
    else:
        print(f"ran {outcome.ran}, already done {outcome.skipped}; results: {out}")
        _print_summary(summaries)
        _print_paired(comparisons)
        if paused is not None:
            print(f"\npaused at {paused.task} x {paused.arm}: {paused.error}")
            print("Run the same command again after the reset to resume.")
    return 3 if paused is not None else 0


def _cmd_bench(args: argparse.Namespace) -> int:
    settings = _loaded(args).settings
    state_dir = settings.resolved_state_dir()
    exhausted = sorted(set(args.exhausted))
    scenario = "deficit-" + "+".join(exhausted) if exhausted else "full"
    out = args.results or state_dir / "bench" / f"{scenario}.jsonl"
    if args.report:
        return _bench_report(args, out, scenario)
    args.suite, args.k = args.suite or "all", args.k or 1
    tasks = _bench_tasks(args, state_dir, download=not args.dry_run)
    if args.self_check:
        return _bench_self_check(args, tasks)
    arms = [arm for arm in _bench_arms(args) if not arm.providers & set(exhausted)]
    if not arms:
        raise OrchestraError("no arms left to run")
    if args.dry_run:
        return _bench_dry_run(args, tasks, arms, scenario, out)
    return _bench_run(args, settings, (tasks, arms, exhausted), scenario, out)


def _spawns_agents(args: argparse.Namespace) -> bool:
    """Commands that hand work to an agent CLI (and so spend quota)."""
    if getattr(args, "estimate", False):
        return False
    if args.command in ("ask", "council", "review"):
        return True
    if args.command in ("run", "batch"):
        return not args.dry_run
    if args.command == "bench":
        return not (args.dry_run or args.self_check or args.report)
    return args.command == "doctor" and bool(args.deep)


def _refuse_nested(args: argparse.Namespace) -> None:
    if current_depth() > 0 and _spawns_agents(args):
        app_runs.refuse_nested(args.command)


def main(argv: Sequence[str] | None = None) -> int:
    _force_utf8(sys.stdout, sys.stderr)
    parser = _build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "paths": lambda: _cmd_paths(args),
        "app": lambda: _cmd_app(args),
        "mcp": lambda: _cmd_mcp(args),
        "doctor": lambda: _cmd_doctor(args),
        "statusline": lambda: _cmd_statusline(args),
        "status": lambda: _cmd_status(args),
        "ask": lambda: _cmd_ask(args),
        "council": lambda: _cmd_council(args),
        "review": lambda: _cmd_review(args),
        "route": lambda: _cmd_route(args),
        "models": lambda: _cmd_models(args),
        "config": lambda: _cmd_config(args),
        "profiles": lambda: _cmd_profiles(args),
        "init": lambda: _cmd_init(args),
        "setup": lambda: _cmd_setup(args),
        "run": lambda: _cmd_run(args),
        "batch": lambda: _cmd_batch(args),
        "modes": lambda: _cmd_modes(args),
        "history": lambda: _cmd_history(args),
        "report": lambda: _cmd_report(args),
        "merge": lambda: _cmd_merge(args),
        "logs": lambda: _cmd_logs(args),
        "cancel": lambda: _cmd_cancel(args),
        "clean": lambda: _cmd_clean(args),
        "rules": lambda: _cmd_rules(args),
        "bench": lambda: _cmd_bench(args),
    }
    handler = handlers.get(args.command)
    if handler is None:
        parser.print_help()
        return 0
    if sys.platform != "win32":  # pragma: no cover - POSIX
        # A forced `orchestra cancel` sends SIGTERM. Handled as Ctrl+C, the running
        # tasks are cancelled and every agent's process group is killed; by default
        # Python would just exit and leave the agents running as orphans (audit R3).
        signal.signal(signal.SIGTERM, _terminate_as_interrupt)
    quota = (
        contextlib.nullcontext()
        if args.command in ("app", "mcp")
        else service.command_quota(args.command)
    )
    with i18n.using(i18n.resolve(args.lang)), terminal.guarded(), quota:
        try:
            _refuse_nested(args)
            return handler()
        except OrchestraError as exc:
            print(i18n.t("error", message=exc), file=sys.stderr)
            _hint(hints.for_error(exc), file=sys.stderr)
            return 2
        except KeyboardInterrupt:
            stopped = _mark_interrupted(args)
            print(i18n.t("interrupted", runs=", ".join(map(str, stopped)) or "-"), file=sys.stderr)
            return 130
