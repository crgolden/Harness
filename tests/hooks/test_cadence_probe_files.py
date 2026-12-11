import ast
import dataclasses
import os
from typing import NamedTuple

from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_code_protocol, plain_words, pwsh_args, pytest_args, workspace_names
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import ASSIGN, COMMA, Bench, python_harness, single_quoted, source
from tests.words import SPACE, folder, line, quoted, word

OPEN_TEMPLATE = "<"
CLOSE_TEMPLATE = ">"
OPEN_CASE = "["
CLOSE_CASE = "]"


def module_source(*nodes: ast.stmt) -> str:
    return ast.unparse(ast.fix_missing_locations(ast.Module(body=list(nodes))))


def function_source(name: str) -> str:
    return module_source(ast.FunctionDef(name=name, args=ast.arguments(), body=[ast.Pass()]))


def method_of(name: str) -> ast.FunctionDef:
    return ast.FunctionDef(name=name, args=ast.arguments(args=[ast.arg(arg=word())]), body=[ast.Pass()])


def class_holding(owner: str, method: str) -> str:
    return module_source(ast.ClassDef(name=owner, body=[method_of(method)]))


def class_beside(owner: str, method: str) -> str:
    return module_source(ast.ClassDef(name=owner, body=[ast.Pass()]), method_of(method))


def pester_test(name: str) -> str:
    return line(pwsh_args.PESTER_TEST, single_quoted(name))


def probed(path: str, name: str) -> str:
    return os.path.basename(path) + gate.TEST_SEPARATOR + name


def edit_of(path: str) -> list[gate.Edit]:
    return [(generated.number(), path)]


def suite(bench: Bench, suffix: str, *lines: str) -> str:
    path = os.path.join(bench.checkout, word() + suffix)
    bench.files.write_text(path, source(*lines))
    return path


def python_test(bench: Bench) -> tuple[str, str]:
    name = pytest_args.TEST_PREFIX + word()
    return suite(bench, workspace_names.PYTHON_SUFFIX, function_source(name)), name


def verdict(bench: Bench, test: str, edits: list[gate.Edit]) -> str | None:
    return gate.unverified_file_probe(test, bench.checkout, edits, cadence=bench.cadence)


def relative(bench: Bench, path: str) -> str:
    return os.path.relpath(path, bench.checkout).replace(os.sep, gate.SLASH)


def test_control_one_test_of_an_edited_file_passes() -> None:
    bench = Bench()
    path, name = python_test(bench)
    assert verdict(bench, probed(path, name), edit_of(path)) is None


def test_must_block_an_only_that_names_nothing_but_blanks() -> None:
    assert verdict(Bench(), generated.blank(), []) == gate.NO_TEST_NAMED


def test_must_block_an_only_that_names_no_file() -> None:
    assert verdict(Bench(), word(), []) == gate.NO_FILE_NAMED


def test_must_block_an_only_that_names_a_file_and_no_test() -> None:
    assert verdict(Bench(), python_harness() + gate.TEST_SEPARATOR, []) == gate.NO_FILE_NAMED


def test_must_block_a_file_outside_the_checkout() -> None:
    bench = Bench()
    path, name = python_test(bench)
    test = os.path.join(os.pardir, os.path.basename(path)) + gate.TEST_SEPARATOR + name
    expected = gate.NOT_A_FILE.format(file=os.path.join(os.pardir, os.path.basename(path)), checkout=bench.checkout)
    assert verdict(bench, test, edit_of(path)) == expected


def test_must_block_a_file_the_checkout_does_not_hold() -> None:
    bench = Bench()
    file = python_harness()
    assert verdict(bench, file + gate.TEST_SEPARATOR + word(), []) == gate.NOT_A_FILE.format(
        file=file, checkout=bench.checkout
    )


def test_must_block_a_test_in_the_integration_folder() -> None:
    bench = Bench()
    name = pytest_args.TEST_PREFIX + word()
    path = os.path.join(bench.checkout, pytest_args.INTEGRATION_FOLDER, python_harness())
    bench.files.write_text(path, function_source(name))
    test = pytest_args.INTEGRATION_FOLDER + os.path.basename(path) + gate.TEST_SEPARATOR + name
    assert verdict(bench, test, edit_of(path)) == gate.INTEGRATION_SUITE.format(relative=relative(bench, path))


