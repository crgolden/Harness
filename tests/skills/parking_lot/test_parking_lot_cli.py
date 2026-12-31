import json
import os
from datetime import UTC, datetime
from typing import Any

from harness.hooks import parking_lot_commits, parking_lot_fields
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    exit_codes,
    gate_status,
    session_home,
    text_lines,
    utc_marks,
    workspace_names,
)
from harness.skills.parking_lot import parking_lot as lot_cli
from harness.skills.parking_lot import parking_lot_page_lint as page_lint
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, narrowed

COLON = ":"
CRLF = "\r\n"


class FakeRule:
    def __init__(self, folder: str, workspace: str) -> None:
        self.REPO_NAME = parking_lot_commits.REPO_NAME
        self.folder = folder
        self.workspace = workspace
        self.in_flight: dict[str, list[str]] = {}
        self.behind = lot_cli.NOT_BEHIND
        self.branch = generated.lowercase_token()
        self.dirty: list[str] = []
        self.answered: list[str] = []
        self.unowned: list[str] = []
        self.state: tuple[str, dict[str, Any] | None] = (lot_cli.GREEN_CURRENT, {lot_cli.VERDICT: generated.text()})
        self.landed = gate_status.CURRENT_IMPLICIT
        self.judged: list[str] = []
        self.machine = generated.host()
        self.key: str | None = None
        self.refusal: str | None = None
        self.explicit: list[str | None] = []
        self.held: list[tuple[str, dict[str, Any]]] = []
        self.elsewhere = False
        self.found: list[str] = []
        self.unproven_steps = [generated.lowercase_token()]
        self.pending: list[tuple[str, str]] = []
        self.cleared: list[str] = []

    def items_in_flight(self, session_id: str) -> dict[str, list[str]]:
        return self.in_flight

    def resolve_checkout(self, repo: str, workspace: str, session_id: str, explicit: str | None = None) -> str:
        self.explicit.append(explicit)
        if self.refusal is not None:
            raise ValueError(self.refusal)
        return explicit or os.path.join(workspace, repo)

    def commits_behind_origin(self, path: str) -> tuple[str, int]:
        return self.branch, self.behind

    def dirty_files(self, path: str) -> list[str]:
        return self.dirty

    def answered_files(self, checkout: str, repo: str, workspace: str, session_id: str) -> list[str]:
        return self.answered

    def unowned_files(self, checkout: str, repo: str, session_id: str, files: list[str]) -> list[str]:
        return [name for name in files if name in self.unowned]

    def gate_state(
        self, repo: str, workspace: str, session_id: str, checkout: str | None = None
    ) -> tuple[str, dict[str, Any] | None]:
        return self.state

    def this_machine(self) -> str:
        return self.machine

    def commit_key(self, repo: str, checkout: str | None, workspace: str) -> str:
        return self.key or repo

    def commit_path(self, session_id: str, repo: str, key: str | None = None) -> str:
        return os.path.join(self.folder, key or repo) + workspace_names.MARKDOWN_SUFFIX

    def landed_path(self, session_id: str, repo: str, key: str | None = None) -> str:
        return os.path.join(self.folder, key or repo) + workspace_names.PYTHON_SUFFIX

    def landed_state(self, repo: str, workspace: str, checkout: str) -> str:
        self.judged.append(checkout)
        return self.landed

    def mark_pending(self, card: str, written_at: str) -> None:
        self.pending.append((card, written_at))

    def clear_pending(self, card: str) -> None:
        self.cleared.append(card)

    def held_messages(self, session_id: str) -> list[tuple[str, dict[str, Any]]]:
        return self.held

    def key_repo(self, key: str, entry: object) -> str:
        return narrowed(entry.get(lot_cli.REPO), str) if isinstance(entry, dict) else key

    def judged_elsewhere(self, entry: dict[str, Any] | None) -> bool:
        return self.elsewhere

    def message_checkout(self, entry: dict[str, Any] | None, repo: str, workspace: str, session_id: str) -> str:
        return os.path.join(workspace, repo)

    def problems(self, workspace: str, session_id: str) -> list[str]:
        return self.found

    def unproven(self, state: str, record: dict[str, Any]) -> tuple[str, str, list[str]]:
        return state, generated.text(), self.unproven_steps


