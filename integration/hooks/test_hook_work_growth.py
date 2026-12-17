import builtins
import contextlib
import dataclasses
import inspect
import itertools
import json
import os
import subprocess
import sys
import time
import traceback
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

import pytest

import harness
from harness.adapters import file_io, process_io
from harness.entries import live_adapters
from harness.hooks import commit_blocks
from harness.hooks import parking_lot_commits as commits
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    exit_codes,
    git_args,
    plain_words,
    pwsh_args,
    safe_names,
    session_home,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from integration import checked_in
from integration.hooks import test_hook_transcript_reads as reads
from tests import picks
from tests.words import line, word


@dataclasses.dataclass(frozen=True)
class Budget:
    files: int
    old_commits: int
    growth: int
    start_slack: int
    output_slack_bytes: int
    turns: int
    appended_turns: int
    pool: int
    open_slack: int
    read_slack_bytes: int
    written_slack_bytes: int
    call_slack: int


BUDGET = Budget(**checked_in.module_data(__file__))
PACKAGE_ROOT = os.path.dirname(os.path.abspath(harness.__file__))
ADAPTERS = os.path.dirname(os.path.abspath(file_io.__file__))
LABEL_MARK = ":"


def frame_label(frame: traceback.FrameSummary) -> str:
    return os.path.basename(frame.filename) + LABEL_MARK + frame.name


def function_label(function: Callable[..., Any]) -> str:
    return os.path.basename(inspect.getfile(function)) + LABEL_MARK + function.__name__


HISTORY_READ = function_label(commit_blocks.history_records)


def caller(stack: list[traceback.FrameSummary]) -> str:
    inside = [
        frame
        for frame in stack
        if os.path.dirname(os.path.abspath(frame.filename)).startswith(PACKAGE_ROOT)
        and os.path.dirname(os.path.abspath(frame.filename)) != ADAPTERS
    ]
    return frame_label(picks.last(inside or stack))


@dataclasses.dataclass
class Work:
    starts: list[str] = dataclasses.field(default_factory=list)
    outputs: list[int] = dataclasses.field(default_factory=list)
    opened: list[str] = dataclasses.field(default_factory=list)
    paths: list[str] = dataclasses.field(default_factory=list)
    reads: list[int] = dataclasses.field(default_factory=list)
    writes: list[int] = dataclasses.field(default_factory=list)
    calls: list[int] = dataclasses.field(default_factory=list)
    readers: Counter[str] = dataclasses.field(default_factory=Counter)

    @property
    def output_bytes(self) -> int:
        return sum(self.outputs)

    @property
    def read_bytes(self) -> int:
        return sum(self.reads)

    @property
    def written_bytes(self) -> int:
        return sum(self.writes)

    @property
    def call_count(self) -> int:
        return sum(self.calls)

    def started(self, label: str, output: str | bytes | None) -> None:
        self.starts.append(label)
        if output is not None:
            self.outputs.append(len(output))

    def read(self, label: str, data: Any) -> Any:
        if data:
            self.reads.append(len(data))
            self.readers[label] += len(data)
        return data

    def wrote(self, data: Any) -> None:
        self.writes.append(len(data))

    def grown_since(self, earlier: Work) -> list[tuple[str, int]]:
        grown = Counter(self.readers)
        grown.subtract(earlier.readers)
        return (+grown).most_common(BUDGET.pool)


class Counted:
    def __init__(self, handle: Any, work: Work, label: str) -> None:
        self.handle, self.work, self.label = handle, work, label

    def __getattr__(self, name: str) -> Any:
        return getattr(self.handle, name)

    def read(self, *arguments: Any) -> Any:
        return self.work.read(self.label, self.handle.read(*arguments))

    def readline(self, *arguments: Any) -> Any:
        return self.work.read(self.label, self.handle.readline(*arguments))

    def readlines(self, *arguments: Any) -> list[Any]:
        lines: list[Any] = self.handle.readlines(*arguments)
        self.work.read(self.label, b"".join(line if isinstance(line, bytes) else line.encode() for line in lines))
        return lines

    def write(self, data: Any) -> Any:
        self.work.wrote(data)
        return self.handle.write(data)

    def __iter__(self) -> Iterator[Any]:
        for each in self.handle:
            yield self.work.read(self.label, each)

    def __enter__(self) -> Self:
        self.handle.__enter__()
        return self

    def __exit__(self, *details: Any) -> Any:
        return self.handle.__exit__(*details)


