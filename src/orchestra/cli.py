"""Command-line entry point: ``orchestra``."""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from orchestra import __version__, roles, service
from orchestra.core import config, paths
from orchestra.core.errors import OrchestraError
from orchestra.modes.council import CouncilResult
from orchestra.modes.review import ReviewReport, git_diff
from orchestra.providers import TaskRequest

_STATUS_MARK = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL", "info": "INFO"}


def _force_utf8(*streams: object) -> None:
    """Pipes on Windows default to the ANSI code page; we always speak UTF-8."""
    for stream in streams:
        if isinstance(stream, io.TextIOWrapper) and stream.encoding.lower() != "utf-8":
            stream.reconfigure(encoding="utf-8", errors="replace")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orchestra",
        description="Subscription-only orchestrator for the Claude Code, Codex and "
        "Antigravity CLIs.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    show_paths = commands.add_parser("paths", help="show configuration and state locations")
    show_paths.add_argument("--json", action="store_true", help="machine-readable output")

    doctor = commands.add_parser("doctor", help="check binaries, logins, quota and safety")
    doctor.add_argument(
        "--deep", action="store_true", help="also run the read-only canary (spends a little quota)"
    )
    doctor.add_argument("--provider", action="append", choices=sorted(service.PROVIDER_TYPES))
    doctor.add_argument("--json", action="store_true")

    status = commands.add_parser("status", help="show subscription quota of every pool")
    status.add_argument("--json", action="store_true")

    ask = commands.add_parser("ask", help="run one task on one provider")
    ask.add_argument("--provider", required=True, choices=sorted(service.PROVIDER_TYPES))
    ask.add_argument("--model")
    ask.add_argument("--effort")
    ask.add_argument(
        "--write", action="store_true", help="allow edits in --cwd (default: read-only)"
    )
    ask.add_argument("--cwd", type=Path, default=None, help="working directory (default: .)")
    ask.add_argument("--timeout", type=float, default=None, help="seconds")
    ask.add_argument("--json", action="store_true")
    ask.add_argument("prompt", nargs="*", help="the task; '-' or nothing reads stdin")

    council = commands.add_parser(
        "council", help="ask several agents independently, then synthesize (no debate)"
    )
    council.add_argument(
        "--members",
        default="codex,antigravity",
        help="comma-separated roles provider[:model][@effort] (default: codex,antigravity)",
    )
    council.add_argument(
        "--synthesizer", default="codex", help="role that compares the answers, or 'none'"
    )
    council.add_argument("--cwd", type=Path, default=None)
    council.add_argument("--json", action="store_true")
    council.add_argument("question", nargs="*", help="'-' or nothing reads stdin")

    review = commands.add_parser("review", help="blind review of a diff by another vendor")
    source = review.add_mutually_exclusive_group()
    source.add_argument("--base", help="review <base>...HEAD (default: uncommitted vs HEAD)")
    source.add_argument("--staged", action="store_true", help="review staged changes")
    source.add_argument("--diff-file", type=Path, help="review a saved diff")
    review.add_argument("--critics", help="comma-separated roles (default: one other vendor)")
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
    return parser


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _cmd_paths(as_json: bool) -> int:
    settings = config.load_settings()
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


def _cmd_doctor(args: argparse.Namespace) -> int:
    providers = service.build_providers(config.load_settings(), only=args.provider)
    checks = asyncio.run(service.doctor(providers, deep=args.deep))
    if args.json:
        _print_json([asdict(check) for check in checks])
    else:
        for check in checks:
            print(
                f"[{_STATUS_MARK[check.status]}] {check.provider:<12} {check.name:<10} "
                f"{check.detail}"
            )
        if not args.deep:
            print("\nRun 'orchestra doctor --deep' to verify read-only mode with a canary.")
    return 1 if any(check.status == "fail" for check in checks) else 0