class Store:
    def __init__(self, covered: bool = True) -> None:
        self.root = os.path.join(generated.upper_letter() + COLON + os.sep, generated.lowercase_token())
        self.workspace = os.path.join(self.root, generated.lowercase_token())
        self.repo = generated.lowercase_token()
        self.folder = os.path.join(self.root, generated.lowercase_token())
        self.template = os.path.join(self.root, generated.file_name(generated.extension()))
        self.session = generated.session_id()
        self.files = FakeFiles()
        self.files.make_dirs(os.path.join(self.workspace, self.repo, session_home.DOT_GIT))
        self.text = (
            lot_cli.SESSION_SLOT
            + CRLF
            + generated.text()
            + text_lines.LINE_END
            + lot_cli.SESSION_ID_SLOT
            + text_lines.LINE_END
        )
        self.files.write_bytes(self.template, self.text.encode())
        self.rule = FakeRule(os.path.join(self.folder, generated.lowercase_token()), self.workspace)
        self.rule.answered = [generated.file_name(workspace_names.PYTHON_SUFFIX)]
        self.rule.dirty = list(self.rule.answered)
        self.covered = covered
        self.moment = datetime.fromtimestamp(generated.number(), UTC)
        self.recorded = False

    def fingerprinted(self, name: str) -> bool:
        return self.covered and not name.endswith(workspace_names.MARKDOWN_SUFFIX)

    def lot(self) -> lot_cli.Lot:
        return lot_cli.Lot(
            session=self.session,
            workspace=self.workspace,
            folder=self.folder,
            template=self.template,
            files=self.files,
            rule=self.rule,
            fingerprinted=self.fingerprinted,
            allowed=[self.root],
            now=lambda: self.moment,
            recorded=self.recorded,
        )

    def message(self, text: str | None = None) -> str:
        path = os.path.join(self.root, generated.file_name(generated.extension()))
        self.files.write_text(
            path, text or generated.text() + text_lines.LINE_END + text_lines.LINE_END + generated.text()
        )
        return path

    def run(self, *arguments: str) -> lot_cli.Outcome:
        return lot_cli.run(lot_cli.parser().parse_args(list(arguments)), self.lot())

    def commit(self, message: str | None = None, *options: str) -> lot_cli.Outcome:
        return self.run(lot_cli.COMMIT, self.repo, message or self.message(), *options)

    def card(self, key: str | None = None) -> Any:
        path = self.rule.commit_path(self.session, self.repo, key)
        return json.loads(self.files.read_text(path)) if self.files.is_file(path) else None

    def stamp(self) -> str:
        return self.moment.isoformat().replace(lot_cli.UTC_SUFFIX, utc_marks.ZULU)


def test_must_block_a_message_file_outside_every_allowed_folder() -> None:
    store = Store()
    outside = os.path.join(generated.upper_letter() + COLON + os.sep, generated.file_name(generated.extension()))
    store.files.write_text(outside, generated.text())
    assert store.commit(outside).refusal == allowed_paths.OUTSIDE.format(path=outside)


def test_must_mark_a_card_commit_wrote_as_pending_with_its_written_time() -> None:
    store = Store()
    store.commit()
    assert store.rule.pending == [(store.rule.commit_path(store.session, store.repo), store.stamp())]


def test_must_block_a_message_carrying_an_attribution_trailer() -> None:
    store = Store()
    text = (
        generated.text()
        + text_lines.LINE_END
        + text_lines.LINE_END
        + picks.first(lot_cli.TRAILER_KEYS).lower()
        + COLON
        + generated.text()
    )
    outcome = store.commit(store.message(text))
    assert (outcome.code, outcome.refusal, store.card()) == (lot_cli.REFUSED_EXIT, lot_cli.HAS_TRAILER, None)


def test_must_block_a_repo_with_nothing_of_this_sessions_naming_what_is_left_out() -> None:
    store = Store()
    store.rule.answered = []
    refusal = lot_cli.NOTHING_OWED.format(repo=store.repo)
    refusal += lot_cli.NOT_THIS_SESSIONS.format(files=lot_cli.LIST_SEPARATOR.join(store.rule.dirty))
    assert store.commit().refusal == refusal


