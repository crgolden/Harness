import os

import pytest

from harness.hooks import declaration, peer_message_check
from harness.shared import claude_temp, session_home, text_lines
from harness.skills.hook_status import hook_status as status
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles
from tests.skills.hook_status.hook_status_bench import (
    Bench,
    after,
    before,
    decision_line,
    exited,
    place,
    running,
    stamp,
)


class UnopenableFiles(FakeFiles):
    def read_first_byte(self, path: str) -> bytes:
        raise IsADirectoryError(path)


def page_url() -> str:
    return status.HTTPS + generated.host() + os.sep + generated.lowercase_token()


def lock_of(bench: Bench) -> str:
    return os.path.join(bench.places.slot, claude_temp.GATE_SLOT_LOCK)


def test_must_keep_the_newest_stop_decision_per_session_and_skip_junk() -> None:
    bench, session_id, signal = Bench(), generated.session_id(), generated.lowercase_token()
    older, newer = before(bench.now, generated.number()), bench.now
    bench.decisions(
        [
            generated.text() + text_lines.LINE_END,
            decision_line(older, session_id, generated.lowercase_token()),
            decision_line(newer, session_id, signal),
        ]
    )
    assert status.stop_decisions(bench.status()) == {session_id: (newer, signal)}


def test_control_no_decision_log_reads_no_decisions() -> None:
    assert status.stop_decisions(Bench().status()) == {}


def test_must_read_the_stop_hooks_block_count_this_turn() -> None:
    bench, session_id, blocks = Bench(), generated.session_id(), generated.number()
    bench.blocks(session_id, blocks)
    assert status.stop_state_files(session_id, bench.status()) == (blocks, [])


def test_must_read_a_pending_asks_strings_only() -> None:
    bench, session_id, ask = Bench(), generated.session_id(), generated.text()
    bench.asks(session_id, [ask, generated.number()])
    assert status.stop_state_files(session_id, bench.status()) == (status.NO_COUNT, [ask])


def test_must_cut_a_pending_ask_to_its_width() -> None:
    bench, session_id = Bench(), generated.session_id()
    ask = generated.lowercase_token(status.ASSISTANT_LIMIT + generated.count())
    bench.asks(session_id, [ask])
    assert status.stop_state_files(session_id, bench.status()) == (
        status.NO_COUNT,
        [ask[: status.ASSISTANT_LIMIT] + status.ELLIPSIS],
    )


def test_control_a_session_with_no_stop_files_has_no_blocks_or_asks() -> None:
    assert status.stop_state_files(generated.session_id(), Bench().status()) == (status.NO_COUNT, [])


def test_control_unparsable_stop_files_read_as_no_blocks_or_asks() -> None:
    bench, session_id = Bench(), generated.session_id()
    bench.files.write_text(
        os.path.join(bench.places.stop_state, session_id + session_home.JSON_SUFFIX), generated.text()
    )
    bench.files.write_text(
        os.path.join(bench.places.stop_state, session_id + session_home.QUESTION_SUFFIX), generated.text()
    )
    assert status.stop_state_files(session_id, bench.status()) == (status.NO_COUNT, [])


def test_must_report_a_declaration_the_reader_refuses() -> None:
    bench, session_id, why = Bench(), generated.session_id(), generated.text()
    path = bench.declaration_path(session_id)
    bench.broken_views[path] = declaration.DeclarationError(why)
    assert status.work_product(session_id, bench.status()) == {
        status.WORK_PATH: path,
        status.ITEMS: [],
        status.OPEN: status.NO_COUNT,
        status.DONE: status.NO_COUNT,
        status.ACCEPTANCE: status.NO_COUNT,
        status.UNREADABLE: why,
    }


def test_control_no_declaration_is_no_work_product() -> None:
    assert status.work_product(generated.session_id(), Bench().status()) is None


def test_must_count_declared_items_skipping_entries_that_are_no_list_or_no_object() -> None:
    bench, session_id, repo, done, open_item, pending = (
        Bench(),
        generated.session_id(),
        generated.repo_name(),
        generated.text(),
        generated.text(),
        generated.lowercase_token(),
    )
    path, acceptance = bench.declaration_path(session_id), [generated.text()]
    bench.views[path] = {
        status.REPOS: {
            generated.repo_name(): generated.text(),
            repo: [
                generated.number(),
                {status.ITEM: done, status.DONE: True},
                {status.ITEM: open_item, status.PENDING: pending},
            ],
        },
        status.ACCEPTANCE: acceptance,
    }
    assert status.work_product(session_id, bench.status()) == {
        status.WORK_PATH: path,
        status.ITEMS: [
            {status.REPO: repo, status.ITEM: done, status.DONE: True, status.PENDING: None},
            {status.REPO: repo, status.ITEM: open_item, status.DONE: False, status.PENDING: pending},
        ],
        status.OPEN: len([open_item]),
        status.DONE: len([done]),
        status.ACCEPTANCE: len(acceptance),
    }


