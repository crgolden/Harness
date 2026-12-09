import os
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, NamedTuple

import attrs
import toml
from cosmic_ray.work_item import MutationSpec, TestOutcome, WorkerOutcome, WorkItem, WorkResult

from harness.shared import git_args, mutation_run, python_args, text_lines, workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import drive

DRIVE_LETTER = 1
SOURCE = """def {function}({parameter}: int | None) -> str | None:
    return {parameter} | {number}
"""
CONSTANT_SOURCE = """{name} = {value}
"""
FUNCTION_CONSTANT_SOURCE = """def {function}():
    {name} = {value}
"""
TUPLE_OPEN, TUPLE_JOIN, TUPLE_CLOSE = "(", ", ", ")"
NEGATIVE = "-"
SUM = " + "
BODY_OPERATOR = "|"
SPACE = " "
WINDOWS_SEPARATOR = "\\"
POSIX_SEPARATOR = "/"
QUOTE = "'"


def settings_text(multiple: int) -> str:
    section = {mutation_run.MUTATION: {mutation_run.TIMEOUT_MULTIPLE_KEY: multiple}}
    return toml.dumps({mutation_run.TOOL: {mutation_run.HARNESS: section}})


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def relative_module() -> str:
    return generated.lowercase_token() + POSIX_SEPARATOR + generated.file_name(workspace_names.PYTHON_SUFFIX)


def mutation(module: str | None = None, line: int | None = None, column: int | None = None) -> MutationSpec:
    start = (line or generated.number(), column or generated.number())
    end = (start[0], start[1] + 1)
    return MutationSpec(module or relative_module(), generated.lowercase_token(), generated.number(), start, end)


def item(spec: MutationSpec | None = None) -> WorkItem:
    return WorkItem.single(generated.lowercase_token(), spec or mutation())


def result(worker: WorkerOutcome, test: TestOutcome | None = None) -> WorkResult:
    return WorkResult(worker, test_outcome=test)


def printed(*lines: str) -> str:
    return text_lines.LINE_END.join(lines)


@dataclass(frozen=True)
class Run:
    returncode: int | None
    stdout: str | None
    stderr: str | None


@dataclass
class Commands:
    answers: dict[str, tuple[int | None, str | None, str | None]] = field(default_factory=dict)
    events: list[Any] = field(default_factory=list)
    calls: list[tuple[list[str], str | None, Mapping[str, str] | None]] = field(default_factory=list)

    def run(self, arguments: Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None) -> Run:
        self.calls.append((list(arguments), cwd, env))
        self.events.append(list(arguments))
        for key, (code, stdout, stderr) in self.answers.items():
            if key in arguments:
                return Run(code, stdout, stderr)
        return Run(0, printed(), printed())


class RecordingFiles(FakeFiles):
    def __init__(self, events: list[Any]) -> None:
        super().__init__()
        self.events = events

    def write_bytes(self, path: str, data: bytes) -> None:
        self.events.append((path, data.decode()))
        super().write_bytes(path, data)


@dataclass
class Store:
    waiting: list[WorkItem] = field(default_factory=list)
    finished: list[tuple[WorkItem, WorkResult]] = field(default_factory=list)
    recorded: dict[str, WorkResult] = field(default_factory=dict)

    def pending(self, session: str) -> list[WorkItem]:
        return list(self.waiting)

    def completed(self, session: str) -> list[tuple[WorkItem, WorkResult]]:
        return list(self.finished)

    def record(self, session: str, results: Mapping[str, WorkResult]) -> None:
        self.recorded.update(results)