def test_control_nothing_owed_names_no_file_when_the_checkout_holds_none() -> None:
    store = Store()
    store.rule.answered, store.rule.dirty = [], []
    assert store.commit().refusal == lot_cli.NOTHING_OWED.format(repo=store.repo)


def test_must_block_a_message_for_a_checkout_behind_origin_and_store_nothing() -> None:
    store = Store()
    store.rule.behind = generated.number()
    path = os.path.join(store.workspace, store.repo)
    refusal = lot_cli.BEHIND.format(path=path, behind=store.rule.behind, branch=store.rule.branch)
    assert (store.commit().refusal, store.card()) == (refusal, None)


def test_must_block_a_card_while_the_page_was_rendered_from_an_older_template() -> None:
    store = Store()
    name = generated.lowercase_token()
    store.run(lot_cli.RENDER, name)
    page = os.path.join(store.folder, lot_cli.PAGE_FILE)
    store.files.write_bytes(page, generated.text().encode())
    refusal = lot_cli.STALE_PAGE.format(page=page, template=store.template, name=name, path=page)
    assert (store.commit().refusal, store.card()) == (refusal, None)


def test_control_a_page_rendered_from_the_current_template_parks_the_card() -> None:
    store = Store()
    store.run(lot_cli.RENDER, generated.lowercase_token())
    assert (store.commit().code, store.card() is None) == (exit_codes.SUCCEEDED, False)


def test_must_park_the_message_stripped_with_a_count_of_the_files_it_answers_for() -> None:
    store = Store()
    store.rule.answered = [
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.file_name(workspace_names.PYTHON_SUFFIX),
    ]
    text = generated.text() + text_lines.LINE_END + text_lines.LINE_END + generated.text()
    store.commit(store.message(text_lines.LINE_END + text + text_lines.LINE_END))
    assert (store.card()[lot_cli.FILE_COUNT], store.card()[lot_cli.MESSAGE]) == (len(store.rule.answered), text)


def test_must_carry_no_file_name_on_the_card() -> None:
    store = Store()
    store.commit()
    assert picks.first(store.rule.answered) not in json.dumps(store.card())


def test_must_park_a_red_trees_message_marked_red_and_print_its_ungated_line() -> None:
    store, red = Store(), generated.uppercase_token()
    store.rule.state = (red, {lot_cli.VERDICT: generated.text()})
    outcome = store.commit()
    files = len(store.rule.answered)
    line = lot_cli.UNGATED_LINE.format(repo=store.repo, state=red, covered=files, count=files)
    assert (store.card()[lot_cli.GATE_STATE], line in outcome.lines) == (red, True)


def test_must_write_a_card_not_ready_while_an_item_of_its_repo_is_still_being_edited() -> None:
    store = Store()
    item = generated.text()
    store.rule.in_flight = {store.repo: [item]}
    store.commit()
    reason = lot_cli.EDITING_REASON.format(items=item)
    assert (store.card()[lot_cli.READY], store.card()[lot_cli.NOT_READY_REASON]) == (False, reason)


def test_control_a_card_with_no_item_of_its_repo_being_edited_on_a_green_tree_is_ready() -> None:
    store = Store()
    store.rule.in_flight = {generated.lowercase_token(): [generated.text()]}
    store.commit()
    assert (store.card()[lot_cli.READY], store.card()[lot_cli.NOT_READY_REASON]) == (True, None)


def test_must_cut_each_item_being_edited_to_the_item_width() -> None:
    long_item = generated.lowercase_token(lot_cli.ITEM_WIDTH + generated.count())
    reasons = lot_cli.readiness([long_item], lot_cli.GREEN_CURRENT, generated.number(), None)
    assert reasons == [lot_cli.EDITING_REASON.format(items=long_item[: lot_cli.ITEM_WIDTH])]


def test_must_write_a_card_starting_a_gate_as_running_and_not_ready() -> None:
    store = Store()
    store.commit(None, lot_cli.GATE_STARTING_OPTION)
    card = store.card()
    assert (card[lot_cli.GATE_STATE], card[lot_cli.NOT_READY_REASON]) == (lot_cli.GATE_RUNNING, lot_cli.RUNNING_REASON)


def test_control_a_card_not_starting_a_gate_keeps_the_records_state() -> None:
    store = Store()
    store.commit()
    assert store.card()[lot_cli.GATE_STATE] == lot_cli.GREEN_CURRENT


