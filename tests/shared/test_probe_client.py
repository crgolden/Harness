import hashlib
import json
import os
from collections.abc import Sequence
from typing import BinaryIO, cast

from harness.shared import probe_client, text_lines, workspace_names
from harness.testing import generated
from tests.words import folder, word


class Pipe:
    def __init__(self, replies: Sequence[object]) -> None:
        self.replies = [(json.dumps(reply) + text_lines.LINE_END).encode() for reply in replies]
        self.sent = bytearray()
        self.shut = False

    def readline(self) -> bytes:
        return self.replies.pop(probe_client.KEY_START) if self.replies else probe_client.END_OF_PIPE

    def write(self, data: bytes) -> int:
        self.sent.extend(data)
        return len(data)

    def close(self) -> None:
        self.shut = True


class Bench:
    def __init__(self) -> None:
        self.owner_variable, self.owner = word(), word()
        self.directory = folder(word())
        self.root = folder(word())
        self.gate = os.path.join(self.root, workspace_names.GATE_PS1)
        self.files: dict[str, bytes] = {os.path.join(self.root, probe_client.REPO_GATE_ENTRY): word().encode()}
        self.key_files = [word() for _ in range(generated.count())]
        for name in self.key_files:
            self.files[os.path.join(self.root, name)] = word().encode()
        self.settings: dict[str, object] = {
            probe_client.KEY_FILES_SETTING: self.key_files,
            probe_client.PIPE_PREFIX_SETTING: word(),
            probe_client.KEY_LENGTH_SETTING: generated.positive_below(len(hashlib.sha256().hexdigest())),
            probe_client.ATTACH_SETTING: generated.number(),
            probe_client.START_SETTING: generated.at_most(generated.LARGEST_COUNT),
        }
        self.write_settings()
        self.environment = {probe_client.GATE_OWNER_VARIABLE: self.owner_variable, self.owner_variable: self.owner}
        self.pipes: dict[str, Pipe] = {}
        self.answering: set[str] = set()
        self.started: list[tuple[list[str], str]] = []
        self.ran: list[tuple[list[str], str]] = []
        self.lines: list[str] = []
        self.foreign = False
        self.has_pipe_folder = True
        self.age: float | None = float(generated.number())
        self.now = float(generated.number())
        self.waits: list[str] = []
        self.waits_block = True
        self.paused: list[float] = []
        self.fallback_code = generated.number()

    def write_settings(self) -> None:
        self.files[os.path.join(self.root, probe_client.SETTINGS_FILE)] = json.dumps(self.settings).encode()

    def wait_for(self, name: str, milliseconds: int) -> bool:
        self.waits.append(name)
        if name in self.answering:
            return True
        if self.waits_block:
            self.now += milliseconds / probe_client.MILLISECONDS_PER_SECOND
        return False

    def pause(self, seconds: float) -> None:
        self.paused.append(seconds)
        self.now += seconds

    def answer(self, replies: Sequence[object], *, now: bool = True) -> Pipe:
        pipe = Pipe(replies)
        name = self.name()
        self.pipes[name] = pipe
        if now:
            self.answering.add(name)
        return pipe

    def name(self) -> str:
        hashes = [hashlib.sha256(self.files[os.path.join(self.root, n)]).hexdigest().upper() for n in self.key_files]
        key = text_lines.LINE_END.join([self.owner, self.root, *hashes])
        digest = hashlib.sha256(key.encode()).hexdigest()
        length = int(cast(int, self.settings[probe_client.KEY_LENGTH_SETTING]))
        return str(self.settings[probe_client.PIPE_PREFIX_SETTING]) + digest[:length]

    def start(self, arguments: Sequence[str], cwd: str) -> int:
        self.started.append((list(arguments), cwd))
        self.answering.update(self.pipes)
        return generated.number()

    def run_attached(self, arguments: Sequence[str], cwd: str) -> int:
        self.ran.append((list(arguments), cwd))
        return self.fallback_code

    def runtime(self) -> probe_client.Runtime:
        return probe_client.Runtime(
            environment=self.environment,
            directory=self.directory,
            temp_folder=folder(word()),
            age=lambda: self.age,
            clock=lambda: self.now,
            pause=self.pause,
            is_file=lambda path: path in self.files,
            read_bytes=lambda path: self.files[path],
            has_pipe_folder=self.has_pipe_folder,
            wait_for=self.wait_for,
            open_pipe=lambda name: cast(BinaryIO, self.pipes[name]),
            owned=lambda _: not self.foreign,
            start=self.start,
            run_attached=self.run_attached,
            write=self.lines.append,
        )

    def move_files_to(self, library: str) -> None:
        for path in list(self.files):
            self.files[os.path.join(library, os.path.basename(path))] = self.files.pop(path)
        self.root = library

    def probed(self, *arguments: str) -> int:
        return probe_client.probed(arguments or (self.gate, probe_client.ONLY_OPTION, word()), self.runtime())


