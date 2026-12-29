import ast
import copy
import functools
import os
from collections import Counter
from datetime import UTC, datetime
from typing import NamedTuple

import pytest

from harness.hooks import gate_cadence_check as check
from harness.shared import plain_words, pwsh_args, pytest_args, workspace_names
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import LookedUpFiles, WholeDriveListedError
from tests.hooks.cadence_bench import ASSIGN, COMMA, Bench, python_harness, single_quoted, source
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, quoted, word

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
    return os.path.basename(path) + check.TEST_SEPARATOR + name


def edit_of(path: str) -> list[check.Edit]:
    return [(generated.number(), path)]


def suite(bench: Bench, suffix: str, *lines: str) -> str:
    path = os.path.join(bench.checkout, word() + suffix)
    bench.files.write_text(path, source(*lines))
    return path


def python_test(bench: Bench) -> tuple[str, str]:
    name = pytest_args.TEST_PREFIX + word()
    return suite(bench, workspace_names.PYTHON_SUFFIX, function_source(name)), name


def verdict(bench: Bench, test: str, edits: list[check.Edit]) -> object:
    transcript = bench.transcript()
    for at, target in edits:
        bench.edit(transcript, datetime.fromtimestamp(at, UTC).isoformat(), target)
    named = functools.partial(bench.edits_named, transcript)
    return check.unverified_file_probe(test, bench.checkout, named, cadence=bench.cadence)


def relative(bench: Bench, path: str) -> str:
    return os.path.relpath(path, bench.checkout).replace(os.sep, check.SLASH)


def test_control_one_test_of_an_edited_file_passes() -> None:
    bench = Bench()
    path, name = python_test(bench)
    assert verdict(bench, probed(path, name), edit_of(path)) is None


def test_must_block_an_only_that_names_nothing_but_blanks() -> None:
    assert verdict(Bench(), generated.blank(), []) == check.NO_TEST_NAMED


def test_must_block_an_only_that_names_no_file() -> None:
    assert verdict(Bench(), word(), []) == check.NO_FILE_NAMED


def test_must_block_an_only_that_names_a_file_and_no_test() -> None:
    assert verdict(Bench(), python_harness() + check.TEST_SEPARATOR, []) == check.NO_FILE_NAMED


def test_must_block_a_file_outside_the_checkout() -> None:
    bench = Bench()
    path, name = python_test(bench)
    test = os.path.join(os.pardir, os.path.basename(path)) + check.TEST_SEPARATOR + name
    expected = check.NOT_A_FILE.format(file=os.path.join(os.pardir, os.path.basename(path)), checkout=bench.checkout)
    assert verdict(bench, test, edit_of(path)) == expected


def test_must_block_a_file_the_checkout_does_not_hold() -> None:
    bench = Bench()
    file = python_harness()
    assert verdict(bench, file + check.TEST_SEPARATOR + word(), []) == check.NOT_A_FILE.format(
        file=file, checkout=bench.checkout
    )


def test_must_block_a_test_in_the_integration_folder() -> None:
    bench = Bench()
    name = pytest_args.TEST_PREFIX + word()
    path = os.path.join(bench.checkout, pytest_args.INTEGRATION_FOLDER, python_harness())
    bench.files.write_text(path, function_source(name))
    test = pytest_args.INTEGRATION_FOLDER + os.path.basename(path) + check.TEST_SEPARATOR + name
    assert verdict(bench, test, edit_of(path)) == check.INTEGRATION_SUITE.format(relative=relative(bench, path))


def test_must_block_a_test_in_a_file_this_session_never_edited() -> None:
    bench = Bench()
    path, name = python_test(bench)
    assert verdict(bench, probed(path, name), []) == check.NEVER_EDITED.format(relative=relative(bench, path))


def test_must_block_a_probe_whose_only_edit_is_a_same_named_file_in_another_folder() -> None:
    bench = Bench()
    path, name = python_test(bench)
    other = os.path.join(bench.checkout, word(), os.path.basename(path))
    bench.files.write_text(other, function_source(name))
    assert verdict(bench, probed(path, name), edit_of(other)) == check.NEVER_EDITED.format(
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
    assert verdict(bench, probed(path, other), edit_of(path)) == check.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=other
    )


