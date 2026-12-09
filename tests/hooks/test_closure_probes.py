import os

from harness.hooks import work_product_closure as closure
from harness.shared import claude_code_protocol as protocol
from harness.shared import pytest_args, text_lines, workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.hooks.closure_bench import (
    Bench,
    FakeCadence,
    ReplayFold,
    RoutedGit,
    absolute,
    diff_section,
    folder,
    hunk,
    pester_test,
    python_test,
)


def name_of_test() -> str:
    return pytest_args.TEST_PREFIX + generated.lowercase_token()


def pytest_file() -> str:
    return closure.SLASH.join((generated.lowercase_token(), name_of_test() + workspace_names.PYTHON_SUFFIX))


def test_must_read_a_pytest_file_as_pytest() -> None:
    assert closure.test_file_kind(pytest_file()) == closure.PYTEST


def test_must_read_a_pester_file_as_pester() -> None:
    assert closure.test_file_kind(generated.lowercase_token() + workspace_names.TESTS_PS1) == closure.PESTER


def test_must_read_a_harness_script_as_a_harness() -> None:
    name = closure.HARNESS_PREFIX + generated.lowercase_token() + workspace_names.POWERSHELL_SUFFIX
    assert closure.test_file_kind(generated.lowercase_token() + closure.BACKSLASH + name) == closure.HARNESS


def test_control_a_module_is_no_test_file() -> None:
    assert closure.test_file_kind(generated.file_name(workspace_names.PYTHON_SUFFIX)) is None


def tree_and_diff(checkout: str, tracked: list[str], diff: str | None) -> RoutedGit:
    listing = "".join(path + text_lines.LINE_END for path in tracked)
    return RoutedGit(
        {
            (checkout, closure.ls_tree_arguments(tracked)): (0, listing),
            (checkout, closure.diff_arguments(tracked)): (0, diff),
        }
    )


def test_must_read_every_line_of_a_file_head_lacks_as_changed() -> None:
    checkout, path = folder(), pytest_file()
    git = RoutedGit()
    found = closure.changed_lines_by_file(checkout, [path], closure=Bench(git=git).closure())
    assert (found, len(git.calls)) == ({path: None}, 1)


def test_must_read_a_hunks_new_lines_as_changed() -> None:
    checkout, path, start, count = folder(), pytest_file(), generated.number(), generated.number()
    git = tree_and_diff(checkout, [path], diff_section(path, hunk(start, count)))
    found = closure.changed_lines_by_file(checkout, [path], closure=Bench(git=git).closure())
    assert found == {path: set(range(start, start + count))}


def test_must_read_a_hunk_with_no_count_as_one_line() -> None:
    checkout, path, start = folder(), pytest_file(), generated.number()
    git = tree_and_diff(checkout, [path], diff_section(path, hunk(start)))
    assert closure.changed_lines_by_file(checkout, [path], closure=Bench(git=git).closure()) == {path: {start}}


def test_must_read_a_pure_deletion_as_the_line_it_follows() -> None:
    checkout, path, start = folder(), pytest_file(), generated.number()
    git = tree_and_diff(checkout, [path], diff_section(path, hunk(start, 0)))
    assert closure.changed_lines_by_file(checkout, [path], closure=Bench(git=git).closure()) == {path: {start}}


def test_must_read_a_checkouts_files_with_two_git_calls_once_per_process() -> None:
    checkout, first, second = folder(), pytest_file(), pytest_file()
    git = tree_and_diff(checkout, [first, second], None)
    bench = Bench(git=git)
    closure.changed_lines_by_file(checkout, [first, second], closure=bench.closure())
    closure.changed_lines_by_file(checkout, [second, first], closure=bench.closure())
    assert len(git.calls) == len(git.routes)


def test_must_ask_git_nothing_for_no_file() -> None:
    bench = Bench()
    assert (closure.changed_lines_by_file(folder(), [], closure=bench.closure()), bench.git.calls) == ({}, [])


def test_must_name_the_test_enclosing_a_changed_line() -> None:
    first, second, first_body, second_body = name_of_test(), name_of_test(), generated.text(), generated.text()
    lines = [python_test(first), first_body, python_test(second), second_body, python_test(name_of_test())]
    numbers = {lines.index(first_body) + 1, lines.index(second_body) + 1}
    assert closure.enclosing_tests(lines, numbers, closure.RE_PYTEST_TEST) == {first, second}