def sent(pipe: Pipe) -> dict[str, object]:
    return cast(dict[str, object], json.loads(bytes(pipe.sent).decode()))


def phase_names(pipe: Pipe) -> list[object]:
    return [phase[probe_client.NAME] for phase in cast(list[dict[str, object]], sent(pipe)[probe_client.PHASES])]


def test_must_relay_each_line_the_host_sends_and_end_on_its_exit_code() -> None:
    bench = Bench()
    lines, code = [word(), word()], generated.number()
    pipe = bench.answer([*lines, code])
    assert bench.probed() == code
    assert bench.lines == lines
    assert pipe.shut


def test_must_attach_to_the_pipe_the_gate_library_names_from_its_key_files() -> None:
    bench = Bench()
    pipe = bench.answer([generated.number()])
    bench.probed()
    assert pipe.sent
    assert bench.started == []


def test_control_an_edited_key_file_names_a_pipe_no_running_host_holds() -> None:
    bench = Bench()
    stale = bench.answer([generated.number()])
    bench.files[os.path.join(bench.root, next(iter(bench.key_files)))] = word().encode()
    fresh = bench.answer([generated.number()], now=False)
    bench.probed()
    assert bench.started
    assert fresh.sent
    assert not stale.sent


def test_control_another_owner_names_a_pipe_no_running_host_holds() -> None:
    bench = Bench()
    stale = bench.answer([generated.number()])
    bench.owner = word()
    bench.environment[bench.owner_variable] = bench.owner
    bench.answer([generated.number()], now=False)
    bench.probed()
    assert not stale.sent


def test_must_send_the_probe_its_test_checkout_folder_environment_and_timed_phases() -> None:
    bench = Bench()
    age = float(generated.number())
    bench.age = age
    pipe = bench.answer([generated.number()])
    only = word()
    bench.probed(bench.gate, probe_client.ONLY_OPTION, only)
    request = sent(pipe)
    assert request[probe_client.ONLY] == only
    assert request[probe_client.REPO_PATH] == bench.root
    assert request[probe_client.DIRECTORY] == bench.directory
    assert request[probe_client.ENVIRONMENT] == bench.environment
    started, _ = cast(list[dict[str, object]], request[probe_client.PHASES])
    assert started == probe_client.phase(probe_client.START_PHASE, age)
    assert phase_names(pipe) == [probe_client.START_PHASE, probe_client.ATTACH_PHASE]


def test_must_send_no_start_phase_when_the_start_was_never_measured() -> None:
    bench = Bench()
    bench.age = None
    pipe = bench.answer([generated.number()])
    bench.probed(bench.gate, probe_client.ONLY_OPTION, word())
    assert phase_names(pipe) == [probe_client.ATTACH_PHASE]


def test_must_start_a_host_on_the_pipe_in_the_temp_folder_when_none_answers() -> None:
    bench = Bench()
    pipe = bench.answer([generated.number()], now=False)
    runtime = bench.runtime()
    probe_client.probed((bench.gate, probe_client.ONLY_OPTION, word()), runtime)
    assert bench.started == [(probe_client.host_command(bench.root, bench.name()), runtime.temp_folder)]
    assert phase_names(pipe) == [probe_client.START_PHASE, probe_client.STARTED_PHASE]


def test_must_pause_out_each_slice_a_wait_returned_from_at_once() -> None:
    bench = Bench()
    bench.waits_block = False
    bench.probed()
    assert (len(bench.paused), all(seconds > probe_client.NO_TIME_LEFT for seconds in bench.paused)) == (
        len(bench.waits),
        True,
    )


