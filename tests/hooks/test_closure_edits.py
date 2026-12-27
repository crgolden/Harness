import os

from harness.hooks import declaration_fields
from harness.hooks import work_product_closure as closure
from harness.shared import checkout_status, exit_codes, git_args, session_home, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.closure_bench import (
    Bench,
    FakeCadence,
    RoutedGit,
    absolute,
    folder,
    relative,
    status_output,
    status_routes,
)
from tests.transcripts import transcript_fixtures


def worktree_of(session: str, repo: str) -> str:
    return os.path.normcase(os.path.join(folder(), session_home.WORKTREES, session, repo))


def edited_world(checkout: str, path: str, since: float) -> tuple[FakeCadence, handle.Session]:
    repo, session = generated.repo_name(), generated.session_id()
    edited = absolute(checkout, path)
    cadence = FakeCadence(
        checkouts=[(checkout, repo)],
        repo_edits=[(repo, edited)],
        edit_times={closure.checkout_key(edited): since},
    )
    return cadence, transcript_fixtures.placed(folder(), session)


def commit(stamp: float, path: str) -> str:
    return closure.COMMIT_MARK + str(int(stamp)) + text_lines.LINE_END + path + text_lines.LINE_END


def session_edits(cadence: FakeCadence, transcript: handle.Session, bench: Bench) -> list[closure.Edit]:
    return closure.dirty_session_edits(cadence, transcript, folder(), {}, closure=bench.closure())


def test_must_list_an_edited_file_still_uncommitted_in_its_checkout() -> None:
    checkout, path = folder(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))))
    assert session_edits(cadence, transcript, bench) == [(picks.second(picks.first(cadence.checkouts)), checkout, path)]


def test_control_an_edited_file_now_clean_is_no_edit() -> None:
    checkout, path = folder(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    assert session_edits(cadence, transcript, Bench()) == []


def test_control_a_checkout_git_cannot_read_judges_nothing() -> None:
    checkout, path = folder(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    bench = Bench(git=RoutedGit(status_routes(checkout, (generated.number(), None))))
    assert session_edits(cadence, transcript, bench) == []


def test_must_read_an_edit_spelled_in_another_case_as_that_file() -> None:
    checkout, path = folder(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    repo = picks.second(picks.first(cadence.checkouts))
    cadence.repo_edits = [(repo, absolute(checkout, path.upper()))]
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))))
    assert session_edits(cadence, transcript, bench) == [(repo, checkout, path.upper())]


def test_must_judge_an_edit_in_the_checkout_it_targeted_never_another() -> None:
    worktree, path = folder(), relative()
    cadence, transcript = edited_world(worktree, path, float(generated.number()))
    repo, main = picks.second(picks.first(cadence.checkouts)), folder()
    cadence.checkouts.append((main, repo))
    routes = {
        **status_routes(worktree, (exit_codes.SUCCEEDED, status_output(path))),
        **status_routes(main, (exit_codes.SUCCEEDED, status_output(path))),
    }
    bench = Bench(git=RoutedGit(routes))
    assert (session_edits(cadence, transcript, bench), (main, checkout_status.ARGUMENTS) in bench.git.calls) == (
        [(repo, worktree, path)],
        False,
    )


def test_control_an_edit_outside_every_checkout_is_not_judged() -> None:
    checkout, path = folder(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    cadence.repo_edits = [(picks.second(picks.first(cadence.checkouts)), absolute(folder(), path))]
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))))
    assert (session_edits(cadence, transcript, bench), bench.git.calls) == ([], [])


def test_must_list_an_edit_made_twice_once() -> None:
    checkout, path = folder(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    cadence.repo_edits = cadence.repo_edits + cadence.repo_edits
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))))
    assert session_edits(cadence, transcript, bench) == [(picks.second(picks.first(cadence.checkouts)), checkout, path)]


def test_must_ask_the_landed_edits_of_only_the_paths_now_dirty() -> None:
    checkout, path, clean = folder(), relative(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    cadence.repo_edits.append((picks.second(picks.first(cadence.checkouts)), absolute(checkout, clean)))
    session_edits(
        cadence,
        transcript,
        Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path))))),
    )
    assert cadence.landed_asks == [[absolute(checkout, path)]]


