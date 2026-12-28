import os
from datetime import UTC, datetime

from harness.hooks import declaration, declaration_fields, parking_lot_commits, parking_lot_fields
from harness.hooks import work_product_closure as closure
from harness.shared import checkout_status, env_names, exit_codes, safe_names, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, bound, fake_adapters
from tests.hooks.closure_bench import (
    CLEAN,
    Answer,
    Bench,
    RoutedGit,
    folder,
    level_with_origin,
    relative,
    status_output,
    status_routes,
)


def spoken(*words: str) -> str:
    return generated.blank().join((generated.text(), *words, generated.text()))


class PeerWorld:
    def __init__(self) -> None:
        self.repo, self.peer, self.waited = generated.repo_name(), generated.session_id(), relative()
        self.worktrees, self.workspace, self.declaration = folder(), folder(), folder()
        self.checkout = os.path.join(self.worktrees, self.peer, self.repo)
        self.writer = self.peer
        self.now, self.budget = float(generated.number()), float(generated.number())
        self.age = float(generated.natural_below(int(self.budget)))
        self.entry: closure.Record = {
            declaration_fields.ITEM: generated.text(),
            declaration_fields.NAMED: spoken(self.waited),
            declaration_fields.WAITS_ON: {declaration_fields.PEER: self.peer, declaration.FILES: [self.waited]},
        }
        self.items: list[closure.Record] = [
            {declaration_fields.ITEM: generated.text(), declaration_fields.NAMED: spoken(self.waited)}
        ]
        self.status: Answer = (exit_codes.SUCCEEDED, status_output(self.waited))
        self.ahead: Answer = CLEAN

    def peer_item(self, done: bool, names_waited: bool = True) -> None:
        named = spoken(self.waited) if names_waited else generated.text()
        self.items = [
            {declaration_fields.ITEM: generated.text(), declaration_fields.NAMED: named, declaration_fields.DONE: done}
        ]

    def in_the_main_checkout(self) -> None:
        self.checkout = os.path.join(self.workspace, self.repo)
        self.peer_item(done=False, names_waited=False)

    def bench(self) -> Bench:
        waited = os.path.join(self.checkout, self.waited)
        files = FakeFiles({waited: generated.text()})
        files.stamps[os.path.normpath(waited)] = self.now - self.age
        git = RoutedGit(
            {
                **status_routes(self.checkout, self.status),
                (self.checkout, closure.peer_log_arguments([self.waited])): self.ahead,
            }
        )
        views = {self.declaration: {declaration_fields.REPOS: {self.repo: self.items}}}
        written = {(self.writer, self.repo, self.checkout): {self.waited}}
        return Bench(files=files, git=git, views=views, session_written=written, worktrees=self.worktrees)

    def judge(
        self, live: bool = True, budget: float | None = None, gating: bool = True, bench: Bench | None = None
    ) -> tuple[str, str]:
        return closure.verify_peer_wait(
            self.repo,
            self.entry,
            [self.peer.upper()] if live else [],
            self.declaration,
            self.workspace,
            self.budget if budget is None else budget,
            self.now,
            gating,
            closure=(bench or self.bench()).closure(),
        )

    def short(self) -> str:
        return self.peer[: safe_names.SHORT_ID_LENGTH]


def test_must_wait_on_a_peer_measured_in_every_part() -> None:
    world = PeerWorld()
    expected = closure.PEER_HOLDS.format(peer=world.short(), files=world.waited)
    assert world.judge() == (closure.WAITING, expected)


def test_must_wait_on_a_peers_open_item_naming_the_file_with_no_git() -> None:
    world = PeerWorld()
    world.peer_item(done=False)
    bench = world.bench()
    assert (picks.first(world.judge(bench=bench)), bench.git.calls) == (closure.WAITING, [])


def test_must_expire_a_wait_on_a_peer_whose_gate_is_not_running() -> None:
    world = PeerWorld()
    assert world.judge(gating=False) == (closure.EXPIRED, closure.PEER_NOT_GATING.format(peer=world.short()))


def test_must_wait_on_a_main_checkout_change_with_no_gate_running() -> None:
    world = PeerWorld()
    world.in_the_main_checkout()
    expected = closure.PEER_HOLDS.format(peer=world.short(), files=world.waited)
    assert world.judge(gating=False) == (closure.WAITING, expected)