def test_must_block_a_test_in_a_file_marked_as_the_integration_suite() -> None:
    bench = Bench()
    name = pytest_args.TEST_PREFIX + word()
    marker = line(gate.COMMENT_MARK, gate.INTEGRATION_MARK)
    path = suite(bench, workspace_names.PYTHON_SUFFIX, marker, function_source(name))
    assert verdict(bench, probed(path, name), edit_of(path)) == gate.INTEGRATION_SUITE.format(
        relative=relative(bench, path)
    )


def test_must_block_a_test_in_a_file_this_session_never_edited() -> None:
    bench = Bench()
    path, name = python_test(bench)
    assert verdict(bench, probed(path, name), []) == gate.NEVER_EDITED.format(relative=relative(bench, path))


def test_must_block_a_probe_whose_only_edit_is_a_same_named_file_in_another_folder() -> None:
    bench = Bench()
    path, name = python_test(bench)
    other = os.path.join(bench.checkout, word(), os.path.basename(path))
    bench.files.write_text(other, function_source(name))
    assert verdict(bench, probed(path, name), edit_of(other)) == gate.NEVER_EDITED.format(
        relative=relative(bench, path)
    )


def test_control_a_file_edited_under_another_spelling_of_its_path_passes() -> None:
    bench = Bench()
    path, name = python_test(bench)
    spelled = os.path.join(bench.checkout, word(), os.pardir, os.path.basename(path))
    assert verdict(bench, probed(path, name), edit_of(spelled)) is None


def test_must_block_a_test_the_named_file_does_not_name() -> None:
    bench = Bench()
    path, _ = python_test(bench)
    other = pytest_args.TEST_PREFIX + word()
    assert verdict(bench, probed(path, other), edit_of(path)) == gate.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=other
    )


def test_must_block_a_test_another_edited_file_names() -> None:
    bench = Bench()
    path, name = python_test(bench)
    other = suite(bench, workspace_names.PYTHON_SUFFIX, word())
    assert verdict(bench, probed(other, name), edit_of(path) + edit_of(other)) == gate.NAMES_NO_TEST.format(
        relative=relative(bench, other), name=name
    )


def test_must_pass_a_probe_naming_a_method_inside_its_test_class() -> None:
    bench = Bench()
    owner, method = word(), word()
    path = suite(bench, workspace_names.PYTHON_SUFFIX, class_holding(owner, method))
    assert verdict(bench, probed(path, owner + gate.TEST_SEPARATOR + method), edit_of(path)) is None


def test_control_a_method_beside_the_named_class_is_refused() -> None:
    bench = Bench()
    owner, method = word(), word()
    name = owner + gate.TEST_SEPARATOR + method
    path = suite(bench, workspace_names.PYTHON_SUFFIX, class_beside(owner, method))
    assert verdict(bench, probed(path, name), edit_of(path)) == gate.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=name
    )


def test_control_a_class_name_in_a_source_that_does_not_parse_names_nothing() -> None:
    assert gate.class_defines_method(OPEN_CASE, word() + gate.TEST_SEPARATOR + word()) is False


def test_control_a_parametrized_function_passes_by_its_name_alone() -> None:
    bench = Bench()
    function, case = pytest_args.TEST_PREFIX + word(), word()
    path = suite(bench, workspace_names.PYTHON_SUFFIX, function_source(function), quoted(case))
    assert verdict(bench, probed(path, function), edit_of(path)) is None


def test_must_block_one_parametrized_case_since_a_probe_names_a_definition() -> None:
    bench = Bench()
    function, case = pytest_args.TEST_PREFIX + word(), word()
    name = function + OPEN_CASE + case + CLOSE_CASE
    path = suite(bench, workspace_names.PYTHON_SUFFIX, function_source(function), quoted(case))
    assert verdict(bench, probed(path, name), edit_of(path)) == gate.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=name
    )


def test_control_a_name_written_as_adjacent_literals_is_found_joined() -> None:
    bench = Bench()
    first, second = word(), word()
    path = suite(bench, workspace_names.PYTHON_SUFFIX, quoted(first), SPACE + quoted(second))
    assert verdict(bench, probed(path, first + second), edit_of(path)) is None


def test_must_block_a_name_the_joined_literals_do_not_spell() -> None:
    bench = Bench()
    first, second = word(), word()
    name = first + word()
    path = suite(bench, workspace_names.PYTHON_SUFFIX, quoted(first), SPACE + quoted(second))
    assert verdict(bench, probed(path, name), edit_of(path)) == gate.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=name
    )


def test_control_a_test_name_holding_a_comma_the_edited_file_names_passes() -> None:
    bench = Bench()
    name = word() + COMMA + word()
    path = suite(bench, workspace_names.POWERSHELL_SUFFIX, pester_test(name))
    assert verdict(bench, probed(path, name), edit_of(path)) is None