class Bench:
    def __init__(
        self,
        commands: Commands | None = None,
        store: Store | None = None,
        clock: Iterator[float] | None = None,
        multiple: int | None = None,
    ) -> None:
        self.commands = commands or Commands()
        self.files = RecordingFiles(self.commands.events)
        self.store = store or Store()
        self.clone, self.python = drive_folder(), os.path.join(drive_folder(), generated.lowercase_token())
        self.environ = {generated.uppercase_token(): generated.text()}
        self.multiple = multiple or generated.number()
        self.removed: list[str] = []
        self.made: list[str] = []
        self.clock = clock or iter([0.0, float(generated.number())])
        self.files.write_text(os.path.join(self.clone, mutation_run.SETTINGS_FILE), settings_text(self.multiple))
        for module, suite in mutation_run.TARGETS.values():
            self.files.write_text(os.path.join(self.clone, module), generated.text())
            self.files.write_text(
                os.path.join(self.clone, suite, generated.file_name(workspace_names.PYTHON_SUFFIX)), generated.text()
            )

    def target(self) -> tuple[str, str]:
        module, suite = relative_module(), generated.lowercase_token()
        self.files.write_text(os.path.join(self.clone, module), generated.text())
        self.files.write_text(
            os.path.join(self.clone, suite, generated.file_name(workspace_names.PYTHON_SUFFIX)), generated.text()
        )
        return module, suite

    def scratch(self, prefix: str) -> str:
        folder = os.path.join(drive_folder(), prefix + generated.lowercase_token())
        self.made.append(folder)
        return folder

    def bench(self) -> mutation_run.Bench:
        return mutation_run.Bench(
            self.clone,
            self.python,
            self.environ,
            self.files,
            self.commands,
            self.store,
            self.next_moment,
            self.scratch,
            self.removed.append,
        )

    def next_moment(self) -> float:
        return next(self.clock)


def git_command(folder: str, *arguments: str) -> list[str]:
    return [
        git_args.GIT,
        mutation_run.CHECKOUT_OPTION,
        folder,
        git_args.CONFIG_OPTION,
        git_args.NO_FSMONITOR,
        *arguments,
    ]


@dataclass(frozen=True)
class Source:
    text: str
    parameter_column: int
    return_column: int


def source() -> Source:
    function, parameter = generated.lowercase_token(), generated.lowercase_token()
    text = SOURCE.format(function=function, parameter=parameter, number=generated.number())
    head = text.splitlines()[0]
    return Source(text, head.index(BODY_OPERATOR), head.rindex(BODY_OPERATOR))


class AfterSkip(NamedTuple):
    bench: Bench
    folder: str
    job: str


def after_skip(text: str, line: int, column: int) -> AfterSkip:
    folder, module = drive_folder(), relative_module()
    pending = item(mutation(module, line, column))
    bench = Bench(store=Store(waiting=[pending]))
    bench.files.write_text(os.path.join(folder, module), text)
    mutation_run.skip_unobservable_mutants(bench.bench(), folder)
    return AfterSkip(bench, folder, pending.job_id)


def last_line(text: str) -> int:
    return len(text.splitlines())


def number_mutant(text: str, number: int) -> Bench:
    line = text.splitlines()[-1]
    bench = after_skip(text, last_line(text), line.index(str(number))).bench
    return bench


def constant(name: str, value: str) -> str:
    return CONSTANT_SOURCE.format(name=name, value=value)


def test_must_count_a_failed_test_run_as_a_kill() -> None:
    found = mutation_run.outcomes([(item(), result(WorkerOutcome.NORMAL, TestOutcome.KILLED))], [])
    assert found == {mutation_run.KILLED: 1, mutation_run.SURVIVED: [], mutation_run.BROKEN: []}


def test_must_count_a_passing_test_run_as_a_survivor_naming_its_file_line_and_operator() -> None:
    spec = mutation()
    found = mutation_run.outcomes([(item(spec), result(WorkerOutcome.NORMAL, TestOutcome.SURVIVED))], [])
    named = mutation_run.LOCATED.format(
        module=spec.module_path.as_posix(),
        line=spec.start_pos[0],
        operator=spec.operator_name,
        occurrence=spec.occurrence,
    )
    assert found == {mutation_run.KILLED: 0, mutation_run.SURVIVED: [named], mutation_run.BROKEN: []}


