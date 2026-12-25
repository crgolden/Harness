import json
import os
from typing import Any

from harness.hooks import card_owed, gate_cadence_check, parking_lot_commits
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, gate_status, messages, pwsh_args, session_home, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import RecordedFiles, RefusingFolders, fake_adapters, narrowed
from tests.hooks import card_bench
from tests.hooks.card_bench import Bench


def stale_line(bench: Bench) -> str:
    return card_owed.STALE_LINE.format(key=bench.repo, refresh=bench.refresh())


def launch(bench: Bench) -> str:
    return pwsh_args.FILE_COMMAND.format(os.path.join(bench.checkout, workspace_names.GATE_PS1))


def test_must_owe_nothing_for_a_card_in_step_with_its_record_and_the_page() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    assert bench.owed_now() == []


def test_must_owe_a_card_whose_gate_finished_a_run_it_does_not_show() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    assert bench.owed_now() == [stale_line(bench)]


def test_must_owe_a_card_whose_record_finished_another_verdict_at_the_same_time() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_FAILED, completed)
    assert bench.owed_now() == [stale_line(bench)]


def test_must_owe_nothing_for_a_card_showing_no_run_over_another_sessions_record() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token(), session=generated.session_id())
    bench.card(None, None)
    assert bench.owed_now() == []


def test_control_a_card_showing_no_run_over_this_sessions_record_is_owed() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(None, None)
    assert bench.owed_now() == [stale_line(bench)]


def test_must_owe_a_card_showing_its_own_run_once_another_sessions_record_replaced_it() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed, session=generated.session_id())
    bench.card(gate_status.VERDICT_PASSED, completed)
    assert bench.owed_now() == [stale_line(bench)]


def test_must_owe_nothing_for_a_card_with_no_record_behind_it() -> None:
    bench = Bench()
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    assert bench.owed_now() == []


def test_must_read_a_record_that_cannot_be_parsed_as_no_run() -> None:
    bench = Bench()
    bench.files.write_text(bench.record_path(bench.repo, bench.checkout), generated.text())
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    assert bench.owed_now() == []


def test_control_another_sessions_running_gate_owes_this_card_nothing() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_RUNNING, None, session=generated.session_id())
    bench.card(None, None)
    assert bench.owed_now() == []


def test_must_owe_a_card_the_page_does_not_hold() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed, published=False)
    assert bench.owed_now() == [card_owed.UNPUBLISHED_LINE.format(key=bench.repo, card=bench.card_path())]


def test_must_owe_a_card_the_page_holds_an_older_version_of() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed, published=False)
    bench.files.write_text(bench.card_path() + card_owed.PUBLISHED_SUFFIX, generated.lowercase_token())
    assert bench.owed_now() == [card_owed.UNPUBLISHED_LINE.format(key=bench.repo, card=bench.card_path())]


def test_must_owe_nothing_for_a_card_an_earlier_version_left_unmarked() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_FAILED, generated.lowercase_token(), published=False, pending=False)
    assert bench.owed_now() == []


def test_must_owe_nothing_for_a_card_the_current_commit_marked_for_another_version() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_FAILED, generated.lowercase_token(), published=False)
    bench.files.write_text(bench.card_path() + parking_lot_commits.PENDING_SUFFIX, generated.lowercase_token())
    assert bench.owed_now() == []


def test_must_owe_nothing_for_a_card_naming_no_checkout() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_FAILED, generated.lowercase_token(), extra={parking_lot_commits.CHECKOUT: None})
    assert bench.owed_now() == []


def test_must_owe_a_verdict_the_card_does_not_show_while_its_repo_is_still_being_edited() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.in_flight = {bench.repo: [generated.lowercase_token()]}
    assert bench.owed_now() == [stale_line(bench)]


def test_must_owe_a_card_reading_ready_while_an_item_of_its_repo_is_being_edited() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.READY: True})
    bench.in_flight = {bench.repo: [generated.lowercase_token()]}
    expected = card_owed.EDITING_LINE.format(key=bench.repo, repo=bench.repo, refresh=bench.refresh())
    assert bench.owed_now() == [expected]


def test_must_owe_the_landed_fold_for_a_card_whose_checkout_holds_no_uncommitted_file() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.READY: True})
    bench.in_flight = {bench.repo: [generated.lowercase_token()]}
    bench.dirty = []
    assert bench.owed_now() == [card_owed.LANDED_LINE.format(key=bench.repo, repo=bench.repo)]


def test_must_owe_the_restore_not_the_landed_fold_while_the_session_s_work_is_set_aside() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    bench.dirty = []
    bench.stashed = {(bench.checkout, bench.session)}
    ref = parking_lot_commits.session_stash_ref(bench.session)
    assert bench.owed_now() == [card_owed.SET_ASIDE_LINE.format(key=bench.repo, ref=ref, checkout=bench.checkout)]


def test_control_another_session_s_set_aside_work_leaves_the_landed_fold_owed() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    bench.dirty = []
    bench.stashed = {(bench.checkout, generated.session_id())}
    assert bench.owed_now() == [card_owed.LANDED_LINE.format(key=bench.repo, repo=bench.repo)]


def test_must_ask_the_card_s_own_checkout_whether_it_holds_uncommitted_files() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.READY: True})
    bench.owed_now()
    assert (bench.uncommitted.__name__, bench.checkout) in bench.asked


def edited_bench() -> tuple[Bench, str]:
    bench = Bench()
    bench.card(None, None)
    return bench, bench.edited_file(bench.now - generated.number())


def test_must_ask_git_once_while_the_uncommitted_file_it_found_stays_as_it_was() -> None:
    bench, _ = edited_bench()
    owed = [bench.owed_now(), bench.owed_now()]
    assert (owed, bench.statuses()) == ([[], []], [(bench.uncommitted.__name__, bench.checkout)])


def test_control_a_moved_head_is_asked_again_and_owes_the_landed_fold() -> None:
    bench, _ = edited_bench()
    bench.owed_now()
    bench.commit, bench.dirty = generated.commit_sha(), []
    assert bench.owed_now() == [card_owed.LANDED_LINE.format(key=bench.repo, repo=bench.repo)]


