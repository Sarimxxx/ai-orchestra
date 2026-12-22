"""Windows Job Objects and process helpers via ctypes (ADR 0003).

Import this module only on Windows. Every foreign function gets explicit ``argtypes`` and
``restype``: without them 64-bit handles are truncated to a 32-bit ``int`` and calls fail
with ``ERROR_INVALID_HANDLE``.
"""

from __future__ import annotations

import sys

assert sys.platform == "win32"  # noqa: S101 - mypy skips the rest of this module elsewhere

import ctypes  # noqa: E402
from ctypes import wintypes  # noqa: E402
from typing import Any  # noqa: E402

CREATE_SUSPENDED = 0x0000_0004
CREATE_NO_WINDOW = 0x0800_0000

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x0000_2000
_JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9

_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_SUSPEND_RESUME = 0x0800
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_THREAD_SUSPEND_RESUME = 0x0002
_TH32CS_SNAPTHREAD = 0x0000_0004
_TH32CS_SNAPPROCESS = 0x0000_0002
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5
_RESUME_FAILED = 0xFFFF_FFFF
_INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _BasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _BasicAccountingInformation(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", wintypes.LARGE_INTEGER),
        ("TotalKernelTime", wintypes.LARGE_INTEGER),
        ("ThisPeriodTotalUserTime", wintypes.LARGE_INTEGER),
        ("ThisPeriodTotalKernelTime", wintypes.LARGE_INTEGER),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class _ThreadEntry32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ThreadID", wintypes.DWORD),
        ("th32OwnerProcessID", wintypes.DWORD),
        ("tpBasePri", wintypes.LONG),
        ("tpDeltaPri", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
    ]


class _ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ntdll = ctypes.WinDLL("ntdll")


def _bind(name: str, restype: Any, *argtypes: Any) -> Any:
    return _typed(getattr(_kernel32, name), restype, *argtypes)


def _typed(function: Any, restype: Any, *argtypes: Any) -> Any:
    function.restype = restype
    function.argtypes = list(argtypes)
    return function


_H = wintypes.HANDLE
_CreateJobObjectW = _bind("CreateJobObjectW", _H, wintypes.LPVOID, wintypes.LPCWSTR)
_SetInformationJobObject = _bind(
    "SetInformationJobObject", wintypes.BOOL, _H, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD
)
_QueryInformationJobObject = _bind(
    "QueryInformationJobObject",
    wintypes.BOOL,
    _H,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
)
_AssignProcessToJobObject = _bind("AssignProcessToJobObject", wintypes.BOOL, _H, _H)
_TerminateJobObject = _bind("TerminateJobObject", wintypes.BOOL, _H, wintypes.UINT)
_OpenProcess = _bind("OpenProcess", _H, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_TerminateProcess = _bind("TerminateProcess", wintypes.BOOL, _H, wintypes.UINT)
_GetExitCodeProcess = _bind("GetExitCodeProcess", wintypes.BOOL, _H, ctypes.POINTER(wintypes.DWORD))
_OpenThread = _bind("OpenThread", _H, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_ResumeThread = _bind("ResumeThread", wintypes.DWORD, _H)
_CreateToolhelp32Snapshot = _bind("CreateToolhelp32Snapshot", _H, wintypes.DWORD, wintypes.DWORD)
_Thread32First = _bind("Thread32First", wintypes.BOOL, _H, ctypes.POINTER(_ThreadEntry32))
_Thread32Next = _bind("Thread32Next", wintypes.BOOL, _H, ctypes.POINTER(_ThreadEntry32))
_Process32FirstW = _bind("Process32FirstW", wintypes.BOOL, _H, ctypes.POINTER(_ProcessEntry32W))
_Process32NextW = _bind("Process32NextW", wintypes.BOOL, _H, ctypes.POINTER(_ProcessEntry32W))
_CloseHandle = _bind("CloseHandle", wintypes.BOOL, _H)
#: Exported by ntdll but not part of the documented Win32 API, so it may be missing one
#: day: :func:`resume_process` then falls back to the documented thread walk.
_NtResumeProcess: Any = (
    _typed(_ntdll.NtResumeProcess, wintypes.LONG, _H)
    if hasattr(_ntdll, "NtResumeProcess")
    else None
)
_GetProcessTimes = _bind(
    "GetProcessTimes",
    wintypes.BOOL,
    _H,
    ctypes.POINTER(wintypes.FILETIME),
    ctypes.POINTER(wintypes.FILETIME),
    ctypes.POINTER(wintypes.FILETIME),
    ctypes.POINTER(wintypes.FILETIME),
)


def _last_error() -> OSError:
    return ctypes.WinError(ctypes.get_last_error())


class JobObject:
    """An anonymous job: every process assigned to it dies when the job is closed."""

    def __init__(self) -> None:
        handle: int | None = _CreateJobObjectW(None, None)
        if not handle:
            raise _last_error()
        self._handle: int | None = handle
        info = _ExtendedLimitInformation()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not _SetInformationJobObject(
            handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        ):
            error = _last_error()
            self.close()
            raise error

    def __enter__(self) -> JobObject:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @property
    def closed(self) -> bool:
        return self._handle is None

    def _require(self) -> int:
        if self._handle is None:
            raise ValueError("job object is closed")
        return self._handle

    def assign(self, pid: int) -> None:
        """Put process ``pid`` (ideally still suspended) into this job."""
        job = self._require()
        process: int | None = _OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
        if not process:
            raise _last_error()
        try:
            if not _AssignProcessToJobObject(job, process):
                raise _last_error()
        finally:
            _CloseHandle(process)

    def active_processes(self) -> int:
        info = _BasicAccountingInformation()
        if not _QueryInformationJobObject(
            self._require(),
            _JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
            None,
        ):
            raise _last_error()
        return int(info.ActiveProcesses)

    def terminate(self, exit_code: int = 1) -> None:
        """Kill every process in the job. Safe to call on an empty or closed job."""
        if self._handle is not None:
            _TerminateJobObject(self._handle, exit_code)

    def close(self) -> None:
        """Release the handle; ``KILL_ON_JOB_CLOSE`` kills anything still running."""
        if self._handle is not None:
            handle, self._handle = self._handle, None
            _CloseHandle(handle)


def resume_process(pid: int) -> None:
    """Let a process created with ``CREATE_SUSPENDED`` run; ``OSError`` if it cannot.

    One ``NtResumeProcess`` call takes microseconds. The fallback looks for the thread in
    a snapshot of every thread on the machine: about 50 ms for each process we start.
    """
    process: int | None = _OpenProcess(_PROCESS_SUSPEND_RESUME, False, pid)
    if process:
        try:
            if _NtResumeProcess is not None and _NtResumeProcess(process) >= 0:
                return
        finally:
            _CloseHandle(process)
    _resume_threads(pid)


def _resume_threads(pid: int) -> None:
    snapshot: int | None = _CreateToolhelp32Snapshot(_TH32CS_SNAPTHREAD, 0)
    if not snapshot or snapshot == _INVALID_HANDLE_VALUE:
        raise _last_error()
    resumed = 0
    try:
        entry = _ThreadEntry32()
        entry.dwSize = ctypes.sizeof(_ThreadEntry32)
        more = _Thread32First(snapshot, ctypes.byref(entry))
        while more:
            if entry.th32OwnerProcessID == pid:
                thread: int | None = _OpenThread(_THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                if thread:
                    try:
                        if _ResumeThread(thread) != _RESUME_FAILED:
                            resumed += 1
                    finally:
                        _CloseHandle(thread)
            entry.dwSize = ctypes.sizeof(_ThreadEntry32)
            more = _Thread32Next(snapshot, ctypes.byref(entry))
    finally:
        _CloseHandle(snapshot)
    if not resumed:
        raise OSError(f"no thread of process {pid} could be resumed")


def terminate_pid(pid: int, exit_code: int = 1) -> bool:
    """Best-effort kill of a single process. Returns ``True`` if the call succeeded."""
    process: int | None = _OpenProcess(_PROCESS_TERMINATE, False, pid)
    if not process:
        return False
    try:
        return bool(_TerminateProcess(process, exit_code))
    finally:
        _CloseHandle(process)


def pid_alive(pid: int) -> bool:
    """Whether a process with this PID is still running."""
    process: int | None = _OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
    try:
        code = wintypes.DWORD()
        if not _GetExitCodeProcess(process, ctypes.byref(code)):
            return False
        return code.value == _STILL_ACTIVE
    finally:
        _CloseHandle(process)


def _creation_time(process: int) -> int | None:
    created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
    if not _GetProcessTimes(
        process,
        ctypes.byref(created),
        ctypes.byref(exited),
        ctypes.byref(kernel),
        ctypes.byref(user),
    ):
        return None
    return (created.dwHighDateTime << 32) | created.dwLowDateTime


def process_started(pid: int) -> int | None:
    """When the process with this PID started (FILETIME ticks); ``None`` if it is gone.

    A PID is reused after its process exits; the pair (PID, start time) is not."""
    process: int | None = _OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return None
    try:
        # an exited process lingers while anyone holds a handle to it: not alive
        code = wintypes.DWORD()
        if not _GetExitCodeProcess(process, ctypes.byref(code)) or code.value != _STILL_ACTIVE:
            return None
        return _creation_time(process)
    finally:
        _CloseHandle(process)


def terminate_if_started(pid: int, started: int, exit_code: int = 1) -> bool:
    """Kill ``pid`` only if it is still the process that started at ``started``.

    Check and kill use one handle, so a PID reused in between cannot be hit."""
    process: int | None = _OpenProcess(
        _PROCESS_TERMINATE | _PROCESS_QUERY_LIMITED_INFORMATION, False, pid
    )
    if not process:
        return False
    try:
        if _creation_time(process) != started:
            return False
        return bool(_TerminateProcess(process, exit_code))
    finally:
        _CloseHandle(process)


def parent_pids() -> dict[int, int]:
    """Every running process's parent PID (``{pid: parent}``), from one snapshot.

    A parent PID may name a process that has exited and whose PID was reused; callers
    compare start times before trusting it."""
    snapshot: int | None = _CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == _INVALID_HANDLE_VALUE:
        return {}
    parents: dict[int, int] = {}
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(_ProcessEntry32W)
        found = _Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            found = _Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _CloseHandle(snapshot)
    return parents