def test_must_count_a_suite_that_could_not_start_as_broken() -> None:
    work = item()
    found = mutation_run.outcomes([(work, result(WorkerOutcome.NORMAL, TestOutcome.INCOMPETENT))], [])
    note = mutation_run.BROKEN_NOTE.format(
        located=mutation_run.located(work), worker=WorkerOutcome.NORMAL.value, test=TestOutcome.INCOMPETENT.value
    )
    assert found[mutation_run.BROKEN] == [note]


def test_must_count_a_worker_that_raised_as_broken() -> None:
    found = mutation_run.outcomes([(item(), result(WorkerOutcome.EXCEPTION, TestOutcome.INCOMPETENT))], [])
    assert (found[mutation_run.KILLED], found[mutation_run.SURVIVED], len(found[mutation_run.BROKEN])) == (0, [], 1)


def test_must_never_count_a_mutant_off_the_changed_lines() -> None:
    found = mutation_run.outcomes([(item(), result(WorkerOutcome.SKIPPED))], [])
    assert found == {mutation_run.KILLED: 0, mutation_run.SURVIVED: [], mutation_run.BROKEN: []}


def test_must_never_count_a_mutant_with_nothing_to_mutate() -> None:
    found = mutation_run.outcomes([(item(), result(WorkerOutcome.NO_TEST))], [])
    assert found == {mutation_run.KILLED: 0, mutation_run.SURVIVED: [], mutation_run.BROKEN: []}


def test_must_count_a_mutant_left_pending_as_broken() -> None:
    work = item()
    found = mutation_run.outcomes([], [work])
    assert found[mutation_run.BROKEN] == [mutation_run.PENDING_NOTE.format(located=mutation_run.located(work))]


def test_must_name_a_broken_mutants_worker_outcome_when_no_test_ran() -> None:
    work = item()
    found = mutation_run.outcomes([(work, result(WorkerOutcome.ABNORMAL))], [])
    note = mutation_run.BROKEN_NOTE.format(
        located=mutation_run.located(work), worker=WorkerOutcome.ABNORMAL.value, test=None
    )
    assert found[mutation_run.BROKEN] == [note]


def test_must_join_every_mutation_of_a_work_item_when_locating_it() -> None:
    first, second = mutation(), mutation()
    work = attrs.evolve(item(first), mutations=(first, second))
    one, other = mutation_run.located(item(first)), mutation_run.located(item(second))
    assert mutation_run.located(work) == one + mutation_run.LOCATED_SEPARATOR + other


def test_must_write_a_backslash_path_in_the_suite_command_with_forward_slashes() -> None:
    drive, folder, name = (
        generated.uppercase_token(DRIVE_LETTER),
        generated.lowercase_token(),
        generated.file_name(workspace_names.PYTHON_SUFFIX),
    )
    suite = drive + ":" + WINDOWS_SEPARATOR + folder + WINDOWS_SEPARATOR + name
    command = mutation_run.suite_command(generated.lowercase_token(), suite, generated.lowercase_token())
    assert command.endswith(SPACE + drive + ":" + POSIX_SEPARATOR + folder + POSIX_SEPARATOR + name)


def test_must_quote_a_suite_path_holding_a_space() -> None:
    first, second = generated.lowercase_token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    command = mutation_run.suite_command(
        generated.lowercase_token(), first + SPACE + second, generated.lowercase_token()
    )
    assert command.endswith(SPACE + QUOTE + first + SPACE + second + QUOTE)


def test_must_skip_a_mutant_inside_a_return_annotation() -> None:
    found = source()
    made = after_skip(found.text, 1, found.return_column)
    bench, job = made.bench, made.job
    assert (list(bench.store.recorded), bench.store.recorded[job].worker_outcome) == ([job], WorkerOutcome.SKIPPED)


def test_must_skip_a_mutant_inside_a_parameter_annotation() -> None:
    found = source()
    made = after_skip(found.text, 1, found.parameter_column)
    bench, job = made.bench, made.job
    assert (list(bench.store.recorded), bench.store.recorded[job].output) == ([job], mutation_run.UNOBSERVABLE_SKIP)