def test_must_cut_a_declared_item_to_its_width() -> None:
    bench, session_id, repo = Bench(), generated.session_id(), generated.repo_name()
    item = generated.lowercase_token(status.ITEM_LIMIT + generated.count())
    bench.views[bench.declaration_path(session_id)] = {status.REPOS: {repo: [{status.ITEM: item}]}}
    product = status.work_product(session_id, bench.status())
    assert product is not None
    assert picks.first(product[status.ITEMS])[status.ITEM] == item[: status.ITEM_LIMIT] + status.ELLIPSIS


def test_must_find_a_recorded_https_page() -> None:
    bench, session_id, url = Bench(), generated.session_id(), page_url()
    bench.urls[session_id] = url
    assert status.parking_lot_url(session_id, bench.status()) == url


def test_control_a_recorded_page_that_is_no_https_page_is_none() -> None:
    bench, session_id = Bench(), generated.session_id()
    bench.urls[session_id] = generated.host()
    assert status.parking_lot_url(session_id, bench.status()) is None


def test_control_no_recorded_page_is_none() -> None:
    assert status.parking_lot_url(generated.session_id(), Bench().status()) is None


def test_must_read_a_lock_nobody_holds_as_free() -> None:
    bench = Bench()
    bench.slot_lock(held=False)
    assert status.lock_state(lock_of(bench), bench.status()) == (False, status.SLOT_FREE)


def test_must_read_a_lock_another_process_holds_as_held() -> None:
    bench = Bench()
    bench.slot_lock(held=True)
    assert status.lock_state(lock_of(bench), bench.status()) == (True, status.SLOT_HELD)


def test_must_read_no_lock_file_as_free_with_no_lock() -> None:
    bench = Bench()
    assert status.lock_state(lock_of(bench), bench.status()) == (False, status.SLOT_NO_LOCK)


def test_must_report_a_lock_that_cannot_be_opened_for_another_reason() -> None:
    bench = Bench()
    bench.files = UnopenableFiles()
    assert status.lock_state(lock_of(bench), bench.status()) == (
        False,
        status.SLOT_UNREADABLE.format(error=lock_of(bench)),
    )


def test_must_report_the_slot_with_the_record_of_its_live_holder() -> None:
    bench, owner, pid = Bench(), generated.text(), generated.number()
    bench.processes[pid] = running()
    bench.slot_lock(held=True)
    bench.slot_record(owner, pid)
    assert status.gate_slot(bench.status()) == {
        status.SLOT_DIRECTORY: bench.places.slot,
        status.HELD: True,
        status.NOTE: status.SLOT_HELD,
        status.HOLDER: {
            claude_temp.GATE_SLOT_OWNER: owner,
            status.PID: pid,
            claude_temp.GATE_SLOT_ACQUIRED_AT: stamp(bench.now),
        },
    }


def test_must_mark_a_slot_record_whose_process_is_gone_stale() -> None:
    bench, pid = Bench(), generated.number()
    bench.processes[pid] = exited()
    bench.slot_record(generated.text(), pid)
    holder = status.gate_slot(bench.status())[status.HOLDER]
    assert holder[status.STALE] is True


def test_control_a_slot_with_no_record_has_no_holder() -> None:
    assert status.gate_slot(Bench().status())[status.HOLDER] is None


def test_control_an_unparsable_slot_record_names_no_holder() -> None:
    bench = Bench()
    bench.files.write_text(os.path.join(bench.places.slot, claude_temp.GATE_SLOT_RECORD), generated.text())
    assert status.gate_slot(bench.status())[status.HOLDER] is None


def test_must_list_the_workspace_folders_holding_a_gate_sorted() -> None:
    bench, first, second = Bench(), generated.repo_name(), generated.repo_name()
    bench.gated(second)
    bench.gated(first)
    bench.files.write_bytes(
        os.path.join(bench.places.workspace, generated.repo_name(), generated.text()), generated.text().encode()
    )
    assert status.gated_repos(bench.status()) == sorted([first, second])


def test_control_a_missing_workspace_holds_no_gated_repo() -> None:
    assert status.gated_repos(Bench().status()) == []


def test_must_report_a_record_that_cannot_be_read() -> None:
    bench, repo, why = Bench(), generated.repo_name(), generated.text()
    bench.unreadable[repo] = ValueError(why)
    assert status.gate_entry(repo, bench.status()) == {
        status.REPO: repo,
        status.VERDICT: status.UNREADABLE_RECORD,
        status.DETAIL: why,
    }


def test_must_report_a_repo_with_no_record_as_never_gated() -> None:
    repo = generated.repo_name()
    assert status.gate_entry(repo, Bench().status()) == {status.REPO: repo, status.VERDICT: status.NEVER_GATED}


