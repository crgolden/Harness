import os
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from harness.shared import git_args, machine_name, os_names, process_facts, text_lines

KERNEL32 = "kernel32"
PROCESS_TIME_FIELDS = 4
DWORD_BITS = 32

NO_FSMONITOR = "core.fsmonitor=false"
GIT_TERMINAL_PROMPT = "GIT_TERMINAL_PROMPT"
PROMPT_OFF = "0"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class ProcessRun:
    returncode: int | None
    stdout: str | None
    stderr: str | None


@dataclass(frozen=True)
class ByteRun:
    returncode: int | None
    stdout: bytes | None
    stderr: str | None


def run(
    arguments: Sequence[str],
    *,
    input_text: str | None = None,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
) -> ProcessRun:
    try:
        done = subprocess.run(
            list(arguments),
            input=input_text,
            stdin=None if input_text is not None else subprocess.DEVNULL,
            cwd=cwd,
            env={**(os.environ if env is None else env), **git_args.WITHOUT_OPTIONAL_LOCKS},
            capture_output=True,
            text=True,
            encoding=text_lines.UTF8,
            errors=text_lines.REPLACE,
            creationflags=CREATE_NO_WINDOW,
            timeout=timeout,
            check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return ProcessRun(None, None, str(error))
    return ProcessRun(done.returncode, done.stdout, done.stderr)


def run_attached(arguments: Sequence[str], *, cwd: str) -> int:
    return subprocess.run(list(arguments), cwd=cwd, check=False).returncode


DETACHED_FLAGS = CREATE_NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def start_detached(arguments: Sequence[str], *, cwd: str) -> subprocess.Popen[bytes] | None:
    try:
        return subprocess.Popen(
            list(arguments),
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=DETACHED_FLAGS,
            close_fds=True,
            start_new_session=not os_names.ON_WINDOWS,
        )
    except OSError, ValueError:
        return None


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
ERROR_ACCESS_DENIED = 5
NO_SIGNAL = 0
PROC_STAT = "/proc/{pid}/stat"
PROC_UPTIME = "/proc/uptime"
CLOCK_TICKS = "SC_CLK_TCK"
PS_ELAPSED = ("ps", "-o", "etime=", "-p")


@dataclass(frozen=True)
class ProcessStatus:
    opened: bool
    access_denied: bool
    created: int | None
    active: bool
    began: float | None = None


def proc_text(path: str) -> str | None:
    try:
        with open(path, encoding=text_lines.UTF8, errors=text_lines.REPLACE) as handle:
            return handle.read()
    except OSError:
        return None


def signal_outcome(pid: int) -> str:
    if not process_facts.may_signal(pid):
        return process_facts.SIGNAL_NO_PROCESS
    try:
        os.kill(pid, NO_SIGNAL)
    except PermissionError:
        return process_facts.SIGNAL_REFUSED
    except OSError:
        return process_facts.SIGNAL_NO_PROCESS
    return process_facts.SIGNAL_DELIVERED


if os_names.ON_WINDOWS:

    def process_status(pid: int) -> ProcessStatus:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL(KERNEL32, use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ProcessStatus(False, ctypes.get_last_error() == ERROR_ACCESS_DENIED, None, False)
        try:
            created, exited, kernel, user = (wintypes.FILETIME() for _ in range(PROCESS_TIME_FIELDS))
            timed = kernel32.GetProcessTimes(
                handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)
            )
            code = wintypes.DWORD()
            active = bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == STILL_ACTIVE
            return ProcessStatus(
                True, False, (created.dwHighDateTime << DWORD_BITS) | created.dwLowDateTime if timed else None, active
            )
        finally:
            kernel32.CloseHandle(handle)

else:

    def seconds_running(pid: int, stat_text: str | None) -> float | None:
        if stat_text is None:
            return process_facts.age_from_elapsed(run([*PS_ELAPSED, str(pid)]).stdout)
        return process_facts.age_from_proc(stat_text, proc_text(PROC_UPTIME), os.sysconf(CLOCK_TICKS))

    def process_status(pid: int) -> ProcessStatus:
        stat_text = proc_text(PROC_STAT.format(pid=pid))
        found = process_facts.liveness(signal_outcome(pid), stat_text)
        age = seconds_running(pid, stat_text) if found.opened else None
        began = None if age is None else time.time() - age
        return ProcessStatus(found.opened, found.access_denied, None, found.active, began)


def program_on_path(name: str) -> str | None:
    import shutil

    return shutil.which(name)


def host_name() -> str:
    import socket

    return socket.gethostname()


def environment() -> Mapping[str, str]:
    return machine_name.named(os.environ, host_name)


def resolve_host(host: str, port: None) -> list[tuple[object, ...]]:
    import socket

    return [tuple(info) for info in socket.getaddrinfo(host, port)]


def git_command(checkout: str | None, arguments: Sequence[str]) -> list[str]:
    located = [git_args.CHECKOUT_OPTION, checkout] if checkout else []
    return [git_args.GIT, *located, git_args.CONFIG_OPTION, NO_FSMONITOR, *arguments]


def git_environment() -> dict[str, str]:
    return {**os.environ, **git_args.WITHOUT_OPTIONAL_LOCKS, GIT_TERMINAL_PROMPT: PROMPT_OFF}


def git(checkout: str | None, *arguments: str, input_text: str | None = None) -> ProcessRun:
    return run(git_command(checkout, arguments), input_text=input_text, env=git_environment())


def git_bytes(checkout: str, arguments: Sequence[str], input_bytes: bytes) -> ByteRun:
    try:
        done = subprocess.run(
            git_command(checkout, arguments),
            input=input_bytes,
            capture_output=True,
            env=git_environment(),
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return ByteRun(None, None, str(error))
    return ByteRun(done.returncode, done.stdout, done.stderr.decode(text_lines.UTF8, text_lines.REPLACE))