def test_control_a_changed_file_is_asked_again_and_owes_the_landed_fold() -> None:
    bench, path = edited_bench()
    bench.owed_now()
    bench.files.write_text(path, generated.lowercase_token())
    bench.dirty = []
    assert bench.owed_now() == [card_owed.LANDED_LINE.format(key=bench.repo, repo=bench.repo)]


def test_control_a_removed_file_is_asked_again_and_owes_the_landed_fold() -> None:
    bench, path = edited_bench()
    bench.owed_now()
    bench.files.remove(path)
    bench.dirty = []
    assert bench.owed_now() == [card_owed.LANDED_LINE.format(key=bench.repo, repo=bench.repo)]


def test_control_a_file_written_while_git_answered_is_no_witness() -> None:
    bench = Bench()
    bench.card(None, None)
    bench.edited_file(bench.now)
    asked = [bench.owed_now(), bench.owed_now()]
    assert len(bench.statuses()) == len(asked)


def test_control_a_checkout_whose_head_cannot_be_read_is_asked_each_time() -> None:
    bench, _ = edited_bench()
    bench.commit = None
    asked = [bench.owed_now(), bench.owed_now()]
    assert len(bench.statuses()) == len(asked)


def test_control_a_card_reading_not_ready_while_an_item_is_being_edited_owes_nothing() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.READY: False})
    bench.in_flight = {bench.repo: [generated.lowercase_token()]}
    assert bench.owed_now() == []


def test_control_a_ready_card_while_only_another_repo_is_being_edited_owes_nothing() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.READY: True})
    bench.in_flight = {generated.repo_name(): [generated.lowercase_token()]}
    assert bench.owed_now() == []


def test_must_owe_a_card_that_does_not_show_this_sessions_running_gate() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_RUNNING, None)
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    expected = card_owed.RUNNING_UNSHOWN_LINE.format(key=bench.repo, refresh=bench.refresh())
    assert bench.owed_now() == [expected]


def test_control_a_card_not_showing_a_running_gate_whose_process_is_gone_owes_nothing() -> None:
    bench = Bench()
    bench.gone = True
    bench.record(gate_status.VERDICT_RUNNING, None)
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    assert bench.owed_now() == []


def test_control_a_card_showing_the_running_gate_owes_nothing_until_it_finishes() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_RUNNING, None)
    bench.card(
        gate_status.VERDICT_PASSED,
        generated.lowercase_token(),
        extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING},
    )
    assert bench.owed_now() == []


def test_must_owe_a_card_showing_a_gate_running_whose_process_is_gone() -> None:
    bench = Bench()
    bench.gone = True
    bench.record(gate_status.VERDICT_RUNNING, None)
    bench.card(
        gate_status.VERDICT_PASSED,
        generated.lowercase_token(),
        extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING},
    )
    assert bench.owed_now() == [card_owed.NOT_THERE_LINE.format(key=bench.repo, refresh=bench.refresh())]


def test_must_owe_nothing_for_a_relaunch_starting_over_the_stopped_gates_gone_run() -> None:
    bench = Bench()
    bench.gone = True
    bench.launch = [generated.lowercase_token()]
    bench.record(gate_status.VERDICT_RUNNING, None)
    bench.card(
        gate_status.VERDICT_PASSED,
        generated.lowercase_token(),
        extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING},
    )
    assert bench.owed_now() == []


def test_control_a_card_showing_a_stopped_gate_over_its_gone_run_owes_nothing() -> None:
    bench = Bench()
    bench.gone = True
    bench.record(gate_status.VERDICT_RUNNING, None)
    bench.card(
        gate_status.VERDICT_PASSED,
        generated.lowercase_token(),
        extra={parking_lot_commits.GATESTATE: gate_status.STOPPED},
    )
    assert bench.owed_now() == []


def test_must_owe_a_card_showing_a_gate_starting_whose_launch_never_ran() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(
        gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING}
    )
    assert bench.owed_now() == [card_owed.NOT_THERE_LINE.format(key=bench.repo, refresh=bench.refresh())]


def test_must_owe_nothing_for_a_card_whose_gate_is_still_in_its_startup() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.launch = [generated.lowercase_token()]
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(
        gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING}
    )
    assert bench.owed_now() == []


def test_must_look_for_the_starting_gate_on_the_cards_own_checkout() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(
        gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING}
    )
    bench.owed_now()
    assert (bench.starting.__name__, bench.session, bench.checkout) in bench.asked


def test_must_owe_nothing_for_a_starting_card_over_no_record() -> None:
    bench = Bench()
    bench.launch = [generated.lowercase_token()]
    bench.card(None, None, extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING})
    assert bench.owed_now() == []


def test_must_judge_a_launch_that_lands_after_the_memo_judged_none_running() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    watched = bench.watched()
    bench.files.write_text(watched, generated.text())
    bench.watch = [watched]
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(
        gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING}
    )
    bench.owed()
    bench.launch = [generated.lowercase_token()]
    bench.files.write_text(watched, generated.text())
    assert bench.owed() == []


def test_control_the_memo_holds_its_answer_while_the_watched_transcript_is_unchanged() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    watched = bench.watched()
    bench.files.write_text(watched, generated.text())
    bench.watch = [watched]
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(
        gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING}
    )
    bench.owed()
    bench.launch = [generated.lowercase_token()]
    assert bench.owed() == [card_owed.NOT_THERE_LINE.format(key=bench.repo, refresh=bench.refresh())]


def test_must_answer_from_the_memo_while_nothing_it_reads_changed() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    bench.owed()
    before = list(bench.asked)
    bench.owed()
    assert bench.asked == before


def test_control_a_new_verdict_on_the_record_is_judged_through_the_memo() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    bench.owed()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    assert bench.owed() == [stale_line(bench)]