def test_must_store_a_green_current_card_with_its_machine_and_gate_and_ask_to_publish_it() -> None:
    store, verdict = Store(), generated.text()
    store.rule.state = (lot_cli.GREEN_CURRENT, {lot_cli.VERDICT: verdict})
    outcome = store.commit()
    card = store.card()
    assert (card[lot_cli.MACHINE], card[lot_cli.GATE_VERDICT]) == (store.rule.machine, verdict)
    publish = lot_cli.PUBLISH.format(key=store.repo)
    assert outcome.lines[outcome.lines.index(publish) :] == [publish, json.dumps(card)]


def test_must_owe_no_page_write_for_a_card_a_session_record_holds() -> None:
    store = Store()
    store.recorded = True
    outcome = store.commit()
    assert picks.last(outcome.lines) == lot_cli.IN_RECORD.format(key=store.repo)
    assert lot_cli.PUBLISH.format(key=store.repo) not in outcome.lines


def test_must_owe_no_page_write_for_a_landed_card_a_session_record_holds() -> None:
    store = Store()
    store.recorded = True
    hold(store, store.repo, held_entry(store))
    store.rule.answered = []
    assert store.run(lot_cli.COMMITTED, store.repo).lines == [lot_cli.IN_RECORD.format(key=store.repo)]


def test_must_not_ask_to_publish_a_card_the_page_already_holds_unchanged() -> None:
    store = Store()
    message = store.message()
    store.commit(message)
    store.moment = datetime.fromtimestamp(generated.number(), UTC)
    outcome = store.commit(message)
    assert picks.last(outcome.lines) == lot_cli.UNCHANGED.format(key=store.repo)


def test_control_a_card_whose_gate_state_changed_is_published_again() -> None:
    store = Store()
    message = store.message()
    store.rule.state = (generated.uppercase_token(), {lot_cli.VERDICT: generated.text()})
    store.commit(message)
    store.rule.state = (lot_cli.GREEN_CURRENT, {lot_cli.VERDICT: generated.text()})
    assert lot_cli.PUBLISH.format(key=store.repo) in store.commit(message).lines


def test_must_report_a_peers_file_in_a_shared_checkout_as_left_out() -> None:
    store = Store()
    peer = generated.file_name(workspace_names.PYTHON_SUFFIX)
    store.rule.dirty = [*store.rule.answered, peer]
    lines = store.commit().lines
    assert lot_cli.LEFT_OUT.format(files=peer) in lines
    assert store.card()[lot_cli.FILE_COUNT] == len(store.rule.answered)


def test_must_count_a_file_no_running_session_owns_on_the_card() -> None:
    store = Store()
    peer, unowned = (
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.file_name(workspace_names.PYTHON_SUFFIX),
    )
    store.rule.unowned = [unowned]
    store.rule.dirty = [*store.rule.answered, unowned, peer]
    lines = store.commit().lines
    counted = [*store.rule.answered, unowned]
    assert (store.card()[lot_cli.FILE_COUNT], store.card()[lot_cli.COVERED_COUNT]) == (len(counted), len(counted))
    assert {lot_cli.UNOWNED.format(count=len(store.rule.unowned)), lot_cli.LEFT_OUT.format(files=peer)} <= set(lines)


def test_must_copy_the_records_tree_and_unproven_steps_onto_the_card() -> None:
    store = Store()
    tree = generated.hex_token()
    store.rule.state = (generated.uppercase_token(), {lot_cli.VERDICT: generated.text(), lot_cli.TREE: tree})
    store.commit()
    card = store.card()
    assert (card[lot_cli.GATE_TREE], card[lot_cli.GATE_UNPROVEN]) == (tree, store.rule.unproven_steps)


def test_control_a_card_with_no_record_names_no_unproven_step() -> None:
    store = Store()
    store.rule.state = (generated.uppercase_token(), None)
    store.commit()
    assert (store.card()[lot_cli.GATE_UNPROVEN], store.card()[lot_cli.GATE_VERDICT]) == ([], None)


