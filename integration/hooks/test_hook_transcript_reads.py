import builtins
import contextlib
import dataclasses
import functools
import importlib
import json
import os
import sys
import traceback
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

import pytest

import harness
from harness.adapters import file_io
from harness.entries import live_adapters, settings_sample_lint
from harness.hooks import (
    agents_doc_check,
    answer_owed,
    artifact_check,
    card_owed,
    card_owed_check,
    coordination,
    declaration_fields,
    deferral_check,
    gate_cadence_check,
    goal_check,
    invoke_deferred_refusal_reminder,
    invoke_page_read_reminder,
    message_display_check,
    parking_lot_fields,
    peer_message_check,
    prompt_check,
    push_check,
    rejection_hold,
    session_start,
    stop_check,
    stop_tokens,
    user_settings,
)
from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    git_args,
    json_fields,
    plain_words,
    plugin_hooks,
    pwsh_args,
    session_home,
    text_lines,
    workspace_names,
)
from harness.skills.parking_lot import parking_lot
from harness.testing import generated
from integration import checked_in
from tests import picks
from tests.words import folder, line, word


@dataclasses.dataclass(frozen=True)
class Budget:
    first_turn: int
    appended_turns: int
    fixture_turns: int
    allowance_bytes: int
    growth_slack_bytes: int
    share_divisor: int
    filler_length: int
    reader_depth: int
    heaviest_shown: int
    stop_budget: int


BUDGET = Budget(**checked_in.module_data(__file__))
PACKAGE = harness.__name__ + plain_words.FULL_STOP
BOARD = generated.host()
REPO = generated.repo_name()
SESSION = generated.session_id()
STOP_STATE = generated.lowercase_token()
CALL_PREFIX = word()
FIXTURE_ROOT = folder(word())
PAGE_URL = parking_lot.ARTIFACT_HOST + parking_lot.ARTIFACT_PATH + word()
GOAL = line(word(), word(), word())
PROBED_TEST = (
    session_home.SLASH.join((word(), word() + workspace_names.PYTHON_SUFFIX))
    + gate_cadence_check.TEST_SEPARATOR
    + word()
)
UNREGISTERED_SESSION = generated.session_id()
WAITING_TEXT = stop_tokens.WAITING + stop_tokens.TOKEN_COLON + plain_words.SPACE + line(REPO, word(), GOAL, word())
AGENTS_FOLDER = generated.uppercase_token()
REPOS_FOLDER = generated.uppercase_token()
GUIDE_TEMPLATE = session_home.SLASH.join(
    (AGENTS_FOLDER, REPOS_FOLDER, agents_doc_check.REPO_SLOT + workspace_names.MARKDOWN_SUFFIX)
)
GATE_SOURCE = """\
param([string]{only})
"""
READER_JOIN = " < "
LABEL_MARK = ":"


def repo_path(*parts: str) -> str:
    return os.path.join(FIXTURE_ROOT, REPO, *parts)


def python_file() -> str:
    return word() + workspace_names.PYTHON_SUFFIX


TOOL_INPUTS: dict[str, dict[str, Any]] = {
    claude_code_protocol.POWERSHELL: {claude_code_protocol.COMMAND: line(git_args.GIT, git_args.STATUS)},
    claude_code_protocol.EDIT: {
        claude_code_protocol.FILE_PATH: repo_path(python_file()),
        claude_code_protocol.OLD_STRING: word(),
        claude_code_protocol.NEW_STRING: word(),
    },
    claude_code_protocol.WRITE: {
        claude_code_protocol.FILE_PATH: repo_path(python_file()),
        claude_code_protocol.CONTENT: word(),
    },
    claude_code_protocol.NOTEBOOK_EDIT: {
        claude_code_protocol.NOTEBOOK_PATH: repo_path(word()),
        claude_code_protocol.NEW_SOURCE: word(),
    },
    claude_code_protocol.READ: {claude_code_protocol.FILE_PATH: repo_path(python_file())},
    claude_code_protocol.GREP: {claude_code_protocol.PATTERN: word(), claude_code_protocol.SEARCH_PATH: repo_path()},
    claude_code_protocol.GLOB: {claude_code_protocol.PATTERN: word()},
    claude_code_protocol.ARTIFACT_DATA: {
        claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_QUERY,
        claude_code_protocol.ARTIFACT_URL: PAGE_URL,
        claude_code_protocol.COLLECTION: parking_lot_fields.QUESTIONS,
    },
    claude_code_protocol.ARTIFACT: {claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_LIST},
    claude_code_protocol.SEND_MESSAGE: {claude_code_protocol.SEND_TO: word(), claude_code_protocol.MESSAGE: word()},
    claude_code_protocol.PUSH_NOTIFICATION: {claude_code_protocol.MESSAGE: word()},
}


