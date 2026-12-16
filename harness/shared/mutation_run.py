import argparse
import ast
import os
import shlex
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import toml
from cosmic_ray.work_item import TestOutcome, WorkerOutcome, WorkItem, WorkResult

from harness.ports import Ran
from harness.shared import equivalent_mutants, exit_codes, git_args, python_args, run_output, text_lines

LINE_PART = 0
ONLY_HELP = "run the one target whose module has this file name"

CHECKOUT_OPTION = "-C"
SHOW = "show"
INIT = "init"
QUIET = "-q"
ADD = "add"
ALL = "-A"
ALLOW_EMPTY = "--allow-empty"
MESSAGE_OPTION = "-m"
ORIGIN_MESSAGE = "origin"
INIT_DEFAULTBRANCH = "init.defaultBranch="
USER_NAME = "user.name=mutation-run"
USER_EMAIL = "user.email=mutation-run@example.invalid"
VERIFY = "--verify"
QUIET_LONG = "--quiet"
REF_SEPARATOR = ":"
LS_FILES = "ls-files"
LISTED_OPTIONS = ("-z", "--cached", "--others", "--exclude-standard")
LISTED_SEPARATOR = "\0"
UNIMPORTABLE = "raise ImportError(__name__)\n"

PYTEST = "pytest"
STOP_FIRST = "-x"
PLUGIN_OPTION = "-p"
NO_CACHE_PROVIDER = "no:cacheprovider"
BASETEMP = "--basetemp="
PYTHONPATH = "PYTHONPATH"

COSMIC_RAY_CLI = "cosmic_ray.cli"
GIT_FILTER_MODULE = "cosmic_ray.tools.filters.git"
CONFIG = "--config"
EXEC = "exec"
CONFIG_FILE = "cosmic-ray.toml"
SESSION_FILE = "session.sqlite"
BASE_BRANCH = "base"
GIT_FILTER = "git-filter"
COSMIC_RAY_SECTION = "cosmic-ray"
MODULE_PATH = "module-path"
TIMEOUT = "timeout"
EXCLUDED_MODULES = "excluded-modules"
TEST_COMMAND = "test-command"
DISTRIBUTOR = "distributor"
NAME = "name"
LOCAL = "local"
FILTERS = "filters"
INIT_ARGUMENTS = (COSMIC_RAY_CLI, INIT, CONFIG_FILE, SESSION_FILE)
FILTER_ARGUMENTS = (GIT_FILTER_MODULE, CONFIG, CONFIG_FILE, SESSION_FILE)
EXEC_ARGUMENTS = (COSMIC_RAY_CLI, EXEC, CONFIG_FILE, SESSION_FILE)
NAMED_WORDS = 2

SETTINGS_FILE = "pyproject.toml"
TOOL = "tool"
HARNESS = "harness"
MUTATION = "mutation"
TIMEOUT_MULTIPLE_KEY = "mutant-timeout-baseline-multiple"
NOT_POSITIVE = "{key} in {file} must be a positive number, so no mutant can be timed"
MINIMUM_SECONDS = 1.0
SCRATCH_PREFIX = "mutation-run-"
COPY = "copy"
PYTEST_TEMP = "pytest-temp"
IDLE_OUTCOMES = {WorkerOutcome.SKIPPED, WorkerOutcome.NO_TEST}

TARGETS = {
    "session_audit.py": (
        "harness/skills/session_audit/session_audit.py",
        "tests/skills/session_audit",
    ),
}