def test_must_judge_again_once_the_memo_is_as_old_as_its_window() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    bench.owed()
    before = list(bench.asked)
    bench.now = bench.now + card_owed.MEMO_SECONDS
    bench.owed()
    assert bench.asked != before


def test_control_a_memo_inside_its_window_still_answers() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    bench.owed()
    before = list(bench.asked)
    bench.now = bench.now + generated.natural_below(card_owed.MEMO_SECONDS)
    bench.owed()
    assert bench.asked == before


def test_must_keep_the_memo_under_the_account_root_with_what_it_found() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    found = bench.owed()
    path = os.path.join(bench.account_root, card_owed.MEMO_FOLDER, bench.session + session_home.JSON_SUFFIX)
    assert json.loads(bench.files.read_text(path))[card_owed.MEMO_OWED] == [messages.as_data(line) for line in found]


def test_must_answer_from_the_memo_with_the_messages_it_found() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    found = bench.owed()
    assert [messages.as_data(line) for line in bench.owed()] == [messages.as_data(line) for line in found]


def test_control_a_memo_line_naming_no_message_is_judged_again() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.owed()
    path = os.path.join(bench.account_root, card_owed.MEMO_FOLDER, bench.session + session_home.JSON_SUFFIX)
    memo = json.loads(bench.files.read_text(path))
    unknown = {messages.DATA_KEY: generated.lowercase_token(), messages.DATA_VALUES: {}}
    bench.files.write_text(path, json.dumps({**memo, card_owed.MEMO_OWED: [unknown]}))
    before = list(bench.asked)
    bench.owed()
    assert bench.asked != before


def test_must_never_parse_an_unchanged_record_twice() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    bench.owed_now()
    bench.owed_now()
    assert bench.reads() == [picks.first(bench.reads())]


def test_must_reread_a_record_whose_seen_cache_lacks_a_field_it_now_reads() -> None:
    bench, pid = Bench(), generated.number()
    bench.record(gate_status.VERDICT_RUNNING, None, extra={gate_status.PID: pid})
    seen = bench.seen(
        **{
            gate_status.COMPLETEDAT: None,
            gate_status.FIELD_VERDICT: gate_status.VERDICT_RUNNING,
            gate_status.SESSION: bench.session,
        }
    )
    finish = card_owed.record_finish(bench.repo, bench.checkout, seen, bench.cards())
    assert (finish or {}).get(gate_status.PID) == pid


def test_control_a_seen_cache_holding_every_field_answers_without_the_record() -> None:
    bench, cached = Bench(), generated.number()
    bench.record(gate_status.VERDICT_RUNNING, None, extra={gate_status.PID: cached + generated.number()})
    seen = bench.seen(
        **{
            gate_status.COMPLETEDAT: None,
            gate_status.FIELD_VERDICT: gate_status.VERDICT_RUNNING,
            gate_status.SESSION: bench.session,
            gate_status.PID: cached,
            gate_status.MACHINE: generated.host(),
        }
    )
    finish = card_owed.record_finish(bench.repo, bench.checkout, seen, bench.cards())
    assert ((finish or {}).get(gate_status.PID), bench.reads()) == (cached, [])


def test_must_reread_a_record_whose_seen_cache_holds_another_stamp() -> None:
    bench, cached = Bench(), generated.number()
    current = cached + generated.number()
    bench.record(gate_status.VERDICT_RUNNING, None, extra={gate_status.PID: current})
    seen = bench.seen(
        **{
            gate_status.COMPLETEDAT: None,
            gate_status.FIELD_VERDICT: gate_status.VERDICT_RUNNING,
            gate_status.SESSION: bench.session,
            gate_status.PID: cached,
            gate_status.MACHINE: generated.host(),
        }
    )
    bench.record(
        gate_status.VERDICT_RUNNING, None, extra={gate_status.PID: current, gate_status.MACHINE: generated.host()}
    )
    finish = card_owed.record_finish(bench.repo, bench.checkout, seen, bench.cards())
    assert (finish or {}).get(gate_status.PID) == current


def test_must_owe_a_waiting_session_this_sessions_newest_verdict() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    waiter = bench.waiter()
    assert bench.owed_now() == [bench.verdict_line(waiter, completed)]


def test_must_owe_every_session_queued_before_the_run_finished_and_not_only_the_first() -> None:
    bench, joined = Bench(), card_bench.moment()
    completed = card_bench.later(joined).isoformat()
    bench.passed(completed)
    waiters = [bench.runs(generated.session_id()) for _ in range(generated.count())]
    entries = [
        {card_owed.QUEUE_SESSION: waiter, claude_temp.GATE_QUEUE_JOINED_AT: joined.isoformat()} for waiter in waiters
    ]
    bench.files.write_text(os.path.join(bench.slot_root, card_owed.GATE_QUEUE_FILE), json.dumps(entries))
    assert bench.owed_now() == [bench.verdict_line(waiter, completed) for waiter in sorted(waiters)]


def test_must_owe_a_queued_session_whose_join_time_is_unread() -> None:
    bench, completed = Bench(), card_bench.moment().isoformat()
    bench.passed(completed)
    waiter = bench.queued()
    assert bench.owed_now() == [bench.verdict_line(waiter, completed)]


def test_control_a_session_queued_after_the_run_finished_is_owed_nothing() -> None:
    bench, finished = Bench(), card_bench.moment()
    bench.passed(finished.isoformat())
    bench.queued(card_bench.later(finished))
    assert bench.owed_now() == []


def test_control_a_queued_session_already_told_is_owed_nothing() -> None:
    bench, joined = Bench(), card_bench.moment()
    completed = card_bench.later(joined).isoformat()
    bench.passed(completed)
    bench.told({bench.queued(joined): completed})
    assert bench.owed_now() == []


def test_control_this_sessions_own_queue_entry_is_owed_nothing() -> None:
    bench, joined = Bench(), card_bench.moment()
    bench.passed(card_bench.later(joined).isoformat())
    bench.queue(bench.runs(bench.session), bench.repo, joined)
    assert bench.owed_now() == []