def record_line(record: dict[str, Any]) -> str:
    return json.dumps(record, separators=json_fields.COMPACT_SEPARATORS) + text_lines.LINE_END


def short_id(index: int) -> str:
    return parking_lot_fields.QUESTION_LETTER + str(index)


def turn(index: int) -> str:
    call_id = CALL_PREFIX + str(index)
    edit = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: call_id,
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.EDIT,
        claude_code_protocol.TOOL_INPUT_FIELD: {claude_code_protocol.FILE_PATH: repo_path(python_file())},
    }
    asked = line(word(), short_id(index), generated.lowercase_token(BUDGET.filler_length))
    said = {
        claude_code_protocol.TYPE: claude_code_protocol.TEXT,
        claude_code_protocol.TEXT: line(word(), short_id(index)),
    }
    result = {claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT, claude_code_protocol.TOOL_USE_ID: call_id}
    records = [
        {
            claude_code_protocol.TYPE: claude_code_protocol.USER,
            claude_code_protocol.ORIGIN: {claude_code_protocol.ORIGIN_KIND: claude_code_protocol.HUMAN},
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: asked},
        },
        {
            claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [said, edit]},
        },
        {
            claude_code_protocol.TYPE: claude_code_protocol.USER,
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [result]},
        },
    ]
    return "".join(record_line(record) for record in records)


@functools.cache
def turns(first: int, count: int) -> str:
    return "".join(turn(index) for index in range(first, first + count))


def started() -> str:
    return record_line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.SYSTEM,
            claude_code_protocol.TIMESTAMP: datetime.now(UTC).isoformat(),
        }
    )


def call_and_result(call_id: str, tool_input: dict[str, Any]) -> list[dict[str, Any]]:
    use = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: call_id,
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.ARTIFACT_DATA,
        claude_code_protocol.TOOL_INPUT_FIELD: tool_input,
    }
    result = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: call_id,
        claude_code_protocol.CONTENT: word(),
    }
    return [
        {
            claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [use]},
        },
        {
            claude_code_protocol.TYPE: claude_code_protocol.USER,
            claude_code_protocol.PERMISSION_DECISION: {
                claude_code_protocol.DECISION: claude_code_protocol.DECISION_ACCEPT
            },
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [result]},
        },
    ]


def page_set(doc_id: str) -> dict[str, Any]:
    return {
        claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_SET,
        claude_code_protocol.ARTIFACT_URL: PAGE_URL,
        claude_code_protocol.COLLECTION: parking_lot_fields.QUESTIONS,
        claude_code_protocol.DOC_ID: doc_id,
        claude_code_protocol.DOCUMENT_DATA: {parking_lot_fields.STATUS: parking_lot_fields.OPEN},
    }


def parked_id() -> str:
    return short_id(generated.number()) + parking_lot_fields.ID_JOIN + word()


def session_head() -> str:
    board_url, collection = coordination.config(coordination.process_board(fresh_adapters()))
    goal = {
        claude_code_protocol.TYPE: claude_code_protocol.GOAL_STATUS,
        claude_code_protocol.GOAL_MET: False,
        claude_code_protocol.GOAL_CONDITION: GOAL,
    }
    row = {
        claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_SET,
        claude_code_protocol.ARTIFACT_URL: board_url,
        claude_code_protocol.COLLECTION: collection,
        claude_code_protocol.DOC_ID: SESSION,
        claude_code_protocol.DOCUMENT_DATA: {coordination.SESSIONID: SESSION},
    }
    records = [
        {claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT, claude_code_protocol.ATTACHMENT: goal},
        *call_and_result(word(), row),
        *call_and_result(word(), page_set(parked_id())),
    ]
    return started() + "".join(record_line(record) for record in records)


