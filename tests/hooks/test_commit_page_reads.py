import copy
import itertools
import json
import os
from datetime import datetime
from typing import Any

from harness.hooks import commit_page_reads as reads
from harness.hooks import declaration, declaration_fields, parking_lot_commits, session_name_check
from harness.shared import claude_code_protocol as protocol
from harness.shared import (
    claude_temp,
    commit_page,
    env_names,
    gate_status,
    gates_checkout,
    session_home,
    workspace_names,
)
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters, generated_environ
from tests.hooks.card_bench import later, moment
from tests.hooks.test_stop_registry import State
from tests.words import folder, word

EXCLUDED_SUFFIX = generated.extension()
EXCLUDED = "".join(
    (
        gate_status.MAGIC_OPEN,
        gate_status.GLOB_MAGIC,
        gate_status.MAGIC_CLOSE,
        gate_status.LEADING_DIRECTORIES,
        gate_status.ANY_IN_SEGMENT,
        EXCLUDED_SUFFIX,
    )
)


class Desk:
    def __init__(self) -> None:
        self.files, self.states = FakeFiles(), dict[int, State]()
        self.pids = itertools.count(generated.number())
        self.workspace, self.gates, self.repo = folder(word()), folder(word()), generated.repo_name()
        self.main = os.path.join(self.workspace, self.repo)
        environ = {
            **generated_environ(self.files),
            session_home.WORKSPACE_VARIABLE: self.workspace,
            gates_checkout.GATE_LIBRARY: os.path.join(self.gates, word()),
            env_names.COMPUTERNAME: generated.uppercase_token(),
        }
        self.adapters = copy.replace(fake_adapters(self.files, environ=environ), process_status=self.states.__getitem__)
        self.files.make_dirs(os.path.join(self.main, session_home.DOT_GIT))
        settings = {gate_status.TREE_EXCLUDED_PATHSPECS: [EXCLUDED]}
        self.files.write_text(os.path.join(self.gates, gate_status.GATE_SETTINGS_JSON), json.dumps(settings))

    def worktree(self, session: str) -> str:
        made = folder(session_home.WORKTREES, session, self.repo)
        self.files.make_dirs(made)
        registry = os.path.join(self.main, session_home.DOT_GIT, session_home.WORKTREES, word(), gate_status.GITDIR)
        self.files.write_text(registry, os.path.join(made, session_home.DOT_GIT))
        return made

    def enter(self, state: State | None = None) -> str:
        session, pid = generated.session_id(), next(self.pids)
        self.states[pid] = state or State()
        entry = {
            protocol.REGISTRY_SESSION_ID: session,
            protocol.REGISTRY_PID: pid,
            protocol.REGISTRY_PROC_START: str(generated.number()),
            protocol.REGISTRY_UPDATED_AT: generated.number(),
        }
        registry = session_name_check.registry_in(self.adapters.environ)
        self.files.write_text(os.path.join(registry, session + session_home.JSON_SUFFIX), json.dumps(entry))
        return session

    def declare(self, session: str, done: bool = False) -> str:
        item = {
            declaration_fields.REPO: self.repo,
            declaration_fields.TEXT: generated.text(),
            declaration_fields.DONE: done,
        }
        doc = {**declaration.empty(), declaration_fields.ITEMS: {word(): item}}
        self.files.write_text(session_home.declaration_path(session, adapters=self.adapters), json.dumps(doc))
        return session

    def message(self, checkout: str, written: datetime) -> str:
        text, session = generated.text(), generated.session_id()
        entry = {
            parking_lot_commits.CARD_REPO: self.repo,
            parking_lot_commits.CHECKOUT: checkout,
            parking_lot_commits.WRITTEN_AT: written.isoformat(),
            protocol.MESSAGE: text,
        }
        held = parking_lot_commits.commits_dir(session, commits=self.adapters)
        self.files.write_text(os.path.join(held, self.repo + session_home.JSON_SUFFIX), json.dumps(entry))
        return text

    def queue(self, held: Any) -> None:
        path = os.path.join(claude_temp.gate_slot_root_of(self.adapters), claude_temp.GATE_QUEUE_RECORD)
        self.files.write_text(path, json.dumps(held))

    def edited(self) -> set[str]:
        return reads.edited_checkouts(self.workspace, self.adapters)

    def reads(self) -> commit_page.Reads:
        return reads.process_reads(self.adapters)