def test_control_a_mutant_in_evaluated_code_is_left_to_run() -> None:
    text = source().text
    body = text.splitlines()[-1]
    bench = after_skip(text, last_line(text), body.index(BODY_OPERATOR)).bench
    assert bench.store.recorded == {}


def test_must_skip_a_mutant_on_a_named_constants_value() -> None:
    number = generated.number()
    bench = number_mutant(constant(generated.uppercase_token(), str(number)), number)
    assert [result.output for result in bench.store.recorded.values()] == [mutation_run.UNOBSERVABLE_SKIP]


def test_must_skip_a_mutant_on_a_named_constants_signed_value() -> None:
    number = generated.number()
    bench = number_mutant(constant(generated.uppercase_token(), NEGATIVE + str(number)), number)
    assert [result.output for result in bench.store.recorded.values()] == [mutation_run.UNOBSERVABLE_SKIP]


def test_must_skip_a_mutant_inside_a_named_constants_tuple() -> None:
    number = generated.number()
    value = TUPLE_OPEN + TUPLE_JOIN.join((str(number), str(generated.number()))) + TUPLE_CLOSE
    bench = number_mutant(constant(generated.uppercase_token(), value), number)
    assert [result.output for result in bench.store.recorded.values()] == [mutation_run.UNOBSERVABLE_SKIP]


def test_control_a_lower_case_names_value_is_left_to_run() -> None:
    number = generated.number()
    assert number_mutant(constant(generated.lowercase_token(), str(number)), number).store.recorded == {}


def test_control_a_value_computed_from_a_constant_is_left_to_run() -> None:
    number = generated.number()
    value = generated.uppercase_token() + SUM + str(number)
    assert number_mutant(constant(generated.uppercase_token(), value), number).store.recorded == {}


def test_control_a_constant_inside_a_function_is_left_to_run() -> None:
    number = generated.number()
    text = FUNCTION_CONSTANT_SOURCE.format(
        function=generated.lowercase_token(), name=generated.uppercase_token(), value=number
    )
    assert number_mutant(text, number).store.recorded == {}


def test_must_read_a_modules_annotations_once_for_two_mutations_in_it() -> None:
    found, folder, module = source(), drive_folder(), relative_module()
    first = mutation(module, 1, found.parameter_column)
    second = mutation(module, 1, found.return_column)
    files = FakeFiles({os.path.join(folder, module): found.text})
    spans: dict[str, list[mutation_run.Span]] = {}
    work = attrs.evolve(item(first), mutations=(first, second))
    assert (mutation_run.unobservable_only(work, folder, spans, files), list(spans)) == (True, [module])


def test_control_a_work_item_with_no_mutation_is_not_unobservable_only() -> None:
    work = WorkItem(generated.lowercase_token(), ())
    assert mutation_run.unobservable_only(work, drive_folder(), {}, FakeFiles()) is False


def test_must_run_cosmic_ray_in_the_copy_and_return_its_code_and_output() -> None:
    word, out, err, code = (
        generated.lowercase_token(),
        generated.lowercase_token(),
        generated.lowercase_token(),
        generated.number(),
    )
    bench = Bench(Commands({word: (code, out + "\n", err)}))
    folder = drive_folder()
    found = mutation_run.cosmic_ray(bench.bench(), folder, word)
    environment = mutation_run.environment(bench.environ, bench.clone)
    expected_call = ([bench.python, python_args.MODULE_OPTION, word], folder, environment)
    assert (found, bench.commands.calls) == ((code, [out, err]), [expected_call])


def test_must_time_the_baseline_and_return_its_code_and_lines() -> None:
    first, second, code = generated.lowercase_token(), generated.lowercase_token(), generated.number()
    started, took = generated.number(), generated.number()
    program, argument = generated.lowercase_token(), generated.lowercase_token()
    bench = Bench(
        Commands({program: (code, first + "\n", second)}), clock=iter([float(started), float(started + took)])
    )
    found = mutation_run.baseline(bench.bench(), drive_folder(), program + SPACE + argument)
    assert (found, bench.commands.calls[0][0]) == ((code, float(took), [first, second]), [program, argument])