def session_state(claude_root: Path) -> None:
    from tests import declaration_fixtures

    page = claude_root / claude_temp.PARKING_LOT / SESSION
    page.mkdir(parents=True)
    (page / parking_lot_fields.STATE_FILE).write_text(
        json.dumps({parking_lot_fields.STATE_URL: PAGE_URL}), encoding=text_lines.UTF8
    )
    declaration = {declaration_fields.REPOS: {REPO: [{declaration_fields.ITEM: GOAL, declaration_fields.DONE: False}]}}
    declaration_fixtures.write(
        str(claude_root / claude_temp.WORK_PRODUCTS / (SESSION + session_home.JSON_SUFFIX)), declaration, files=file_io
    )


def workspace_with_repo(root: Path) -> Path:
    (root / REPO / session_home.DOT_GIT).mkdir(parents=True)
    (root / REPO / workspace_names.GATE_PS1).write_text(
        GATE_SOURCE.format(only=gate_cadence_check.ONLY_PARAMETER), encoding=text_lines.UTF8
    )
    guides = root / AGENTS_FOLDER / REPOS_FOLDER
    guides.mkdir(parents=True)
    (guides / (REPO + workspace_names.MARKDOWN_SUFFIX)).write_text(GOAL, encoding=text_lines.UTF8)
    return root


def workspace() -> Path:
    return Path(os.environ[session_home.WORKSPACE_VARIABLE])


def gate_command() -> str:
    return pwsh_args.FILE_COMMAND.format(workspace() / REPO / workspace_names.GATE_PS1)


def gate_launch() -> tuple[str, dict[str, Any]]:
    return claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: gate_command()}


def probe_command() -> str:
    return line(
        gate_command(), gate_cadence_check.ONLY_OPTION, plain_words.APOSTROPHE + PROBED_TEST + plain_words.APOSTROPHE
    )


def probe_launch() -> tuple[str, dict[str, Any]]:
    return claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: probe_command()}


def page_write() -> tuple[str, dict[str, Any]]:
    return claude_code_protocol.ARTIFACT_DATA, page_set(parked_id())


def repo_edit() -> tuple[str, dict[str, Any]]:
    return claude_code_protocol.EDIT, {
        claude_code_protocol.FILE_PATH: str(workspace() / REPO / python_file()),
        claude_code_protocol.OLD_STRING: word(),
        claude_code_protocol.NEW_STRING: word(),
    }


READING_INPUTS: dict[str, Callable[[], tuple[str, dict[str, Any]]]] = {
    gate_cadence_check.__name__: probe_launch,
    card_owed_check.__name__: gate_launch,
    artifact_check.__name__: page_write,
    agents_doc_check.__name__: repo_edit,
}