ONLY = "--only"
FAILED = "FAILED"
PASSED = "PASSED"
KILLED = "killed"
SURVIVED = "survived"
BROKEN = "broken"
VERDICT_LINE = "MUTATION RUN: {}"
SURVIVED_LINE = "SURVIVED  "
BROKEN_LINE = "BROKEN    "
CASES = "{count} case(s)"
NO_TARGET = "no target is named {only!r}: {names}"
NO_ORIGIN = "{ref} does not resolve in {clone}: fetch origin, since without it every line would read as changed"
BASELINE_LINE = "{name}: baseline exit {code} in {seconds:.1f}s :: {last}"
NO_OUTPUT = "(no output)"
INVALID = "{name}: INVALID, the suite over the unmutated copy is already red"
UNREACHED = "{name}: INVALID, the suite passes with the copy's {module} unimportable, so no mutant of it can be killed"
NO_LISTING = "{name}: INVALID, git could not list the files of {clone} to copy"
COSMIC_RAY_FAILED = "{name}: Cosmic Ray failed at {command}"
COUNTS = "{name}: {killed} killed, {survived} survived, {broken} broken, of the mutants on changed lines"
LOCATED = "{module}:{line} {operator} #{occurrence}"
BROKEN_NOTE = "{located} ({worker}, {test})"
PENDING_NOTE = "{located} (pending)"
UNOBSERVABLE_SKIP = "inside an annotation or a named constant's value, which no row observes"
EQUIVALENT_SKIP = "equivalent: the replaced comparison agrees with the original on every value its operands can hold"
EQUIVALENT_LINE = "EQUIVALENT "
LOCATED_SEPARATOR = ", "
TIMEOUT_MULTIPLE_FLOOR = 0

type Position = tuple[int, int]
type Span = tuple[Position, Position]


class CommandRun(Ran, Protocol):
    @property
    def stderr(self) -> str | None: ...


class CommandRuns(Protocol):
    def run(
        self, arguments: Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None
    ) -> CommandRun: ...


class CopyFiles(Protocol):
    def read_text(self, path: str) -> str: ...

    def read_bytes(self, path: str) -> bytes: ...

    def make_dirs(self, path: str) -> None: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...


class SessionStore(Protocol):
    def pending(self, session: str) -> list[WorkItem]: ...

    def completed(self, session: str) -> list[tuple[WorkItem, WorkResult]]: ...

    def record(self, session: str, results: Mapping[str, WorkResult]) -> None: ...


@dataclass(frozen=True)
class Bench:
    clone: str
    python: str
    environ: Mapping[str, str]
    files: CopyFiles
    commands: CommandRuns
    store: SessionStore
    clock: Callable[[], float]
    scratch: Callable[[str], str]
    remove: Callable[[str], None]


def git(bench: Bench, folder: str, *arguments: str) -> CommandRun:
    return bench.commands.run(
        [git_args.GIT, CHECKOUT_OPTION, folder, git_args.CONFIG_OPTION, git_args.NO_FSMONITOR, *arguments]
    )


def origin_text(bench: Bench, rel: str) -> str | None:
    shown = git(bench, bench.clone, SHOW, git_args.ORIGIN_HEAD + REF_SEPARATOR + rel)
    return run_output.succeeded_output(shown)


def write_data(files: CopyFiles, folder: str, rel: str, data: bytes) -> None:
    path = os.path.join(folder, rel)
    files.make_dirs(os.path.dirname(path))
    files.write_bytes(path, data)


def write_file(files: CopyFiles, folder: str, rel: str, text: str) -> None:
    write_data(files, folder, rel, text.encode(text_lines.UTF8))


def tree_files(bench: Bench) -> list[str] | None:
    listed = run_output.succeeded_output(git(bench, bench.clone, LS_FILES, *LISTED_OPTIONS))
    if listed is None:
        return None
    return [rel for rel in listed.split(LISTED_SEPARATOR) if rel]


def build_copy(bench: Bench, folder: str, module: str, tree: list[str]) -> None:
    git(bench, folder, git_args.CONFIG_OPTION, INIT_DEFAULTBRANCH + BASE_BRANCH, INIT, QUIET)
    origin = origin_text(bench, module)
    if origin is not None:
        write_file(bench.files, folder, module, origin)
    git(bench, folder, ADD, ALL)
    git(
        bench,
        folder,
        git_args.CONFIG_OPTION,
        USER_NAME,
        git_args.CONFIG_OPTION,
        USER_EMAIL,
        git_args.COMMIT,
        QUIET,
        ALLOW_EMPTY,
        MESSAGE_OPTION,
        ORIGIN_MESSAGE,
    )
    for rel in tree:
        try:
            data = bench.files.read_bytes(os.path.join(bench.clone, rel))
        except FileNotFoundError:
            continue
        write_data(bench.files, folder, rel, data)