def test_must_name_the_session_build_when_it_fails() -> None:
    bench = Bench(Commands({mutation_run.INIT: (1, printed(), printed())}))
    failed, _ = mutation_run.mutate(bench.bench(), drive_folder())
    assert failed == " ".join(mutation_run.INIT_ARGUMENTS[: mutation_run.NAMED_WORDS])


def test_must_name_the_git_filter_when_it_fails() -> None:
    bench = Bench(Commands({mutation_run.GIT_FILTER_MODULE: (1, printed(), printed())}))
    failed, _ = mutation_run.mutate(bench.bench(), drive_folder())
    assert failed == " ".join(mutation_run.FILTER_ARGUMENTS[: mutation_run.NAMED_WORDS])


def test_must_name_the_run_when_it_fails() -> None:
    bench = Bench(Commands({mutation_run.EXEC: (1, printed(), printed())}))
    failed, _ = mutation_run.mutate(bench.bench(), drive_folder())
    assert failed == " ".join(mutation_run.EXEC_ARGUMENTS[: mutation_run.NAMED_WORDS])


def test_control_a_mutation_run_whose_commands_all_succeed_names_nothing_and_runs_each_in_order() -> None:
    bench = Bench()
    failed, _ = mutation_run.mutate(bench.bench(), drive_folder())
    ran = [call[0] for call in bench.commands.calls]
    assert (failed, ran) == (
        None,
        [
            [bench.python, python_args.MODULE_OPTION, *mutation_run.INIT_ARGUMENTS],
            [bench.python, python_args.MODULE_OPTION, *mutation_run.FILTER_ARGUMENTS],
            [bench.python, python_args.MODULE_OPTION, *mutation_run.EXEC_ARGUMENTS],
        ],
    )


def test_must_pass_a_target_whose_every_mutant_was_killed_and_remove_its_scratch() -> None:
    name = generated.file_name(workspace_names.PYTHON_SUFFIX)
    bench = Bench(store=Store(finished=[(item(), result(WorkerOutcome.NORMAL, TestOutcome.KILLED))]))
    passed, lines = mutation_run.run_target(bench.bench(), name, *bench.target())
    counts = mutation_run.COUNTS.format(name=name, killed=1, survived=0, broken=0)
    assert (passed, lines[-1], bench.removed) == (True, counts, bench.made)


def test_must_fail_a_target_whose_baseline_is_red_and_remove_its_scratch() -> None:
    name = generated.file_name(workspace_names.PYTHON_SUFFIX)
    bench = Bench(Commands({mutation_run.PYTEST: (1, printed(generated.lowercase_token()), printed())}))
    passed, lines = mutation_run.run_target(bench.bench(), name, *bench.target())
    assert (passed, lines[-1], bench.removed) == (False, mutation_run.INVALID.format(name=name), bench.made)


def test_must_name_a_baseline_that_printed_nothing_as_no_output() -> None:
    bench = Bench(Commands({mutation_run.PYTEST: (1, generated.blank(), generated.blank())}))
    _, lines = mutation_run.run_target(
        bench.bench(), generated.file_name(workspace_names.PYTHON_SUFFIX), *bench.target()
    )
    assert lines[0].endswith(mutation_run.NO_OUTPUT)


def test_must_fail_a_target_whose_cosmic_ray_run_fails() -> None:
    name = generated.file_name(workspace_names.PYTHON_SUFFIX)
    bench = Bench(Commands({mutation_run.EXEC: (1, printed(), printed())}))
    passed, lines = mutation_run.run_target(bench.bench(), name, *bench.target())
    command = " ".join(mutation_run.EXEC_ARGUMENTS[: mutation_run.NAMED_WORDS])
    assert (passed, lines[-1]) == (False, mutation_run.COSMIC_RAY_FAILED.format(name=name, command=command))


def test_must_fail_a_target_with_a_survivor_and_print_it() -> None:
    survivor = item()
    bench = Bench(store=Store(finished=[(survivor, result(WorkerOutcome.NORMAL, TestOutcome.SURVIVED))]))
    passed, lines = mutation_run.run_target(bench.bench(), generated.lowercase_token(), *bench.target())
    assert (passed, mutation_run.SURVIVED_LINE + mutation_run.located(survivor) in lines) == (False, True)


