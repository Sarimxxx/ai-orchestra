"""Test child process. Usage: ``python child.py <mode> [args...]``.

Modes
-----
echo <code>          copy stdin to stdout, write "err:<n>" to stderr, exit with <code>
stdin-len            print how many bytes arrived on stdin (EOF must come immediately)
spawn-sleep <secs>   start a grandchild that sleeps, print its PID, then sleep too
sleep <secs>         sleep silently (idle-timeout target)
chatty <secs>        print a line every 0.1 s for <secs> seconds
big <mib>            write <mib> MiB to stdout and to stderr, interleaved
env                  print the environment as JSON
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time


def main() -> int:
    mode, *args = sys.argv[1:]
    if mode == "echo":
        data = sys.stdin.buffer.read()
        sys.stdout.buffer.write(data)
        sys.stdout.flush()
        sys.stderr.write(f"err:{len(data)}")
        return int(args[0]) if args else 0
    if mode == "stdin-len":
        print(len(sys.stdin.buffer.read()))
        return 0
    if mode == "spawn-sleep":
        seconds = args[0]
        grandchild = subprocess.Popen(
            [sys.executable, "-c", f"import time; time.sleep({float(seconds)})"]
        )
        print(grandchild.pid, flush=True)
        time.sleep(float(seconds))
        return 0
    if mode == "sleep":
        time.sleep(float(args[0]))
        return 0
    if mode == "chatty":
        deadline = time.monotonic() + float(args[0])
        while time.monotonic() < deadline:
            print("tick", flush=True)
            time.sleep(0.1)
        return 0
    if mode == "big":
        block = b"x" * (64 * 1024)
        for _ in range(int(args[0]) * 16):
            sys.stdout.buffer.write(block)
            sys.stderr.buffer.write(block)
        sys.stdout.flush()
        sys.stderr.flush()
        return 0
    if mode == "env":
        print(json.dumps(dict(os.environ)))
        return 0
    if mode == "rpc":
        sys.stderr.write("rpc ready\n")
        sys.stderr.flush()
        for line in sys.stdin:
            print(json.dumps({"echo": json.loads(line)}), flush=True)
        return 0
    print(f"unknown mode {mode!r}", file=sys.stderr)
    return 64


if __name__ == "__main__":
    raise SystemExit(main())