@pytest.mark.parametrize("passed_step", status.PASSED_STEPS)
def test_must_report_a_completed_record_with_its_steps_that_did_not_pass(passed_step: str) -> None:
    bench, repo, verdict, step, failed = (
        Bench(),
        generated.repo_name(),
        generated.uppercase_token(),
        generated.text(),
        generated.uppercase_token(),
    )
    record = {
        status.VERDICT: verdict,
        status.STARTED_AT: stamp(before(bench.now, generated.number())),
        status.COMPLETED_AT: stamp(bench.now),
        status.RECORD_SESSION: generated.session_id(),
        status.PID: generated.number(),
        status.MACHINE: bench.places.machine,
        status.STEPS: [
            {status.STEP_NAME: generated.text(), status.VERDICT: passed_step},
            {status.STEP_NAME: step, status.VERDICT: failed},
            generated.text(),
        ],
    }
    checkout = bench.record(repo, record)
    assert status.gate_entry(repo, bench.status()) == {
        status.REPO: repo,
        status.VERDICT: verdict,
        status.STARTED_AT: record[status.STARTED_AT],
        status.COMPLETED_AT: record[status.COMPLETED_AT],
        status.RECORD_SESSION: record[status.RECORD_SESSION],
        status.PID: record[status.PID],
        status.MACHINE: record[status.MACHINE],
        status.CHECKOUT: checkout,
        status.NOT_PASSED: [status.NOT_PASSED_ROW.format(name=step, verdict=failed)],
    }


def test_must_report_a_running_records_progress_liveness_and_step_age() -> None:
    bench, repo, pid = Bench(), generated.repo_name(), generated.number()
    bench.processes[pid] = running()
    bench.progress = {status.CURRENT: generated.text()}
    step_start = before(bench.now, generated.number())
    bench.record(
        repo,
        {
            status.VERDICT: status.RUNNING,
            status.PID: pid,
            status.STARTED_AT: stamp(before(step_start, generated.number())),
            status.CURRENT_STEP_STARTED_AT: stamp(step_start),
        },
    )
    entry = status.gate_entry(repo, bench.status())
    assert (entry[status.PROGRESS], entry[status.PROCESS_ALIVE], entry[status.AGE]) == (
        bench.progress,
        True,
        status.age_text(step_start, bench.now),
    )


def test_must_age_a_running_record_between_steps_from_its_start() -> None:
    bench, repo = Bench(), generated.repo_name()
    started = before(bench.now, generated.number())
    bench.record(repo, {status.VERDICT: status.RUNNING, status.STARTED_AT: stamp(started)})
    entry = status.gate_entry(repo, bench.status())
    assert (entry[status.PROCESS_ALIVE], entry[status.AGE]) == (False, status.age_text(started, bench.now))


def test_must_read_every_gated_repos_record() -> None:
    bench, repo = Bench(), generated.repo_name()
    bench.gated(repo)
    assert status.gate_records(bench.status()) == [{status.REPO: repo, status.VERDICT: status.NEVER_GATED}]


def test_control_a_tail_with_no_turn_end_has_not_ended() -> None:
    assert status.turn_ended({status.TURN_ENDED_AT: None}) is False


def test_must_read_a_turn_end_after_the_newest_assistant_record_as_ended() -> None:
    said = before(Bench().now, generated.number())
    tail = {status.TURN_ENDED_AT: after(said, generated.number()), status.LAST_ASSISTANT: {status.AT: said}}
    assert status.turn_ended(tail) is True


def test_must_read_a_turn_end_at_the_newest_assistant_record_as_ended() -> None:
    said = Bench().now
    assert status.turn_ended({status.TURN_ENDED_AT: said, status.LAST_ASSISTANT: {status.AT: said}}) is True


def test_control_an_assistant_record_after_the_turn_end_has_not_ended() -> None:
    ended = Bench().now
    tail = {status.TURN_ENDED_AT: ended, status.LAST_ASSISTANT: {status.AT: after(ended, generated.number())}}
    assert status.turn_ended(tail) is False


def test_must_read_a_turn_end_with_no_assistant_record_as_ended() -> None:
    assert status.turn_ended({status.TURN_ENDED_AT: Bench().now, status.LAST_ASSISTANT: None}) is True


def test_must_owe_the_reply_the_peer_message_check_denies_for() -> None:
    bench, transcript, reason = Bench(), handle.named(place()), generated.text()
    bench.decision = (peer_message_check.DENY, reason)
    assert (status.peer_reply_owed(transcript, bench.status()), bench.peer_transcripts) == (reason, [transcript])


def test_control_a_peer_message_check_that_allows_owes_nothing() -> None:
    assert status.peer_reply_owed(handle.named(place()), Bench().status()) is None


def test_must_record_a_peer_message_check_that_cannot_judge_and_owe_nothing() -> None:
    bench, failure = Bench(), OSError(generated.text())
    bench.peer_failure = failure
    assert (status.peer_reply_owed(handle.named(place()), bench.status()), bench.errors) == (None, [failure])
