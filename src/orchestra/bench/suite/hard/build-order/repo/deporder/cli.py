"""``deporder [--levels] FILE``"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from deporder.errors import ParseError
from deporder.order import build_levels, build_order
from deporder.parser import parse_file


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="deporder")
    parser.add_argument("--levels", action="store_true", help="print parallel levels")
    parser.add_argument("file")
    args = parser.parse_args(argv)
    try:
        graph = parse_file(args.file)
    except ParseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.levels:
        for level in build_levels(graph):
            print(" ".join(level))
    else:
        for node in build_order(graph):
            print(node)
    return 0


if __name__ == "__main__":
    sys.exit(main())
