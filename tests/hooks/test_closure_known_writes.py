import json
import os
from collections.abc import Callable, Iterator

import pytest

from harness.hooks import work_product_closure as closure
from harness.shared import checkout_status, exit_codes, git_args, session_home
from harness.testing import generated
from harness.transcripts import session
from tests.hooks.closure_bench import (
    Answer,
    Bench,
    FakeCadence,
    absolute,
    folder,
    level_with_origin,
    relative,
    status_output,
    status_routes,
)
from tests.transcripts import transcript_fixtures


class Writing:
    def __init__(self, checkout: str | None = None, session_id: str | None = None) -> None:
        self.checkout, self.path, self.repo = checkout or folder(), relative(), generated.repo_name()
        self.session = session_id or generated.session_id()
        self.transcript = transcript_fixtures.placed(folder(), self.session)
        self.cadence = FakeCadence(checkouts=[(self.checkout, self.repo)])
        self.bench = Bench(written={self.session: {self.checkout: {self.path}}})
        self.commit()
        self.stage()
        self.write(self.path)

    def git_file(self, name: str) -> str:
        return os.path.join(self.checkout, session_home.DOT_GIT, name)

    def commit(self) -> None:
        level_with_origin(self.bench.files, self.checkout)

    def stage(self) -> None:
        self.bench.files.write_text(self.git_file(git_args.INDEX), generated.text())

    def write(self, path: str) -> None:
        self.bench.files.write_text(absolute(self.checkout, path), generated.text())

    def rewrite(self) -> None:
        self.write(self.path)

    def remove(self) -> None:
        self.bench.files.remove(absolute(self.checkout, self.path))

    def status(self, answer: Answer) -> None:
        self.bench.git.routes.update(status_routes(self.checkout, answer))

    def dirty(self, *paths: str) -> None:
        self.status((exit_codes.SUCCEEDED, status_output(*paths)))

    def ask(self) -> list[closure.Edit]:
        return closure.dirty_session_edits(self.cadence, self.transcript, folder(), {}, closure=self.bench.closure())

    def edit(self, path: str) -> closure.Edit:
        return self.repo, self.checkout, path

    def ledger_path(self) -> str:
        root = closure.ledger_root_of(self.cadence, closure=self.bench.closure())
        return closure.edit_ledger_path(root, session.session_id(self.transcript))


@pytest.fixture
def begin_decision() -> Iterator[Callable[[], None]]:
    yield checkout_status.begin_decision
    checkout_status.end_decision()


def test_must_ask_no_status_again_for_a_written_file_found_clean() -> None:
    world = Writing()
    world.ask()
    world.bench.git.calls.clear()
    assert (world.ask(), world.bench.git.calls) == ([], [])


def test_must_keep_listing_a_written_file_found_dirty_with_no_status_again() -> None:
    world = Writing()
    world.dirty(world.path, relative())
    world.ask()
    world.bench.git.calls.clear()
    assert (world.ask(), world.bench.git.calls) == ([world.edit(world.path)], [])


@pytest.mark.parametrize("change", [Writing.rewrite, Writing.remove, Writing.commit, Writing.stage])
def test_must_read_the_checkout_again_once_the_file_the_commit_or_the_index_changed(
    change: Callable[[Writing], None],
) -> None:
    world = Writing()
    world.ask()
    change(world)
    world.dirty(world.path)
    assert world.ask() == [world.edit(world.path)]


def test_must_read_the_checkout_again_once_a_command_wrote_another_file_there() -> None:
    world, later = Writing(), relative()
    world.ask()
    world.bench.written[world.session][world.checkout].add(later)
    world.dirty(later)
    assert world.ask() == [world.edit(later)]


def test_control_a_checkout_with_no_index_to_stamp_is_read_at_every_decision() -> None:
    world = Writing()
    world.bench.files.remove(world.git_file(git_args.INDEX))
    world.ask()
    world.dirty(world.path)
    assert world.ask() == [world.edit(world.path)]


def test_control_a_checkout_git_could_not_read_is_read_at_the_next_decision() -> None:
    world = Writing()
    world.status((generated.number(), None))
    world.ask()
    world.dirty(world.path)
    assert world.ask() == [world.edit(world.path)]


def test_control_the_sessions_own_worktree_is_read_at_every_decision() -> None:
    session_id, unwritten = generated.session_id(), relative()
    checkout = os.path.normcase(os.path.join(folder(), session_home.WORKTREES, session_id, generated.repo_name()))
    world = Writing(checkout, session_id)
    world.ask()
    world.dirty(unwritten)
    assert world.ask() == [world.edit(unwritten)]


def test_must_read_a_ledger_that_holds_no_known_writes() -> None:
    world = Writing()
    world.ask()
    kept = json.loads(world.bench.files.read_text(world.ledger_path()))
    known = kept.pop(closure.KNOWN)
    world.bench.files.write_text(world.ledger_path(), json.dumps(kept))
    ledger = closure.read_edit_ledger(world.ledger_path(), closure=world.bench.closure())
    assert (list(known), ledger.known, set(ledger.marks)) == ([world.checkout], {}, {world.session})


def asked_ahead(world: Writing, begin: Callable[[], None]) -> list[str]:
    begin()
    closure.plan_ahead([world.checkout], closure=world.bench.closure())
    checkout_status.start_planned()
    world.rewrite()
    world.ask()
    listed = checkout_status.read_checkouts()
    checkout_status.end_decision()
    return listed


def test_must_not_keep_what_a_status_started_before_the_file_was_stamped_said(
    begin_decision: Callable[[], None],
) -> None:
    world = Writing()
    asked_ahead(world, begin_decision)
    world.dirty(world.path)
    assert world.ask() == [world.edit(world.path)]


def test_must_leave_a_checkout_read_ahead_for_its_written_files_to_the_next_stop_to_ask(
    begin_decision: Callable[[], None],
) -> None:
    assert asked_ahead(Writing(), begin_decision) == []