def test_must_owe_a_session_whose_last_stop_queued_behind_this_one() -> None:
    bench, stopped = Bench(), card_bench.moment()
    completed = card_bench.later(stopped).isoformat()
    bench.passed(completed)
    waiter = bench.stopped(stopped)
    assert bench.owed_now() == [bench.verdict_line(waiter, completed)]


def test_control_a_session_whose_last_stop_queued_behind_another_is_owed_nothing() -> None:
    bench, stopped = Bench(), card_bench.moment()
    bench.passed(card_bench.later(stopped).isoformat())
    bench.stopped(stopped, peer=generated.session_id())
    assert bench.owed_now() == []


def test_control_a_session_that_stopped_after_the_run_finished_is_owed_nothing() -> None:
    bench, finished = Bench(), card_bench.moment()
    bench.passed(finished.isoformat())
    bench.stopped(card_bench.later(finished))
    assert bench.owed_now() == []


def test_must_owe_a_session_that_stopped_before_the_run_finished_and_again_after_it() -> None:
    bench, stopped = Bench(), card_bench.moment()
    finished = card_bench.later(stopped)
    bench.passed(finished.isoformat())
    waiter = bench.stopped(stopped)
    bench.stops(waiter, card_bench.later(finished), generated.session_id(), bench.session)
    assert bench.owed_now() == [bench.verdict_line(waiter, finished.isoformat())]


def test_control_a_session_that_first_named_this_one_after_the_run_finished_is_owed_nothing() -> None:
    bench, stopped = Bench(), card_bench.moment()
    finished, another = card_bench.later(stopped), generated.session_id()
    bench.passed(finished.isoformat())
    waiter = bench.stopped(stopped, peer=another)
    bench.stops(waiter, card_bench.later(finished), another, bench.session)
    assert bench.owed_now() == []


def test_must_drop_the_wait_of_a_session_whose_next_stop_names_nobody() -> None:
    bench, stopped = Bench(), card_bench.moment()
    bench.passed(card_bench.later(stopped).isoformat())
    card_owed.note_stop(bench.stopped(stopped), [], bench.cards())
    assert bench.owed_now() == []


def test_control_a_stop_naming_nobody_with_no_wait_kept_writes_nothing() -> None:
    bench = Bench()
    card_owed.note_stop(generated.session_id(), [], bench.cards())
    assert bench.files.file_paths() == set()


def test_control_a_waiting_session_that_no_longer_runs_is_owed_nothing() -> None:
    bench, joined = Bench(), card_bench.moment()
    bench.passed(card_bench.later(joined).isoformat())
    bench.queued(joined)
    bench.running = {}
    assert bench.owed_now() == []


def test_control_a_session_nobody_waits_on_asks_for_no_address() -> None:
    bench = Bench()
    bench.passed(card_bench.moment().isoformat())
    bench.owed_now()
    assert (bench.addresses.__name__, bench.session) not in bench.asked


def test_must_judge_a_session_that_queued_since_the_memo_was_written() -> None:
    bench, joined = Bench(), card_bench.moment()
    completed = card_bench.later(joined).isoformat()
    bench.passed(completed)
    before = bench.owed()
    waiter = bench.queued(joined)
    assert (before, bench.owed()) == ([], [bench.verdict_line(waiter, completed)])


def test_must_judge_a_session_that_stopped_since_the_memo_was_written() -> None:
    bench, stopped = Bench(), card_bench.moment()
    completed = card_bench.later(stopped).isoformat()
    bench.now = stopped.timestamp()
    bench.passed(completed)
    before = bench.owed()
    waiter = bench.stopped(stopped)
    assert (before, bench.owed()) == ([], [bench.verdict_line(waiter, completed)])


def test_control_a_waiting_session_already_told_owes_nothing() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    bench.told({bench.waiter(): completed})
    assert bench.owed_now() == []


def test_must_owe_a_waiting_session_told_only_an_older_verdict() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    waiter = bench.waiter()
    bench.told({waiter: generated.lowercase_token()})
    assert bench.owed_now() == [bench.verdict_line(waiter, completed)]


def test_control_a_waiting_session_with_no_verdict_of_this_session_owes_nothing() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed, session=generated.session_id())
    bench.card(None, None)
    bench.waiter()
    assert bench.owed_now() == []


def test_must_drop_a_waiter_older_than_the_peer_wait_budget() -> None:
    bench = Bench()
    bench.waiter(at=bench.now - narrowed(bench.budget, float) - generated.number())
    assert card_owed.waiters_of(bench.session, bench.cards()) == []


def test_control_a_waiter_as_old_as_the_budget_is_kept() -> None:
    bench = Bench()
    waiter = bench.waiter(at=bench.now - narrowed(bench.budget, float))
    assert card_owed.waiters_of(bench.session, bench.cards()) == [waiter]


def test_control_a_waiter_on_another_session_is_not_this_ones() -> None:
    bench = Bench()
    bench.waiter(peer=generated.session_id())
    assert card_owed.waiters_of(bench.session, bench.cards()) == []


def test_must_measure_no_waiter_with_no_peer_wait_budget() -> None:
    bench = Bench()
    bench.waiter()
    bench.budget = None
    assert card_owed.waiters_of(bench.session, bench.cards()) == []


def test_must_register_a_wait_with_its_peer_files_and_moment() -> None:
    bench, waiter, peer, named = Bench(), generated.session_id(), generated.session_id(), generated.lowercase_token()
    card_owed.register_wait(waiter, peer, [named], bench.cards())
    expected = {card_owed.WAIT_PEER: peer, card_owed.WAIT_FILES: [named], card_owed.WAIT_AT: bench.now}
    assert bench.wait_rows() == {waiter: expected}


def test_must_drop_a_cleared_waiter() -> None:
    bench, waiter = Bench(), generated.session_id()
    card_owed.register_wait(waiter, bench.session, [generated.lowercase_token()], bench.cards())
    card_owed.clear_wait(waiter, bench.cards())
    assert bench.wait_rows() == {}