def test_must_block_two_tests_joined_by_a_comma() -> None:
    bench = Bench()
    path, name = python_test(bench)
    joined = name + COMMA + probed(path, word())
    assert verdict(bench, probed(path, joined), edit_of(path)) == gate.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=joined
    )


def test_control_a_pester_name_with_a_doubled_apostrophe_passes_by_the_name_pester_reports() -> None:
    bench = Bench()
    first, second = word(), word()
    path = suite(bench, workspace_names.POWERSHELL_SUFFIX, pester_test(first + gate.DOUBLED_APOSTROPHE + second))
    assert verdict(bench, probed(path, first + plain_words.APOSTROPHE + second), edit_of(path)) is None


def test_must_block_a_doubled_apostrophe_in_a_python_file_read_as_one() -> None:
    bench = Bench()
    first, second = word(), word()
    name = first + plain_words.APOSTROPHE + second
    path = suite(bench, workspace_names.PYTHON_SUFFIX, first + gate.DOUBLED_APOSTROPHE + second)
    assert verdict(bench, probed(path, name), edit_of(path)) == gate.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=name
    )


def template_suite(bench: Bench, key: str, value: str) -> tuple[str, str, str]:
    lead, tail = word(), word()
    template = line(lead, OPEN_TEMPLATE + key + CLOSE_TEMPLATE, tail)
    path = suite(bench, workspace_names.POWERSHELL_SUFFIX, pester_test(template), key + ASSIGN + single_quoted(value))
    return path, lead, tail


def test_control_a_pester_foreach_it_passes_by_its_title_as_written() -> None:
    bench = Bench()
    key = word()
    path, lead, tail = template_suite(bench, key, word())
    assert verdict(bench, probed(path, line(lead, OPEN_TEMPLATE + key + CLOSE_TEMPLATE, tail)), edit_of(path)) is None


def test_must_block_one_expanded_foreach_row_since_a_probe_names_a_definition() -> None:
    bench = Bench()
    value = word()
    path, lead, tail = template_suite(bench, word(), value)
    name = line(lead, value, tail)
    assert verdict(bench, probed(path, name), edit_of(path)) == gate.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=name
    )


def test_must_read_a_planted_file_holding_the_marker_as_in_place() -> None:
    bench = Bench()
    repo, plant = generated.repo_name(), python_harness()
    bench.files.write_text(os.path.join(bench.workspace, repo, plant), line(word(), gate.PLANT_MARKER))
    assert gate.plant_in_place(bench.workspace, repo, plant, cadence=bench.cadence) is True


def test_control_a_planted_file_without_the_marker_is_not_in_place() -> None:
    bench = Bench()
    repo, plant = generated.repo_name(), python_harness()
    bench.files.write_text(os.path.join(bench.workspace, repo, plant), word())
    assert gate.plant_in_place(bench.workspace, repo, plant, cadence=bench.cadence) is False


def test_control_a_missing_planted_file_is_not_in_place() -> None:
    bench = Bench()
    assert gate.plant_in_place(bench.workspace, generated.repo_name(), python_harness(), cadence=bench.cadence) is False


def test_control_no_plant_is_not_in_place() -> None:
    bench = Bench()
    assert gate.plant_in_place(bench.workspace, generated.repo_name(), None, cadence=bench.cadence) is False


def test_must_list_each_workspace_repo_with_its_worktrees() -> None:
    bench = Bench()
    repo = generated.repo_name()
    main = bench.repo(os.path.join(bench.workspace, repo))
    worktree = folder(word(), repo)
    bench.worktrees[repo] = [main, worktree]
    expected = [(os.path.normcase(main), repo), (os.path.normcase(worktree), repo)]
    assert gate.workspace_checkouts(bench.workspace, cadence=bench.cadence) == expected


def test_control_a_folder_holding_no_git_is_no_repo() -> None:
    bench = Bench()
    bench.files.make_dirs(os.path.join(bench.workspace, generated.repo_name()))
    assert gate.workspace_checkouts(bench.workspace, cadence=bench.cadence) == []


def test_control_a_workspace_that_cannot_be_listed_holds_no_repo() -> None:
    assert gate.workspace_checkouts(folder(word()), cadence=Bench().cadence) == []


