import os
from collections.abc import Callable, Iterator

import pytest

from harness.hooks import declaration_fields
from harness.hooks import work_product_closure as closure
from harness.shared import checkout_status, exit_codes, git_args, session_home, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.closure_bench import (
    Answer,
    Bench,
    FakeCadence,
    RoutedGit,
    absolute,
    folder,
    level_with_origin,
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


def test_must_read_one_status_for_every_edited_file_of_a_checkout() -> None:
    checkout, first, second = folder(), relative(), relative()
    cadence, transcript = edited_world(checkout, first, float(generated.number()))
    repo = picks.second(picks.first(cadence.checkouts))
    cadence.repo_edits.append((repo, absolute(checkout, second)))
    cadence.edit_times.clear()
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(first, second)))))
    assert (set(session_edits(cadence, transcript, bench)), bench.git.calls) == (
        {(repo, checkout, first), (repo, checkout, second)},
        [(checkout, checkout_status.ARGUMENTS)],
    )


class Settling:
    def __init__(self) -> None:
        self.checkout, self.path = folder(), relative()
        self.cadence, self.transcript = edited_world(self.checkout, self.path, float(generated.number()))
        self.repo = picks.second(picks.first(self.cadence.checkouts))
        self.bench = Bench()
        self.edit = (self.repo, self.checkout, self.path)
        self.commit()
        self.stage()

    def git_file(self, name: str) -> str:
        return os.path.join(self.checkout, session_home.DOT_GIT, name)

    def commit(self) -> None:
        level_with_origin(self.bench.files, self.checkout)

    def stage(self) -> None:
        self.bench.files.write_text(self.git_file(git_args.INDEX), generated.text())

    def ask(self) -> list[closure.Edit]:
        return session_edits(self.cadence, self.transcript, self.bench)

    def settle(self) -> None:
        self.ask()
        self.ask()
        self.bench.git.calls.clear()

    def status(self, answer: Answer) -> None:
        self.bench.git.routes.update(status_routes(self.checkout, answer))

    def dirty(self) -> None:
        self.status((exit_codes.SUCCEEDED, status_output(self.path)))


def test_must_ask_no_status_for_an_edit_an_earlier_decision_found_clean() -> None:
    world = Settling()
    world.settle()
    assert (world.ask(), world.bench.git.calls) == ([], [])


def test_control_an_edit_first_seen_in_this_decision_is_read_again_in_the_next() -> None:
    world = Settling()
    world.ask()
    world.dirty()
    assert world.ask() == [world.edit]


def test_must_keep_listing_a_file_still_dirty_with_no_edit_since() -> None:
    world = Settling()
    world.dirty()
    world.settle()
    assert world.ask() == [world.edit]


def test_must_list_a_settled_file_edited_again() -> None:
    world = Settling()
    world.settle()
    world.cadence.repo_edits.append((world.repo, absolute(world.checkout, world.path)))
    world.dirty()
    assert world.ask() == [world.edit]


def test_must_list_a_settled_file_a_moved_head_left_dirty_again() -> None:
    world = Settling()
    world.settle()
    world.commit()
    world.dirty()
    assert world.ask() == [world.edit]


def test_must_list_a_settled_file_a_changed_index_left_dirty_again() -> None:
    world = Settling()
    world.settle()
    world.stage()
    world.dirty()
    assert world.ask() == [world.edit]


def test_must_read_one_status_after_a_change_that_left_a_settled_file_clean() -> None:
    world = Settling()
    world.settle()
    world.commit()
    assert (world.ask(), world.ask(), world.bench.git.calls) == ([], [], [(world.checkout, checkout_status.ARGUMENTS)])


def test_must_keep_a_settled_file_beside_one_settled_later() -> None:
    world, later = Settling(), relative()
    world.settle()
    world.cadence.repo_edits.append((world.repo, absolute(world.checkout, later)))
    world.settle()
    world.commit()
    world.status((exit_codes.SUCCEEDED, status_output(world.path, later)))
    assert set(world.ask()) == {world.edit, (world.repo, world.checkout, later)}


def test_must_not_settle_a_file_from_a_status_cached_before_the_index_changed() -> None:
    world = Settling()
    world.ask()
    cache: closure.StatusCache = {closure.checkout_key(world.checkout): set()}
    world.stage()
    asked = (world.cadence, world.transcript, folder(), cache)
    closure.dirty_session_edits(*asked, closure=world.bench.closure())
    world.dirty()
    assert world.ask() == [world.edit]


@pytest.fixture
def begin_decision() -> Iterator[Callable[[], None]]:
    yield checkout_status.begin_decision
    checkout_status.end_decision()


def test_must_not_settle_a_file_from_a_status_its_decision_read_before_the_index_changed(
    begin_decision: Callable[[], None],
) -> None:
    world = Settling()
    world.ask()
    begin_decision()
    checkout_status.read(world.checkout, lambda asked: world.bench.git.git(asked, *checkout_status.ARGUMENTS))
    world.stage()
    world.ask()
    checkout_status.end_decision()
    world.dirty()
    assert world.ask() == [world.edit]


def started_ahead(checkout: str, bench: Bench, begin: Callable[[], None]) -> None:
    begin()
    closure.plan_ahead([checkout], closure=bench.closure())
    checkout_status.start_planned()


def asked_ahead(world: Settling, begin: Callable[[], None]) -> None:
    started_ahead(world.checkout, world.bench, begin)
    world.ask()
    checkout_status.end_decision()


def test_must_not_settle_a_file_whose_checkout_had_no_index_when_its_status_was_read_ahead(
    begin_decision: Callable[[], None],
) -> None:
    world = Settling()
    world.ask()
    world.bench.files.remove(world.git_file(git_args.INDEX))
    started_ahead(world.checkout, world.bench, begin_decision)
    world.stage()
    world.ask()
    checkout_status.end_decision()
    world.dirty()
    assert world.ask() == [world.edit]