def test_control_clearing_a_waiter_with_no_row_writes_nothing() -> None:
    bench = Bench()
    card_owed.clear_wait(generated.session_id(), bench.cards())
    assert not bench.files.exists(os.path.join(bench.slot_root, card_owed.WAITERS_FILE))


def test_must_record_a_write_the_folder_refuses() -> None:
    bench = Bench(RefusingFolders())
    card_owed.register_wait(generated.session_id(), bench.session, [generated.lowercase_token()], bench.cards())
    assert isinstance(picks.first(bench.errors), NotADirectoryError)


def test_must_owe_an_item_for_this_sessions_red_gate_when_none_is_open() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_FAILED, completed)
    bench.card(gate_status.VERDICT_FAILED, completed)
    assert bench.owed_now() == [
        card_owed.RED_LINE.format(repo=bench.repo, verdict=gate_status.VERDICT_FAILED, at=completed)
    ]


def test_must_owe_only_the_landed_fold_once_a_red_gates_change_has_landed() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_FAILED, completed)
    bench.card(gate_status.VERDICT_FAILED, completed)
    bench.dirty = []
    assert bench.owed_now() == [card_owed.LANDED_LINE.format(key=bench.repo, repo=bench.repo)]


def test_control_a_red_gate_whose_change_is_set_aside_still_owes_its_item() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_FAILED, completed)
    bench.card(gate_status.VERDICT_FAILED, completed)
    bench.dirty = []
    bench.stashed = {(bench.checkout, bench.session)}
    red = card_owed.RED_LINE.format(repo=bench.repo, verdict=gate_status.VERDICT_FAILED, at=completed)
    assert red in bench.owed_now()


def test_control_a_red_gate_with_an_open_item_of_its_repo_owes_nothing() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_FAILED, completed)
    bench.card(gate_status.VERDICT_FAILED, completed)
    bench.open_repos = {bench.repo}
    assert bench.owed_now() == []


def test_control_an_open_item_of_another_repo_leaves_the_red_step_owed() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_FAILED, completed)
    bench.card(gate_status.VERDICT_FAILED, completed)
    bench.open_repos = {generated.repo_name()}
    assert bench.owed_now() == [
        card_owed.RED_LINE.format(repo=bench.repo, verdict=gate_status.VERDICT_FAILED, at=completed)
    ]


def test_control_another_sessions_red_gate_owes_this_session_nothing() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_FAILED, completed, session=generated.session_id())
    bench.card(None, None)
    assert bench.owed_now() == []


def test_must_owe_no_item_for_a_red_gate_whose_fix_was_finished_after_it() -> None:
    bench, finished = Bench(), card_bench.moment()
    bench.record(gate_status.VERDICT_FAILED, finished.isoformat())
    bench.card(gate_status.VERDICT_FAILED, finished.isoformat())
    bench.finished_fix(card_bench.later(finished))
    assert bench.owed_now() == []


def test_control_a_red_gate_newer_than_every_finished_fix_owes_an_item() -> None:
    bench, fixed = Bench(), card_bench.moment()
    finished = card_bench.later(fixed).isoformat()
    bench.record(gate_status.VERDICT_FAILED, finished)
    bench.card(gate_status.VERDICT_FAILED, finished)
    bench.finished_fix(fixed)
    assert bench.owed_now() == [
        card_owed.RED_LINE.format(repo=bench.repo, verdict=gate_status.VERDICT_FAILED, at=finished)
    ]


def test_control_a_fix_finished_at_the_red_gates_own_moment_owes_an_item() -> None:
    bench, finished = Bench(), card_bench.moment()
    bench.record(gate_status.VERDICT_FAILED, finished.isoformat())
    bench.card(gate_status.VERDICT_FAILED, finished.isoformat())
    bench.finished_fix(finished)
    expected = card_owed.RED_LINE.format(repo=bench.repo, verdict=gate_status.VERDICT_FAILED, at=finished.isoformat())
    assert bench.owed_now() == [expected]


def test_must_owe_a_rerun_not_an_item_for_a_drifted_gate() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_DRIFTED, completed)
    bench.card(gate_status.VERDICT_DRIFTED, completed)
    assert bench.owed_now() == [card_owed.DRIFTED_LINE.format(repo=bench.repo, at=completed)]


def test_must_owe_nothing_for_a_drifted_gate_whose_rerun_is_queued() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_DRIFTED, completed)
    bench.card(gate_status.VERDICT_DRIFTED, completed)
    bench.queue(bench.session.upper(), bench.repo.upper())
    assert bench.owed_now() == []


def test_control_a_drifted_gate_queued_for_another_repo_still_owes_its_rerun() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_DRIFTED, completed)
    bench.card(gate_status.VERDICT_DRIFTED, completed)
    bench.queue(bench.session, generated.repo_name())
    assert bench.owed_now() == [card_owed.DRIFTED_LINE.format(repo=bench.repo, at=completed)]


def test_control_a_drifted_gate_queued_by_another_session_still_owes_its_rerun() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_DRIFTED, completed)
    bench.card(gate_status.VERDICT_DRIFTED, completed)
    bench.queue(generated.session_id(), bench.repo)
    assert bench.owed_now() == [card_owed.DRIFTED_LINE.format(repo=bench.repo, at=completed)]


def test_must_owe_nothing_for_a_drifted_gate_whose_rerun_has_left_the_queue_and_is_starting() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_DRIFTED, completed)
    bench.card(gate_status.VERDICT_DRIFTED, completed)
    bench.launch = [generated.lowercase_token()]
    assert bench.owed_now() == []


def test_must_owe_no_rerun_for_a_drifted_gate_whose_card_shows_the_rerun_running() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_DRIFTED, completed)
    bench.card(
        gate_status.VERDICT_DRIFTED, completed, extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING}
    )
    assert card_owed.DRIFTED_LINE.format(repo=bench.repo, at=completed) not in bench.owed_now()


def test_must_watch_the_launch_transcript_while_a_drifted_gate_owes_its_rerun() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    watched: list[str] = []
    bench.record(gate_status.VERDICT_DRIFTED, completed)
    bench.card(gate_status.VERDICT_DRIFTED, completed)
    bench.watch = [generated.lowercase_token()]
    card_owed.owed_now(bench.session, watched, bench.cards())
    assert watched == bench.watch