def _cmd_status(as_json: bool) -> int:
    settings = config.load_settings()
    providers = service.build_providers(settings)
    with service.open_store(settings) as store:
        views = asyncio.run(service.collect_quota(providers, store))
    if as_json:
        _print_json(
            [
                {
                    "provider": v.provider,
                    "fresh": v.fresh,
                    "error": v.error,
                    "snapshot": v.snapshot.model_dump(mode="json") if v.snapshot else None,
                }
                for v in views
            ]
        )
        return 0
    for view in views:
        if view.snapshot is None:
            print(f"{view.provider:<12} {view.error}")
            continue
        age = "" if view.fresh else f" (as of {service.humanize_ago(view.snapshot.observed_at)})"
        print(f"{view.provider:<12} {service.describe(view.snapshot)}{age}")
    return 0


def _read_prompt(words: Sequence[str]) -> str:
    if words and list(words) != ["-"]:
        return " ".join(words)
    if sys.stdin is None or sys.stdin.isatty():
        raise OrchestraError("no prompt: pass it as arguments or pipe it on stdin")
    return sys.stdin.read()


def _cmd_ask(args: argparse.Namespace) -> int:
    prompt = _read_prompt(args.prompt).strip()
    if not prompt:
        raise OrchestraError("empty prompt")
    settings = config.load_settings()
    provider = service.build_providers(settings, only=[args.provider])[args.provider]
    request = TaskRequest(
        prompt=prompt,
        cwd=(args.cwd or Path.cwd()).resolve(),
        model=args.model,
        effort=args.effort,
        access="workspace-write" if args.write else "read-only",
        timeout_s=args.timeout,
    )
    with service.open_store(settings) as store:
        result = asyncio.run(service.ask(provider, request, store))
    if args.json:
        payload = asdict(result)
        payload["quota"] = [s.model_dump(mode="json") for s in result.quota]
        _print_json(payload)
    else:
        for warning in result.warnings:
            print(f"warning: {warning}", file=sys.stderr)
        if result.ok:
            print(result.text)
        else:
            print(
                f"orchestra: {result.provider} failed ({result.error}): {result.error_message}",
                file=sys.stderr,
            )
    return 0 if result.ok else 1


def _cmd_council(args: argparse.Namespace) -> int:
    question = _read_prompt(args.question).strip()
    if not question:
        raise OrchestraError("empty question")
    members = roles.parse_roles(args.members)
    synthesizer = None if args.synthesizer.lower() == "none" else roles.parse_role(args.synthesizer)
    members = [member.with_defaults() for member in members]
    synthesizer = synthesizer.with_defaults() if synthesizer else None
    settings = config.load_settings()
    providers = service.build_providers(settings)
    cwd = (args.cwd or Path.cwd()).resolve()
    with service.open_store(settings) as store:
        result = asyncio.run(
            service.council(
                providers, store, question, cwd, members=members, synthesizer=synthesizer
            )
        )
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
            print(f"  failed: {member.result.error}: {member.result.error_message}")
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
    settings = config.load_settings()
    providers = service.build_providers(settings)
    if args.critics:
        critics = [critic.with_defaults() for critic in roles.parse_roles(args.critics)]
    else:
        critics = service.default_critics(providers, author_vendor)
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
            print(
                f"[{outcome.critic}] failed: {outcome.result.error}: {outcome.result.error_message}"
            )
        else:
            print(f"[{outcome.critic}] {outcome.review.verdict}: {outcome.review.summary}")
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


def main(argv: Sequence[str] | None = None) -> int:
    _force_utf8(sys.stdout, sys.stderr)
    parser = _build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "paths": lambda: _cmd_paths(args.json),
        "doctor": lambda: _cmd_doctor(args),
        "status": lambda: _cmd_status(args.json),
        "ask": lambda: _cmd_ask(args),
        "council": lambda: _cmd_council(args),
        "review": lambda: _cmd_review(args),
    }
    handler = handlers.get(args.command)
    if handler is None:
        parser.print_help()
        return 0
    try:
        return handler()
    except OrchestraError as exc:
        print(f"orchestra: error: {exc}", file=sys.stderr)
        return 2