def test_must_fail_a_target_with_a_broken_mutant_and_print_it() -> None:
    work = item()
    bench = Bench(store=Store(finished=[(work, result(WorkerOutcome.ABNORMAL))]))
    passed, lines = mutation_run.run_target(bench.bench(), generated.lowercase_token(), *bench.target())
    note = mutation_run.BROKEN_NOTE.format(
        located=mutation_run.located(work), worker=WorkerOutcome.ABNORMAL.value, test=None
    )
    assert (passed, mutation_run.BROKEN_LINE + note in lines) == (False, True)


def test_must_bound_each_mutant_by_the_baseline_time_times_the_settings_multiple() -> None:
    took = generated.number()
    bench = Bench(clock=iter([0.0, float(took)]))
    mutation_run.run_target(bench.bench(), generated.lowercase_token(), *bench.target())
    config = toml.loads(bench.files.stored(os.path.join(bench.made[0], mutation_run.COPY, mutation_run.CONFIG_FILE)))
    assert config[mutation_run.COSMIC_RAY_SECTION][mutation_run.TIMEOUT] == float(took * bench.multiple)


def test_must_bound_a_baseline_quicker_than_the_minimum_by_the_minimum() -> None:
    bench = Bench(clock=iter([0.0, 0.0]))
    mutation_run.run_target(bench.bench(), generated.lowercase_token(), *bench.target())
    config = toml.loads(bench.files.stored(os.path.join(bench.made[0], mutation_run.COPY, mutation_run.CONFIG_FILE)))
    expected = mutation_run.MINIMUM_SECONDS * bench.multiple
    assert config[mutation_run.COSMIC_RAY_SECTION][mutation_run.TIMEOUT] == expected