def test_must_write_gate_covered_files_with_no_pass_on_the_current_tree_as_not_ready() -> None:
    store, stale = Store(), generated.uppercase_token()
    store.rule.state = (stale, {lot_cli.VERDICT: generated.text()})
    store.commit()
    reason = lot_cli.UNGATED_REASON.format(covered=len(store.rule.answered), state=stale)
    assert (store.card()[lot_cli.READY], store.card()[lot_cli.NOT_READY_REASON]) == (False, reason)


def test_control_a_card_of_only_files_no_gate_covers_is_ready_on_any_state() -> None:
    store, covered = Store(covered=False), list[str]()
    store.rule.state = (generated.uppercase_token(), {lot_cli.VERDICT: generated.text()})
    store.commit()
    assert (store.card()[lot_cli.READY], store.card()[lot_cli.COVERED_COUNT]) == (True, len(covered))


def test_must_record_a_card_as_not_ready_when_the_session_says_so() -> None:
    store = Store()
    reason = generated.text()
    store.commit(None, lot_cli.NOT_READY_OPTION, reason)
    assert (store.card()[lot_cli.READY], store.card()[lot_cli.NOT_READY_REASON]) == (False, reason)


def test_must_note_a_change_outside_the_gate_manifest_and_print_no_ungated_line() -> None:
    store = Store(covered=False)
    store.rule.state = (generated.uppercase_token(), None)
    lines = store.commit().lines
    assert lot_cli.OUTSIDE_MANIFEST.format(repo=store.repo) in lines
    assert not any(line.startswith(picks.first(lot_cli.UNGATED_LINE.split(COLON))) for line in lines)


def test_must_count_a_change_to_the_repos_own_gate_script_alone_as_covered_by_nothing() -> None:
    assert lot_cli.gate_covered([workspace_names.GATE_PS1], Store().fingerprinted) == []


def test_control_a_source_change_beside_the_gate_script_still_needs_the_gate() -> None:
    source = generated.file_name(workspace_names.PYTHON_SUFFIX)
    assert lot_cli.gate_covered([workspace_names.GATE_PS1, source], Store().fingerprinted) == [source]


def test_must_judge_each_file_by_the_manifest_alone() -> None:
    judged: list[str] = []
    code, doc = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.file_name(workspace_names.MARKDOWN_SUFFIX)

    def fingerprinted(name: str) -> bool:
        judged.append(name)
        return name == code

    assert (lot_cli.gate_covered([code, doc], fingerprinted), judged) == ([code], [code, doc])


def test_must_count_only_the_files_the_gate_covers_on_the_card() -> None:
    store = Store()
    covered = [generated.file_name(workspace_names.PYTHON_SUFFIX)]
    store.rule.answered = [generated.file_name(workspace_names.MARKDOWN_SUFFIX), *covered]
    store.rule.state = (generated.uppercase_token(), None)
    lines = store.commit().lines
    line = lot_cli.UNGATED_LINE.format(
        repo=store.repo, state=picks.first(store.rule.state), covered=len(covered), count=len(store.rule.answered)
    )
    assert (store.card()[lot_cli.COVERED_COUNT], line in lines) == (len(covered), True)


def test_must_resolve_a_named_checkout_through_the_rule_and_park_it_under_its_key() -> None:
    store = Store()
    worktree = os.path.join(store.root, generated.lowercase_token())
    store.rule.key = store.repo + "@" + generated.lowercase_token()
    outcome = store.commit(None, lot_cli.CHECKOUT_OPTION, worktree)
    assert (store.rule.explicit, store.card(store.rule.key)[lot_cli.CHECKOUT]) == ([worktree], worktree)
    assert picks.first(outcome.lines) == lot_cli.CHECKOUT_LINE.format(path=worktree)


def test_must_block_a_checkout_the_rule_refuses_and_store_nothing() -> None:
    store = Store()
    store.rule.refusal = generated.text()
    outcome = store.commit()
    assert (outcome.refusal, store.card()) == (store.rule.refusal, None)


def test_must_block_a_repo_outside_the_workspace() -> None:
    store = Store()
    other = generated.lowercase_token()
    outcome = store.run(lot_cli.COMMIT, other, store.message())
    assert outcome.refusal == lot_cli.NOT_A_REPO.format(repo=other)


def hold(store: Store, key: str, entry: dict[str, Any]) -> str:
    path = store.rule.commit_path(store.session, store.repo, key)
    store.files.write_text(path, json.dumps(entry))
    store.rule.held = [(key, entry)]
    return path


