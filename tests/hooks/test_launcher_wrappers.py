import dataclasses
import io
from collections.abc import Callable
from typing import NamedTuple, TextIO

import pytest

from harness import launch_dispatcher, launch_prompt, launch_session_start, launch_stop
from harness.shared import exit_codes
from harness.testing import generated
from tests import picks

Run = Callable[..., BaseException | None]


class Planted(LookupError):
    pass


@dataclasses.dataclass
class Streams:
    stdin: TextIO = dataclasses.field(default_factory=io.StringIO)
    argv: list[str] = dataclasses.field(default_factory=lambda: [generated.lowercase_token()])


@dataclasses.dataclass(frozen=True)
class Load:
    path: str
    run_name: object
    stdin: str
    argv: list[str]


class Loader:
    def __init__(self, streams: Streams, ending: BaseException | None = None) -> None:
        self.streams = streams
        self.ending = ending
        self.calls: list[Load] = []

    def __call__(self, path: str, run_name: object) -> object:
        self.calls.append(Load(path, run_name, self.streams.stdin.read(), list(self.streams.argv)))
        if self.ending is not None:
            raise self.ending
        return self.calls


class Launched(NamedTuple):
    result: BaseException | None
    loader: Loader
    text: str
    path: str


def launched(run: Run, ending: BaseException | None = None) -> Launched:
    streams, text, path = Streams(), generated.text(), generated.lowercase_token()
    loader = Loader(streams, ending)
    return Launched(run(text.encode(), path, loader, streams=streams), loader, text, path)


def handed(run: Run) -> tuple[BaseException | None, str, str]:
    found = launched(run)
    result, loader, text = found.result, found.loader, found.text
    return result, picks.first(loader.calls).stdin, text


def loaded_as(run: Run) -> tuple[str, object, str]:
    found = launched(run)
    loader, path = found.loader, found.path
    return picks.first(loader.calls).path, picks.first(loader.calls).run_name, path


def exit_failure(run: Run) -> tuple[type, bool]:
    code = generated.number()
    failure = picks.first(launched(run, SystemExit(code)))
    return type(failure), str(code) in str(failure)


def raised(run: Run) -> bool:
    error = Planted(generated.text())
    return picks.first(launched(run, error)) is error


def kept_arguments(run: Run) -> bool:
    streams = Streams()
    before = list(streams.argv)
    loader = Loader(streams)
    run(generated.text().encode(), generated.lowercase_token(), loader, streams=streams)
    return picks.first(loader.calls).argv == before


def test_must_hand_the_dispatcher_stdins_bytes_and_report_no_failure() -> None:
    result, read, text = handed(launch_dispatcher.run)
    assert (result, read) == (None, text)


def test_must_run_the_dispatcher_by_its_path_as_main() -> None:
    path, name, asked = loaded_as(launch_dispatcher.run)
    assert (path, name) == (asked, launch_dispatcher.RUN_NAME)


def test_must_report_a_dispatcher_that_exits_with_a_failing_code() -> None:
    assert exit_failure(launch_dispatcher.run) == (RuntimeError, True)


def test_must_return_the_error_a_dispatcher_raises() -> None:
    assert raised(launch_dispatcher.run)


def test_control_a_dispatcher_that_ends_cleanly_ends_the_launch() -> None:
    given = SystemExit(exit_codes.SUCCEEDED)
    with pytest.raises(SystemExit):
        launched(launch_dispatcher.run, given)


def test_control_the_dispatcher_launcher_passes_no_load_time() -> None:
    assert kept_arguments(launch_dispatcher.run)


def test_must_hand_the_prompt_hook_stdins_bytes_and_report_no_failure() -> None:
    result, read, text = handed(launch_prompt.run)
    assert (result, read) == (None, text)


def test_must_run_the_prompt_hook_by_its_path_as_main() -> None:
    path, name, asked = loaded_as(launch_prompt.run)
    assert (path, name) == (asked, launch_prompt.RUN_NAME)


def test_must_report_a_prompt_hook_that_exits_with_a_failing_code() -> None:
    assert exit_failure(launch_prompt.run) == (RuntimeError, True)


def test_must_return_the_error_a_prompt_hook_raises() -> None:
    assert raised(launch_prompt.run)


def test_control_a_prompt_hook_that_ends_cleanly_ends_the_launch() -> None:
    given = SystemExit(exit_codes.SUCCEEDED)
    with pytest.raises(SystemExit):
        launched(launch_prompt.run, given)


def test_control_the_prompt_launcher_passes_no_load_time() -> None:
    assert kept_arguments(launch_prompt.run)


def test_must_hand_the_session_start_hook_stdins_bytes_and_report_no_failure() -> None:
    result, read, text = handed(launch_session_start.run)
    assert (result, read) == (None, text)


def test_must_run_the_session_start_hook_by_its_path_as_main() -> None:
    path, name, asked = loaded_as(launch_session_start.run)
    assert (path, name) == (asked, launch_session_start.RUN_NAME)


def test_must_report_a_session_start_hook_that_exits_with_a_failing_code() -> None:
    assert exit_failure(launch_session_start.run) == (RuntimeError, True)


def test_must_return_the_error_a_session_start_hook_raises() -> None:
    assert raised(launch_session_start.run)


def test_control_a_session_start_hook_that_ends_cleanly_ends_the_launch() -> None:
    given = SystemExit(exit_codes.SUCCEEDED)
    with pytest.raises(SystemExit):
        launched(launch_session_start.run, given)


def test_control_the_session_start_launcher_passes_no_load_time() -> None:
    assert kept_arguments(launch_session_start.run)


def test_must_hand_the_stop_hook_stdins_bytes_and_report_no_failure() -> None:
    result, read, text = handed(launch_stop.run)
    assert (result, read) == (None, text)


def test_must_run_the_stop_hook_by_its_path_as_main() -> None:
    path, name, asked = loaded_as(launch_stop.run)
    assert (path, name) == (asked, launch_stop.RUN_NAME)


def test_must_report_a_stop_hook_that_exits_with_a_failing_code() -> None:
    assert exit_failure(launch_stop.run) == (RuntimeError, True)


def test_must_return_the_error_a_stop_hook_raises() -> None:
    assert raised(launch_stop.run)


def test_control_a_stop_hook_that_ends_cleanly_ends_the_launch() -> None:
    given = SystemExit(exit_codes.SUCCEEDED)
    with pytest.raises(SystemExit):
        launched(launch_stop.run, given)


def test_must_start_the_stop_s_statuses_with_its_payload_before_the_hook_loads() -> None:
    streams, raw, seen = Streams(), generated.text().encode(), list[tuple[bytes, int]]()
    loader = Loader(streams)
    launch_stop.run(
        raw,
        generated.lowercase_token(),
        loader,
        streams=streams,
        ahead=lambda given: seen.append((given, len(loader.calls))),
    )
    assert (seen, len(loader.calls)) == ([(raw, len(()))], len(seen))


def test_must_tell_the_stop_hook_when_its_load_began() -> None:
    streams, path, began = Streams(), generated.lowercase_token(), float(generated.number())
    loader = Loader(streams)
    launch_stop.run(generated.text().encode(), path, loader, lambda: began, streams=streams)
    assert picks.first(loader.calls).argv == [path, launch_stop.LOAD_STARTED, repr(began)]