def suite_command(python: str, suite: str, basetemp: str) -> str:
    parts = [
        python,
        python_args.MODULE_OPTION,
        PYTEST,
        STOP_FIRST,
        QUIET,
        PLUGIN_OPTION,
        NO_CACHE_PROVIDER,
        BASETEMP + basetemp,
    ]
    return shlex.join(part.replace("\\", "/") for part in [*parts, suite])


def environment(environ: Mapping[str, str], folder: str) -> dict[str, str]:
    return dict(environ, PYTHONPATH=os.pathsep.join(filter(None, (folder, environ.get(PYTHONPATH)))))


def suite_run(bench: Bench, folder: str, command: str) -> CommandRun:
    return bench.commands.run(shlex.split(command), cwd=folder, env=environment(bench.environ, folder))


def reaches_module(bench: Bench, folder: str, module: str, command: str) -> bool:
    path = os.path.join(folder, module)
    working = bench.files.read_bytes(path)
    bench.files.write_bytes(path, UNIMPORTABLE.encode(text_lines.UTF8))
    try:
        return suite_run(bench, folder, command).returncode != exit_codes.SUCCEEDED
    finally:
        bench.files.write_bytes(path, working)


def baseline(bench: Bench, folder: str, command: str) -> tuple[int | None, float, list[str]]:
    started = bench.clock()
    ran = suite_run(bench, folder, command)
    return ran.returncode, bench.clock() - started, run_output.combined_output(ran).strip().splitlines()


def timeout_multiple(settings: str) -> float | None:
    multiple = float(toml.loads(settings)[TOOL][HARNESS][MUTATION][TIMEOUT_MULTIPLE_KEY])
    return multiple if multiple > TIMEOUT_MULTIPLE_FLOOR else None


def write_config(files: CopyFiles, folder: str, module: str, command: str, timeout: float) -> None:
    config = {
        MODULE_PATH: [module],
        TIMEOUT: timeout,
        EXCLUDED_MODULES: [],
        TEST_COMMAND: command,
        DISTRIBUTOR: {NAME: LOCAL},
        FILTERS: {GIT_FILTER: {git_args.BRANCH: BASE_BRANCH}},
    }
    write_file(files, folder, CONFIG_FILE, toml.dumps({COSMIC_RAY_SECTION: config}))


def cosmic_ray(bench: Bench, folder: str, *arguments: str) -> tuple[int | None, list[str]]:
    ran = bench.commands.run(
        [bench.python, python_args.MODULE_OPTION, *arguments], cwd=folder, env=environment(bench.environ, folder)
    )
    return ran.returncode, run_output.combined_output(ran).splitlines()


def mutate(bench: Bench, folder: str) -> tuple[str | None, list[str]]:
    output: list[str] = []
    for arguments in (INIT_ARGUMENTS, FILTER_ARGUMENTS):
        code, lines = cosmic_ray(bench, folder, *arguments)
        output += lines
        if code != exit_codes.SUCCEEDED:
            return " ".join(arguments[:NAMED_WORDS]), output
    output += skip_unkillable_mutants(bench, folder)
    code, lines = cosmic_ray(bench, folder, *EXEC_ARGUMENTS)
    return (None if code == exit_codes.SUCCEEDED else " ".join(EXEC_ARGUMENTS[:NAMED_WORDS])), output + lines


def span_of(node: ast.expr) -> Span:
    return (node.lineno, node.col_offset), (node.end_lineno or node.lineno, node.end_col_offset or node.col_offset)


def is_literal(node: ast.expr) -> bool:
    if isinstance(node, ast.UnaryOp):
        return isinstance(node.operand, ast.Constant)
    if isinstance(node, ast.Tuple):
        return all(is_literal(element) for element in node.elts)
    return isinstance(node, ast.Constant)


