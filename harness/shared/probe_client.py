import hashlib
import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, BinaryIO

from harness.shared import text_lines, workspace_names

GATE_LIBRARY_VARIABLE = "GATE_LIBRARY"
GATE_OWNER_VARIABLE = "GATE_OWNER_VARIABLE"
REPO_GATE_ENTRY = "Invoke-RepoGate.ps1"
PROBE_HOST_ENTRY = "Invoke-ProbeHost.ps1"
SETTINGS_FILE = "gate-settings.json"
KEY_FILES_SETTING = "probeHostKeyFiles"
PIPE_PREFIX_SETTING = "probeHostPipePrefix"
KEY_LENGTH_SETTING = "probeHostKeyLength"
ATTACH_SETTING = "probeHostAttachMilliseconds"
START_SETTING = "probeHostStartSeconds"
KEY_START = 0
POWERSHELL = "pwsh"
FILE_OPTION = "-File"
NO_PROFILE_OPTION = "-NoProfile"
PIPE_NAME_OPTION = "-PipeName"
ONLY_OPTION = "-Only"
GATE_ARGUMENT = 0
OPTION_ARGUMENT = 1
ONLY_ARGUMENT = 2
ARGUMENT_COUNT = 3
MILLISECONDS_PER_SECOND = 1000
WAIT_SLICE_MILLISECONDS = 50
NO_TIME_LEFT = 0
FAILED = 1
FILETIME_TICKS_PER_SECOND = 10_000_000
FILETIME_UNIX_START = 116_444_736_000_000_000
REPO_PATH = "RepoPath"
ONLY = "Only"
DIRECTORY = "Directory"
ENVIRONMENT = "Environment"
PHASES = "Phases"
NAME = "Name"
SECONDS = "Seconds"
END_OF_PIPE = b""
START_PHASE = "the probe client's python start and load, before its attach"
ATTACH_PHASE = "the probe host's key and the attach to the running host"
STARTED_PHASE = "the probe host's key, the start of a new host and the attach to it"
UNREACHED_LINE = "PROBE: FAILED (no probe host answered on pipe {pipe} within {seconds}s of starting one)"
FOREIGN_LINE = "PROBE: FAILED (the pipe {pipe} is held by a process of another account, so the probe sends it nothing)"
CLOSED_LINE = "PROBE: FAILED (the probe host closed its pipe before the probe's exit code)"
USAGE_LINE = "PROBE: FAILED (the probe client takes \"<checkout>/gate.ps1\" -Only '<file>::<test>')"


@dataclass(frozen=True)
class Runtime:
    environment: Mapping[str, str]
    directory: str
    temp_folder: str
    age: Callable[[], float | None]
    clock: Callable[[], float]
    pause: Callable[[float], None]
    is_file: Callable[[str], bool]
    read_bytes: Callable[[str], bytes]
    has_pipe_folder: bool
    wait_for: Callable[[str, int], bool]
    open_pipe: Callable[[str], BinaryIO]
    owned: Callable[[BinaryIO], bool]
    start: Callable[[Sequence[str], str], object]
    run_attached: Callable[[Sequence[str], str], int]
    write: Callable[[str], None]


@dataclass(frozen=True)
class Connection:
    handle: BinaryIO
    phase: str


def age_of(created: int | None, now: float) -> float | None:
    if created is None:
        return None
    return (now * FILETIME_TICKS_PER_SECOND + FILETIME_UNIX_START - created) / FILETIME_TICKS_PER_SECOND