def test_must_name_this_sessions_newest_verdict_with_its_repo() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    expected = {
        gate_status.COMPLETEDAT: completed,
        gate_status.FIELD_VERDICT: gate_status.VERDICT_PASSED,
        gate_status.SESSION: bench.session,
        gate_status.PID: None,
        gate_status.MACHINE: None,
        card_owed.NEWEST_REPO: bench.repo,
        card_owed.CHECKOUT: bench.checkout,
    }
    assert card_owed.newest_own_verdict(bench.session, bench.cards()) == expected


def test_control_another_sessions_verdict_is_no_newest_verdict_of_this_one() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed, session=generated.session_id())
    bench.card(gate_status.VERDICT_PASSED, completed)
    assert card_owed.newest_own_verdict(bench.session, bench.cards()) is None


def test_must_owe_a_ready_card_an_edit_followed_even_while_items_are_edited() -> None:
    bench, completed, written = Bench(), generated.lowercase_token(), card_bench.moment()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(
        gate_status.VERDICT_PASSED,
        completed,
        extra={parking_lot_commits.READY: True, parking_lot_commits.WRITTEN_AT: written.isoformat()},
    )
    bench.edited(card_bench.later(written))
    bench.in_flight = {bench.repo: [generated.lowercase_token()]}
    assert bench.owed_now() == [card_owed.EDITED_LINE.format(key=bench.repo, repo=bench.repo)]


def test_control_an_edit_before_the_ready_card_was_written_owes_nothing() -> None:
    bench, completed, edited = Bench(), generated.lowercase_token(), card_bench.moment()
    bench.record(gate_status.VERDICT_PASSED, completed)
    written = card_bench.later(edited).isoformat()
    bench.card(
        gate_status.VERDICT_PASSED,
        completed,
        extra={parking_lot_commits.READY: True, parking_lot_commits.WRITTEN_AT: written},
    )
    bench.edited(edited)
    assert bench.owed_now() == []


def test_control_an_edit_after_a_card_that_read_not_ready_owes_nothing() -> None:
    bench, completed, written = Bench(), generated.lowercase_token(), card_bench.moment()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(
        gate_status.VERDICT_PASSED,
        completed,
        extra={parking_lot_commits.READY: False, parking_lot_commits.WRITTEN_AT: written.isoformat()},
    )
    bench.edited(card_bench.later(written))
    assert bench.owed_now() == []


def test_must_name_the_checkout_of_each_card_the_owed_lines_name() -> None:
    bench = Bench()
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    assert card_owed.owed_checkouts(bench.owed_now()) == [bench.checkout]


def test_must_name_no_checkout_for_a_waiters_verdict_debt_so_it_holds_work_everywhere() -> None:
    bench = Bench()
    bench.passed(generated.lowercase_token())
    bench.waiter()
    assert card_owed.owed_checkouts(bench.owed_now()) is None


def test_must_name_the_gated_checkout_for_a_drifted_gates_rerun() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.record(gate_status.VERDICT_DRIFTED, completed)
    bench.card(gate_status.VERDICT_DRIFTED, completed)
    assert card_owed.owed_checkouts(bench.owed_now()) == [bench.checkout]


def test_control_a_line_naming_no_checkout_names_no_checkouts() -> None:
    assert card_owed.owed_checkouts([messages.Text(generated.lowercase_token())]) is None


def test_must_refuse_a_gate_launch_until_the_published_card_shows_it_starting() -> None:
    bench, completed = Bench(), generated.lowercase_token()
    bench.card(gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.READY: True})
    expected = card_owed.LAUNCH_REFUSAL.format(key=bench.repo, repo=bench.repo, checkout=bench.checkout)
    assert card_owed.launch_unshown(bench.session, bench.checkout, bench.cards()) == expected


def test_control_a_gate_launch_runs_once_the_published_card_shows_it_starting() -> None:
    bench = Bench()
    bench.card(
        gate_status.VERDICT_PASSED,
        generated.lowercase_token(),
        extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING},
    )
    assert card_owed.launch_unshown(bench.session, bench.checkout, bench.cards()) is None


def test_must_refuse_a_gate_launch_while_its_starting_card_is_written_but_unpublished() -> None:
    bench = Bench()
    bench.card(
        gate_status.VERDICT_PASSED,
        generated.lowercase_token(),
        published=False,
        extra={parking_lot_commits.GATESTATE: gate_status.VERDICT_RUNNING},
    )
    expected = card_owed.LAUNCH_REFUSAL.format(key=bench.repo, repo=bench.repo, checkout=bench.checkout)
    assert card_owed.launch_unshown(bench.session, bench.checkout, bench.cards()) == expected


def test_must_refuse_a_gate_launch_on_the_cards_checkout_spelled_with_a_trailing_separator() -> None:
    bench = Bench()
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token(), extra={parking_lot_commits.READY: True})
    expected = card_owed.LAUNCH_REFUSAL.format(key=bench.repo, repo=bench.repo, checkout=bench.checkout)
    assert card_owed.launch_unshown(bench.session, bench.checkout + os.sep, bench.cards()) == expected


def test_control_a_gate_launch_on_a_checkout_with_no_card_runs() -> None:
    bench = Bench()
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token(), extra={parking_lot_commits.READY: True})
    other = os.path.join(bench.root, generated.lowercase_token())
    assert card_owed.launch_unshown(bench.session, other, bench.cards()) is None


def test_must_refuse_an_edit_into_a_checkout_whose_card_reads_ready() -> None:
    bench = Bench()
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token(), extra={parking_lot_commits.READY: True})
    path = os.path.join(bench.checkout, generated.lowercase_token())
    expected = card_owed.EDIT_REFUSAL.format(key=bench.repo, repo=bench.repo, checkout=bench.checkout)
    assert card_owed.edit_unshown(bench.session, path, bench.cards()) == expected