def assigned_targets(node: ast.stmt) -> list[ast.expr]:
    if isinstance(node, ast.Assign):
        return node.targets
    if isinstance(node, ast.AnnAssign):
        return [node.target]
    return []


def named_constant_values(tree: ast.Module) -> list[ast.expr]:
    found: list[ast.expr] = []
    for node in tree.body:
        targets = assigned_targets(node)
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        named = bool(targets) and all(isinstance(target, ast.Name) and target.id.isupper() for target in targets)
        if named and value is not None and is_literal(value):
            found.append(value)
    return found


def unobservable_spans(source: str) -> list[Span]:
    tree = ast.parse(source)
    spans = [span_of(value) for value in named_constant_values(tree)]
    for node in ast.walk(tree):
        found = [node.annotation] if isinstance(node, (ast.arg, ast.AnnAssign)) else []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append(node.returns)
        spans += [span_of(part) for part in found if part is not None]
    return spans


def in_spans(position: Position, spans: list[Span]) -> bool:
    return any(start <= tuple(position) < end for start, end in spans)


def unobservable_only(item: WorkItem, folder: str, spans: dict[str, list[Span]], files: CopyFiles) -> bool:
    for mutation in item.mutations:
        module = mutation.module_path.as_posix()
        if module not in spans:
            spans[module] = unobservable_spans(files.read_text(os.path.join(folder, module)))
        if not in_spans(mutation.start_pos, spans[module]):
            return False
    return bool(item.mutations)


def equivalent_only(item: WorkItem, sources: equivalent_mutants.Sources) -> bool:
    return bool(item.mutations) and all(
        equivalent_mutants.equivalent(
            mutation.operator_name, mutation.module_path.as_posix(), position_of(mutation.start_pos), sources
        )
        for mutation in item.mutations
    )


def position_of(start: Sequence[int]) -> Position:
    line, column = start
    return line, column


def skip_unkillable_mutants(bench: Bench, folder: str) -> list[str]:
    session = os.path.join(folder, SESSION_FILE)
    spans: dict[str, list[Span]] = {}
    sources = equivalent_mutants.Sources(lambda rel: bench.files.read_text(os.path.join(folder, rel)))
    pending = bench.store.pending(session)
    unobservable = [item.job_id for item in pending if unobservable_only(item, folder, spans, bench.files)]
    equivalent = [item for item in pending if item.job_id not in unobservable and equivalent_only(item, sources)]
    results = dict.fromkeys(unobservable, WorkResult(worker_outcome=WorkerOutcome.SKIPPED, output=UNOBSERVABLE_SKIP))
    skipped = WorkResult(worker_outcome=WorkerOutcome.SKIPPED, output=EQUIVALENT_SKIP)
    results.update(dict.fromkeys((item.job_id for item in equivalent), skipped))
    if results:
        bench.store.record(session, results)
    return [EQUIVALENT_LINE + located(item) for item in equivalent]


def located(item: WorkItem) -> str:
    return LOCATED_SEPARATOR.join(
        LOCATED.format(
            module=mutation.module_path.as_posix(),
            line=mutation.start_pos[LINE_PART],
            operator=mutation.operator_name,
            occurrence=mutation.occurrence,
        )
        for mutation in item.mutations
    )


def outcomes(completed: Sequence[tuple[WorkItem, WorkResult]], pending: Sequence[WorkItem]) -> dict[str, Any]:
    killed: list[str] = []
    survived: list[str] = []
    broken: list[str] = []
    for item, result in completed:
        if result.worker_outcome in IDLE_OUTCOMES:
            continue
        if result.worker_outcome == WorkerOutcome.NORMAL and result.test_outcome == TestOutcome.KILLED:
            killed.append(located(item))
        elif result.worker_outcome == WorkerOutcome.NORMAL and result.test_outcome == TestOutcome.SURVIVED:
            survived.append(located(item))
        else:
            test = result.test_outcome and result.test_outcome.value
            broken.append(BROKEN_NOTE.format(located=located(item), worker=result.worker_outcome.value, test=test))
    broken += [PENDING_NOTE.format(located=located(item)) for item in pending]
    return {KILLED: killed, SURVIVED: survived, BROKEN: broken}