@contextlib.contextmanager
def metered_files(monkeypatch: pytest.MonkeyPatch, root: Path) -> Iterator[Work]:
    work = Work()
    within = os.path.normcase(os.path.abspath(root))
    real_open, real_fdopen, real_run = builtins.open, os.fdopen, subprocess.run

    def opened(file: Any, *arguments: Any, **options: Any) -> Any:
        handle = real_open(file, *arguments, **options)
        if not isinstance(file, (str, os.PathLike)):
            return handle
        path = os.path.normcase(os.path.abspath(os.fspath(file)))
        if not path.startswith(within):
            return handle
        *callers, _ = traceback.extract_stack()
        label = caller(callers)
        work.opened.append(label)
        work.paths.append(path)
        return Counted(handle, work, label)

    def described(descriptor: int, *arguments: Any, **options: Any) -> Any:
        *callers, _ = traceback.extract_stack()
        return Counted(real_fdopen(descriptor, *arguments, **options), work, caller(callers))

    def counted(*arguments: Any, **options: Any) -> Any:
        *callers, _ = traceback.extract_stack()
        done = real_run(*arguments, **options)
        work.started(caller(callers), done.stdout)
        return done

    with monkeypatch.context() as patched, counted_calls(work):
        patched.setattr(builtins, builtins.open.__name__, opened)
        patched.setattr(os, os.fdopen.__name__, described)
        patched.setattr(subprocess, subprocess.run.__name__, counted)
        yield work


MONITORS = (sys.monitoring.PROFILER_ID, sys.monitoring.OPTIMIZER_ID)


@contextlib.contextmanager
def counted_calls(work: Work) -> Iterator[None]:
    tool = next(candidate for candidate in MONITORS if sys.monitoring.get_tool(candidate) is None)
    ticks = itertools.count()
    sys.monitoring.use_tool_id(tool, word())
    sys.monitoring.register_callback(tool, sys.monitoring.events.PY_START, lambda code, offset: next(ticks))
    sys.monitoring.set_events(tool, sys.monitoring.events.PY_START)
    try:
        yield
    finally:
        sys.monitoring.set_events(tool, sys.monitoring.events.NO_EVENTS)
        sys.monitoring.register_callback(tool, sys.monitoring.events.PY_START, None)
        sys.monitoring.free_tool_id(tool)
        work.calls.append(next(ticks))


@contextlib.contextmanager
def metered(monkeypatch: pytest.MonkeyPatch) -> Iterator[Work]:
    work = Work()
    real = subprocess.run

    def counted(*arguments: Any, **options: Any) -> Any:
        *callers, _ = traceback.extract_stack()
        done = real(*arguments, **options)
        work.started(caller(callers), done.stdout)
        return done

    with monkeypatch.context() as patched:
        patched.setattr(subprocess, subprocess.run.__name__, counted)
        yield work


def raise_error(error: BaseException) -> None:
    raise error


def git_in(checkout: str, *arguments: str) -> None:
    done = process_io.git(checkout, *arguments)
    assert done.returncode == exit_codes.SUCCEEDED, done.stderr


def commit_all(checkout: str) -> None:
    git_in(checkout, git_args.ADD, git_args.ALL)
    git_in(
        checkout,
        git_args.CONFIG_OPTION,
        git_args.SETTING_JOIN.join((git_args.USER_NAME, word())),
        git_args.CONFIG_OPTION,
        git_args.SETTING_JOIN.join((git_args.USER_EMAIL, generated.email())),
        git_args.COMMIT,
        git_args.QUIET,
        git_args.MESSAGE_OPTION,
        word(),
    )


