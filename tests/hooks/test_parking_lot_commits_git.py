import dataclasses
import os

import pytest

from harness.hooks import parking_lot_commits as commits
from harness.shared import git_args, plain_words, session_home
from harness.testing import generated
from tests.fakes import FakeGit
from tests.hooks.commits_bench import Bench, blank_lead, later, moment, repo_file, status_text


def commit_subject() -> str:
    return commits.REFLOG_COMMIT + generated.blank() + generated.text()


def test_must_list_every_uncommitted_path_once_sorted() -> None:
    bench = Bench()
    first, second = repo_file(), repo_file()
    bench.dirty(bench.main, first, second, first)
    assert commits.dirty_files(bench.main, commits=bench.commits()) == sorted({first, second})


def test_must_advise_the_status_options_the_check_lists_paths_by() -> None:
    options = plain_words.SPACE.join((git_args.NO_RENAMES, commits.UNTRACKED_ALL))
    assert (options in commits.STATUS_COMMAND, commits.UNTRACKED_ALL in commits.STATUS_ARGUMENTS) == (True, True)


def test_must_keep_the_first_path_whole_when_its_status_opens_with_a_space() -> None:
    bench = Bench()
    name = repo_file()
    bench.status[bench.main] = status_text([name], blank_lead())
    assert commits.dirty_files(bench.main, commits=bench.commits()) == [name]


def test_must_ask_git_for_every_file_without_renames_or_quoted_paths() -> None:
    bench = Bench()
    commits.dirty_files(bench.main, commits=bench.commits())
    assert bench.git.calls == [(bench.main, commits.STATUS_ARGUMENTS)]


def test_must_raise_naming_the_command_the_checkout_and_its_error_when_git_fails() -> None:
    bench = Bench()
    stderr = generated.lowercase_token()
    bench.failing[bench.main] = stderr
    given = bench.commits()
    with pytest.raises(RuntimeError) as raised:
        commits.dirty_files(bench.main, commits=given)
    command = plain_words.SPACE.join(commits.STATUS_ARGUMENTS)
    assert str(raised.value) == commits.GIT_FAILED.format(command=command, path=bench.main, stderr=stderr)


def test_must_raise_naming_the_command_when_git_does_not_start() -> None:
    bench = Bench()
    unstarted = dataclasses.replace(bench.commits(), git=FakeGit(lambda checkout, arguments: (None, None)))
    with pytest.raises(RuntimeError) as raised:
        commits.git_output(bench.main, *commits.FETCH, commits=unstarted)
    command = plain_words.SPACE.join(commits.FETCH)
    assert str(raised.value) == commits.GIT_DID_NOT_START.format(command=command, path=bench.main)


def test_must_strip_a_commands_output() -> None:
    bench = Bench()
    branch = bench.branch
    bench.branch = generated.blank() + branch + generated.blank()
    assert commits.git_output(bench.main, git_args.REV_PARSE, commits=bench.commits()) == branch


def test_must_count_origins_commits_head_lacks_after_fetching_now() -> None:
    bench = Bench()
    assert commits.commits_behind_origin(bench.main, commits=bench.commits()) == (bench.branch, bench.behind)


def test_must_fetch_then_name_origins_branch_then_count_the_range() -> None:
    bench = Bench()
    commits.commits_behind_origin(bench.main, commits=bench.commits())
    expected = [
        commits.FETCH,
        (git_args.REV_PARSE, git_args.ABBREV_REF, git_args.ORIGIN_HEAD),
        (git_args.REV_LIST, commits.COUNT, commits.BEHIND_RANGE.format(head=git_args.HEAD, branch=bench.branch)),
    ]
    assert [arguments for _, arguments in bench.git.calls] == expected


def test_must_stop_at_a_fetch_that_fails_so_a_stale_origin_never_reads_current() -> None:
    bench = Bench()
    bench.fetch_code = generated.number()
    given = bench.commits()
    with pytest.raises(RuntimeError):
        commits.commits_behind_origin(bench.main, commits=given)
    assert [arguments for _, arguments in bench.git.calls] == [commits.FETCH]


def test_must_read_no_files_and_run_no_git_for_a_removed_checkout() -> None:
    bench = Bench()
    assert commits.landed_files(os.path.join(bench.root, generated.lowercase_token()), commits=bench.commits()) == []
    assert bench.git.calls == []


def test_control_a_checkout_that_exists_lists_its_uncommitted_files() -> None:
    bench = Bench()
    dirty = bench.dirty(bench.main, repo_file())
    assert commits.landed_files(bench.main, commits=bench.commits()) == dirty


def test_must_read_a_main_checkouts_git_folder_as_its_own_and_common_folder() -> None:
    bench = Bench()
    dot_git = os.path.join(bench.main, session_home.DOT_GIT)
    assert commits.git_dirs(bench.main, commits=bench.commits()) == (dot_git, dot_git)


def test_must_follow_a_worktrees_git_file_to_its_own_and_common_folder() -> None:
    bench = Bench()
    checkout = bench.own_worktree()
    own, common = bench.git_layout(checkout, moment(), commit_subject())
    assert commits.git_dirs(checkout, commits=bench.commits()) == (os.path.normpath(own), os.path.normpath(common))


def test_control_a_worktree_with_no_common_folder_named_is_its_own_common_folder() -> None:
    bench = Bench()
    checkout = bench.own_worktree()
    own, _ = bench.git_layout(checkout, moment(), commit_subject())
    bench.files.write_bytes(os.path.join(own, git_args.COMMONDIR), b"")
    assert commits.git_dirs(checkout, commits=bench.commits()) == (os.path.normpath(own), os.path.normpath(own))