def test_must_refuse_a_target_name_it_does_not_hold_and_run_nothing() -> None:
    bench, wanted = Bench(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    found = mutation_run.run([mutation_run.ONLY, wanted], bench.bench())
    names = mutation_run.LOCATED_SEPARATOR.join(mutation_run.TARGETS)
    assert (found, bench.commands.calls) == ((1, [mutation_run.NO_TARGET.format(only=wanted, names=names)]), [])


def test_must_refuse_a_run_when_origin_does_not_resolve() -> None:
    bench = Bench(Commands({git_args.REV_PARSE: (1, printed(), printed())}))
    found = mutation_run.run([], bench.bench())
    assert found == (1, [mutation_run.NO_ORIGIN.format(ref=git_args.ORIGIN_HEAD, clone=bench.clone)])


def test_must_run_every_target_and_print_a_green_verdict() -> None:
    bench = Bench(store=Store(finished=[(item(), result(WorkerOutcome.NORMAL, TestOutcome.KILLED))]))
    code, lines = mutation_run.run([], bench.bench())
    count = mutation_run.CASES.format(count=len(mutation_run.TARGETS))
    assert (code, lines[0], lines[-1]) == (0, count, mutation_run.VERDICT_LINE.format(mutation_run.PASSED))


def test_must_print_a_red_verdict_when_a_target_fails() -> None:
    bench = Bench(Commands({mutation_run.PYTEST: (1, printed(), printed())}))
    code, lines = mutation_run.run([], bench.bench())
    assert (code, lines[-1]) == (1, mutation_run.VERDICT_LINE.format(mutation_run.FAILED))


def test_must_run_git_in_the_folder_with_fsmonitor_off_and_return_its_result() -> None:
    folder, argument = drive_folder(), generated.lowercase_token()
    answer = (generated.number(), generated.text(), generated.text())
    bench = Bench(Commands({argument: answer}))
    ran = mutation_run.git(bench.bench(), folder, argument)
    assert ((ran.returncode, ran.stdout, ran.stderr), bench.commands.calls[0][0]) == (
        answer,
        git_command(folder, argument),
    )


def test_must_read_the_module_as_origin_holds_it() -> None:
    origin, rel = generated.text(), relative_module()
    bench = Bench(Commands({mutation_run.SHOW: (0, printed(origin), printed())}))
    found = mutation_run.origin_text(bench.bench(), rel)
    expected = git_command(bench.clone, mutation_run.SHOW, git_args.ORIGIN_HEAD + mutation_run.REF_SEPARATOR + rel)
    assert (found, bench.commands.calls[0][0]) == (origin, expected)


def test_control_a_module_origin_does_not_hold_reads_as_no_text() -> None:
    bench = Bench(Commands({mutation_run.SHOW: (generated.number(), generated.text(), generated.text())}))
    assert mutation_run.origin_text(bench.bench(), relative_module()) is None


def test_must_resolve_origin_when_git_verifies_it() -> None:
    bench = Bench()
    resolved = mutation_run.origin_resolves(bench.bench())
    expected = git_command(
        bench.clone, git_args.REV_PARSE, mutation_run.VERIFY, mutation_run.QUIET_LONG, git_args.ORIGIN_HEAD
    )
    assert (resolved, bench.commands.calls[0][0]) == (True, expected)


def test_control_origin_git_cannot_verify_does_not_resolve() -> None:
    bench = Bench(Commands({git_args.REV_PARSE: (generated.number(), printed(), printed())}))
    assert mutation_run.origin_resolves(bench.bench()) is False


def test_must_read_a_module_from_the_clone() -> None:
    bench, rel, text = Bench(), relative_module(), generated.text()
    bench.files.write_text(os.path.join(bench.clone, rel), text)
    assert mutation_run.checkout_text(bench.bench(), rel) == text


def test_must_write_a_file_under_new_folders_keeping_its_line_endings() -> None:
    folder, rel = drive_folder(), relative_module()
    text = generated.text() + "\r\n" + generated.text() + "\n"
    files = FakeFiles()
    mutation_run.write_file(files, folder, rel, text)
    assert (files.stored(os.path.join(folder, rel)), files.is_dir(os.path.dirname(os.path.join(folder, rel)))) == (
        text,
        True,
    )


class SuiteFolder:
    def __init__(self, origin_holds_the_module: bool = True) -> None:
        self.origin, self.folder = generated.text(), drive_folder()
        shown = 0 if origin_holds_the_module else generated.number()
        self.bench = Bench(Commands({mutation_run.SHOW: (shown, self.origin, generated.text())}))
        self.module, self.suite = relative_module(), generated.lowercase_token()
        self.changed, self.first, self.second = generated.text(), generated.text(), generated.text()
        self.first_name = generated.lowercase_token() + workspace_names.PYTHON_SUFFIX
        self.second_name = self.first_name + generated.lowercase_token() + workspace_names.PYTHON_SUFFIX
        self.bench.files.write_text(os.path.join(self.bench.clone, self.module), self.changed)
        self.bench.files.write_text(os.path.join(self.bench.clone, self.suite, self.second_name), self.second)
        self.bench.files.write_text(os.path.join(self.bench.clone, self.suite, self.first_name), self.first)
        nested = os.path.join(
            self.bench.clone,
            self.suite,
            generated.lowercase_token(),
            generated.file_name(workspace_names.PYTHON_SUFFIX),
        )
        self.bench.files.write_text(nested, generated.text())
        self.bench.commands.events.clear()

    def build(self) -> None:
        mutation_run.build_copy(self.bench.bench(), self.folder, self.module, self.suite)


def test_must_list_only_the_files_directly_in_the_suite_folder_by_name() -> None:
    seen = SuiteFolder()
    assert mutation_run.suite_files(seen.bench.bench(), seen.suite) == [
        os.path.join(seen.suite, seen.first_name),
        os.path.join(seen.suite, seen.second_name),
    ]


def test_must_leave_a_module_origin_lacks_out_of_the_base_commit() -> None:
    seen = SuiteFolder(origin_holds_the_module=False)
    seen.build()
    assert (os.path.join(seen.folder, seen.module), seen.origin) not in seen.bench.commands.events


def test_must_commit_origins_module_then_write_the_checkouts_module_and_suite() -> None:
    seen = SuiteFolder()
    seen.build()
    origin, folder, module, suite, bench = seen.origin, seen.folder, seen.module, seen.suite, seen.bench
    show = git_args.ORIGIN_HEAD + mutation_run.REF_SEPARATOR + module
    assert bench.commands.events == [
        git_command(
            folder,
            git_args.CONFIG_OPTION,
            mutation_run.INIT_DEFAULTBRANCH + mutation_run.BASE_BRANCH,
            mutation_run.INIT,
            mutation_run.QUIET,
        ),
        git_command(bench.clone, mutation_run.SHOW, show),
        (os.path.join(folder, module), origin),
        git_command(folder, mutation_run.ADD, mutation_run.ALL),
        git_command(
            folder,
            git_args.CONFIG_OPTION,
            mutation_run.USER_NAME,
            git_args.CONFIG_OPTION,
            mutation_run.USER_EMAIL,
            git_args.COMMIT,
            mutation_run.QUIET,
            mutation_run.ALLOW_EMPTY,
            mutation_run.MESSAGE_OPTION,
            mutation_run.ORIGIN_MESSAGE,
        ),
        (os.path.join(folder, module), seen.changed),
        (os.path.join(folder, suite, seen.first_name), seen.first),
        (os.path.join(folder, suite, seen.second_name), seen.second),
    ]


def test_must_put_the_clone_before_an_inherited_pythonpath() -> None:
    clone, inherited = drive_folder(), drive_folder()
    found = mutation_run.environment({mutation_run.PYTHONPATH: inherited}, clone)
    assert found[mutation_run.PYTHONPATH] == clone + os.pathsep + inherited


def test_control_no_inherited_pythonpath_leaves_only_the_clone() -> None:
    clone, name, value = drive_folder(), generated.uppercase_token(), generated.text()
    assert mutation_run.environment({name: value}, clone) == {name: value, mutation_run.PYTHONPATH: clone}


def test_must_read_the_timeout_multiple_from_the_project_settings() -> None:
    multiple = generated.number()
    assert mutation_run.timeout_multiple(settings_text(multiple)) == float(multiple)


def test_must_read_a_zero_timeout_multiple_as_none() -> None:
    assert mutation_run.timeout_multiple(settings_text(0)) is None


def test_must_read_a_negative_timeout_multiple_as_none() -> None:
    assert mutation_run.timeout_multiple(settings_text(-generated.number())) is None


def test_must_fail_a_target_whose_settings_hold_no_positive_multiple_and_mutate_nothing() -> None:
    name = generated.file_name(workspace_names.PYTHON_SUFFIX)
    bench = Bench(multiple=-generated.number())
    passed, lines = mutation_run.run_target(bench.bench(), name, *bench.target())
    refusal = mutation_run.NOT_POSITIVE.format(key=mutation_run.TIMEOUT_MULTIPLE_KEY, file=mutation_run.SETTINGS_FILE)
    config = os.path.join(bench.made[0], mutation_run.COPY, mutation_run.CONFIG_FILE)
    assert (passed, lines[-1], bench.files.exists(config)) == (False, refusal, False)


def test_must_write_a_config_naming_the_module_command_timeout_and_git_filter() -> None:
    folder, module, command, timeout = drive_folder(), relative_module(), generated.text(), float(generated.number())
    files = FakeFiles()
    mutation_run.write_config(files, folder, module, command, timeout)
    config = toml.loads(files.stored(os.path.join(folder, mutation_run.CONFIG_FILE)))[mutation_run.COSMIC_RAY_SECTION]
    assert (
        config[mutation_run.MODULE_PATH],
        config[mutation_run.TEST_COMMAND],
        config[mutation_run.TIMEOUT],
        config[mutation_run.FILTERS],
    ) == ([module], command, timeout, {mutation_run.GIT_FILTER: {git_args.BRANCH: mutation_run.BASE_BRANCH}})