def main_world() -> PeerWorld:
    world = PeerWorld()
    world.in_the_main_checkout()
    return world


def main_bench(world: PeerWorld, status: Answer, ahead: Answer) -> Bench:
    bench = world.bench()
    bench.git.routes = {
        **status_routes(world.checkout, status),
        (world.checkout, closure.peer_log_arguments(())): ahead,
    }
    return bench


def holds(world: PeerWorld, status: Answer, ahead: Answer) -> bool:
    bench = main_bench(world, status, ahead)
    return closure.main_checkout_held(world.repo, world.peer, world.checkout, closure=bench.closure())


def test_must_hold_a_main_checkout_with_a_file_the_peer_wrote_uncommitted() -> None:
    world = main_world()
    assert holds(world, world.status, CLEAN) is True


def test_must_hold_a_main_checkout_with_a_file_the_peer_wrote_in_a_commit_origin_lacks() -> None:
    world = main_world()
    assert holds(world, CLEAN, (exit_codes.SUCCEEDED, world.waited + text_lines.LINE_END)) is True


def test_control_a_landed_main_checkout_is_held_by_nobody() -> None:
    assert holds(main_world(), CLEAN, CLEAN) is False


def test_control_a_main_checkout_change_another_session_wrote_is_not_the_peers() -> None:
    world = main_world()
    world.writer = generated.session_id()
    assert holds(world, world.status, CLEAN) is False


def test_control_a_main_checkout_git_cannot_read_is_held_by_nobody() -> None:
    world = main_world()
    assert holds(world, (generated.number(), generated.lowercase_token()), CLEAN) is False


def test_must_refuse_a_wait_naming_no_files() -> None:
    world = PeerWorld()
    world.entry[declaration_fields.WAITS_ON] = {declaration_fields.PEER: world.peer, declaration.FILES: []}
    assert world.judge() == (closure.INVALID, closure.WAIT_NEEDS_PEER)


def test_must_refuse_a_peer_named_by_anything_but_its_session_id() -> None:
    world = PeerWorld()
    world.entry[declaration_fields.WAITS_ON] = {
        declaration_fields.PEER: generated.text(),
        declaration.FILES: [world.waited],
    }
    assert world.judge() == (closure.INVALID, closure.WAIT_NEEDS_PEER)


def test_must_measure_the_wait_of_an_item_that_names_no_files() -> None:
    world = PeerWorld()
    del world.entry[declaration_fields.NAMED]
    assert picks.first(world.judge()) == closure.WAITING


def test_must_refuse_an_item_naming_none_of_the_files_it_waits_on() -> None:
    world = PeerWorld()
    world.entry[declaration_fields.NAMED] = generated.text()
    assert world.judge() == (closure.INVALID, closure.WAIT_NAMES_NO_FILE)


def test_must_refuse_a_wait_with_no_budget() -> None:
    world = PeerWorld()
    found = closure.verify_peer_wait(
        world.repo,
        world.entry,
        [world.peer],
        world.declaration,
        world.workspace,
        None,
        world.now,
        closure=world.bench().closure(),
    )
    assert found == (closure.INVALID, closure.NO_PEER_WAIT_MAX.format(setting=env_names.HARNESS_PEER_WAIT_MAX_SECONDS))


def test_must_refuse_a_wait_handed_no_peer_declaration() -> None:
    world = PeerWorld()
    found = closure.verify_peer_wait(
        world.repo,
        world.entry,
        [world.peer],
        None,
        world.workspace,
        world.budget,
        world.now,
        closure=world.bench().closure(),
    )
    assert found == (closure.INVALID, closure.WAIT_NEEDS_PEER)


def test_must_refuse_a_peer_not_running_here() -> None:
    world = PeerWorld()
    assert world.judge(live=False) == (closure.INVALID, closure.PEER_NOT_RUNNING.format(peer=world.short()))


def test_must_expire_when_the_peer_names_none_of_the_files_and_holds_no_change_to_them() -> None:
    world = PeerWorld()
    world.peer_item(done=False, names_waited=False)
    world.status = CLEAN
    expected = closure.PEER_NOTHING_UNLANDED.format(peer=world.short(), files=world.waited)
    assert world.judge() == (closure.EXPIRED, expected)


