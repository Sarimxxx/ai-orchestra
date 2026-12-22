"""Child-process transport (ADR 0003).

* Only native executables are launched: ``.cmd``/``.bat`` shims are refused because
  Windows routes them through ``cmd.exe`` (BatBadBut, 8191-character limit).
* Prompts travel through stdin as UTF-8 bytes, never through argv. stdin is closed right
  after writing, or is the null device when there is nothing to send.
* The whole process tree is bound to a Windows Job Object or a POSIX session, so a
  timeout (wall-clock or idle) kills grandchildren too, and leftovers die on exit.
* stdout and stderr are drained concurrently into bounded buffers: no pipe deadlocks.
* An optional callback sees each complete stdout line as it arrives (live progress); it
  can never break the run: its exceptions switch it off, and huge lines are skipped.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orchestra.core.errors import ProcessSpawnError, UnsafeExecutableError

if sys.platform == "win32":
    from orchestra.core import winjob

DEFAULT_MAX_OUTPUT_BYTES = 32 * 1024 * 1024
_READ_CHUNK = 64 * 1024
_KILL_GRACE_S = 10.0
_DRAIN_GRACE_S = 2.0
_EXIT_POLL_S = 0.05
_LINE_LIMIT = 16 * 1024 * 1024  # JSON lines from agents can be large
_WINDOWS_ALLOWED_SUFFIXES = frozenset({".exe"})


@dataclass(frozen=True, slots=True)
class ProcessSpec:
    """What to run. ``stdin=None`` means the child sees end-of-file immediately."""

    argv: tuple[str, ...]
    env: Mapping[str, str]
    stdin: bytes | None = None
    cwd: Path | None = None
    timeout_s: float = 600.0
    idle_timeout_s: float | None = None
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES
    #: Called with each complete stdout line (no newline) while the child runs.
    on_stdout_line: Callable[[bytes], None] | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class ProcessResult:
    """What happened. ``returncode`` is ``None`` only if the OS never reported one."""

    argv: tuple[str, ...]
    returncode: int | None
    stdout: bytes
    stderr: bytes
    duration_s: float
    timed_out: bool = False
    idle_timed_out: bool = False
    truncated: bool = False

    @property
    def killed(self) -> bool:
        return self.timed_out or self.idle_timed_out

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.killed

    @property
    def stdout_text(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")

    @property
    def stderr_text(self) -> str:
        return self.stderr.decode("utf-8", errors="replace")


def validate_argv(argv: Sequence[str], *, windows: bool = sys.platform == "win32") -> None:
    """Reject anything that is not an absolute path to an existing native executable."""
    if not argv:
        raise UnsafeExecutableError("empty argv")
    executable = Path(argv[0])
    if not executable.is_absolute():
        raise UnsafeExecutableError(f"executable must be an absolute path, got {argv[0]!r}")
    if windows and executable.suffix.lower() not in _WINDOWS_ALLOWED_SUFFIXES:
        raise UnsafeExecutableError(
            f"refusing to launch {executable.name!r}: only native .exe files are allowed on "
            "Windows (.cmd/.bat files run through cmd.exe)"
        )
    if not executable.is_file():
        raise UnsafeExecutableError(f"executable does not exist: {argv[0]!r}")
    if any("\x00" in arg for arg in argv):
        raise UnsafeExecutableError("argv contains a NUL character")


class _Sink:
    """Keeps the first ``limit`` bytes and keeps draining (discarding) the rest."""

    __slots__ = ("_buffer", "_limit", "truncated")

    def __init__(self, limit: int) -> None:
        self._buffer = bytearray()
        self._limit = limit
        self.truncated = False

    def feed(self, chunk: bytes) -> None:
        room = self._limit - len(self._buffer)
        if len(chunk) <= room:
            self._buffer += chunk
            return
        if room > 0:
            self._buffer += chunk[:room]
        self.truncated = True

    def value(self) -> bytes:
        return bytes(self._buffer)


class _LineSplitter:
    """Cuts a byte stream into lines for a callback that must not break the run.

    A line longer than ``limit`` is dropped whole (the sink still keeps the bytes); a
    callback that raises is switched off for the rest of the run.
    """

    __slots__ = ("_buffer", "_callback", "_limit", "_skipping")

    def __init__(self, callback: Callable[[bytes], None], limit: int = _LINE_LIMIT) -> None:
        self._callback: Callable[[bytes], None] | None = callback
        self._buffer = bytearray()
        self._limit = limit
        self._skipping = False

    def feed(self, chunk: bytes) -> None:
        if self._callback is None:
            return
        start = 0
        while (end := chunk.find(b"\n", start)) != -1:
            if not self._skipping:
                self._buffer += chunk[start:end]
                self._emit()
            self._buffer.clear()
            self._skipping = False
            start = end + 1
        if not self._skipping:
            self._buffer += chunk[start:]
            if len(self._buffer) > self._limit:
                self._buffer.clear()
                self._skipping = True

    def finish(self) -> None:
        """Deliver a last line that had no newline."""
        if self._buffer and not self._skipping:
            self._emit()
        self._buffer.clear()

    def _emit(self) -> None:
        callback = self._callback
        if callback is None or len(self._buffer) > self._limit:
            return
        try:
            callback(bytes(self._buffer).rstrip(b"\r"))
        except Exception:
            self._callback = None


class _Activity:
    __slots__ = ("last",)

    def __init__(self) -> None:
        self.last = time.monotonic()

    def touch(self) -> None:
        self.last = time.monotonic()


if sys.platform == "win32":

    class _ProcessTree:
        """Job Object around a suspended child; resumed only once it is inside the job."""

        def __init__(self, pid: int) -> None:
            self._job = winjob.JobObject()
            try:
                self._job.assign(pid)
                winjob.resume_process(pid)
            except OSError:
                winjob.terminate_pid(pid)
                self._job.close()
                raise

        def kill(self) -> None:
            self._job.terminate()

        def close(self) -> None:
            self._job.close()

    _CREATION_KWARGS: dict[str, Any] = {
        "creationflags": winjob.CREATE_SUSPENDED | winjob.CREATE_NO_WINDOW
    }

else:

    class _ProcessTree:
        """The child leads a new session; its process group is killed as a whole."""

        def __init__(self, pid: int) -> None:
            self._pgid = pid

        def kill(self) -> None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self._pgid, signal.SIGKILL)

        def close(self) -> None:
            self.kill()

    _CREATION_KWARGS: dict[str, Any] = {"start_new_session": True}


#: Seconds a cancelled run waits for its killed child to be reaped.
_REAP_S = 5.0


async def run_process(spec: ProcessSpec) -> ProcessResult:
    """Run one child process to completion under the rules in the module docstring."""
    validate_argv(spec.argv)
    started = time.monotonic()
    process = await _spawn(spec)
    try:
        tree = _ProcessTree(process.pid)
    except OSError as exc:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        raise ProcessSpawnError(f"cannot supervise {spec.argv[0]!r}: {exc}") from exc

    supervisor = _Supervisor(process, spec)
    try:
        returncode, timed_out, idle_timed_out = await supervisor.wait(tree)
    finally:
        tree.close()
        if process.returncode is None:
            # Cancelled (``orchestra cancel``, Ctrl+C): the tree is dead now; reap the
            # child so its pipes and transport close instead of leaking.
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(process.wait(), _REAP_S)

    return ProcessResult(
        argv=spec.argv,
        returncode=returncode,
        stdout=supervisor.stdout.value(),
        stderr=supervisor.stderr.value(),
        duration_s=time.monotonic() - started,
        timed_out=timed_out,
        idle_timed_out=idle_timed_out,
        truncated=supervisor.stdout.truncated or supervisor.stderr.truncated,
    )


class _Supervisor:
    """Feeds stdin, drains both pipes and enforces the wall-clock and idle timeouts."""

    def __init__(self, process: asyncio.subprocess.Process, spec: ProcessSpec) -> None:
        self._process = process
        self._spec = spec
        self.stdout = _Sink(spec.max_output_bytes)
        self.stderr = _Sink(spec.max_output_bytes)
        self._activity = _Activity()
        self._lines = (
            _LineSplitter(spec.on_stdout_line) if spec.on_stdout_line is not None else None
        )

    async def wait(self, tree: _ProcessTree) -> tuple[int | None, bool, bool]:
        """Return ``(returncode, timed_out, idle_timed_out)``; kill the tree on timeout."""
        main = asyncio.ensure_future(self._communicate(tree))
        idle_limit = self._spec.idle_timeout_s
        watchdog = (
            asyncio.ensure_future(_idle_watchdog(self._activity, idle_limit))
            if idle_limit
            else None
        )
        waiters: set[asyncio.Future[Any]] = {main} if watchdog is None else {main, watchdog}
        try:
            done, _ = await asyncio.wait(
                waiters, timeout=self._spec.timeout_s, return_when=asyncio.FIRST_COMPLETED
            )
            if main in done:
                return main.result(), False, False
            idle_timed_out = watchdog is not None and watchdog in done
            tree.kill()
            return (
                await _collect_after_kill(main, self._process),
                not idle_timed_out,
                idle_timed_out,
            )
        finally:
            for task in (watchdog, main):
                if task is not None and not task.done():
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task

    async def _communicate(self, tree: _ProcessTree) -> int:
        """Run I/O until the child exits and its pipes are drained.

        A descendant that outlives the child can inherit our pipes and keep them open
        forever, so once the child has exited the pipes get a short grace period to drain
        and then the rest of the tree is killed.
        """
        io = asyncio.gather(
            self._feed(),
            self._pump(self._process.stdout, self.stdout, self._lines),
            self._pump(self._process.stderr, self.stderr),
        )
        exited = asyncio.ensure_future(self._exited())
        try:
            first: set[asyncio.Future[Any]] = {io, exited}
            await asyncio.wait(first, return_when=asyncio.FIRST_COMPLETED)
            if not io.done():
                _, pending = await asyncio.wait({io}, timeout=_DRAIN_GRACE_S)
                if pending:
                    tree.kill()
                    await asyncio.wait({io}, timeout=_KILL_GRACE_S)
            return await exited
        finally:
            for task in (io, exited):
                if not task.done():
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task

    async def _exited(self) -> int:
        """Return the child's exit code as soon as it exits, pipes open or not.

        ``Process.wait`` wakes us without delay, but only once the pipes are closed too
        (Python 3.11 to 3.14); the poll covers a descendant that keeps them open.
        """
        waiter = asyncio.ensure_future(self._process.wait())
        try:
            while (code := self._process.returncode) is None:
                done, _ = await asyncio.wait({waiter}, timeout=_EXIT_POLL_S)
                if done:
                    return waiter.result()
            return code
        finally:
            if not waiter.done():
                waiter.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await waiter

    async def _pump(
        self,
        stream: asyncio.StreamReader | None,
        sink: _Sink,
        lines: _LineSplitter | None = None,
    ) -> None:
        if stream is None:
            return
        while chunk := await stream.read(_READ_CHUNK):
            sink.feed(chunk)
            if lines is not None:
                lines.feed(chunk)
            self._activity.touch()
        if lines is not None:
            lines.finish()

    async def _feed(self) -> None:
        pipe = self._process.stdin
        if pipe is None:
            return
        try:
            if self._spec.stdin:
                pipe.write(self._spec.stdin)
                await pipe.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the child exited or closed stdin early; its output still counts
        finally:
            pipe.close()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                await pipe.wait_closed()


class ProcessSession:
    """A supervised child kept open for line-oriented request/response (e.g. JSON-RPC).

    Same guarantees as :func:`run_process` — native executable, scrubbed environment,
    whole-tree kill — but stdin stays open until :meth:`close`. Use it as an async
    context manager; leaving the block always kills whatever is left of the tree.
    """

    def __init__(self, spec: ProcessSpec) -> None:
        self._spec = spec
        self._process: asyncio.subprocess.Process | None = None
        self._tree: _ProcessTree | None = None
        self._stderr = _Sink(spec.max_output_bytes)
        self._stderr_task: asyncio.Future[None] | None = None

    async def __aenter__(self) -> ProcessSession:
        validate_argv(self._spec.argv)
        process = await _spawn(self._spec, keep_stdin=True)
        try:
            self._tree = _ProcessTree(process.pid)
        except OSError as exc:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
            raise ProcessSpawnError(f"cannot supervise {self._spec.argv[0]!r}: {exc}") from exc
        self._process = process
        self._stderr_task = asyncio.ensure_future(self._drain_stderr(process.stderr))
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    @property
    def stderr_text(self) -> str:
        return self._stderr.value().decode("utf-8", errors="replace")

    def _require(self) -> asyncio.subprocess.Process:
        if self._process is None:
            raise ProcessSpawnError("session is not running")
        return self._process

    async def send_line(self, data: bytes) -> None:
        pipe = self._require().stdin
        if pipe is None:  # pragma: no cover - always a pipe in sessions
            raise ProcessSpawnError("session has no stdin")
        pipe.write(data.rstrip(b"\n") + b"\n")
        await pipe.drain()

    async def read_line(self, timeout_s: float) -> bytes:
        """Next stdout line without the newline; ``b""`` at end of file."""
        stream = self._require().stdout
        if stream is None:  # pragma: no cover - always a pipe in sessions
            raise ProcessSpawnError("session has no stdout")
        line = await asyncio.wait_for(stream.readline(), timeout_s)
        return line.rstrip(b"\r\n")

    async def close(self) -> None:
        process, tree = self._process, self._tree
        self._process = self._tree = None
        if process is not None and process.stdin is not None:
            process.stdin.close()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                await process.stdin.wait_closed()
        if tree is not None:
            tree.close()
        if process is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), _KILL_GRACE_S)
        if self._stderr_task is not None:
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(self._stderr_task, _DRAIN_GRACE_S)

    async def _drain_stderr(self, stream: asyncio.StreamReader | None) -> None:
        if stream is None:  # pragma: no cover - always a pipe in sessions
            return
        while chunk := await stream.read(_READ_CHUNK):
            self._stderr.feed(chunk)


async def _spawn(spec: ProcessSpec, *, keep_stdin: bool = False) -> asyncio.subprocess.Process:
    stdin = (
        asyncio.subprocess.PIPE
        if keep_stdin or spec.stdin is not None
        else asyncio.subprocess.DEVNULL
    )
    try:
        return await asyncio.create_subprocess_exec(
            spec.argv[0],
            *spec.argv[1:],
            stdin=stdin,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=spec.cwd,
            env=dict(spec.env),
            limit=_LINE_LIMIT,
            **_CREATION_KWARGS,
        )
    except (OSError, NotImplementedError) as exc:
        raise ProcessSpawnError(f"cannot start {spec.argv[0]!r}: {exc}") from exc


async def _idle_watchdog(activity: _Activity, idle_timeout_s: float) -> None:
    tick = min(1.0, idle_timeout_s / 4)
    while time.monotonic() - activity.last < idle_timeout_s:
        await asyncio.sleep(tick)


async def _collect_after_kill(
    main: asyncio.Future[int], process: asyncio.subprocess.Process
) -> int | None:
    """After a kill the pipes close and ``main`` finishes; don't wait forever if not."""
    try:
        return await asyncio.wait_for(asyncio.shield(main), _KILL_GRACE_S)
    except TimeoutError:
        return process.returncode


def run_process_sync(spec: ProcessSpec) -> ProcessResult:
    """Blocking convenience wrapper for callers outside an event loop."""
    return asyncio.run(run_process(spec))