def test_control_an_edit_into_a_checkout_whose_card_reads_not_ready_runs() -> None:
    bench = Bench()
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token(), extra={parking_lot_commits.READY: False})
    path = os.path.join(bench.checkout, generated.lowercase_token())
    assert card_owed.edit_unshown(bench.session, path, bench.cards()) is None


def test_control_an_edit_into_a_sibling_sharing_the_checkouts_name_runs() -> None:
    bench = Bench()
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token(), extra={parking_lot_commits.READY: True})
    path = os.path.join(bench.checkout + generated.lowercase_token(), generated.lowercase_token())
    assert card_owed.edit_unshown(bench.session, path, bench.cards()) is None


def test_must_read_a_full_gate_launch_as_its_checkout() -> None:
    bench = Bench()
    assert card_owed.launch_checkout(launch(bench)) == bench.checkout


def test_control_a_probe_launch_names_no_checkout() -> None:
    bench = Bench()
    probe = launch(bench) + " " + gate_cadence_check.ONLY_OPTION + " " + generated.lowercase_token()
    assert card_owed.launch_checkout(probe) is None


def test_control_another_script_names_no_checkout() -> None:
    bench = Bench()
    script = pwsh_args.FILE_COMMAND.format(os.path.join(bench.checkout, generated.lowercase_token()))
    assert card_owed.launch_checkout(script) is None


def launched(bench: Bench, command: str, response: object) -> dict[str, Any]:
    return {
        protocol.TOOL_NAME: protocol.POWERSHELL,
        protocol.SESSION_ID: bench.session,
        protocol.TOOL_INPUT: {protocol.COMMAND: command},
        protocol.TOOL_RESPONSE: response,
    }


def backgrounded(output: str) -> dict[str, Any]:
    return {protocol.BACKGROUND_TASK_ID: generated.lowercase_token(), protocol.BACKGROUND_OUTPUT_PATH: output}


def launch_row(command: str, output: str) -> dict[str, Any]:
    return {
        protocol.COMMAND: command,
        gate_cadence_check.STATE: gate_cadence_check.BACKGROUND,
        gate_cadence_check.OUTPUT_FILE: output,
    }


def launches(bench: Bench) -> Any:
    path = card_owed.launches_path(bench.session, bench.account_root)
    return json.loads(bench.files.read_text(path)) if bench.files.exists(path) else None


def test_must_record_a_background_gate_launch_under_its_checkout_with_its_output_file() -> None:
    bench, output = Bench(), generated.lowercase_token()
    card_owed.record_launch(launched(bench, launch(bench), backgrounded(output)), bench.cards())
    assert launches(bench) == {card_owed.checkout_key(bench.checkout): launch_row(launch(bench), output)}


def test_must_keep_only_the_newest_launch_of_a_checkout() -> None:
    bench, first, second = Bench(), generated.lowercase_token(), generated.lowercase_token()
    card_owed.record_launch(launched(bench, launch(bench), backgrounded(first)), bench.cards())
    card_owed.record_launch(launched(bench, launch(bench), backgrounded(second)), bench.cards())
    assert launches(bench) == {card_owed.checkout_key(bench.checkout): launch_row(launch(bench), second)}


def test_control_a_probe_launch_records_nothing() -> None:
    bench = Bench()
    probe = launch(bench) + " " + gate_cadence_check.ONLY_OPTION + " " + generated.lowercase_token()
    card_owed.record_launch(launched(bench, probe, backgrounded(generated.lowercase_token())), bench.cards())
    assert launches(bench) is None


def test_control_a_foreground_launch_records_nothing() -> None:
    bench = Bench()
    card_owed.record_launch(launched(bench, launch(bench), {protocol.STDOUT: generated.text()}), bench.cards())
    assert launches(bench) is None


def test_control_a_launch_with_no_session_records_nothing() -> None:
    bench = Bench()
    payload = {**launched(bench, launch(bench), backgrounded(generated.lowercase_token())), protocol.SESSION_ID: None}
    card_owed.record_launch(payload, bench.cards())
    assert bench.files.texts == {}


def test_must_watch_the_launch_marker_and_never_the_transcript() -> None:
    adapters, session = fake_adapters(), generated.session_id()
    expected = card_owed.launches_path(session, claude_temp.account_root_of(adapters))
    assert card_owed.live_launch_watch(session, adapters=adapters) == [expected]


def test_must_learn_a_launch_from_the_marker_alone() -> None:
    files, session = RecordedFiles(), generated.session_id()
    adapters = fake_adapters(files)
    marker = card_owed.launches_path(session, claude_temp.account_root_of(adapters))
    checkout = os.path.join(generated.lowercase_token(), generated.lowercase_token())
    command = pwsh_args.FILE_COMMAND.format(os.path.join(checkout, workspace_names.GATE_PS1))
    files.write_text(marker, json.dumps({checkout: launch_row(command, generated.lowercase_token())}))
    card_owed.live_starting(session, checkout, adapters=adapters)
    assert files.loads == [marker]


def marker_reads(written_at: float) -> tuple[card_owed.MarkerLaunches, dict[str, Any], float]:
    bench, output, stale = Bench(), generated.lowercase_token(), float(generated.number())
    bench.files.write_text(output, generated.text())
    bench.files.stamps[os.path.normpath(output)] = written_at
    return card_owed.MarkerLaunches(bench.files, stale), launch_row(launch(bench), output), stale


def test_must_read_a_launch_whose_output_was_written_within_the_stale_window_as_live() -> None:
    written_at = float(generated.number())
    reads, row, stale = marker_reads(written_at)
    assert reads.is_live(row, written_at + stale) is True


def test_control_a_launch_whose_output_went_quiet_past_the_window_is_not_live() -> None:
    written_at = float(generated.number())
    reads, row, stale = marker_reads(written_at)
    assert reads.is_live(row, written_at + stale + generated.number()) is False


def test_control_a_launch_whose_output_is_gone_is_not_live() -> None:
    reads, row, _ = marker_reads(float(generated.number()))
    row[gate_cadence_check.OUTPUT_FILE] = generated.lowercase_token()
    assert reads.is_live(row, float(generated.number())) is False