def test_must_wait_on_a_peer_whose_items_name_no_file_while_its_worktree_holds_the_change() -> None:
    world = PeerWorld()
    world.peer_item(done=False, names_waited=False)
    assert picks.first(world.judge()) == closure.WAITING


def test_must_wait_on_a_change_the_peer_wrote_in_the_main_checkout() -> None:
    world = PeerWorld()
    world.in_the_main_checkout()
    expected = closure.PEER_HOLDS.format(peer=world.short(), files=world.waited)
    assert world.judge() == (closure.WAITING, expected)


def test_must_expire_a_wait_on_a_main_checkout_change_another_session_wrote() -> None:
    world = PeerWorld()
    world.in_the_main_checkout()
    world.writer = generated.session_id()
    expected = closure.PEER_NOTHING_UNLANDED.format(peer=world.short(), files=world.waited)
    assert world.judge() == (closure.EXPIRED, expected)


def test_must_read_a_peers_writes_from_the_records_the_hooks_keep() -> None:
    adapters = fake_adapters()
    written = closure.process_closure(adapters).session_written
    assert bound(written) == (parking_lot_commits.session_written, dict(commits=adapters))


def test_must_wait_on_a_change_in_the_peers_worktree_no_write_record_names() -> None:
    world = PeerWorld()
    world.peer_item(done=False, names_waited=False)
    world.writer = generated.session_id()
    assert picks.first(world.judge()) == closure.WAITING


def test_must_refuse_a_peer_whose_worktree_git_cannot_read() -> None:
    world = PeerWorld()
    world.peer_item(done=False, names_waited=False)
    world.status = (generated.number(), generated.lowercase_token())
    expected = closure.PEER_UNREADABLE.format(peer=world.short(), repo=world.repo)
    assert world.judge() == (closure.INVALID, expected)


def test_must_expire_once_the_peers_item_is_done_and_landed() -> None:
    world = PeerWorld()
    world.peer_item(done=True)
    world.status = CLEAN
    expected = closure.PEER_ITEM_LANDED.format(peer=world.short(), files=world.waited)
    assert world.judge() == (closure.EXPIRED, expected)


def test_must_wait_on_a_done_peer_item_whose_file_is_still_unlanded() -> None:
    world = PeerWorld()
    world.peer_item(done=True)
    world.status = CLEAN
    world.ahead = (exit_codes.SUCCEEDED, world.waited + text_lines.LINE_END)
    assert picks.first(world.judge()) == closure.WAITING


def test_must_expire_a_wait_whose_files_went_stale() -> None:
    world = PeerWorld()
    world.age = world.budget + generated.number()
    expected = closure.PEER_FILES_STALE.format(peer=world.short(), seconds=int(world.budget))
    assert world.judge() == (closure.EXPIRED, expected)


def test_control_a_change_at_the_budgets_edge_still_waits() -> None:
    world = PeerWorld()
    world.age = world.budget
    assert picks.first(world.judge()) == closure.WAITING


def changed(status: Answer, ahead: Answer, waited: list[str]) -> set[str] | None:
    checkout = folder()
    git = RoutedGit(
        {
            **status_routes(checkout, status),
            (checkout, closure.peer_log_arguments(waited)): ahead,
        }
    )
    files = FakeFiles({os.path.join(checkout, picks.first(waited)): generated.text()})
    return closure.peer_changed_files(checkout, waited, closure=Bench(files=files, git=git).closure())


def test_must_name_a_waited_file_the_peer_holds_uncommitted() -> None:
    held, other = relative(), relative()
    assert changed((exit_codes.SUCCEEDED, status_output(held)), CLEAN, [other, held]) == {held}


def test_must_name_a_waited_file_in_a_commit_origin_lacks() -> None:
    held, other = relative(), relative()
    assert changed(CLEAN, (exit_codes.SUCCEEDED, held.upper() + text_lines.LINE_END), [other, held]) == {held}


def held_twice(level: bool) -> list[tuple[str, ...]]:
    world = main_world()
    bench = main_bench(world, world.status, CLEAN)
    if level:
        level_with_origin(bench.files, world.checkout)
    checkout_status.begin_decision()
    closure.main_checkout_held(world.repo, world.peer, world.checkout, closure=bench.closure())
    closure.main_checkout_held(world.repo, world.peer, world.checkout, closure=bench.closure())
    return [arguments for _, arguments in bench.git.calls]