def test_must_settle_a_file_from_a_status_its_decision_read_ahead(begin_decision: Callable[[], None]) -> None:
    world = Settling()
    world.ask()
    asked_ahead(world, begin_decision)
    world.bench.git.calls.clear()
    assert (world.ask(), world.bench.git.calls) == ([], [])


def test_must_list_a_file_the_index_changed_under_after_its_status_was_read_ahead(
    begin_decision: Callable[[], None],
) -> None:
    world = Settling()
    world.ask()
    asked_ahead(world, begin_decision)
    world.stage()
    world.dirty()
    assert world.ask() == [world.edit]


def test_control_reading_ahead_a_checkout_since_removed_asks_nothing_of_the_decision(
    begin_decision: Callable[[], None],
) -> None:
    world, removed = Settling(), folder()
    started_ahead(removed, world.bench, begin_decision)
    assert (checkout_status.stamp_ahead(removed), checkout_status.read_checkouts()) == (None, [])


def test_control_a_checkout_with_no_index_to_stamp_is_read_at_every_decision() -> None:
    world = Settling()
    world.bench.files.remove(world.git_file(git_args.INDEX))
    world.settle()
    world.dirty()
    assert world.ask() == [world.edit]


def test_must_keep_an_edit_whose_checkout_git_could_not_read() -> None:
    world = Settling()
    world.status((generated.number(), None))
    world.settle()
    world.dirty()
    assert world.ask() == [world.edit]


def test_must_list_an_edit_with_no_result_yet_and_drop_it_once_it_failed() -> None:
    world = Settling()
    edited = absolute(world.checkout, world.path)
    world.dirty()
    world.cadence.unanswered.add(edited)
    waiting = world.ask()
    world.cadence.unanswered.clear()
    world.cadence.failed.add(edited)
    assert (waiting, world.ask()) == ([world.edit], [])


def test_must_list_an_edit_whose_result_landed_after_its_file_was_seen_clean() -> None:
    world = Settling()
    world.cadence.unanswered.add(absolute(world.checkout, world.path))
    world.settle()
    world.cadence.unanswered.clear()
    world.dirty()
    assert world.ask() == [world.edit]


def test_must_find_every_edit_again_when_the_kept_ones_cannot_be_read() -> None:
    world = Settling()
    world.settle()
    root = closure.ledger_root_of(world.cadence, closure=world.bench.closure())
    kept = closure.edit_ledger_path(root, session.session_id(world.transcript))
    world.bench.files.write_text(kept, generated.text())
    world.dirty()
    assert world.ask() == [world.edit]


def asked_once_joined(world: Settling) -> list[closure.Edit]:
    workspace = os.path.dirname(world.checkout)
    checkouts, world.cadence.checkouts = world.cadence.checkouts, []
    closure.dirty_session_edits(world.cadence, world.transcript, workspace, {}, closure=world.bench.closure())
    world.cadence.checkouts = checkouts
    world.dirty()
    return world.ask()


def test_must_list_an_edit_whose_folder_became_a_checkout_later() -> None:
    world = Settling()
    world.bench.files.write_text(absolute(world.checkout, world.path), generated.text())
    assert asked_once_joined(world) == [world.edit]


def test_control_an_edit_in_no_checkout_whose_file_is_gone_is_dropped() -> None:
    assert asked_once_joined(Settling()) == []


def test_must_keep_the_newer_time_of_a_file_an_older_edit_lands_for_later() -> None:
    since = float(generated.number())
    older = closure.SessionEdit(generated.text(), since)
    newer = closure.SessionEdit(older.path, since + generated.number())
    assert (closure.edited_before(older, newer), closure.edited_before(newer, older)) == (True, False)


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
    assert (again, len(cadence.edit_asks)) == (first, len(first))


def test_control_with_no_decision_every_ask_finds_the_edits_again() -> None:
    cadence, first, again = edits_asked_twice(None)
    assert len(cadence.edit_asks) == len([*first, *again])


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


def reached_with_no_write() -> tuple[FakeCadence, handle.Session, Bench]:
    session, checkout = generated.session_id(), folder()
    cadence = FakeCadence(checkouts=[(checkout, generated.repo_name())], commanded={checkout})
    bench = Bench(git=RoutedGit(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(relative())))))
    return cadence, transcript_fixtures.placed(folder(), session), bench


def commands_left(cadence: FakeCadence, transcript: handle.Session, bench: Bench) -> list[closure.Edit]:
    return closure.command_changed_files(
        cadence,
        transcript,
        folder(),
        {},
        session.session_id(transcript),
        cadence.checkouts,
        set(),
        closure=bench.closure(),
    )


def test_must_ask_no_status_of_a_shared_checkout_no_command_wrote_a_file_in() -> None:
    cadence, transcript, bench = reached_with_no_write()
    assert (session_edits(cadence, transcript, bench), bench.git.calls) == ([], [])


def test_must_ask_no_status_for_this_turns_commands_in_a_shared_checkout_they_wrote_nothing_in() -> None:
    cadence, transcript, bench = reached_with_no_write()
    assert (commands_left(cadence, transcript, bench), bench.git.calls) == ([], [])


def test_must_list_a_file_this_turns_commands_wrote_in_a_shared_checkout() -> None:
    cadence, transcript, bench = reached_with_no_write()
    checkout, repo = picks.first(cadence.checkouts)
    path = relative()
    bench.git.routes.update(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path, relative()))))
    bench.written[session.session_id(transcript)] = {checkout: {path}}
    assert commands_left(cadence, transcript, bench) == [(repo, checkout, path)]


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