def session_outcomes(bench: Bench, folder: str) -> dict[str, Any]:
    session = os.path.join(folder, SESSION_FILE)
    return outcomes(bench.store.completed(session), bench.store.pending(session))


def origin_resolves(bench: Bench) -> bool:
    return (
        git(bench, bench.clone, git_args.REV_PARSE, VERIFY, QUIET_LONG, git_args.ORIGIN_HEAD).returncode
        == exit_codes.SUCCEEDED
    )


def copy_refusal(bench: Bench, name: str, module: str, folder: str, command: str) -> str | None:
    tree = tree_files(bench)
    if tree is None:
        return NO_LISTING.format(name=name, clone=bench.clone)
    build_copy(bench, folder, module, tree)
    if not reaches_module(bench, folder, module, command):
        return UNREACHED.format(name=name, module=module)
    return None


def run_target(bench: Bench, name: str, module: str, suite: str) -> tuple[bool, list[str]]:
    scratch = bench.scratch(SCRATCH_PREFIX)
    folder = os.path.join(scratch, COPY)
    try:
        bench.files.make_dirs(folder)
        command = suite_command(bench.python, suite, os.path.join(scratch, PYTEST_TEMP))
        refusal = copy_refusal(bench, name, module, folder, command)
        if refusal is not None:
            return False, [refusal]
        code, seconds, output = baseline(bench, folder, command)
        last = next(reversed(output), NO_OUTPUT)
        lines = [BASELINE_LINE.format(name=name, code=code, seconds=seconds, last=last)]
        if code != exit_codes.SUCCEEDED:
            return False, [*lines, *output, INVALID.format(name=name)]
        multiple = timeout_multiple(bench.files.read_text(os.path.join(bench.clone, SETTINGS_FILE)))
        if multiple is None:
            return False, [*lines, NOT_POSITIVE.format(key=TIMEOUT_MULTIPLE_KEY, file=SETTINGS_FILE)]
        write_config(bench.files, folder, module, command, max(MINIMUM_SECONDS, seconds) * multiple)
        failed, ran = mutate(bench, folder)
        lines += ran
        if failed:
            return False, [*lines, COSMIC_RAY_FAILED.format(name=name, command=failed)]
        found = session_outcomes(bench, folder)
        lines += [SURVIVED_LINE + survivor for survivor in found[SURVIVED]]
        lines += [BROKEN_LINE + broken for broken in found[BROKEN]]
        counts = {key: len(found[key]) for key in (KILLED, SURVIVED, BROKEN)}
        lines.append(COUNTS.format(name=name, **counts))
        return not found[SURVIVED] and not found[BROKEN], lines
    finally:
        bench.remove(scratch)


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(ONLY, help=ONLY_HELP)
    return found


def run(arguments: Sequence[str], bench: Bench) -> tuple[int, list[str]]:
    options = parser().parse_args(arguments)
    names = [name for name in TARGETS if options.only is None or name == options.only]
    if not names:
        return exit_codes.FAILED, [NO_TARGET.format(only=options.only, names=LOCATED_SEPARATOR.join(TARGETS))]
    if not origin_resolves(bench):
        return exit_codes.FAILED, [NO_ORIGIN.format(ref=git_args.ORIGIN_HEAD, clone=bench.clone)]
    lines = [CASES.format(count=len(names))]
    passed: list[bool] = []
    for name in names:
        verdict, printed = run_target(bench, name, *TARGETS[name])
        passed.append(verdict)
        lines += printed
    lines.append(VERDICT_LINE.format(PASSED if all(passed) else FAILED))
    return (exit_codes.SUCCEEDED if all(passed) else exit_codes.FAILED), lines