def test_must_judge_every_wait_on_a_checkout_at_origin_s_commit_by_one_status() -> None:
    assert held_twice(level=True) == [checkout_status.ARGUMENTS]


def test_control_a_checkout_off_origin_s_commit_is_asked_for_its_own_commits() -> None:
    log = closure.peer_log_arguments(())
    assert held_twice(level=False) == [checkout_status.ARGUMENTS, log, log]


def statuses_read(bench: Bench) -> list[str | None]:
    return [checkout for checkout, arguments in bench.git.calls if arguments == checkout_status.ARGUMENTS]


def read_for_the_wait(world: PeerWorld) -> list[str | None]:
    bench = world.bench()
    waits = [(world.repo, world.entry)]
    closure.read_waited(waits, lambda peer: world.declaration, world.workspace, {}, closure=bench.closure())
    return statuses_read(bench)


def test_must_read_the_checkout_a_wait_is_judged_by() -> None:
    world = PeerWorld()
    world.peer_item(done=True)
    assert read_for_the_wait(world) == [world.checkout]


def test_must_read_the_main_checkout_of_a_peer_with_no_worktree() -> None:
    world = main_world()
    assert read_for_the_wait(world) == [world.checkout]


def test_control_a_peer_s_open_item_naming_the_file_needs_no_status() -> None:
    world = PeerWorld()
    world.peer_item(done=False)
    assert read_for_the_wait(world) == []


def test_control_a_wait_naming_no_file_needs_no_status() -> None:
    world = PeerWorld()
    world.entry[declaration_fields.WAITS_ON] = {declaration_fields.PEER: world.peer, declaration.FILES: []}
    assert read_for_the_wait(world) == []


def test_must_judge_a_wait_already_read_with_no_other_status() -> None:
    world = PeerWorld()
    world.peer_item(done=True)
    bench = world.bench()
    checkout_status.begin_decision()
    waits = [(world.repo, world.entry)]
    closure.read_waited(waits, lambda peer: world.declaration, world.workspace, {}, closure=bench.closure())
    world.judge(bench=bench)
    assert statuses_read(bench) == [world.checkout]


def test_must_read_the_shared_checkouts_the_peer_wrote_in_beside_its_worktrees() -> None:
    world, other, worktree = main_world(), folder(), folder()
    bench = world.bench()
    shared = [(world.repo, world.peer, world.checkout), (generated.repo_name(), world.peer, other)]
    closure.read_peer_statuses(shared, [worktree], {}, closure=bench.closure())
    assert set(statuses_read(bench)) == {world.checkout, worktree}


def test_control_a_peer_holding_no_waited_change_names_nothing() -> None:
    assert changed(CLEAN, CLEAN, [relative()]) == set()


def test_control_a_log_git_cannot_read_verifies_nothing() -> None:
    assert changed(CLEAN, (generated.number(), generated.lowercase_token()), [relative()]) is None


def test_control_git_that_cannot_start_verifies_nothing() -> None:
    assert changed((None, None), CLEAN, [relative()]) is None


def test_control_a_missing_checkout_verifies_nothing() -> None:
    bench = Bench()
    assert (closure.peer_changed_files(folder(), [relative()], closure=bench.closure()), bench.git.calls) == (None, [])


def test_must_take_the_declarations_own_time_when_no_waited_file_is_there() -> None:
    stamp, declaration = float(generated.number()), folder()
    files = FakeFiles({declaration: generated.text()})
    files.stamps[os.path.normpath(declaration)] = stamp
    assert closure.newest_change(folder(), [relative()], declaration, closure=Bench(files=files).closure()) == stamp


def test_control_no_file_there_has_no_newest_change() -> None:
    assert closure.newest_change(folder(), [relative()], None, closure=Bench().closure()) is None