def held_entry(store: Store) -> dict[str, Any]:
    return {lot_cli.REPO: store.repo, lot_cli.MESSAGE: generated.text()}


def test_must_fold_a_clean_repos_message_as_a_landed_copy() -> None:
    store = Store()
    entry = held_entry(store)
    path = hold(store, store.repo, entry)
    store.rule.answered = []
    outcome = store.run(lot_cli.COMMITTED, store.repo)
    landed = {
        **entry,
        **dict.fromkeys(lot_cli.RUN_FIELDS),
        lot_cli.GATE_STATE: gate_status.CURRENT_IMPLICIT,
        lot_cli.READY: True,
        lot_cli.NOT_READY_REASON: None,
        lot_cli.LANDED_AT: store.stamp(),
    }
    stored = json.loads(store.files.read_text(store.rule.landed_path(store.session, store.repo, store.repo)))
    assert (store.files.is_file(path), stored, store.rule.cleared) == (False, landed, [path])
    assert outcome.lines == [lot_cli.FOLD.format(key=store.repo), json.dumps(landed)]


def failed_run(store: Store) -> dict[str, Any]:
    return {
        **held_entry(store),
        lot_cli.COVERED_COUNT: generated.count(),
        lot_cli.GATE_VERDICT: gate_status.VERDICT_FAILED,
        lot_cli.GATE_STATE: lot_cli.GATE_RUNNING,
        lot_cli.GATE_COMPLETED: generated.text(),
        lot_cli.GATE_TREE: generated.lowercase_token(),
        lot_cli.GATE_UNPROVEN: [generated.lowercase_token()],
        lot_cli.READY: False,
        lot_cli.NOT_READY_REASON: lot_cli.RUNNING_REASON,
    }


def landed_copy(store: Store) -> Any:
    store.rule.answered = []
    store.run(lot_cli.COMMITTED, store.repo)
    return json.loads(store.files.read_text(store.rule.landed_path(store.session, store.repo, store.repo)))


def test_must_show_the_landed_trees_state_and_nothing_of_the_failed_run_before_it() -> None:
    store = Store()
    hold(store, store.repo, failed_run(store))
    landed = landed_copy(store)
    assert (landed[lot_cli.GATE_STATE], landed[lot_cli.READY], landed[lot_cli.NOT_READY_REASON]) == (
        gate_status.CURRENT_IMPLICIT,
        True,
        None,
    )
    assert {name: landed[name] for name in lot_cli.RUN_FIELDS} == dict.fromkeys(lot_cli.RUN_FIELDS)
    assert store.rule.judged == [os.path.join(store.workspace, store.repo)]


def test_control_a_committed_tree_origin_lacks_keeps_its_red_run_and_reads_not_ready() -> None:
    store = Store()
    entry = failed_run(store)
    hold(store, store.repo, entry)
    store.rule.landed = gate_status.RED
    landed = landed_copy(store)
    reason = lot_cli.UNGATED_REASON.format(covered=entry[lot_cli.COVERED_COUNT], state=gate_status.RED)
    assert (landed[lot_cli.GATE_STATE], landed[lot_cli.READY], landed[lot_cli.NOT_READY_REASON]) == (
        gate_status.RED,
        False,
        reason,
    )
    assert [landed[name] for name in lot_cli.RUN_FIELDS] == [entry[name] for name in lot_cli.RUN_FIELDS]


def test_must_keep_a_message_whose_checkout_is_still_dirty() -> None:
    store = Store()
    path = hold(store, store.repo, held_entry(store))
    outcome = store.run(lot_cli.COMMITTED, store.repo)
    checkout = os.path.join(store.workspace, store.repo)
    refusal = lot_cli.STILL_DIRTY.format(
        key=store.repo, count=len(store.rule.answered), path=checkout, files=picks.first(store.rule.answered)
    )
    assert (outcome.code, outcome.refusal, store.files.is_file(path)) == (lot_cli.REFUSED_EXIT, refusal, True)


