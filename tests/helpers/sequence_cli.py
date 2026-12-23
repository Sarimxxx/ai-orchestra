"""``fake_cli.py`` whose scenario changes from one agent call to the next.

Usage: ``python sequence_cli.py <counter file> <provider> <first,second,...> <real args...>``
The last scenario stays. It is about calls that would spend quota: ``--version`` and other status
commands always work. ``half`` edits one file and then hits the limit.
"""

from __future__ import annotations

import sys
from pathlib import Path

import fake_cli

_STATUS = ("--version", "auth", "login", "debug", "app-server", "models", "usage")


def main() -> int:
    counter, provider, names, *args = sys.argv[1:]
    scenarios = names.split(",")
    scenario = "ok"
    if args[:1] and args[0] not in _STATUS and args[:2] != ["-p", "/credits"]:
        path = Path(counter)
        calls = len(path.read_text(encoding="utf-8")) if path.is_file() else 0
        path.write_text("x" * (calls + 1), encoding="utf-8")
        scenario = scenarios[min(calls, len(scenarios) - 1)]
        if scenario == "half":
            if fake_cli.writes(args):
                Path("half.py").write_text("half = True\n", encoding="utf-8")
            scenario = "quota"
    sys.argv = [sys.argv[0], provider, scenario, *args]
    return fake_cli.main()


if __name__ == "__main__":
    raise SystemExit(main())
