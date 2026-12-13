"""Command-line entry point: ``orchestra``."""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Sequence

from orchestra import __version__
from orchestra.core import config, paths
from orchestra.core.errors import OrchestraError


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
    return parser


def _cmd_paths(as_json: bool) -> int:
    settings = config.load_settings()
    info = {
        "config_files": [str(path) for path in config.config_files()],
        "state_dir": str(settings.resolved_state_dir()),
        "config_dir": str(paths.config_dir()),
    }
    if as_json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print(f"config dir : {info['config_dir']}")
        print(f"state dir  : {info['state_dir']}")
        print("config files (applied in order):")
        for path in info["config_files"]:
            print(f"  - {path}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    _force_utf8(sys.stdout, sys.stderr)
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "paths":
            return _cmd_paths(args.json)
    except OrchestraError as exc:
        print(f"orchestra: error: {exc}", file=sys.stderr)
        return 2
    parser.print_help()
    return 0