def test_must_read_the_main_checkout_of_a_running_session_with_an_open_item_as_edited() -> None:
    desk = Desk()
    desk.declare(desk.enter())
    assert desk.edited() == {os.path.normcase(desk.main)}


def test_must_read_that_sessions_own_worktree_as_edited_and_not_the_main_checkout() -> None:
    desk = Desk()
    worktree = desk.worktree(desk.declare(desk.enter()))
    assert desk.edited() == {os.path.normcase(worktree)}


def test_control_another_sessions_worktree_leaves_the_main_checkout_edited() -> None:
    desk = Desk()
    desk.declare(desk.enter())
    desk.worktree(generated.session_id())
    assert desk.edited() == {os.path.normcase(desk.main)}


def test_control_a_session_whose_items_are_done_edits_nothing() -> None:
    desk = Desk()
    desk.declare(desk.enter(), done=True)
    assert desk.edited() == set()


def test_control_a_session_whose_process_is_gone_edits_nothing() -> None:
    desk = Desk()
    desk.declare(desk.enter(State(active=False)))
    assert desk.edited() == set()


def test_control_a_running_session_that_declared_nothing_edits_nothing() -> None:
    desk = Desk()
    desk.enter()
    assert desk.edited() == set()


def test_control_a_repo_with_no_checkout_is_worked_in_nowhere() -> None:
    assert reads.works_in(generated.session_id(), []) is None


def test_must_show_the_newest_message_any_session_wrote_for_the_checkout() -> None:
    desk, first = Desk(), moment()
    newest = desk.message(desk.main, later(first))
    desk.message(desk.main, first)
    assert reads.newest_message(desk.main, desk.adapters) == newest


def test_control_a_message_for_another_checkout_is_not_shown() -> None:
    desk = Desk()
    desk.message(folder(word()), moment())
    assert reads.newest_message(desk.main, desk.adapters) is None


def test_must_count_only_the_files_the_gate_reads() -> None:
    desk = Desk()
    desk.files.write_text(os.path.join(desk.main, workspace_names.GATE_PS1), generated.text())
    names = [generated.file_name(generated.extension()), word() + EXCLUDED_SUFFIX, workspace_names.GATE_PS1]
    assert reads.covered(desk.main, names, desk.adapters) == commit_page.ONE


def test_control_a_checkout_with_no_gate_has_no_file_a_gate_covers() -> None:
    desk = Desk()
    assert reads.covered(desk.main, [generated.file_name(generated.extension())], desk.adapters) == reads.NONE_COVERED


def test_must_read_every_row_of_the_line() -> None:
    desk, first, second = Desk(), {word(): word()}, {word(): word()}
    desk.queue([first, second])
    assert reads.queue_entries(desk.adapters) == [first, second]


def test_must_read_a_line_of_one_kept_as_a_single_row() -> None:
    desk, only = Desk(), {word(): word()}
    desk.queue(only)
    assert reads.queue_entries(desk.adapters) == [only]


def test_control_no_queue_file_is_an_empty_line() -> None:
    assert reads.queue_entries(Desk().adapters) == []


def test_must_hand_the_page_this_workspaces_repos_and_their_checkouts() -> None:
    desk = Desk()
    session = generated.session_id()
    worktree = desk.worktree(session)
    found = desk.reads()
    placed = found.queued_checkout(desk.repo, session)
    assert (found.repos(), found.checkouts(desk.repo), placed) == ([desk.repo], [desk.main, worktree], worktree)


def test_must_hand_the_page_whether_a_checkout_is_edited() -> None:
    desk = Desk()
    desk.declare(desk.enter())
    found = desk.reads()
    assert (found.editing(desk.main), found.editing(folder(word()))) == (True, False)


def test_control_a_free_slot_names_no_holder() -> None:
    assert Desk().reads().slot() is None