def test_control_a_wait_that_spent_its_whole_slice_pauses_no_further() -> None:
    bench = Bench()
    bench.probed()
    assert set(bench.paused) == {float(probe_client.NO_TIME_LEFT)}


def test_must_fail_naming_the_pipe_when_a_started_host_never_answers() -> None:
    bench = Bench()
    assert bench.probed() == probe_client.FAILED
    seconds = bench.settings[probe_client.START_SETTING]
    assert bench.lines == [probe_client.UNREACHED_LINE.format(pipe=bench.name(), seconds=seconds)]


def test_must_send_nothing_to_a_pipe_another_account_holds() -> None:
    bench = Bench()
    pipe = bench.answer([generated.number()])
    bench.foreign = True
    assert bench.probed() == probe_client.FAILED
    assert not pipe.sent
    assert bench.lines == [probe_client.FOREIGN_LINE.format(pipe=bench.name())]
    assert pipe.shut


def test_must_fail_when_the_host_closes_before_an_exit_code() -> None:
    bench = Bench()
    line = word()
    bench.answer([line])
    assert bench.probed() == probe_client.FAILED
    assert bench.lines == [line, probe_client.CLOSED_LINE]


def test_control_a_boolean_from_the_host_is_no_exit_code() -> None:
    bench = Bench()
    code = generated.number()
    bench.answer([True, code])
    assert bench.probed() == code


def test_must_run_the_gate_in_pwsh_when_no_owner_is_named() -> None:
    bench = Bench()
    bench.environment = {}
    only = word()
    assert bench.probed(bench.gate, probe_client.ONLY_OPTION, only) == bench.fallback_code
    command = [probe_client.POWERSHELL, probe_client.FILE_OPTION, bench.gate, probe_client.ONLY_OPTION, only]
    assert bench.ran == [(command, bench.directory)]


def test_must_run_the_gate_in_pwsh_when_no_folder_is_named_for_the_pipe() -> None:
    bench = Bench()
    pipe = bench.answer([generated.number()])
    bench.has_pipe_folder = False
    assert bench.probed() == bench.fallback_code
    assert (bool(bench.ran), bench.started, bench.waits, bool(pipe.sent)) == (True, [], [], False)


def test_control_an_owner_variable_naming_a_blank_value_names_no_owner() -> None:
    bench = Bench()
    bench.environment[bench.owner_variable] = generated.blank()
    bench.probed()
    assert bench.ran


def test_must_find_the_library_the_library_variable_names_beside_a_gate_with_none_of_its_own() -> None:
    bench = Bench()
    name = word()
    library = os.path.join(bench.directory, name)
    bench.move_files_to(library)
    bench.files.pop(os.path.join(library, probe_client.REPO_GATE_ENTRY))
    bench.environment[probe_client.GATE_LIBRARY_VARIABLE] = os.path.join(name, generated.file_name(word()))
    bench.gate = os.path.join(folder(word()), workspace_names.GATE_PS1)
    pipe = bench.answer([generated.number()])
    bench.probed()
    assert pipe.sent


def test_control_no_library_variable_and_no_library_beside_the_gate_runs_pwsh() -> None:
    bench = Bench()
    bench.files.pop(os.path.join(bench.root, probe_client.REPO_GATE_ENTRY))
    bench.probed()
    assert bench.ran


def test_must_refuse_a_command_line_that_is_not_a_gate_and_its_only_test() -> None:
    bench = Bench()
    assert bench.probed(bench.gate, word(), word()) == probe_client.FAILED
    assert bench.lines == [probe_client.USAGE_LINE]


def test_must_refuse_a_script_that_is_not_a_gate_and_run_nothing() -> None:
    bench = Bench()
    other = os.path.join(bench.root, generated.file_name(generated.extension()))
    assert bench.probed(other, probe_client.ONLY_OPTION, word()) == probe_client.FAILED
    assert (bench.lines, bench.ran, bench.started) == ([probe_client.USAGE_LINE], [], [])


def test_must_read_a_missing_process_start_as_no_age() -> None:
    assert probe_client.age_of(None, float(generated.number())) is None


def test_must_read_a_filetime_start_as_seconds_since_it() -> None:
    seconds, now = generated.number(), generated.number()
    created = (now - seconds) * probe_client.FILETIME_TICKS_PER_SECOND + probe_client.FILETIME_UNIX_START
    assert probe_client.age_of(created, float(now)) == seconds
