import os

import pytest

from harness.shared import allowed_paths, claude_code_protocol, claude_temp, env_names, session_home
from harness.testing import generated
from tests.fakes import FakeFiles, exactly, fake_adapters
from tests.words import drive

TEXT = generated.extension()


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def state() -> allowed_paths.StateRoots:
    return allowed_paths.StateRoots(drive_folder(), drive_folder(), drive_folder())


def test_must_build_the_roots_from_the_handed_adapters() -> None:
    workspace, home = drive_folder(), drive_folder()
    environ = {session_home.WORKSPACE_VARIABLE: workspace, env_names.USERPROFILE: home}
    adapters = fake_adapters(environ=environ)
    roots = allowed_paths.StateRoots(
        claude_temp.scratch_root_of(adapters),
        claude_temp.account_root_of(adapters),
        claude_temp.gate_slot_root_of(adapters),
    )
    assert allowed_paths.roots_of(adapters) == allowed_paths.candidate_roots(home, workspace, environ, roots)


def test_control_a_file_inside_an_allowed_folder_resolves() -> None:
    allowed = drive_folder()
    inside = os.path.join(allowed, generated.file_name(TEXT))
    assert allowed_paths.confined_in(inside, [allowed], FakeFiles()) == inside


def test_must_resolve_a_file_under_an_allowed_drive_root() -> None:
    root = drive()
    inside = os.path.join(root, generated.lowercase_token(), generated.file_name(TEXT))
    assert allowed_paths.confined_in(inside, [root], FakeFiles()) == inside


def test_must_block_a_file_outside_every_allowed_folder() -> None:
    outside = os.path.join(drive_folder(), generated.file_name(TEXT))
    given = [drive_folder()]
    given_2 = FakeFiles()
    with pytest.raises(ValueError, match=exactly(allowed_paths.OUTSIDE.format(path=outside))):
        allowed_paths.confined_in(outside, given, given_2)


def test_must_block_a_traversal_out_of_an_allowed_folder() -> None:
    allowed = drive_folder()
    climbed = os.path.join(allowed, os.pardir, generated.file_name(TEXT))
    with pytest.raises(ValueError, match=exactly(allowed_paths.OUTSIDE.format(path=climbed))):
        allowed_paths.confined_in(climbed, [allowed], FakeFiles())


def test_must_block_a_sibling_whose_name_starts_with_an_allowed_folder() -> None:
    allowed = drive_folder()
    sibling = os.path.join(allowed + generated.lowercase_token(), generated.file_name(TEXT))
    with pytest.raises(ValueError, match=exactly(allowed_paths.OUTSIDE.format(path=sibling))):
        allowed_paths.confined_in(sibling, [allowed], FakeFiles())


def test_must_hold_every_folder_a_handed_in_path_may_resolve_into() -> None:
    home, workspace, roots = drive_folder(), drive_folder(), state()
    assert allowed_paths.candidate_roots(home, workspace, {}, roots) == [
        workspace,
        os.path.join(home, allowed_paths.SOURCE, session_home.WORKTREES),
        os.path.join(home, claude_temp.CLAUDE_FOLDER),
        roots.scratch,
        roots.account,
        roots.gates,
    ]


def test_must_add_the_claude_config_folder_the_environment_names() -> None:
    profile = drive_folder()
    found = allowed_paths.candidate_roots(
        drive_folder(), drive_folder(), {claude_code_protocol.CONFIG_DIR_ENV: profile}, state()
    )
    assert profile in found


def test_must_read_a_payload_path_inside_an_allowed_folder() -> None:
    allowed = drive_folder()
    inside = os.path.join(allowed, generated.file_name(TEXT))
    assert allowed_paths.payload_path_in(inside, [allowed], FakeFiles()) == inside


def test_control_a_refused_payload_path_reads_as_none() -> None:
    outside = os.path.join(drive_folder(), generated.file_name(TEXT))
    assert allowed_paths.payload_path_in(outside, [drive_folder()], FakeFiles()) is None


def test_control_a_payload_naming_no_path_reads_as_none() -> None:
    assert allowed_paths.payload_path_in(None, [drive_folder()], FakeFiles()) is None


def test_must_count_a_root_as_within_itself_and_not_beneath_itself() -> None:
    root = drive_folder()
    assert (allowed_paths.within(root, root), allowed_paths.beneath(root, root)) == (True, False)


def test_must_count_a_drive_root_as_within_itself_and_not_beneath_itself() -> None:
    root = drive()
    assert (allowed_paths.within(root, root), allowed_paths.beneath(root, root)) == (True, False)


def test_must_count_a_file_under_a_root_written_with_a_trailing_separator_as_beneath_it() -> None:
    root = drive_folder()
    inside = os.path.join(root, generated.file_name(TEXT))
    assert (allowed_paths.beneath(inside, root + os.sep), allowed_paths.within(inside, root)) == (True, True)


def test_control_a_sibling_whose_name_starts_with_the_root_is_not_within_it() -> None:
    root = drive_folder()
    sibling = os.path.join(root + generated.lowercase_token(), generated.file_name(TEXT))
    assert (allowed_paths.within(sibling, root), allowed_paths.beneath(sibling, root)) == (False, False)


def test_control_a_payload_value_that_is_no_string_reads_as_none() -> None:
    assert allowed_paths.payload_path_in(generated.number(), [drive_folder()], FakeFiles()) is None