def test_must_list_a_repo_whose_worktrees_cannot_be_read_by_its_main_checkout_recorded() -> None:
    bench = Bench()
    repo = generated.repo_name()
    main = bench.repo(os.path.join(bench.workspace, repo))
    failure = OSError(word())
    bench.cadence = dataclasses.replace(bench.cadence, checkouts=lambda name, workspace: raise_error(failure))
    listed = gate.workspace_checkouts(bench.workspace, cadence=bench.cadence)
    assert (listed, bench.errors) == ([(os.path.normcase(main), repo)], [failure])


def raise_error(error: BaseException) -> list[str]:
    raise error


def test_control_a_repo_listing_no_checkout_is_its_main_checkout() -> None:
    bench = Bench()
    repo = generated.repo_name()
    main = bench.repo(os.path.join(bench.workspace, repo))
    assert gate.workspace_checkouts(bench.workspace, cadence=bench.cadence) == [(os.path.normcase(main), repo)]


def test_must_list_a_session_transcript_then_its_subagents_in_order() -> None:
    bench = Bench()
    transcript = folder(word(), word() + claude_code_protocol.TRANSCRIPT_SUFFIX)
    subagents = os.path.join(picks.first(os.path.splitext(transcript)), claude_code_protocol.SUBAGENTS)
    first, second = sorted(
        [word() + claude_code_protocol.TRANSCRIPT_SUFFIX, word() + claude_code_protocol.TRANSCRIPT_SUFFIX]
    )
    bench.files.write_text(os.path.join(subagents, second), word())
    bench.files.write_text(os.path.join(subagents, first), word())
    bench.files.write_text(os.path.join(subagents, word()), word())
    expected = [transcript, os.path.join(subagents, first), os.path.join(subagents, second)]
    assert gate.session_files(transcript, cadence=bench.cadence) == expected


def test_control_a_session_with_no_subagents_is_its_transcript_alone() -> None:
    transcript = folder(word(), word() + claude_code_protocol.TRANSCRIPT_SUFFIX)
    assert gate.session_files(transcript, cadence=Bench().cadence) == [transcript]


class PeerWorld(NamedTuple):
    own: str
    peer: str
    helper: str
    old: str


def peer_world(bench: Bench, now: float) -> PeerWorld:
    projects = folder(word())
    own = os.path.join(projects, word(), word() + claude_code_protocol.TRANSCRIPT_SUFFIX)
    peer = os.path.join(projects, word(), word() + claude_code_protocol.TRANSCRIPT_SUFFIX)
    helper = os.path.join(
        picks.first(os.path.splitext(peer)),
        claude_code_protocol.SUBAGENTS,
        word() + claude_code_protocol.TRANSCRIPT_SUFFIX,
    )
    old = os.path.join(os.path.dirname(peer), word() + claude_code_protocol.TRANSCRIPT_SUFFIX)
    own_helper = os.path.join(
        picks.first(os.path.splitext(own)),
        claude_code_protocol.SUBAGENTS,
        word() + claude_code_protocol.TRANSCRIPT_SUFFIX,
    )
    for path in (own, peer, helper, old, own_helper):
        bench.files.write_text(path, word())
        bench.files.stamps[os.path.normpath(path)] = now
    bench.files.stamps[os.path.normpath(old)] = now - gate.PEER_WINDOW_SECONDS - generated.number()
    return PeerWorld(own, peer, helper, old)


def test_must_list_every_recent_peer_transcript_and_subagent_but_this_sessions_own() -> None:
    bench = Bench()
    now = float(generated.number())
    found = peer_world(bench, now)
    own, peer, helper = found.own, found.peer, found.helper
    assert sorted(gate.peer_files(own, now, cadence=bench.cadence)) == sorted([peer, helper])


def test_control_a_peer_written_at_the_window_edge_is_still_a_peer() -> None:
    bench = Bench()
    now = float(generated.number())
    own, peer, helper, old = peer_world(bench, now)
    bench.files.stamps[os.path.normpath(old)] = now - gate.PEER_WINDOW_SECONDS
    assert sorted(gate.peer_files(own, now, cadence=bench.cadence)) == sorted([peer, helper, old])


def test_must_read_a_files_age_from_its_modified_time() -> None:
    bench = Bench()
    path, written, age = folder(word()), float(generated.number()), float(generated.number())
    bench.files.write_text(path, word())
    bench.files.stamps[os.path.normpath(path)] = written
    assert gate.file_age(path, written + age, cadence=bench.cadence) == age


def test_control_a_missing_file_has_no_age() -> None:
    assert gate.file_age(folder(word()), float(generated.number()), cadence=Bench().cadence) is None