def test_must_ask_no_landed_edit_while_nothing_edited_is_dirty() -> None:
    cadence, transcript = edited_world(folder(), relative(), float(generated.number()))
    session_edits(cadence, transcript, Bench())
    assert cadence.landed_asks == []


def test_control_a_dirty_file_whose_every_edit_failed_is_no_edit() -> None:
    checkout, path = folder(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    cadence.failed.add(absolute(checkout, path))
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))))
    assert session_edits(cadence, transcript, bench) == []


def edits_asked_twice(held: closure.EditsCache | None) -> tuple[FakeCadence, list[closure.Edit], list[closure.Edit]]:
    checkout, path, workspace = folder(), relative(), folder()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))))
    first = closure.dirty_session_edits(cadence, transcript, workspace, {}, held, closure=bench.closure())
    again = closure.dirty_session_edits(cadence, transcript, workspace, {}, held, closure=bench.closure())
    return cadence, first, again


def test_must_find_the_sessions_edits_once_for_one_decision() -> None:
    cadence, first, again = edits_asked_twice({})
    assert (again, len(cadence.path_asks)) == (first, len(first))


def test_control_with_no_decision_every_ask_finds_the_edits_again() -> None:
    cadence, first, again = edits_asked_twice(None)
    assert len(cadence.path_asks) == len([*first, *again])


def test_must_leave_out_a_file_a_commit_changed_after_the_edit() -> None:
    checkout, path, since = folder(), relative(), float(generated.number())
    cadence, transcript = edited_world(checkout, path, since)
    routes = status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))
    routes[(checkout, closure.log_since_arguments(since, git_args.HEAD))] = (
        exit_codes.SUCCEEDED,
        commit(since + generated.number(), path),
    )
    assert session_edits(cadence, transcript, Bench(git=RoutedGit(routes))) == []


def test_must_keep_a_file_in_the_sessions_own_worktree_a_later_commit_changed() -> None:
    session, repo, path, since = generated.session_id(), generated.repo_name(), relative(), float(generated.number())
    checkout = worktree_of(session, repo)
    edited = absolute(checkout, path)
    cadence = FakeCadence(
        checkouts=[(checkout, repo)], repo_edits=[(repo, edited)], edit_times={closure.checkout_key(edited): since}
    )
    routes = status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))
    routes[(checkout, closure.log_since_arguments(since, git_args.HEAD))] = (
        exit_codes.SUCCEEDED,
        commit(since + generated.number(), path),
    )
    edits = session_edits(cadence, transcript_fixtures.placed(folder(), session), Bench(git=RoutedGit(routes)))
    assert edits == [(repo, checkout, path)]


def merging(checkout: str, path: str, differs: int) -> Bench:
    routes = status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))
    routes[(checkout, (closure.DIFF, closure.QUIET, closure.MERGE_HEAD, closure.PATHS_FOLLOW, path))] = (differs, None)
    files = FakeFiles({os.path.join(checkout, session_home.DOT_GIT, closure.MERGE_HEAD): generated.hex_token()})
    return Bench(files=files, git=RoutedGit(routes))


def test_must_leave_out_a_file_mid_merge_whose_bytes_are_the_merged_commits() -> None:
    checkout, path = folder(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    assert session_edits(cadence, transcript, merging(checkout, path, exit_codes.SUCCEEDED)) == []


def test_control_a_file_mid_merge_the_session_changed_stays_its_edit() -> None:
    checkout, path = folder(), relative()
    cadence, transcript = edited_world(checkout, path, float(generated.number()))
    repo = picks.second(picks.first(cadence.checkouts))
    assert session_edits(cadence, transcript, merging(checkout, path, exit_codes.FAILED)) == [(repo, checkout, path)]


def test_must_list_every_dirty_file_a_command_left_in_the_sessions_own_worktree() -> None:
    session, repo, path = generated.session_id(), generated.repo_name(), relative()
    checkout = worktree_of(session, repo)
    cadence = FakeCadence(checkouts=[(checkout, repo)], commanded={checkout})
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))))
    assert session_edits(cadence, transcript_fixtures.placed(folder(), session), bench) == [(repo, checkout, path)]