def test_must_block_a_test_another_edited_file_names() -> None:
    bench = Bench()
    path, name = python_test(bench)
    other = suite(bench, workspace_names.PYTHON_SUFFIX, word())
    assert verdict(bench, probed(other, name), edit_of(path) + edit_of(other)) == check.NAMES_NO_TEST.format(
        relative=relative(bench, other), name=name
    )


def test_must_pass_a_probe_naming_a_method_inside_its_test_class() -> None:
    bench = Bench()
    owner, method = word(), word()
    path = suite(bench, workspace_names.PYTHON_SUFFIX, class_holding(owner, method))
    assert verdict(bench, probed(path, owner + check.TEST_SEPARATOR + method), edit_of(path)) is None


def test_control_a_method_beside_the_named_class_is_refused() -> None:
    bench = Bench()
    owner, method = word(), word()
    name = owner + check.TEST_SEPARATOR + method
    path = suite(bench, workspace_names.PYTHON_SUFFIX, class_beside(owner, method))
    assert verdict(bench, probed(path, name), edit_of(path)) == check.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=name
    )


def test_control_a_class_name_in_a_source_that_does_not_parse_names_nothing() -> None:
    assert check.class_defines_method(OPEN_CASE, word() + check.TEST_SEPARATOR + word()) is False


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
    assert verdict(bench, probed(path, name), edit_of(path)) == check.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=name
    )


def test_control_a_name_written_as_adjacent_literals_is_found_joined() -> None:
    bench = Bench()
    first, second = word(), word()
    path = suite(bench, workspace_names.PYTHON_SUFFIX, quoted(first), plain_words.SPACE + quoted(second))
    assert verdict(bench, probed(path, first + second), edit_of(path)) is None


def test_must_block_a_name_the_joined_literals_do_not_spell() -> None:
    bench = Bench()
    first, second = word(), word()
    name = first + word()
    path = suite(bench, workspace_names.PYTHON_SUFFIX, quoted(first), plain_words.SPACE + quoted(second))
    assert verdict(bench, probed(path, name), edit_of(path)) == check.NAMES_NO_TEST.format(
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
    assert verdict(bench, probed(path, joined), edit_of(path)) == check.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=joined
    )


def test_control_a_pester_name_with_a_doubled_apostrophe_passes_by_the_name_pester_reports() -> None:
    bench = Bench()
    first, second = word(), word()
    path = suite(bench, workspace_names.POWERSHELL_SUFFIX, pester_test(first + check.DOUBLED_APOSTROPHE + second))
    assert verdict(bench, probed(path, first + plain_words.APOSTROPHE + second), edit_of(path)) is None