def test_control_no_marker_names_no_launch() -> None:
    adapters = fake_adapters()
    checkout = os.path.join(generated.lowercase_token(), generated.lowercase_token())
    assert card_owed.live_starting(generated.session_id(), checkout, adapters=adapters) == []


def test_must_stamp_a_card_published_at_the_moment_it_was_written() -> None:
    bench, written = Bench(), generated.lowercase_token()
    card_owed.stamp_published(bench.session, bench.repo, written, bench.cards())
    assert bench.files.read_text(bench.card_path() + card_owed.PUBLISHED_SUFFIX) == written


def test_control_a_card_with_no_written_moment_stamps_nothing() -> None:
    bench = Bench()
    card_owed.stamp_published(bench.session, bench.repo, None, bench.cards())
    assert not bench.files.exists(bench.card_path() + card_owed.PUBLISHED_SUFFIX)


def test_must_stamp_told_the_waiter_whose_registered_socket_the_recipient_names() -> None:
    bench, socket, completed = Bench(), generated.lowercase_token(), generated.lowercase_token()
    transcript = bench.transcript()
    waiter = bench.waiter()
    bench.registry(transcript, waiter, socket)
    card_owed.stamp_told(bench.session, socket.upper(), transcript, completed, bench.cards())
    assert bench.told_rows() == {waiter: completed}


def test_control_a_recipient_naming_another_sessions_socket_tells_no_waiter() -> None:
    bench, socket = Bench(), generated.lowercase_token()
    transcript = bench.transcript()
    bench.waiter()
    bench.registry(transcript, generated.session_id(), socket)
    card_owed.stamp_told(bench.session, socket, transcript, generated.lowercase_token(), bench.cards())
    assert bench.told_rows() == {}


def test_must_stamp_told_a_queued_session_so_one_message_pays_its_debt() -> None:
    bench, joined, socket = Bench(), card_bench.moment(), generated.lowercase_token()
    completed, transcript = card_bench.later(joined).isoformat(), bench.transcript()
    bench.passed(completed)
    bench.registry(transcript, bench.queued(joined), socket)
    card_owed.stamp_told(bench.session, socket, transcript, completed, bench.cards())
    assert bench.owed_now() == []


def test_must_leave_the_second_queued_session_owed_once_only_the_first_is_told() -> None:
    bench, joined, socket = Bench(), card_bench.moment(), generated.lowercase_token()
    completed, transcript = card_bench.later(joined).isoformat(), bench.transcript()
    bench.passed(completed)
    second = bench.stopped(joined)
    bench.registry(transcript, bench.queued(joined), socket)
    bench.registry(transcript, second, generated.lowercase_token())
    card_owed.stamp_told(bench.session, socket, transcript, completed, bench.cards())
    assert bench.owed_now() == [bench.verdict_line(second, completed)]


class Launches:
    def __init__(self, live: bool = True) -> None:
        self.live = live
        self.asked: list[tuple[dict[str, Any], float]] = []

    def __getattr__(self, name: str) -> Any:
        if name.isupper():
            return getattr(gate_cadence_check, name)
        raise AttributeError(name)

    def is_live(self, gate: dict[str, Any], now: float) -> bool:
        self.asked.append((gate, now))
        return self.live

    def gate(self, command: str, state: str | None = None) -> dict[str, Any]:
        return {
            protocol.COMMAND: command,
            gate_cadence_check.STATE: state or gate_cadence_check.BACKGROUND,
            gate_cadence_check.OUTPUT_FILE: generated.lowercase_token(),
        }


def test_must_name_the_output_of_a_live_background_launch_on_the_checkout() -> None:
    bench, reads = Bench(), Launches()
    gate = reads.gate(launch(bench))
    started = card_owed.started_on([gate], bench.checkout, bench.now, reads)
    assert started == [gate[gate_cadence_check.OUTPUT_FILE]]


def test_must_ask_whether_the_launch_is_live_at_the_moment_handed_in() -> None:
    bench, reads = Bench(), Launches()
    gate = reads.gate(launch(bench))
    card_owed.started_on([gate], bench.checkout, bench.now, reads)
    assert reads.asked == [(gate, bench.now)]


def test_control_a_launch_no_longer_live_names_nothing() -> None:
    bench, reads = Bench(), Launches(live=False)
    assert card_owed.started_on([reads.gate(launch(bench))], bench.checkout, bench.now, reads) == []


def test_control_a_launch_in_another_state_names_nothing() -> None:
    bench, reads = Bench(), Launches()
    gate = reads.gate(launch(bench), state=generated.lowercase_token())
    assert card_owed.started_on([gate], bench.checkout, bench.now, reads) == []


def test_control_a_launch_on_another_checkout_names_nothing() -> None:
    bench, reads = Bench(), Launches()
    other = pwsh_args.FILE_COMMAND.format(os.path.join(generated.lowercase_token(), workspace_names.GATE_PS1))
    assert card_owed.started_on([reads.gate(other)], bench.checkout, bench.now, reads) == []


def test_must_match_the_checkout_spelled_with_a_trailing_separator() -> None:
    bench, reads = Bench(), Launches()
    gate = reads.gate(launch(bench))
    started = card_owed.started_on([gate], bench.checkout + os.sep, bench.now, reads)
    assert started == [gate[gate_cadence_check.OUTPUT_FILE]]


def test_control_a_command_launching_no_gate_names_nothing() -> None:
    bench, reads = Bench(), Launches()
    assert card_owed.started_on([reads.gate(generated.text())], bench.checkout, bench.now, reads) == []


def test_must_name_only_the_first_live_launch_on_the_checkout() -> None:
    bench, reads = Bench(), Launches()
    first, second = reads.gate(launch(bench)), reads.gate(launch(bench))
    started = card_owed.started_on([first, second], bench.checkout, bench.now, reads)
    assert started == [first[gate_cadence_check.OUTPUT_FILE]]