def test_must_read_no_git_folder_from_a_git_file_that_points_nowhere() -> None:
    bench = Bench()
    checkout = bench.own_worktree()
    bench.files.write_text(os.path.join(checkout, session_home.DOT_GIT), generated.text())
    assert commits.git_dirs(checkout, commits=bench.commits()) is None


def test_must_read_a_ref_from_packed_refs_when_it_has_no_loose_file() -> None:
    bench = Bench()
    common, ref, sha = bench.root, generated.lowercase_token(), generated.hex_token()
    packed = plain_words.SPACE.join([sha, ref])
    bench.files.write_text(os.path.join(common, commits.PACKED_REFS), packed)
    assert commits.ref_sha(common, common, ref, commits=bench.commits()) == sha


def test_control_a_ref_no_file_names_has_no_commit() -> None:
    bench = Bench()
    assert commits.ref_sha(bench.root, bench.root, generated.lowercase_token(), commits=bench.commits()) is None


def test_must_give_up_on_a_symbolic_ref_loop() -> None:
    bench = Bench()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    bench.files.write_text(os.path.join(bench.root, first), git_args.SYMREF_PREFIX + second)
    bench.files.write_text(os.path.join(bench.root, second), git_args.SYMREF_PREFIX + first)
    assert commits.ref_sha(bench.root, bench.root, first, commits=bench.commits()) is None


def test_must_read_when_head_last_moved_by_a_commit_from_its_reflog() -> None:
    bench = Bench()
    moved = moment()
    own, _ = bench.git_layout(bench.own_worktree(), moved, commit_subject())
    assert commits.head_committed_at(own, commits=bench.commits()) == moved.timestamp()


def test_control_head_moved_by_anything_but_a_commit_has_no_commit_time() -> None:
    bench = Bench()
    own, _ = bench.git_layout(bench.own_worktree(), moment(), generated.lowercase_token())
    assert commits.head_committed_at(own, commits=bench.commits()) is None


def test_control_a_git_folder_with_no_reflog_has_no_commit_time() -> None:
    bench = Bench()
    assert commits.head_committed_at(bench.root, commits=bench.commits()) is None


def test_must_read_a_tree_committed_after_the_card_and_on_origin_as_landed() -> None:
    bench = Bench()
    written = moment()
    checkout = bench.own_worktree()
    bench.git_layout(checkout, later(written), commit_subject())
    assert commits.landed_since(checkout, written.isoformat(), commits=bench.commits()) is True


def test_control_a_commit_older_than_the_card_landed_nothing_it_describes() -> None:
    bench = Bench()
    moved = moment()
    checkout = bench.own_worktree()
    bench.git_layout(checkout, moved, commit_subject())
    assert commits.landed_since(checkout, later(moved).isoformat(), commits=bench.commits()) is False


def test_control_a_commit_origin_does_not_hold_has_not_landed() -> None:
    bench = Bench()
    written = moment()
    checkout = bench.own_worktree()
    bench.git_layout(checkout, later(written), commit_subject(), at_origin=False)
    assert commits.landed_since(checkout, written.isoformat(), commits=bench.commits()) is False


def test_control_a_fast_forward_after_the_card_landed_nothing_it_describes() -> None:
    bench = Bench()
    written = moment()
    checkout = bench.own_worktree()
    bench.git_layout(checkout, later(written), generated.lowercase_token())
    assert commits.landed_since(checkout, written.isoformat(), commits=bench.commits()) is False


def test_control_a_card_with_no_readable_time_has_not_landed() -> None:
    bench = Bench()
    checkout = bench.own_worktree()
    bench.git_layout(checkout, moment(), commit_subject())
    assert commits.landed_since(checkout, generated.lowercase_token(), commits=bench.commits()) is False


def test_must_read_a_worktree_s_head_commit_from_its_own_git_folder() -> None:
    bench, sha = Bench(), generated.commit_sha()
    checkout = bench.own_worktree()
    own, _ = bench.git_layout(checkout, moment(), commit_subject())
    bench.files.write_text(os.path.join(own, git_args.HEAD), sha)
    assert commits.head_sha(checkout, commits=bench.commits()) == sha


def test_control_a_checkout_with_no_git_files_has_no_head_commit() -> None:
    bench = Bench()
    assert commits.head_sha(bench.own_worktree(), commits=bench.commits()) is None


def test_must_find_the_session_s_work_set_aside_under_its_stash_ref() -> None:
    bench, session = Bench(), generated.session_id()
    checkout = bench.own_worktree()
    _, common = bench.git_layout(checkout, moment(), commit_subject())
    bench.files.write_text(os.path.join(common, commits.session_stash_ref(session)), generated.hex_token())
    assert commits.set_aside(checkout, session, commits=bench.commits()) is True


def test_control_another_session_s_stash_ref_sets_none_of_this_session_s_work_aside() -> None:
    bench = Bench()
    checkout = bench.own_worktree()
    _, common = bench.git_layout(checkout, moment(), commit_subject())
    bench.files.write_text(
        os.path.join(common, commits.session_stash_ref(generated.session_id())), generated.hex_token()
    )
    assert commits.set_aside(checkout, generated.session_id(), commits=bench.commits()) is False


def test_control_a_checkout_with_no_git_files_has_not_landed() -> None:
    bench = Bench()
    assert commits.landed_since(bench.own_worktree(), moment().isoformat(), commits=bench.commits()) is False