def test_must_block_a_doubled_apostrophe_in_a_python_file_read_as_one() -> None:
    bench = Bench()
    first, second = word(), word()
    name = first + plain_words.APOSTROPHE + second
    path = suite(bench, workspace_names.PYTHON_SUFFIX, first + check.DOUBLED_APOSTROPHE + second)
    assert verdict(bench, probed(path, name), edit_of(path)) == check.NAMES_NO_TEST.format(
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
    assert verdict(bench, probed(path, name), edit_of(path)) == check.NAMES_NO_TEST.format(
        relative=relative(bench, path), name=name
    )


def test_must_read_a_planted_file_holding_the_marker_as_in_place() -> None:
    bench = Bench()
    repo, plant = generated.repo_name(), python_harness()
    bench.files.write_text(os.path.join(bench.workspace, repo, plant), line(word(), check.PLANT_MARKER))
    assert check.plant_in_place(bench.workspace, repo, plant, cadence=bench.cadence) is True


def test_control_a_planted_file_without_the_marker_is_not_in_place() -> None:
    bench = Bench()
    repo, plant = generated.repo_name(), python_harness()
    bench.files.write_text(os.path.join(bench.workspace, repo, plant), word())
    assert check.plant_in_place(bench.workspace, repo, plant, cadence=bench.cadence) is False


def test_control_a_missing_planted_file_is_not_in_place() -> None:
    bench = Bench()
    assert (
        check.plant_in_place(bench.workspace, generated.repo_name(), python_harness(), cadence=bench.cadence) is False
    )


def test_control_no_plant_is_not_in_place() -> None:
    bench = Bench()
    assert check.plant_in_place(bench.workspace, generated.repo_name(), None, cadence=bench.cadence) is False


def test_must_list_each_workspace_repo_with_its_worktrees() -> None:
    bench = Bench()
    repo = generated.repo_name()
    main = bench.repo(os.path.join(bench.workspace, repo))
    worktree = folder(word(), repo)
    bench.worktrees[repo] = [main, worktree]
    expected = [(os.path.normcase(main), repo), (os.path.normcase(worktree), repo)]
    assert check.workspace_checkouts(bench.workspace, cadence=bench.cadence) == expected


def test_must_list_the_workspace_checkouts_once_within_one_decision_whatever_a_caller_does_with_the_list() -> None:
    bench = Bench()
    repo = generated.repo_name()
    main = bench.repo(os.path.join(bench.workspace, repo))
    check.begin_decision(cadence=bench.cadence)
    check.workspace_checkouts(bench.workspace, cadence=bench.cadence).clear()
    bench.repo(os.path.join(bench.workspace, generated.repo_name()))
    again = check.workspace_checkouts(bench.workspace, cadence=bench.cadence)
    check.end_decision(cadence=bench.cadence)
    assert again == [(os.path.normcase(main), repo)]


def test_control_with_no_decision_open_the_workspace_checkouts_are_listed_every_time() -> None:
    bench = Bench()
    before = check.workspace_checkouts(bench.workspace, cadence=bench.cadence)
    repo = generated.repo_name()
    main = bench.repo(os.path.join(bench.workspace, repo))
    after = check.workspace_checkouts(bench.workspace, cadence=bench.cadence)
    assert (before, after) == ([], [(os.path.normcase(main), repo)])


def test_control_a_folder_holding_no_git_is_no_repo() -> None:
    bench = Bench()
    bench.files.make_dirs(os.path.join(bench.workspace, generated.repo_name()))
    assert check.workspace_checkouts(bench.workspace, cadence=bench.cadence) == []


def test_control_a_workspace_that_cannot_be_listed_holds_no_repo() -> None:
    assert check.workspace_checkouts(folder(word()), cadence=Bench().cadence) == []


def test_must_list_a_repo_whose_worktrees_cannot_be_read_by_its_main_checkout_recorded() -> None:
    bench = Bench()
    repo = generated.repo_name()
    main = bench.repo(os.path.join(bench.workspace, repo))
    failure = OSError(word())
    bench.cadence = copy.replace(bench.cadence, checkouts=lambda name, workspace: raise_error(failure))
    listed = check.workspace_checkouts(bench.workspace, cadence=bench.cadence)
    assert (listed, bench.errors) == ([(os.path.normcase(main), repo)], [failure])


def raise_error(error: BaseException) -> list[str]:
    raise error


def test_control_a_repo_listing_no_checkout_is_its_main_checkout() -> None:
    bench = Bench()
    repo = generated.repo_name()
    main = bench.repo(os.path.join(bench.workspace, repo))
    assert check.workspace_checkouts(bench.workspace, cadence=bench.cadence) == [(os.path.normcase(main), repo)]


def test_must_list_a_session_transcript_then_its_subagents_in_order() -> None:
    bench = Bench()
    transcript = transcript_fixtures.placed(folder(word()), word())
    first, second = (
        transcript_fixtures.subagent(transcript, stem)
        for stem in sorted([word(), word()], key=transcript_fixtures.transcript_name)
    )
    transcript_fixtures.write_bytes(bench.files, second, word().encode())
    transcript_fixtures.write_bytes(bench.files, first, word().encode())
    transcript_fixtures.write_beside_subagents(bench.files, transcript, word(), word())
    assert session.with_subagents(transcript, files=bench.files) == [transcript, first, second]


def test_control_a_session_with_no_subagents_is_its_transcript_alone() -> None:
    transcript = transcript_fixtures.placed(folder(word()), word())
    assert session.with_subagents(transcript, files=Bench().files) == [transcript]


class PeerWorld(NamedTuple):
    own: handle.Session
    peer: handle.Session
    helper: handle.Session
    old: handle.Session


def peer_world(bench: Bench, now: float) -> PeerWorld:
    projects = folder(word())
    peer_project = os.path.join(projects, word())
    own = transcript_fixtures.placed(os.path.join(projects, word()), word())
    peer = transcript_fixtures.placed(peer_project, word())
    helper = transcript_fixtures.subagent(peer, word())
    old = transcript_fixtures.placed(peer_project, word())
    own_helper = transcript_fixtures.subagent(own, word())
    for transcript in (own, peer, helper, old, own_helper):
        transcript_fixtures.stamp(bench.files, transcript_fixtures.write_text(bench.files, transcript, word()), now)
    transcript_fixtures.stamp(bench.files, old, now - check.PEER_WINDOW_SECONDS - generated.number())
    return PeerWorld(own, peer, helper, old)


def test_must_list_every_recent_peer_transcript_and_subagent_but_this_sessions_own() -> None:
    bench = Bench()
    now = float(generated.number())
    found = peer_world(bench, now)
    own, peer, helper = found.own, found.peer, found.helper
    assert Counter(check.peer_files(own, now, cadence=bench.cadence)) == Counter([peer, helper])


def test_must_find_the_recent_peers_from_the_folder_listings_alone() -> None:
    files = LookedUpFiles()
    bench, now = Bench(files=files), float(generated.number())
    found = peer_world(bench, now)
    files.looked_up.clear()
    peers = check.peer_files(found.own, now, cadence=bench.cadence)
    assert (Counter(peers), files.looked_up) == (Counter([found.peer, found.helper]), [])


def test_control_a_peer_written_at_the_window_edge_is_still_a_peer() -> None:
    bench = Bench()
    now = float(generated.number())
    own, peer, helper, old = peer_world(bench, now)
    transcript_fixtures.stamp(bench.files, old, now - check.PEER_WINDOW_SECONDS)
    assert Counter(check.peer_files(own, now, cadence=bench.cadence)) == Counter([peer, helper, old])


def test_control_this_sessions_own_transcript_under_another_project_folder_is_no_peer() -> None:
    bench = Bench()
    now = float(generated.number())
    projects, own_id = folder(word()), word()
    own = transcript_fixtures.placed(os.path.join(projects, word()), own_id)
    linked = transcript_fixtures.placed(os.path.join(projects, word()), own_id)
    peer = transcript_fixtures.placed(os.path.join(projects, word()), word())
    transcript_fixtures.stamp(bench.files, transcript_fixtures.write_text(bench.files, own, word()), now)
    transcript_fixtures.stamp(bench.files, transcript_fixtures.write_text(bench.files, linked, word()), now)
    transcript_fixtures.stamp(bench.files, transcript_fixtures.write_text(bench.files, peer, word()), now)
    assert check.peer_files(own, now, cadence=bench.cadence) == [peer]


def test_control_a_transcript_whose_project_sits_straight_under_a_drive_lists_the_whole_drive() -> None:
    bench, now = Bench(), float(generated.number())
    own = transcript_fixtures.placed(folder(word()), word())
    with pytest.raises(WholeDriveListedError):
        check.peer_files(own, now, cadence=bench.cadence)


def test_must_read_a_files_age_from_its_modified_time() -> None:
    bench = Bench()
    path, written, age = folder(word()), float(generated.number()), float(generated.number())
    bench.files.write_text(path, word())
    bench.files.stamps[os.path.normpath(path)] = written
    assert check.file_age(path, written + age, cadence=bench.cadence) == age


def test_control_a_missing_file_has_no_age() -> None:
    assert check.file_age(folder(word()), float(generated.number()), cadence=Bench().cadence) is None