class HandoffWorld:
    def __init__(self) -> None:
        self.own: str | None = generated.session_id()
        self.peer = generated.session_id()
        self.handoff: str | None = generated.lowercase_token()
        self.budget = float(generated.number())
        self.now = self.budget + float(generated.number())
        self.row: object = self.read_row(self.own, self.peer, parking_lot_fields.OPEN, self.fresh())

    def fresh(self) -> float:
        return float(generated.natural_below(int(self.budget)))

    def read_row(self, sender: str | None, receiver: str, status: str, age: float) -> closure.Record:
        written = datetime.fromtimestamp(self.now - age, UTC).isoformat()
        return {
            closure.ROW_FROM: sender,
            closure.ROW_TO: receiver,
            parking_lot_fields.STATUS: status,
            closure.ROW_AT: written,
        }

    def judge(self, live: bool = True, budget: float | None = None) -> tuple[str, str]:
        wait = {declaration_fields.PEER: self.peer, declaration_fields.HANDOFF: self.handoff}
        held = self.budget if budget is None else budget
        return closure.verify_handoff_wait(wait, [self.peer] if live else [], self.row, self.own, held, self.now)


def test_must_wait_on_an_open_fresh_row_to_a_live_peer() -> None:
    world = HandoffWorld()
    expected = closure.HANDOFF_OWED.format(peer=world.peer[: safe_names.SHORT_ID_LENGTH], handoff=world.handoff)
    assert world.judge() == (closure.WAITING, expected)


def test_must_refuse_a_handoff_wait_with_no_read_of_the_row() -> None:
    world = HandoffWorld()
    world.row = None
    assert world.judge() == (closure.INVALID, closure.HANDOFF_UNREAD.format(handoff=world.handoff))


def test_must_expire_a_wait_on_a_closed_row() -> None:
    world, status = HandoffWorld(), generated.lowercase_token()
    world.row = world.read_row(world.own, world.peer, status, world.fresh())
    assert world.judge() == (closure.EXPIRED, closure.HANDOFF_CLOSED.format(handoff=world.handoff, status=status))


def test_must_refuse_a_row_to_another_peer() -> None:
    world = HandoffWorld()
    world.row = world.read_row(world.own, generated.session_id(), parking_lot_fields.OPEN, world.fresh())
    expected = closure.HANDOFF_NOT_OURS.format(handoff=world.handoff, peer=world.peer[: safe_names.SHORT_ID_LENGTH])
    assert world.judge() == (closure.INVALID, expected)


def test_must_refuse_a_handoff_wait_on_a_peer_not_running_here() -> None:
    world = HandoffWorld()
    assert picks.first(world.judge(live=False)) == closure.INVALID


def test_must_expire_a_stale_row() -> None:
    world = HandoffWorld()
    world.row = world.read_row(world.own, world.peer, parking_lot_fields.OPEN, world.budget + generated.number())
    expected = closure.HANDOFF_STALE.format(handoff=world.handoff, seconds=int(world.budget))
    assert world.judge() == (closure.EXPIRED, expected)


def test_must_refuse_a_row_with_no_readable_time() -> None:
    world = HandoffWorld()
    world.row = {**world.read_row(world.own, world.peer, parking_lot_fields.OPEN, world.fresh()), closure.ROW_AT: None}
    assert world.judge() == (closure.INVALID, closure.HANDOFF_NO_TIME.format(handoff=world.handoff))


def test_must_refuse_a_handoff_wait_naming_no_row() -> None:
    world = HandoffWorld()
    world.handoff = None
    assert world.judge() == (closure.INVALID, closure.HANDOFF_NEEDS_PEER)


def test_must_refuse_a_handoff_wait_naming_a_blank_row() -> None:
    world = HandoffWorld()
    world.handoff = generated.blank()
    assert world.judge() == (closure.INVALID, closure.HANDOFF_NEEDS_PEER)


def test_must_refuse_a_row_judged_with_no_session_of_its_own() -> None:
    world = HandoffWorld()
    world.row = world.read_row(None, world.peer, parking_lot_fields.OPEN, world.fresh())
    world.own = None
    expected = closure.HANDOFF_NOT_OURS.format(handoff=world.handoff, peer=world.peer[: safe_names.SHORT_ID_LENGTH])
    assert world.judge() == (closure.INVALID, expected)


def test_must_refuse_a_handoff_wait_with_no_budget() -> None:
    world = HandoffWorld()
    found = closure.verify_handoff_wait(
        {declaration_fields.PEER: world.peer, declaration_fields.HANDOFF: world.handoff},
        [world.peer],
        world.row,
        world.own,
        None,
        world.now,
    )
    assert found == (closure.INVALID, closure.NO_PEER_WAIT_MAX.format(setting=env_names.HARNESS_PEER_WAIT_MAX_SECONDS))