def write_all(checkout: str, names: list[str]) -> dict[str, bytes]:
    written = {name: (word() + text_lines.LINE_END).encode(text_lines.UTF8) for name in names}
    for name, data in written.items():
        file_io.write_bytes(os.path.join(checkout, name), data)
    return written


def before_the_session() -> str:
    moment = time.time() - commit_blocks.LANDED_SINCE_MARGIN_SECONDS - generated.number()
    return datetime.fromtimestamp(moment, UTC).isoformat()


@dataclasses.dataclass(frozen=True)
class Scene:
    workspace: str
    repo: str
    session: str
    state_root: str
    names: list[str]

    @property
    def checkout(self) -> str:
        return os.path.join(self.workspace, self.repo)


def scene(root: Path, monkeypatch: pytest.MonkeyPatch, files: int, old_commits: int) -> Scene:
    made = Scene(
        str(root / word()),
        generated.repo_name(),
        generated.session_id(),
        str(root / word()),
        [generated.file_name(generated.extension()) for _ in range(files)],
    )
    file_io.make_dirs(made.checkout)
    file_io.make_dirs(made.state_root)
    git_in(made.checkout, git_args.INIT, git_args.QUIET)
    with monkeypatch.context() as dated:
        dated.setenv(env_names.GIT_COMMITTER_DATE, before_the_session())
        for _ in range(old_commits):
            write_all(made.checkout, made.names)
            commit_all(made.checkout)
    landed = write_all(made.checkout, made.names)
    safe = safe_names.safe_name(made.session)
    digests = {name: commit_blocks.content_digest(data) for name, data in landed.items()}
    commit_blocks.remember_edited_paths(
        made.state_root, safe, {made.repo: set(made.names)}, files=file_io, record=raise_error
    )
    commit_blocks.remember_written_digests(
        made.state_root, safe, {made.repo: dict(digests)}, files=file_io, record=raise_error
    )
    commit_all(made.checkout)
    write_all(made.checkout, made.names)
    return made


@pytest.fixture
def account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(env_names.CLAUDE_CODE_TMPDIR, str(tmp_path / claude_temp.CLAUDE))
    return tmp_path


def answered(made: Scene, monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], Work]:
    bundle = commits.process_commits(live_adapters.live())
    with metered(monkeypatch) as work:
        found = commits.answered_files(
            made.checkout, made.repo, made.workspace, made.session, made.state_root, [], commits=bundle
        )
    return found, work


def per_file_history(made: Scene, monkeypatch: pytest.MonkeyPatch) -> Work:
    with metered(monkeypatch) as work:
        for name in made.names:
            process_io.git(made.checkout, *commit_blocks.history_command([name], None))
    return work


def unbounded_history(made: Scene, monkeypatch: pytest.MonkeyPatch) -> Work:
    with metered(monkeypatch) as work:
        commit_blocks.history_records(made.checkout, made.names, None, process_io)
    return work


def sized(account: Path, monkeypatch: pytest.MonkeyPatch, files: int, old_commits: int) -> Scene:
    return scene(account / word(), monkeypatch, files, old_commits)