def test_must_name_at_most_the_shown_files_of_a_dirty_checkout() -> None:
    store = Store()
    hold(store, store.repo, held_entry(store))
    store.rule.answered = [
        generated.file_name(workspace_names.PYTHON_SUFFIX) for _ in range(lot_cli.SHOWN_FILES + generated.count())
    ]
    refusal = str(store.run(lot_cli.COMMITTED, store.repo).refusal)
    shown = picks.last(store.rule.answered[: lot_cli.SHOWN_FILES])
    hidden = picks.first(store.rule.answered[lot_cli.SHOWN_FILES :])
    assert (shown in refusal, hidden in refusal) == (True, False)


def test_must_keep_another_machines_message_naming_it() -> None:
    store = Store()
    entry = {**held_entry(store), lot_cli.MACHINE: generated.host(), lot_cli.CHECKOUT: generated.lowercase_token()}
    path = hold(store, store.repo, entry)
    store.rule.elsewhere, store.rule.answered = True, []
    refusal = lot_cli.ELSEWHERE.format(
        key=store.repo, checkout=entry[lot_cli.CHECKOUT], machine=entry[lot_cli.MACHINE], repo=store.repo
    )
    assert (store.run(lot_cli.COMMITTED, store.repo).refusal, store.files.is_file(path)) == (refusal, True)


def test_must_name_another_machine_for_a_machine_less_message_judged_elsewhere() -> None:
    store = Store()
    entry = held_entry(store)
    hold(store, store.repo, entry)
    store.rule.elsewhere, store.rule.answered = True, []
    assert lot_cli.ANOTHER_MACHINE in str(store.run(lot_cli.COMMITTED, store.repo).refusal)


def test_must_fold_a_worktrees_message_under_its_key() -> None:
    store = Store()
    key = store.repo + "@" + generated.lowercase_token()
    path = hold(store, key, held_entry(store))
    store.rule.answered = []
    outcome = store.run(lot_cli.COMMITTED, store.repo)
    assert (store.files.is_file(path), picks.first(outcome.lines)) == (False, lot_cli.FOLD.format(key=key))


def test_control_committed_with_no_held_message_says_so() -> None:
    store = Store()
    store.rule.answered = []
    outcome = store.run(lot_cli.COMMITTED, store.repo)
    assert (outcome.code, outcome.lines) == (
        exit_codes.SUCCEEDED,
        [lot_cli.NO_MESSAGE.format(repo=store.repo, key=store.repo)],
    )


def test_control_check_passes_when_nothing_is_owed() -> None:
    store = Store()
    assert (store.run(lot_cli.CHECK).code, store.run(lot_cli.CHECK).lines) == (exit_codes.SUCCEEDED, [lot_cli.CHECK_OK])


def test_must_fail_check_naming_each_owed_message() -> None:
    store = Store()
    problem = generated.text()
    store.rule.found = [problem]
    outcome = store.run(lot_cli.CHECK)
    assert (outcome.code, outcome.lines) == (lot_cli.REFUSED_EXIT, [lot_cli.MISSING_LINE.format(problem=problem)])


def test_must_render_the_page_with_the_session_name_and_id_and_its_line_endings() -> None:
    store = Store()
    name = generated.lowercase_token()
    store.run(lot_cli.RENDER, name)
    page = store.files.read_bytes(os.path.join(store.folder, lot_cli.PAGE_FILE)).decode()
    assert page == store.text.replace(lot_cli.SESSION_SLOT, name).replace(lot_cli.SESSION_ID_SLOT, store.session)


def test_must_record_the_rendered_page_and_name_in_the_state() -> None:
    store = Store()
    name = generated.lowercase_token()
    outcome = store.run(lot_cli.RENDER, name)
    page = os.path.join(store.folder, lot_cli.PAGE_FILE)
    lines = [lot_cli.PAGE_LINE.format(page=page), lot_cli.URL_LINE.format(url=lot_cli.UNPUBLISHED)]
    assert (outcome.lines, lot_cli.read_state(store.lot())[lot_cli.STATE_NAME]) == (lines, name)


def test_must_block_render_of_a_name_outside_the_allowed_set() -> None:
    assert Store().run(lot_cli.RENDER, generated.blank() + generated.lowercase_token()).refusal == lot_cli.BAD_NAME


def artifact_url() -> str:
    return lot_cli.ARTIFACT_HOST + lot_cli.ARTIFACT_PATH + generated.lowercase_token()