def test_must_list_only_the_files_a_command_measurably_wrote_in_a_shared_checkout() -> None:
    session, repo, checkout, written, peers = (
        generated.session_id(),
        generated.repo_name(),
        folder(),
        relative(),
        relative(),
    )
    cadence = FakeCadence(checkouts=[(checkout, repo)], commanded={checkout})
    bench = Bench(
        git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(written, peers)))),
        written={session: {checkout: {written.upper()}}},
    )
    assert session_edits(cadence, transcript_fixtures.placed(folder(), session), bench) == [(repo, checkout, written)]


def test_must_list_a_file_the_journal_holds_in_a_checkout_no_git_command_reached() -> None:
    session, repo, checkout, written = generated.session_id(), generated.repo_name(), folder(), relative()
    bench = Bench(
        git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(written, relative())))),
        written={session: {checkout: {written}}},
    )
    cadence = FakeCadence(checkouts=[(checkout, repo)])
    assert session_edits(cadence, transcript_fixtures.placed(folder(), session), bench) == [(repo, checkout, written)]


def test_control_a_checkout_no_command_reached_holds_no_command_written_file() -> None:
    session, repo, checkout = generated.session_id(), generated.repo_name(), folder()
    cadence = FakeCadence(checkouts=[(checkout, repo)], commanded={folder()})
    bench = Bench(
        git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(relative())))),
        written={session: {checkout: {relative()}}},
    )
    assert session_edits(cadence, transcript_fixtures.placed(folder(), session), bench) == []


def test_must_list_a_file_both_edited_and_command_written_once() -> None:
    session, repo, path = generated.session_id(), generated.repo_name(), relative()
    checkout = worktree_of(session, repo)
    edited = absolute(checkout, path)
    cadence = FakeCadence(checkouts=[(checkout, repo)], repo_edits=[(repo, edited)], commanded={checkout})
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path)))))
    assert session_edits(cadence, transcript_fixtures.placed(folder(), session), bench) == [(repo, checkout, path)]


def declaration(repo: str) -> closure.Record:
    return {
        declaration_fields.REPOS: {repo: [{declaration_fields.ITEM: generated.text()}]},
        declaration_fields.ASKS: [],
    }


def test_must_refuse_an_edit_in_a_repo_no_item_covers() -> None:
    repo, path, place = generated.repo_name(), relative(), folder()
    edits, uncovered = [(repo, folder(), path)], [repo + closure.SLASH + path]
    files = closure.LIST_SEPARATOR.join(uncovered)
    expected = closure.UNCOVERED_REASON.format(count=len(uncovered), files=files, path=place)
    assert closure.uncovered_problem(declaration(generated.repo_name()), edits, place) == expected


def test_control_an_edit_in_a_repo_with_an_item_is_covered() -> None:
    repo = generated.repo_name()
    assert closure.uncovered_problem(declaration(repo), [(repo, folder(), relative())], folder()) is None


def test_control_an_ask_covers_an_edit_in_any_repo() -> None:
    data = {declaration_fields.ASKS: [{declaration_fields.ITEM: generated.text()}]}
    assert closure.uncovered_problem(data, [(generated.repo_name(), folder(), relative())], folder()) is None


def test_must_name_how_many_more_values_a_cut_list_left_out() -> None:
    first, second, third = generated.text(), generated.text(), generated.text()
    kept, left_out = [first], [second, third]
    shown = closure.listed([*kept, *left_out], len(kept))
    assert shown == closure.ITEM_SEPARATOR.join([*kept, closure.MORE_FILES_TAIL.format(count=len(left_out))])


def test_control_a_list_within_its_limit_is_whole() -> None:
    values = [generated.text(), generated.text()]
    assert closure.listed(values, len(values)) == closure.ITEM_SEPARATOR.join(values)