def test_must_answer_no_file_whose_landed_write_a_later_writer_changed(
    account: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, work = answered(sized(account, monkeypatch, BUDGET.files, BUDGET.old_commits), monkeypatch)
    assert (found, HISTORY_READ in work.starts) == ([], True)


def test_must_start_no_more_git_processes_for_more_superseded_files(
    account: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, few = answered(sized(account, monkeypatch, BUDGET.files, BUDGET.old_commits), monkeypatch)
    _, many = answered(sized(account, monkeypatch, BUDGET.files * BUDGET.growth, BUDGET.old_commits), monkeypatch)
    assert len(many.starts) <= len(few.starts) + BUDGET.start_slack, (few.starts, many.starts)


def test_must_read_no_more_git_output_for_more_history_before_the_session(
    account: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, short = answered(sized(account, monkeypatch, BUDGET.files, BUDGET.old_commits), monkeypatch)
    _, deep = answered(sized(account, monkeypatch, BUDGET.files, BUDGET.old_commits * BUDGET.growth), monkeypatch)
    assert deep.output_bytes <= short.output_bytes + BUDGET.output_slack_bytes, (short, deep)


def test_control_a_history_read_per_file_is_caught_by_its_starts(
    account: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    few = per_file_history(sized(account, monkeypatch, BUDGET.files, BUDGET.old_commits), monkeypatch)
    many = per_file_history(sized(account, monkeypatch, BUDGET.files * BUDGET.growth, BUDGET.old_commits), monkeypatch)
    assert len(many.starts) > len(few.starts) + BUDGET.start_slack


def test_control_a_history_read_with_no_bound_is_caught_by_its_output(
    account: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    short = unbounded_history(sized(account, monkeypatch, BUDGET.files, BUDGET.old_commits), monkeypatch)
    deep = unbounded_history(sized(account, monkeypatch, BUDGET.files, BUDGET.old_commits * BUDGET.growth), monkeypatch)
    assert deep.output_bytes > short.output_bytes + BUDGET.output_slack_bytes


original_modules = reads.original_modules


def tool_turn(index: int, tool: str, tool_input: dict[str, Any]) -> str:
    call_id = reads.CALL_PREFIX + str(index)
    asked = line(word(), reads.short_id(index), generated.lowercase_token(reads.BUDGET.filler_length))
    use = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: call_id,
        claude_code_protocol.TOOL_NAME_FIELD: tool,
        claude_code_protocol.TOOL_INPUT_FIELD: tool_input,
    }
    result = {claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT, claude_code_protocol.TOOL_USE_ID: call_id}
    records: list[dict[str, Any]] = [
        {
            claude_code_protocol.TYPE: claude_code_protocol.USER,
            claude_code_protocol.ORIGIN: {claude_code_protocol.ORIGIN_KIND: claude_code_protocol.HUMAN},
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: asked},
        },
        {
            claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST,
            claude_code_protocol.QUERY_SOURCE: claude_code_protocol.MAIN_THREAD_QUERY,
        },
        {
            claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [use]},
        },
        {
            claude_code_protocol.TYPE: claude_code_protocol.USER,
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [result]},
        },
    ]
    return "".join(reads.record_line(record) for record in records)


@dataclasses.dataclass
class Session:
    path: Path
    scripts: list[str]
    steps: list[tuple[str, dict[str, Any]]]
    next_turn: int = reads.BUDGET.first_turn

    def turns(self, count: int) -> str:
        first = self.next_turn
        self.next_turn += count
        planned = itertools.islice(itertools.cycle(self.steps), first, self.next_turn)
        return "".join(tool_turn(index, tool, tool_input) for index, (tool, tool_input) in enumerate(planned, first))

    def grow(self, count: int) -> None:
        file_io.append_text(str(self.path), self.turns(count), newline=text_lines.LINE_END)


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv(env_names.CLAUDE_CODE_TMPDIR, str(tmp_path / claude_temp.CLAUDE))
    monkeypatch.setenv(env_names.HARNESS_BOARD_URL, reads.BOARD)
    monkeypatch.setenv(env_names.HARNESS_REPO_GUIDE, reads.GUIDE_TEMPLATE)
    workspace = reads.workspace_with_repo(tmp_path / word())
    monkeypatch.setenv(session_home.WORKSPACE_VARIABLE, str(workspace))
    monkeypatch.setenv(claude_code_protocol.CONFIG_DIR_ENV, str(tmp_path))
    reads.session_state(tmp_path / claude_temp.CLAUDE / claude_temp.CLAUDE)
    repo = workspace / reads.REPO
    scripts = [str(repo / (word() + workspace_names.POWERSHELL_SUFFIX)) for _ in range(BUDGET.pool)]
    for script in scripts:
        file_io.write_text(script, word())
    edits = [str(repo / reads.python_file()) for _ in range(BUDGET.pool)]
    steps = [
        step
        for edited, script in zip(edits, scripts, strict=True)
        for step in (
            (claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: edited}),
            (claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: pwsh_args.FILE_COMMAND.format(script)}),
        )
    ]
    path = (
        tmp_path
        / claude_code_protocol.PROJECTS_FOLDER
        / word()
        / (reads.SESSION + claude_code_protocol.TRANSCRIPT_SUFFIX)
    )
    path.parent.mkdir(parents=True)
    made = Session(path, scripts, steps)
    path.write_bytes((reads.session_head() + made.turns(BUDGET.turns)).encode(text_lines.UTF8))
    return made


