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

from orchestra import __version__, service
from orchestra.core import config, paths
from orchestra.core.errors import OrchestraError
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


def main(argv: Sequence[str] | None = None) -> int:
    _force_utf8(sys.stdout, sys.stderr)
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "paths":
            return _cmd_paths(args.json)
        if args.command == "doctor":
            return _cmd_doctor(args)
        if args.command == "status":
            return _cmd_status(args.json)
        if args.command == "ask":
            return _cmd_ask(args)
    except OrchestraError as exc:
        print(f"orchestra: error: {exc}", file=sys.stderr)
        return 2
    parser.print_help()
    return 0