@pytest.fixture
def transcript(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(env_names.CLAUDE_CODE_TMPDIR, str(tmp_path / claude_temp.CLAUDE))
    monkeypatch.setenv(env_names.HARNESS_BOARD_URL, BOARD)
    monkeypatch.setenv(env_names.HARNESS_REPO_GUIDE, GUIDE_TEMPLATE)
    monkeypatch.setenv(session_home.WORKSPACE_VARIABLE, str(workspace_with_repo(tmp_path / word())))
    monkeypatch.setenv(claude_code_protocol.CONFIG_DIR_ENV, str(tmp_path))
    session_state(tmp_path / claude_temp.CLAUDE / claude_temp.CLAUDE)
    path = tmp_path / claude_code_protocol.PROJECTS_FOLDER / word() / (SESSION + claude_code_protocol.TRANSCRIPT_SUFFIX)
    path.parent.mkdir(parents=True)
    path.write_bytes((session_head() + turns(BUDGET.first_turn, BUDGET.fixture_turns)).encode(text_lines.UTF8))
    return path


ADAPTERS = os.path.dirname(os.path.abspath(file_io.__file__))
PACKAGE_ROOT = os.path.dirname(os.path.abspath(harness.__file__))


def frame_label(frame: traceback.FrameSummary) -> str:
    return os.path.basename(frame.filename) + LABEL_MARK + frame.name


def reading_frame(stack: list[traceback.FrameSummary]) -> str:
    chain = [
        frame_label(frame)
        for frame in reversed(stack)
        if os.path.dirname(os.path.abspath(frame.filename)).startswith(PACKAGE_ROOT)
        and os.path.dirname(os.path.abspath(frame.filename)) != ADAPTERS
    ]
    return READER_JOIN.join(chain[: BUDGET.reader_depth]) or frame_label(picks.last(stack))


class Meter:
    def __init__(self, target: Path) -> None:
        self.name = os.path.normcase(target.name)
        self.within = os.path.normcase(os.path.abspath(target.parent.parent))
        self.counts: list[int] = []
        self.by_reader: dict[str, list[int]] = {}
        self.starts: dict[str, set[int]] = {}

    def wrap(self, real: Callable[..., Any]) -> Callable[..., Any]:
        meter = self

        def opened(file: Any, *args: Any, **kwargs: Any) -> Any:
            handle = real(file, *args, **kwargs)
            try:
                opened_path = os.path.normcase(os.path.abspath(os.fspath(file)))
                same = os.path.basename(opened_path) == meter.name and opened_path.startswith(meter.within)
            except TypeError:
                same = False
            *callers, _ = traceback.extract_stack()
            reader = reading_frame(callers)
            return Counted(handle, meter, reader) if same else handle

        return opened

    @property
    def read(self) -> int:
        return sum(self.counts)

    def heaviest(self) -> list[tuple[str, int, list[int]]]:
        totals = {reader: sum(counts) for reader, counts in self.by_reader.items()}
        ranked = sorted(totals, key=totals.__getitem__, reverse=True)[: BUDGET.heaviest_shown]
        return [(reader, totals[reader], sorted(self.starts.get(reader, set()))) for reader in ranked]


class Counted:
    def __init__(self, handle: Any, meter: Meter, reader: str) -> None:
        self.handle, self.meter, self.reader = handle, meter, reader

    def __getattr__(self, name: str) -> Any:
        return getattr(self.handle, name)

    def counted(self, data: Any) -> Any:
        if data:
            self.add(len(data))
        return data

    def seek(self, *args: Any) -> Any:
        landed = self.handle.seek(*args)
        self.meter.starts.setdefault(self.reader, set()).add(landed)
        return landed

    def add(self, count: int) -> None:
        self.meter.counts.append(count)
        self.meter.by_reader.setdefault(self.reader, []).append(count)

    def read(self, *args: Any) -> Any:
        return self.counted(self.handle.read(*args))

    def readline(self, *args: Any) -> Any:
        return self.counted(self.handle.readline(*args))

    def readlines(self, *args: Any) -> list[Any]:
        read: list[Any] = self.handle.readlines(*args)
        self.add(sum(len(each) for each in read))
        return read

    def __iter__(self) -> Iterator[Any]:
        for each in self.handle:
            yield self.counted(each)

    def __enter__(self) -> Counted:
        self.handle.__enter__()
        return self

    def __exit__(self, *details: Any) -> Any:
        return self.handle.__exit__(*details)


def fresh_adapters() -> Any:
    global live_adapters
    live_adapters = importlib.import_module(live_adapters.__name__)
    return live_adapters.live()


def fresh_modules() -> None:
    kept = user_settings.__name__
    for name in list(sys.modules):
        if name.startswith(PACKAGE) and name != kept:
            del sys.modules[name]


type Run = Callable[[Path], Any]
type Table = Callable[[ModuleType], tuple[tuple[str, Any, Any], ...]]


def pre_gates(module: ModuleType) -> tuple[tuple[str, Any, Any], ...]:
    return tuple(module.PRE_GATES)


def post_reminders(module: ModuleType) -> tuple[tuple[str, Any, Any], ...]:
    return tuple(module.POST_REMINDERS)


def dispatcher_runs(table: Table, event: str) -> list[tuple[str, Run]]:
    runs: list[tuple[str, Run]] = []
    for name, tools, _adapter in table(dispatcher):
        tool = claude_code_protocol.POWERSHELL if tools is dispatcher.ALL_TOOLS or not tools else picks.first(tools)

        def run(path: Path, name: str = name, tool: str = tool) -> Any:
            from harness.hooks import invoke_hook_dispatcher

            adapter = next(found for gate, _, found in table(invoke_hook_dispatcher) if gate == name)
            reading = READING_INPUTS.get(name)
            tool, tool_input = reading() if reading else (tool, TOOL_INPUTS.get(tool, {}))
            payload = {
                claude_code_protocol.SESSION_ID: SESSION,
                claude_code_protocol.TRANSCRIPT_PATH: str(path),
                claude_code_protocol.TOOL_NAME: tool,
                claude_code_protocol.TOOL_INPUT: tool_input,
                claude_code_protocol.TOOL_RESPONSE: {},
                claude_code_protocol.TOOL_USE_ID: generated.session_id(),
                claude_code_protocol.CWD: str(path.parent),
                claude_code_protocol.HOOK_EVENT_NAME: event,
            }
            return adapter(
                importlib.import_module(name),
                invoke_hook_dispatcher.Call(payload, os.environ, file_io, fresh_adapters()),
            )

        runs.append((name, run))
    return runs


def label(function: Callable[..., Any]) -> str:
    return picks.last(function.__module__.rpartition(plain_words.FULL_STOP)) + plain_words.FULL_STOP + function.__name__


def prompt_run(path: Path) -> Any:
    from harness.hooks import prompt_check

    payload = {
        claude_code_protocol.SESSION_ID: SESSION,
        claude_code_protocol.TRANSCRIPT_PATH: str(path),
        claude_code_protocol.HOOK_EVENT_NAME: claude_code_protocol.USER_PROMPT_SUBMIT,
        claude_code_protocol.PROMPT: claude_code_protocol.GOAL_COMMAND + plain_words.SPACE + GOAL,
    }
    return prompt_check.respond(json.dumps(payload), prompt_check.process_prompts(fresh_adapters()), confined_as_given)


def confined_as_given(given: object) -> str | None:
    return given if isinstance(given, str) else None


class Untimed:
    def span(self, name: str) -> contextlib.AbstractContextManager[object]:
        return contextlib.nullcontext()


def session_start_run(path: Path) -> Any:
    from harness.adapters import session_start_io
    from harness.hooks import session_start

    payload = {
        claude_code_protocol.SESSION_ID: SESSION,
        claude_code_protocol.TRANSCRIPT_PATH: str(path),
        claude_code_protocol.HOOK_EVENT_NAME: claude_code_protocol.SESSION_START,
        claude_code_protocol.SOURCE: session_start.COMPACT,
    }
    return session_start.answered_step(payload, session_start_io.process_start(fresh_adapters()), Untimed())


def unregistered_run(path: Path) -> Any:
    from harness.hooks import coordination as board

    return board.registered([str(path)], UNREGISTERED_SESSION, board.process_board(fresh_adapters()))


def consented_run(path: Path) -> Any:
    from harness.hooks import coordination as board

    return board.consented([str(path)], board.process_board(fresh_adapters()))


def cadence_probe_run(path: Path) -> Any:
    from harness.hooks import gate_cadence_check

    return gate_cadence_check.evaluate(
        probe_command(), str(path), cadence=gate_cadence_check.process_cadence(fresh_adapters())
    )


def card_starting_run(path: Path) -> Any:
    from harness.hooks import card_owed

    return card_owed.live_starting(SESSION, str(workspace() / REPO), adapters=fresh_adapters())


def stop_run(path: Path) -> Any:
    from harness.hooks import stop_check

    payload = {
        claude_code_protocol.SESSION_ID: SESSION,
        claude_code_protocol.TRANSCRIPT_PATH: str(path),
        claude_code_protocol.STOP_HOOK_ACTIVE: False,
        claude_code_protocol.LAST_ASSISTANT_MESSAGE: WAITING_TEXT,
    }
    state = str(path.parent.parent / STOP_STATE)
    return stop_check.decide(payload, str(path), state, BUDGET.stop_budget, adapters=fresh_adapters())


def message_display_run(path: Path) -> Any:
    from harness.hooks import message_display_check

    event = {message_display_check.DELTA: short_id(generated.number()) + plain_words.SPACE + WAITING_TEXT}
    return message_display_check.respond(event, str(path), fresh_adapters(), {})


PROMPT = label(prompt_check.respond)
SESSION_START = label(session_start.answered_step)
REGISTERED = label(coordination.registered)
CONSENTED = label(coordination.consented)
CADENCE_PROBE = label(gate_cadence_check.evaluate)
CARD_STARTING = label(card_owed.live_starting)
MESSAGE_DISPLAY = label(message_display_check.respond)
EVENT_RUNS: dict[str, list[tuple[str, Run]]] = {
    claude_code_protocol.PRE_TOOL_USE: [
        *dispatcher_runs(pre_gates, claude_code_protocol.PRE_TOOL_USE),
        (CARD_STARTING, card_starting_run),
        (CADENCE_PROBE, cadence_probe_run),
    ],
    claude_code_protocol.POST_TOOL_USE: dispatcher_runs(post_reminders, claude_code_protocol.POST_TOOL_USE),
    claude_code_protocol.STOP_EVENT: [(stop_check.__name__, stop_run), (CONSENTED, consented_run)],
    claude_code_protocol.USER_PROMPT_SUBMIT: [(PROMPT, prompt_run), (REGISTERED, unregistered_run)],
    claude_code_protocol.SESSION_START: [(SESSION_START, session_start_run)],
    claude_code_protocol.MESSAGE_DISPLAY: [(MESSAGE_DISPLAY, message_display_run)],
}
LAUNCHED = dict.fromkeys(
    [*settings_sample_lint.COMMITTED_LAUNCHERS, *(event for event, _, _ in plugin_hooks.LAUNCHERS)]
)
RUNS: list[tuple[str, str, Run]] = [(event, name, run) for event in LAUNCHED for name, run in EVENT_RUNS[event]]
READERS = {
    peer_message_check.__name__,
    goal_check.__name__,
    gate_cadence_check.__name__,
    agents_doc_check.__name__,
    artifact_check.__name__,
    push_check.__name__,
    deferral_check.__name__,
    answer_owed.__name__,
    rejection_hold.__name__,
    invoke_page_read_reminder.__name__,
    invoke_deferred_refusal_reminder.__name__,
    stop_check.__name__,
    MESSAGE_DISPLAY,
    PROMPT,
    SESSION_START,
    CARD_STARTING,
    CADENCE_PROBE,
    REGISTERED,
    CONSENTED,
}
EARLY_REFUSALS = tuple(
    stop_check.BLOCK_SIGNAL_PREFIX + tag
    for tag in (stop_check.UNREGISTERED_TAG, stop_check.UNCONSENTED_TAG, stop_check.GOAL_TAG)
)


@pytest.fixture(autouse=True)
def original_modules() -> Iterator[None]:
    saved = dict(sys.modules)
    yield
    for name in [name for name in sys.modules if name not in saved]:
        del sys.modules[name]
    sys.modules.update(saved)


def grow(path: Path, first: int, count: int) -> int:
    added = turns(first, count)
    file_io.append_text(str(path), added, newline=text_lines.LINE_END)
    return len(added.encode(text_lines.UTF8))


def metered(path: Path, run: Callable[[Path], Any]) -> Meter:
    fresh_modules()
    meter = Meter(path)
    real_open = builtins.open
    builtins.open = meter.wrap(real_open)
    try:
        run(path)
    finally:
        builtins.open = real_open
    return meter


class SecondRun(NamedTuple):
    read: int
    appended: int
    readers: list[tuple[str, int, list[int]]]


def second_run_reads(
    path: Path, run: Callable[[Path], Any], index: int = BUDGET.first_turn + BUDGET.fixture_turns
) -> SecondRun:
    fresh_modules()
    run(path)
    appended = grow(path, index, BUDGET.appended_turns)
    meter = metered(path, run)
    return SecondRun(meter.read, appended, meter.heaviest())


def grown_run_reads(path: Path, run: Callable[[Path], Any]) -> SecondRun:
    grown_from = BUDGET.first_turn + BUDGET.fixture_turns + BUDGET.appended_turns
    grow(path, grown_from, BUDGET.fixture_turns)
    return second_run_reads(path, run, grown_from + BUDGET.fixture_turns)


def readers_of(transcript: Path) -> set[str]:
    reading = set()
    for index, (_, name, run) in enumerate(RUNS):
        copy = transcript.parent.parent / str(index) / transcript.name
        copy.parent.mkdir(parents=True)
        copy.write_bytes(transcript.read_bytes())
        if metered(copy, run).read:
            reading.add(name)
    return reading


def bare_transcript(tmp_path: Path) -> Path:
    path = tmp_path / claude_code_protocol.PROJECTS_FOLDER / word() / (SESSION + claude_code_protocol.TRANSCRIPT_SUFFIX)
    path.parent.mkdir(parents=True)
    path.write_bytes((started() + turn(BUDGET.first_turn)).encode(text_lines.UTF8))
    return path


def whole(path: Path) -> Any:
    with open(path, file_io.READ_BYTES) as handle:
        return len(handle.read())


def share(path: Path) -> Any:
    with open(path, file_io.READ_BYTES) as handle:
        return len(handle.read(path.stat().st_size // BUDGET.share_divisor))


@pytest.mark.parametrize(("event", "name", "run"), RUNS, ids=[name for _, name, _ in RUNS])
def test_must_read_only_what_the_transcript_gained_since_the_last_call(
    event: str, name: str, run: Callable[[Path], Any], transcript: Path
) -> None:
    read, appended, readers = second_run_reads(transcript, run)
    assert read <= appended + BUDGET.allowance_bytes, (event, name, read, appended, readers)
    found = grown_run_reads(transcript, run)
    larger, larger_readers = found.read, found.readers
    assert larger <= read + BUDGET.growth_slack_bytes, (event, name, read, larger, larger_readers)


def test_must_reach_the_transcript_in_exactly_the_hooks_that_read_one(transcript: Path) -> None:
    reading = readers_of(transcript)
    assert reading == READERS, READER_JOIN.join(sorted(reading ^ READERS))


def test_must_read_only_what_the_transcript_gained_for_the_stop_hook(transcript: Path) -> None:
    read, appended, readers = second_run_reads(transcript, stop_run)
    assert read <= appended + BUDGET.allowance_bytes, readers


def test_must_carry_the_stop_decision_past_every_early_refusal(transcript: Path) -> None:
    signal, _ = stop_run(transcript)
    assert not str(signal).startswith(EARLY_REFUSALS), signal


def test_control_a_bare_transcript_stops_at_an_early_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(env_names.CLAUDE_CODE_TMPDIR, str(tmp_path / claude_temp.CLAUDE))
    monkeypatch.setenv(env_names.HARNESS_BOARD_URL, BOARD)
    signal, _ = stop_run(bare_transcript(tmp_path))
    assert str(signal).startswith(EARLY_REFUSALS), signal


def test_control_a_reader_that_reads_the_transcript_whole_is_caught(transcript: Path) -> None:
    read, appended, readers = second_run_reads(transcript, whole)
    heaviest, *_ = picks.first(readers)
    assert (
        read > appended + BUDGET.allowance_bytes,
        heaviest.endswith(LABEL_MARK + whole.__name__),
    ) == (
        True,
        True,
    )


def test_control_a_reader_that_reads_a_share_of_the_transcript_is_caught_by_its_growth(transcript: Path) -> None:
    found = second_run_reads(transcript, share)
    read, appended = found.read, found.appended
    larger = grown_run_reads(transcript, share).read
    caught = (read <= appended + BUDGET.allowance_bytes, larger > read + BUDGET.growth_slack_bytes)
    assert caught == (True, True)