def every_hook(path: Path, extra: Callable[[Path], Any] | None) -> None:
    for _, _, run in reads.RUNS:
        reads.fresh_modules()
        run(path)
    if extra is not None:
        extra(path)


def rounds(
    session: Session, root: Path, monkeypatch: pytest.MonkeyPatch, extra: Callable[[Path], Any] | None
) -> tuple[Work, Work]:
    every_hook(session.path, extra)
    session.grow(BUDGET.appended_turns)
    with metered_files(monkeypatch, root) as short:
        every_hook(session.path, extra)
    session.grow(BUDGET.turns)
    every_hook(session.path, extra)
    session.grow(BUDGET.appended_turns)
    with metered_files(monkeypatch, root) as long_session:
        every_hook(session.path, extra)
    return short, long_session


def escaped(script: str) -> str:
    return json.dumps(script).strip(plain_words.DOUBLE_QUOTE)


def reread_every_script(scripts: list[str]) -> Callable[[Path], Any]:
    def classify_all(path: Path) -> None:
        lines = path.read_text(encoding=text_lines.UTF8).splitlines()
        for script in [script for text in lines for script in scripts if escaped(script) in text]:
            file_io.read_text(script)

    return classify_all


def test_must_do_no_more_work_in_every_hook_as_the_session_doubles(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    short, long_session = rounds(session, tmp_path, monkeypatch, None)
    assert len(long_session.opened) <= len(short.opened) + BUDGET.open_slack, long_session.grown_since(short)
    assert long_session.read_bytes <= short.read_bytes + BUDGET.read_slack_bytes, long_session.grown_since(short)
    assert long_session.written_bytes <= short.written_bytes + BUDGET.written_slack_bytes
    assert len(long_session.starts) <= len(short.starts) + BUDGET.start_slack, long_session.starts
    assert long_session.call_count <= short.call_count + BUDGET.call_slack, (short.call_count, long_session.call_count)


def test_must_classify_the_scripts_the_appended_turns_ran(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    short, _ = rounds(session, tmp_path, monkeypatch, None)
    assert {os.path.normcase(script) for script in session.scripts} & set(short.paths)


def test_control_a_hook_that_reads_the_transcript_whole_is_caught(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    short, long_session = rounds(session, tmp_path, monkeypatch, reads.whole)
    assert long_session.read_bytes > short.read_bytes + BUDGET.read_slack_bytes


def judged_line(text: str) -> str:
    return text


def judge_every_line(path: Path) -> None:
    for text in path.read_text(encoding=text_lines.UTF8).splitlines():
        judged_line(text)


def test_control_a_hook_that_calls_once_per_transcript_line_is_caught(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    short, long_session = rounds(session, tmp_path, monkeypatch, judge_every_line)
    assert long_session.call_count > short.call_count + BUDGET.call_slack


def test_control_a_hook_that_reclassifies_every_script_call_is_caught(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    short, long_session = rounds(session, tmp_path, monkeypatch, reread_every_script(session.scripts))
    assert len(long_session.opened) > len(short.opened) + BUDGET.open_slack