def stripped(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return value.strip()


def named_value(environment: Mapping[str, str], variable: str) -> str | None:
    name = stripped(environment.get(variable))
    return stripped(environment.get(name)) if name else None


def library_root(gate: str, runtime: Runtime) -> str | None:
    checkout = os.path.dirname(os.path.abspath(gate))
    if runtime.is_file(os.path.join(checkout, REPO_GATE_ENTRY)):
        return checkout
    library = stripped(runtime.environment.get(GATE_LIBRARY_VARIABLE))
    if library is None:
        return None
    return os.path.dirname(os.path.abspath(os.path.join(runtime.directory, library)))


def file_hash(path: str, runtime: Runtime) -> str:
    return hashlib.sha256(runtime.read_bytes(path)).hexdigest().upper()


def pipe_name(owner: str, root: str, settings: Mapping[str, Any], runtime: Runtime) -> str:
    hashes = [file_hash(os.path.join(root, name), runtime) for name in settings[KEY_FILES_SETTING]]
    key = text_lines.LINE_END.join([owner, root, *hashes])
    digest = hashlib.sha256(key.encode(text_lines.UTF8)).hexdigest()
    return str(settings[PIPE_PREFIX_SETTING]) + digest[KEY_START : int(settings[KEY_LENGTH_SETTING])]


def attached(name: str, milliseconds: int, runtime: Runtime) -> BinaryIO | None:
    deadline = runtime.clock() + milliseconds / MILLISECONDS_PER_SECOND
    while True:
        left = int((deadline - runtime.clock()) * MILLISECONDS_PER_SECOND)
        if left <= NO_TIME_LEFT:
            return None
        sliced = min(left, WAIT_SLICE_MILLISECONDS)
        slice_end = runtime.clock() + sliced / MILLISECONDS_PER_SECOND
        if runtime.wait_for(name, sliced):
            try:
                return runtime.open_pipe(name)
            except OSError:
                pass
        runtime.pause(max(float(NO_TIME_LEFT), slice_end - runtime.clock()))


def host_command(root: str, name: str) -> list[str]:
    return [POWERSHELL, NO_PROFILE_OPTION, FILE_OPTION, os.path.join(root, PROBE_HOST_ENTRY), PIPE_NAME_OPTION, name]


def connected(name: str, root: str, settings: Mapping[str, Any], runtime: Runtime) -> Connection | None:
    handle = attached(name, int(settings[ATTACH_SETTING]), runtime)
    if handle is not None:
        return Connection(handle, ATTACH_PHASE)
    runtime.start(host_command(root, name), runtime.temp_folder)
    seconds = int(settings[START_SETTING])
    handle = attached(name, seconds * MILLISECONDS_PER_SECOND, runtime)
    if handle is not None:
        return Connection(handle, STARTED_PHASE)
    runtime.write(UNREACHED_LINE.format(pipe=name, seconds=seconds))
    return None


def phase(name: str, seconds: float) -> dict[str, object]:
    return {NAME: name, SECONDS: seconds}


def request_line(repo: str, only: str, phases: list[dict[str, object]], runtime: Runtime) -> bytes:
    request = {
        REPO_PATH: repo,
        ONLY: only,
        DIRECTORY: runtime.directory,
        ENVIRONMENT: dict(runtime.environment),
        PHASES: phases,
    }
    return (json.dumps(request) + text_lines.LINE_END).encode(text_lines.UTF8)


def relayed(handle: BinaryIO, runtime: Runtime) -> int:
    for raw in iter(handle.readline, END_OF_PIPE):
        value = json.loads(raw.decode(text_lines.UTF8, errors=text_lines.REPLACE))
        if isinstance(value, str):
            runtime.write(value)
        elif isinstance(value, int) and not isinstance(value, bool):
            return value
    runtime.write(CLOSED_LINE)
    return FAILED


def fallback(gate: str, only: str, runtime: Runtime) -> int:
    return runtime.run_attached([POWERSHELL, FILE_OPTION, gate, ONLY_OPTION, only], runtime.directory)


def served(name: str, connection: Connection, request: bytes, runtime: Runtime) -> int:
    try:
        if not runtime.owned(connection.handle):
            runtime.write(FOREIGN_LINE.format(pipe=name))
            return FAILED
        connection.handle.write(request)
        return relayed(connection.handle, runtime)
    finally:
        connection.handle.close()


def probed(arguments: Sequence[str], runtime: Runtime) -> int:
    if (
        len(arguments) != ARGUMENT_COUNT
        or os.path.basename(arguments[GATE_ARGUMENT]).lower() != workspace_names.GATE_PS1
        or arguments[OPTION_ARGUMENT].lower() != ONLY_OPTION.lower()
    ):
        runtime.write(USAGE_LINE)
        return FAILED
    gate, only = arguments[GATE_ARGUMENT], arguments[ONLY_ARGUMENT]
    started = runtime.age()
    owner = named_value(runtime.environment, GATE_OWNER_VARIABLE)
    root = library_root(gate, runtime)
    if owner is None or root is None or not runtime.has_pipe_folder:
        return fallback(gate, only, runtime)
    attach_started = runtime.clock()
    settings = json.loads(runtime.read_bytes(os.path.join(root, SETTINGS_FILE)).decode(text_lines.UTF8))
    name = pipe_name(owner, root, settings, runtime)
    connection = connected(name, root, settings, runtime)
    if connection is None:
        return FAILED
    measured = [] if started is None else [phase(START_PHASE, started)]
    phases = [*measured, phase(connection.phase, runtime.clock() - attach_started)]
    request = request_line(os.path.dirname(os.path.abspath(gate)), only, phases, runtime)
    return served(name, connection, request, runtime)