def test_must_show_the_recorded_url() -> None:
    store = Store()
    url = artifact_url()
    store.run(lot_cli.RECORD_URL, url)
    assert picks.last(store.run(lot_cli.SHOW).lines) == lot_cli.URL_LINE.format(url=url)


def test_must_block_record_url_of_a_url_that_is_not_an_artifact() -> None:
    url = (
        lot_cli.ARTIFACT_HOST + generated.lowercase_token() + "/" + lot_cli.ARTIFACT_PATH + generated.lowercase_token()
    )
    assert Store().run(lot_cli.RECORD_URL, url).refusal == lot_cli.NOT_AN_ARTIFACT.format(url=url)


def test_control_recording_the_same_url_again_succeeds() -> None:
    store = Store()
    url = artifact_url()
    store.run(lot_cli.RECORD_URL, url)
    assert (store.run(lot_cli.RECORD_URL, url).code, lot_cli.read_state(store.lot())[parking_lot_fields.STATE_URL]) == (
        exit_codes.SUCCEEDED,
        url,
    )


def test_must_block_record_url_from_replacing_a_recorded_url() -> None:
    store = Store()
    first = artifact_url()
    store.run(lot_cli.RECORD_URL, first)
    outcome = store.run(lot_cli.RECORD_URL, artifact_url())
    assert (outcome.refusal, lot_cli.read_state(store.lot())[parking_lot_fields.STATE_URL]) == (
        lot_cli.URL_KEPT.format(url=first),
        first,
    )


def test_must_show_nothing_rendered_with_no_state() -> None:
    lines = [lot_cli.PAGE_LINE.format(page=lot_cli.NOT_RENDERED), lot_cli.URL_LINE.format(url=lot_cli.NOT_PUBLISHED)]
    assert Store().run(lot_cli.SHOW).lines == lines


def test_must_read_the_session_id_the_environment_holds() -> None:
    session = generated.session_id()
    assert lot_cli.session_id_in({claude_code_protocol.SESSION_ENV: session}) == session


def test_must_read_no_session_id_from_a_value_that_is_not_one() -> None:
    assert lot_cli.session_id_in({claude_code_protocol.SESSION_ENV: generated.lowercase_token()}) is None


def test_control_no_session_id_when_the_environment_holds_none() -> None:
    assert lot_cli.session_id_in({}) is None


def test_must_refuse_a_run_with_no_session_id_before_building_a_lot() -> None:
    asked: list[str] = []

    def lot_for(session: str) -> lot_cli.Lot:
        asked.append(session)
        return Store().lot()

    outcome = lot_cli.run_in(lot_cli.parser().parse_args([lot_cli.SHOW]), {}, lot_for)
    assert (outcome, asked) == (lot_cli.refused(lot_cli.NO_SESSION), [])


def test_control_a_run_with_a_session_id_builds_its_lot() -> None:
    store = Store()
    asked: list[str] = []

    def lot_for(session: str) -> lot_cli.Lot:
        asked.append(session)
        return store.lot()

    environ = {claude_code_protocol.SESSION_ENV: store.session}
    outcome = lot_cli.run_in(lot_cli.parser().parse_args([lot_cli.SHOW]), environ, lot_for)
    assert (outcome.code, asked) == (lot_cli.SUCCEEDED_EXIT, [store.session])


def test_must_take_the_first_session_folder_that_exists() -> None:
    files, first, second = FakeFiles(), generated.lowercase_token(), generated.lowercase_token()
    files.make_dirs(second)
    assert lot_cli.session_folder([first, second], files) == second


def test_control_take_the_first_session_folder_when_none_exists() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    assert lot_cli.session_folder([first, second], FakeFiles()) == first


def test_must_fail_a_page_lacking_a_marker() -> None:
    marker = generated.lowercase_token()
    assert page_lint.page_problems(generated.text(), [marker]) == [page_lint.MISSING_MARKER_PROBLEM.format(marker)]


def test_must_fail_a_page_whose_folded_section_starts_open() -> None:
    assert page_lint.page_problems(page_lint.OPEN_FOLD + ">", []) == [page_lint.OPEN_FOLD_PROBLEM]


def test_control_a_page_carrying_every_marker_and_no_open_fold_passes() -> None:
    markers = [generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()]
    assert page_lint.page_problems(text_lines.LINE_END.join(markers), markers) == []