def test_control_a_line_above_every_test_names_none() -> None:
    lines = [generated.text(), python_test(name_of_test())]
    assert closure.enclosing_tests(lines, {1}, closure.RE_PYTEST_TEST) == set()


def test_must_name_a_pester_block_by_its_title() -> None:
    title, body = generated.text(), generated.text()
    lines = [pester_test(title), body]
    assert closure.enclosing_tests(lines, {lines.index(body) + 1}, closure.RE_PESTER_TEST) == {title}


def changed_world(
    path: str, lines: list[str], numbers: set[int] | None
) -> tuple[str, Bench, dict[str, set[int] | None]]:
    checkout = folder()
    files = FakeFiles({absolute(checkout, path): text_lines.LINE_END.join(lines)})
    return checkout, Bench(files=files), {path: numbers}


def test_must_owe_the_test_a_changed_line_sits_in() -> None:
    name, path, body = name_of_test(), pytest_file(), generated.text()
    lines = [python_test(name), body]
    checkout, bench, known = changed_world(path, lines, {lines.index(body) + 1})
    assert closure.changed_tests(checkout, path, known, closure=bench.closure()) == {name}


def test_must_owe_every_test_of_a_file_head_lacks() -> None:
    first, second, path = name_of_test(), name_of_test(), pytest_file()
    checkout, bench, known = changed_world(path, [python_test(first), python_test(second)], None)
    assert closure.changed_tests(checkout, path, known, closure=bench.closure()) == {first, second}


def test_control_a_changed_helper_line_owes_no_test() -> None:
    path = pytest_file()
    checkout, bench, known = changed_world(path, [generated.text(), python_test(name_of_test())], {1})
    assert closure.changed_tests(checkout, path, known, closure=bench.closure()) == set()


def test_must_owe_any_case_of_a_changed_harness() -> None:
    path = closure.HARNESS_PREFIX + generated.lowercase_token() + workspace_names.POWERSHELL_SUFFIX
    checkout, bench, known = changed_world(path, [generated.text()], {1})
    assert closure.changed_tests(checkout, path, known, closure=bench.closure()) == {closure.ANY_CASE}


def test_control_an_unchanged_harness_owes_nothing() -> None:
    path = closure.HARNESS_PREFIX + generated.lowercase_token() + workspace_names.POWERSHELL_SUFFIX
    checkout, bench, known = changed_world(path, [generated.text()], set())
    assert closure.changed_tests(checkout, path, known, closure=bench.closure()) == set()


def test_control_an_unreadable_test_file_owes_nothing() -> None:
    path = pytest_file()
    assert closure.changed_tests(folder(), path, {path: None}, closure=Bench().closure()) == set()


def launch_record(block_id: str, command: str, stamp: float) -> closure.Record:
    block = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: block_id,
        protocol.TOOL_INPUT_FIELD: {protocol.COMMAND: command},
    }
    return {protocol.CONTENT: [block], protocol.TIMESTAMP: stamp}


def result_record(block_id: str, text: str, errored: bool = False) -> closure.Record:
    block = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: block_id,
        protocol.CONTENT: text,
        protocol.IS_ERROR: errored,
    }
    return {protocol.CONTENT: [block]}


class ProbeWorld:
    def __init__(self, path: str, test: str, stamp: float) -> None:
        self.checkout, self.workspace, self.transcript = folder(), folder(), folder()
        self.command, self.block_id, self.stamp = generated.text(), generated.hex_token(), stamp
        self.path, self.test = path, test
        self.cadence = FakeCadence(
            gates={self.command: (generated.repo_name(), self.checkout)},
            probes={self.command: path + closure.PROBE_SEPARATOR + test},
            transcripts=[self.transcript],
        )

    def bench(
        self, result: closure.Record, files: FakeFiles | None = None, outputs: dict[str, str] | None = None
    ) -> Bench:
        records = [launch_record(self.block_id, self.command, self.stamp), result]
        return Bench(
            files=files or FakeFiles(), fold=ReplayFold({self.transcript: records}), outputs=dict(outputs or {})
        )

    def passed(self, bench: Bench) -> list[closure.Launch]:
        return closure.passed_probes(self.cadence, self.transcript, self.workspace, closure=bench.closure())

    def launch(self) -> closure.Launch:
        return closure.checkout_key(self.checkout), self.path, self.test, self.stamp


def world() -> ProbeWorld:
    return ProbeWorld(pytest_file(), name_of_test(), float(generated.number()))


def test_must_read_a_probe_whose_result_printed_its_pass() -> None:
    probe = world()
    bench = probe.bench(result_record(probe.block_id, generated.text() + closure.PROBE_PASSED))
    assert probe.passed(bench) == [probe.launch()]


def test_control_a_probe_whose_result_printed_no_pass_passed_nothing() -> None:
    probe = world()
    assert probe.passed(probe.bench(result_record(probe.block_id, generated.text()))) == []


def test_control_an_errored_result_passed_nothing() -> None:
    probe = world()
    assert probe.passed(probe.bench(result_record(probe.block_id, closure.PROBE_PASSED, errored=True))) == []


def test_control_a_result_for_another_call_passed_nothing() -> None:
    probe = world()
    assert probe.passed(probe.bench(result_record(generated.hex_token(), closure.PROBE_PASSED))) == []


def test_must_read_a_background_probes_pass_from_its_output_file() -> None:
    probe, text, output = world(), generated.text(), folder()
    files = FakeFiles({output: generated.text() + closure.PROBE_PASSED})
    bench = probe.bench(result_record(probe.block_id, text), files, {text: output})
    assert probe.passed(bench) == [probe.launch()]


def test_control_an_unreadable_output_file_passed_nothing() -> None:
    probe, text = world(), generated.text()
    assert probe.passed(probe.bench(result_record(probe.block_id, text), outputs={text: folder()})) == []


def test_must_fold_each_transcript_by_probe_kind_and_needles_for_this_workspace() -> None:
    probe = world()
    bench = probe.bench(result_record(probe.block_id, closure.PROBE_PASSED))
    probe.passed(bench)
    kind = closure.PROBE_FOLD_KIND + closure.FOLD_SEPARATOR + os.path.normcase(probe.workspace)
    assert bench.fold.calls == [(probe.transcript, kind, closure.PROBE_NEEDLES, bench.digest)]


def test_control_a_command_naming_no_probe_is_no_launch() -> None:
    probe = world()
    block = launch_record(probe.block_id, generated.text(), probe.stamp)[protocol.CONTENT][0]
    assert closure.probe_launch(probe.cadence, block, probe.workspace) is None


def test_control_a_probe_naming_no_test_is_no_launch() -> None:
    probe = ProbeWorld(pytest_file(), generated.lowercase_token(), float(generated.number()))
    probe.cadence.probes = {probe.command: probe.path}
    block = launch_record(probe.block_id, probe.command, probe.stamp)[protocol.CONTENT][0]
    assert closure.probe_launch(probe.cadence, block, probe.workspace) is None


def covered(edit_after_launch: int) -> bool:
    probe = world()
    lines = [python_test(probe.test), generated.text()]
    files = FakeFiles({absolute(probe.checkout, probe.path): text_lines.LINE_END.join(lines)})
    bench = probe.bench(result_record(probe.block_id, closure.PROBE_PASSED), files)
    probe.cadence.edit_times = {absolute(probe.checkout, probe.path): probe.stamp + edit_after_launch}
    return closure.probes_cover(
        probe.cadence, probe.transcript, probe.workspace, probe.checkout, [probe.path], closure=bench.closure()
    )


def test_must_count_a_changed_test_probed_after_its_last_edit_covered() -> None:
    assert covered(-1) is True


def test_control_a_probe_launched_before_the_last_edit_covers_nothing() -> None:
    assert covered(1) is False


def test_control_dirty_files_holding_no_changed_test_cover_nothing() -> None:
    probe = world()
    bench = probe.bench(result_record(probe.block_id, closure.PROBE_PASSED))
    module = generated.file_name(workspace_names.PYTHON_SUFFIX)
    assert (
        closure.probes_cover(
            probe.cadence, probe.transcript, probe.workspace, probe.checkout, [module], closure=bench.closure()
        )
        is False
    )
