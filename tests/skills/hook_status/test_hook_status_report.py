import json
from dataclasses import asdict
from typing import Any

import pytest

from harness.shared import claude_code_protocol, claude_temp, plain_words, safe_names, text_lines, utc_marks
from harness.skills.hook_status import hook_status as status
from harness.testing import generated
from tests import picks
from tests.skills.hook_status.hook_status_bench import (
    Bench,
    Record,
    assistant_text,
    before,
    decision_line,
    place,
    running,
    stamp,
)


def stuck(
    severity: str | None = None, label: str | None = None, severity_order: str = picks.first(status.SEVERITY_ORDER)
) -> Record:
    return {
        status.SEVERITY: severity or severity_order,
        status.LABEL: label or generated.text(),
        status.DETAIL: generated.text(),
    }


def session_row(**fields: object) -> Record:
    return {
        status.NAME: generated.lowercase_token(),
        status.SESSION_ID: generated.session_id(),
        status.SHORT: generated.lowercase_token(safe_names.SHORT_ID_LENGTH),
        status.PID: generated.number(),
        status.LOCAL: True,
        status.ALIVE: True,
        status.MACHINE: generated.lowercase_token(),
        status.STATUS: None,
        status.WAITING_FOR: None,
        status.CWD: None,
        status.TAIL: {},
        status.LAST_STOP: {},
        status.STUCK: stuck(),
        status.GOAL: None,
        status.WORK_PRODUCT: None,
        status.PENDING_ASKS: [],
        status.GATE_RUNNING: None,
        status.PARKING_LOT: None,
        status.BLOCKS_THIS_TURN: status.NO_COUNT,
        status.LAST_ACTIVITY: None,
        **fields,
    }


def free_slot() -> Record:
    return {status.NOTE: generated.text(), status.HOLDER: None}


def holder_slot(stale: bool) -> Record:
    holder = {
        claude_temp.GATE_SLOT_OWNER: generated.text(),
        status.PID: generated.number(),
        claude_temp.GATE_SLOT_ACQUIRED_AT: generated.text(),
        status.STALE: stale,
    }
    return {status.NOTE: generated.text(), status.HOLDER: holder}


def report_of(
    bench: Bench,
    sessions: list[Record] | None = None,
    gates: list[Record] | None = None,
    quarantine: list[Record] | None = None,
) -> Record:
    return {
        status.GENERATED_AT: bench.now,
        status.MACHINE: bench.places.machine,
        status.PATHS: bench.places,
        status.SESSIONS: sessions or [],
        status.GATES: gates or [],
        status.SLOT: free_slot(),
        status.QUARANTINE: quarantine or [],
    }


def page_data() -> status.PageData:
    template = generated.blank().join(f"{{{slot}}}" for slot in status.PAGE_SLOTS)
    row = {field: generated.text() for field in status.HOOK_TABLE_FIELDS}
    charts = tuple((title, generated.text()) for title in status.DIAGRAM_TITLES)
    return status.PageData(template=template, rows=(row,), charts=charts)


def running_gate(alive: bool = True) -> Record:
    return {
        status.VERDICT: status.RUNNING,
        status.REPO: generated.repo_name(),
        status.AGE: generated.text(),
        status.PROCESS_ALIVE: alive,
        status.PROGRESS: {status.CURRENT: generated.text(), status.FINISHED: generated.number()},
    }


def live_session(bench: Bench, **fields: Any) -> str:
    session_id, pid = generated.session_id(), generated.number()
    bench.processes[pid] = running()
    bench.register(session_id, pid, **fields)
    return session_id


def test_must_report_a_local_sessions_process_and_machine() -> None:
    bench, session_id, pid = Bench(), generated.session_id(), generated.number()
    bench.processes[pid] = running()
    bench.register(session_id, pid)
    session = picks.first(status.collect(bench.status())[status.SESSIONS])
    assert (
        session[status.SESSION_ID],
        session[status.SHORT],
        session[status.PID],
        session[status.LOCAL],
        session[status.ALIVE],
        session[status.MACHINE],
    ) == (session_id, session_id[: safe_names.SHORT_ID_LENGTH], pid, True, True, bench.places.machine.lower())


def test_must_name_a_session_by_its_registry_name() -> None:
    bench, name = Bench(), generated.lowercase_token()
    live_session(bench, **{claude_code_protocol.REGISTRY_NAME: name})
    assert picks.first(status.collect(bench.status())[status.SESSIONS])[status.NAME] == name


def test_must_name_a_session_with_no_registry_name_by_its_short_id() -> None:
    bench = Bench()
    session_id = live_session(bench)
    assert (
        picks.first(status.collect(bench.status())[status.SESSIONS])[status.NAME]
        == session_id[: safe_names.SHORT_ID_LENGTH]
    )


def test_must_report_another_machines_session_with_no_liveness() -> None:
    bench, machine = Bench(), generated.uppercase_token()
    bench.register(generated.session_id(), generated.number(), machine=machine)
    session = picks.first(status.collect(bench.status())[status.SESSIONS])
    assert (session[status.LOCAL], session[status.ALIVE], session[status.MACHINE]) == (False, None, machine.lower())


def test_must_report_a_session_sharing_this_sessions_domain_as_local_whatever_the_platform() -> None:
    bench = Bench()
    domain = {claude_code_protocol.PID_DOMAIN: generated.text()}
    bench.own_session = live_session(bench, **domain)
    peer = live_session(bench, **domain)
    sessions = {session[status.SESSION_ID]: session for session in status.collect(bench.status())[status.SESSIONS]}
    assert (sessions[peer][status.LOCAL], sessions[peer][status.ALIVE]) == (True, True)


def test_control_a_session_of_another_domain_than_this_sessions_is_not_local() -> None:
    bench = Bench()
    bench.own_session = live_session(bench, **{claude_code_protocol.PID_DOMAIN: generated.text()})
    peer = live_session(bench)
    sessions = {session[status.SESSION_ID]: session for session in status.collect(bench.status())[status.SESSIONS]}
    assert sessions[peer][status.LOCAL] is False


def test_must_report_a_local_session_whose_process_is_gone() -> None:
    bench = Bench()
    bench.register(generated.session_id(), generated.number())
    session = picks.first(status.collect(bench.status())[status.SESSIONS])
    assert (session[status.ALIVE], session[status.STUCK][status.LABEL]) == (False, status.PROCESS_GONE_LABEL)


def test_must_read_the_registry_fields() -> None:
    bench = Bench()
    started, updated = before(bench.now, generated.number()), bench.now
    values = {
        status.REGISTRY_STATUS: generated.lowercase_token(),
        status.REGISTRY_WAITING_FOR: generated.text(),
        status.REGISTRY_CWD: place(),
        status.REGISTRY_KIND: generated.lowercase_token(),
        status.REGISTRY_STARTED_AT: stamp(started),
        status.REGISTRY_STATUS_UPDATED_AT: stamp(updated),
        claude_code_protocol.REGISTRY_UPDATED_AT: stamp(started),
    }
    live_session(bench, **values)
    session = picks.first(status.collect(bench.status())[status.SESSIONS])
    assert (
        session[status.STATUS],
        session[status.WAITING_FOR],
        session[status.CWD],
        session[status.KIND],
        session[status.STARTED_AT],
        session[status.UPDATED_AT],
    ) == (
        values[status.REGISTRY_STATUS],
        values[status.REGISTRY_WAITING_FOR],
        values[status.REGISTRY_CWD],
        values[status.REGISTRY_KIND],
        started,
        updated,
    )


def test_control_a_session_with_no_status_update_reads_its_update_time() -> None:
    bench = Bench()
    live_session(bench, **{claude_code_protocol.REGISTRY_UPDATED_AT: stamp(bench.now)})
    assert picks.first(status.collect(bench.status())[status.SESSIONS])[status.UPDATED_AT] == bench.now


def test_must_read_the_sessions_tail_and_last_activity() -> None:
    bench, text = Bench(), generated.text()
    said = before(bench.now, generated.number())
    session_id = live_session(bench)
    bench.transcript(session_id, [assistant_text(said, text)])
    session = picks.first(status.collect(bench.status())[status.SESSIONS])
    assert (
        session[status.TAIL][status.LAST_ASSISTANT_TEXT],
        session[status.LAST_ACTIVITY],
    ) == (text, said)


def test_control_a_session_with_no_transcript_reads_no_records() -> None:
    bench = Bench()
    live_session(bench)
    session = picks.first(status.collect(bench.status())[status.SESSIONS])
    assert (
        session[status.TAIL],
        session[status.GOAL],
        session[status.LAST_ACTIVITY],
        (
            session[status.STUCK][status.SEVERITY],
            session[status.STUCK][status.LABEL],
            session[status.STUCK][status.DETAIL],
        ),
    ) == ({}, None, None, status.NO_RECORDS)


def test_must_carry_the_newest_stop_decision() -> None:
    bench, signal = Bench(), generated.lowercase_token()
    session_id = live_session(bench)
    bench.decisions([decision_line(bench.now, session_id, signal)])
    session = picks.first(status.collect(bench.status())[status.SESSIONS])
    assert session[status.LAST_STOP] == {status.AT: bench.now, status.SIGNAL: signal}


def test_control_a_session_with_no_stop_decision_has_none() -> None:
    bench = Bench()
    live_session(bench)
    assert picks.first(status.collect(bench.status())[status.SESSIONS])[status.LAST_STOP] == {}


def test_must_carry_the_stop_blocks_asks_and_page() -> None:
    bench, blocks, ask, url = Bench(), generated.number(), generated.text(), status.HTTPS + generated.host()
    session_id = live_session(bench)
    bench.blocks(session_id, blocks)
    bench.asks(session_id, [ask])
    bench.urls[session_id] = url
    session = picks.first(status.collect(bench.status())[status.SESSIONS])
    assert (session[status.BLOCKS_THIS_TURN], session[status.PENDING_ASKS], session[status.PARKING_LOT]) == (
        blocks,
        [ask],
        url,
    )


def test_must_carry_the_sessions_work_product() -> None:
    bench, repo, item = Bench(), generated.repo_name(), generated.text()
    session_id = live_session(bench)
    bench.views[bench.declaration_path(session_id)] = {status.REPOS: {repo: [{status.ITEM: item}]}}
    product = picks.first(status.collect(bench.status())[status.SESSIONS])[status.WORK_PRODUCT]
    assert (product[status.OPEN], product[status.DONE]) == (len([item]), status.NO_COUNT)


def test_must_list_an_ejected_session_in_the_quarantine() -> None:
    bench, why = Bench(), generated.text()
    session_id = live_session(bench)
    bench.ejections[session_id] = why
    report = status.collect(bench.status())
    assert (picks.first(report[status.SESSIONS])[status.QUARANTINED], report[status.QUARANTINE]) == (
        why,
        [{status.QUARANTINE_SESSION: session_id, status.QUARANTINE_WHY: why}],
    )


def test_control_a_session_not_ejected_is_no_quarantine_entry() -> None:
    bench = Bench()
    live_session(bench)
    assert status.collect(bench.status())[status.QUARANTINE] == []


def test_must_carry_the_running_gate_the_session_holds() -> None:
    bench, repo = Bench(), generated.repo_name()
    session_id = live_session(bench)
    bench.record(repo, {status.VERDICT: status.RUNNING, status.RECORD_SESSION: session_id})
    gate = picks.first(status.collect(bench.status())[status.SESSIONS])[status.GATE_RUNNING]
    assert (gate[status.REPO], gate[status.VERDICT]) == (repo, status.RUNNING)


def test_control_a_finished_gate_of_the_session_is_no_running_gate() -> None:
    bench = Bench()
    session_id = live_session(bench)
    bench.record(
        generated.repo_name(), {status.VERDICT: generated.uppercase_token(), status.RECORD_SESSION: session_id}
    )
    assert picks.first(status.collect(bench.status())[status.SESSIONS])[status.GATE_RUNNING] is None


def test_must_sort_local_sessions_before_another_machines() -> None:
    bench = Bench()
    remote = generated.session_id()
    bench.register(remote, generated.number(), machine=generated.uppercase_token())
    local = live_session(bench)
    sessions = status.collect(bench.status())[status.SESSIONS]
    assert (picks.first(sessions)[status.SESSION_ID], picks.second(sessions)[status.SESSION_ID]) == (local, remote)


def test_must_sort_the_worst_state_first() -> None:
    bench = Bench()
    quiet = live_session(bench)
    ejected = live_session(bench)
    bench.ejections[ejected] = generated.text()
    sessions = status.collect(bench.status())[status.SESSIONS]
    assert (picks.first(sessions)[status.SESSION_ID], picks.second(sessions)[status.SESSION_ID]) == (ejected, quiet)


def test_must_sort_sessions_of_one_state_by_name() -> None:
    bench, first = Bench(), generated.lowercase_token()
    second = first + generated.letter()
    live_session(bench, **{claude_code_protocol.REGISTRY_NAME: second})
    live_session(bench, **{claude_code_protocol.REGISTRY_NAME: first})
    sessions = status.collect(bench.status())[status.SESSIONS]
    assert (picks.first(sessions)[status.NAME], picks.second(sessions)[status.NAME]) == (first, second)


def test_must_report_the_moment_machine_places_gates_and_slot() -> None:
    bench, repo = Bench(), generated.repo_name()
    bench.gated(repo)
    report = status.collect(bench.status())
    assert (
        report[status.GENERATED_AT],
        report[status.MACHINE],
        report[status.PATHS],
        report[status.GATES],
        report[status.SLOT][status.NOTE],
    ) == (
        bench.now,
        bench.places.machine,
        bench.places,
        [{status.REPO: repo, status.VERDICT: status.NEVER_GATED}],
        status.SLOT_NO_LOCK,
    )


def test_must_write_a_moment_as_its_iso_text() -> None:
    now = Bench().now
    assert status.jsonable(now) == now.isoformat()


def test_must_write_the_places_as_a_mapping() -> None:
    places = Bench().places
    assert status.jsonable(places) == asdict(places)


def test_must_write_a_tuple_as_a_list_and_every_key_as_text() -> None:
    key, value = generated.number(), generated.text()
    assert status.jsonable({key: (value,)}) == {str(key): [value]}


def test_control_any_other_value_is_written_as_it_is() -> None:
    value = generated.number()
    assert status.jsonable(value) == value


def test_must_print_an_empty_report_as_its_heading_and_the_slot() -> None:
    bench = Bench()
    report = report_of(bench)
    heading = status.TEXT_HEADING.format(
        machine=bench.places.machine, at=bench.now.isoformat(timespec=utc_marks.SECONDS)
    )
    slot_line = status.TEXT_SLOT.format(note=report[status.SLOT][status.NOTE])
    assert status.render_text(report) == heading + text_lines.PARAGRAPH_BREAK + slot_line


def test_must_print_a_local_session_with_what_it_is_stuck_on() -> None:
    row = session_row()
    assert status.session_text_lines(row, Bench().now) == [
        status.TEXT_SESSION.format(name=row[status.NAME], short=row[status.SHORT], where=status.THIS_MACHINE),
        status.TEXT_STUCK.format(label=row[status.STUCK][status.LABEL])
        + status.TEXT_DETAIL.format(detail=row[status.STUCK][status.DETAIL]),
    ]


@pytest.mark.parametrize("severity_order", status.SEVERITY_ORDER)
def test_must_print_a_stuck_label_with_no_detail_alone(severity_order: str) -> None:
    row = session_row(**{status.STUCK: {**stuck(severity_order=severity_order), status.DETAIL: None}})
    assert picks.second(status.session_text_lines(row, Bench().now)) == status.TEXT_STUCK.format(
        label=row[status.STUCK][status.LABEL]
    )


def test_must_print_another_machines_session_where_it_is_registered() -> None:
    row = session_row(**{status.LOCAL: False, status.ALIVE: None})
    where = status.REGISTERED_ON.format(machine=row[status.MACHINE])
    assert picks.first(status.session_text_lines(row, Bench().now)) == status.TEXT_SESSION.format(
        name=row[status.NAME], short=row[status.SHORT], where=where
    )


def test_must_mark_a_session_whose_process_is_gone() -> None:
    row = session_row(**{status.ALIVE: False})
    assert picks.first(status.session_text_lines(row, Bench().now)) == (
        status.TEXT_SESSION.format(name=row[status.NAME], short=row[status.SHORT], where=status.THIS_MACHINE)
        + status.PROCESS_GONE_MARK
    )


def test_must_print_the_goal_with_its_source() -> None:
    source, text = generated.text(), generated.lowercase_token(status.GOAL_LIMIT)
    row = session_row(**{status.GOAL: {status.SOURCE: source, status.TEXT: text}})
    assert status.TEXT_GOAL.format(source=source, text=text) in status.session_text_lines(row, Bench().now)


def test_must_print_a_goal_with_no_text_as_none_shown() -> None:
    source = generated.text()
    row = session_row(**{status.GOAL: {status.SOURCE: source, status.TEXT: None}})
    expected = status.TEXT_GOAL.format(source=source, text=status.NONE_SHOWN)
    assert expected in status.session_text_lines(row, Bench().now)


def test_must_print_an_unreadable_work_product() -> None:
    error = generated.lowercase_token(status.UNREADABLE_PRODUCT_WIDTH)
    row = session_row(**{status.WORK_PRODUCT: {status.UNREADABLE: error}})
    expected = status.TEXT_UNREADABLE_PRODUCT.format(error=error)
    assert expected in status.session_text_lines(row, Bench().now)


def test_must_print_the_work_products_counts() -> None:
    open_count, done = generated.number(), generated.number()
    row = session_row(**{status.WORK_PRODUCT: {status.OPEN: open_count, status.DONE: done}})
    expected = status.TEXT_PRODUCT.format(open=open_count, done=done)
    assert expected in status.session_text_lines(row, Bench().now)


def test_must_print_the_last_stop_decision_and_its_age() -> None:
    now, signal, seconds = Bench().now, generated.lowercase_token(), generated.number(largest=status.MINUTE)
    row = session_row(**{status.LAST_STOP: {status.SIGNAL: signal, status.AT: before(now, seconds)}})
    expected = status.TEXT_LAST_STOP.format(signal=signal, age=status.AGE_SECONDS.format(seconds))
    assert expected in status.session_text_lines(row, now)


def test_must_print_the_hook_timeouts_in_the_tail() -> None:
    count = generated.number()
    row = session_row(**{status.TAIL: {status.HOOK_TIMEOUTS: count}})
    assert status.TEXT_TIMEOUTS.format(count=count) in status.session_text_lines(row, Bench().now)


def test_must_print_a_running_gates_step_and_rows() -> None:
    bench, gate = Bench(), running_gate()
    progress = gate[status.PROGRESS]
    expected = status.TEXT_GATE.format(
        repo=gate[status.REPO], step=progress[status.CURRENT], finished=progress[status.FINISHED]
    )
    assert expected in status.render_text(report_of(bench, gates=[gate])).splitlines()


def test_must_print_a_running_gate_whose_process_is_gone_between_steps() -> None:
    bench = Bench()
    gate = {**running_gate(alive=False), status.PROGRESS: None}
    expected = (
        status.TEXT_GATE.format(repo=gate[status.REPO], step=status.UNKNOWN_STEP, finished=status.NO_COUNT)
        + status.TEXT_GATE_GONE
    )
    assert expected in status.render_text(report_of(bench, gates=[gate])).splitlines()


def test_control_a_finished_gate_prints_no_line() -> None:
    bench = Bench()
    report = report_of(bench)
    finished = {
        **report,
        status.GATES: [{status.VERDICT: generated.uppercase_token(), status.REPO: generated.repo_name()}],
    }
    assert status.render_text(finished) == status.render_text(report)


def test_must_print_a_quarantined_session() -> None:
    bench, session_id, why = Bench(), generated.session_id(), generated.text()
    entry = {status.QUARANTINE_SESSION: session_id, status.QUARANTINE_WHY: why}
    expected = status.TEXT_QUARANTINED.format(session=session_id, why=why)
    assert picks.last(status.render_text(report_of(bench, quarantine=[entry])).splitlines()) == expected


def test_must_mark_a_stale_slot_holder_in_the_text() -> None:
    slot = holder_slot(stale=True)
    holder = slot[status.HOLDER]
    assert status.slot_text_lines(slot) == [
        status.TEXT_SLOT.format(note=slot[status.NOTE]),
        status.TEXT_HOLDER.format(
            owner=holder[claude_temp.GATE_SLOT_OWNER],
            pid=holder[status.PID],
            since=holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
        )
        + status.TEXT_STALE,
    ]


def test_control_a_live_slot_holder_is_not_marked_stale() -> None:
    slot = holder_slot(stale=False)
    holder = slot[status.HOLDER]
    assert picks.second(status.slot_text_lines(slot)) == status.TEXT_HOLDER.format(
        owner=holder[claude_temp.GATE_SLOT_OWNER],
        pid=holder[status.PID],
        since=holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
    )


def test_must_name_a_gone_slot_holder_in_the_sentence() -> None:
    slot = holder_slot(stale=True)
    holder = slot[status.HOLDER]
    assert status.slot_sentence(slot) == (
        slot[status.NOTE]
        + status.SLOT_SENTENCE_HOLDER.format(
            owner=holder[claude_temp.GATE_SLOT_OWNER],
            pid=holder[status.PID],
            since=holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
        )
        + status.SLOT_SENTENCE_GONE
    )


def test_control_a_live_slot_holder_is_not_gone_in_the_sentence() -> None:
    slot = holder_slot(stale=False)
    holder = slot[status.HOLDER]
    assert status.slot_sentence(slot) == slot[status.NOTE] + status.SLOT_SENTENCE_HOLDER.format(
        owner=holder[claude_temp.GATE_SLOT_OWNER],
        pid=holder[status.PID],
        since=holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
    )


def test_control_a_slot_with_no_holder_is_its_note() -> None:
    slot = free_slot()
    assert status.slot_sentence(slot) == slot[status.NOTE]


def test_must_say_a_running_gates_age_step_and_rows() -> None:
    gate = running_gate()
    progress = gate[status.PROGRESS]
    assert status.gate_when(gate) == status.GATE_WHEN.format(
        age=gate[status.AGE], step=progress[status.CURRENT], finished=progress[status.FINISHED]
    )


def test_must_say_a_running_gate_whose_process_is_gone_is_between_steps_and_gone() -> None:
    gate = {**running_gate(alive=False), status.PROGRESS: None}
    assert status.gate_when(gate) == (
        status.GATE_WHEN.format(age=gate[status.AGE], step=status.BETWEEN_STEPS_WORDS, finished=status.NO_COUNT)
        + status.GATE_WHEN_GONE
    )


def test_must_say_when_a_finished_gate_completed() -> None:
    completed = generated.text()
    gate = {
        status.VERDICT: generated.uppercase_token(),
        status.COMPLETED_AT: completed,
        status.STARTED_AT: generated.text(),
    }
    assert status.gate_when(gate) == completed


def test_must_say_when_an_unfinished_gate_started() -> None:
    started = generated.text()
    assert status.gate_when({status.VERDICT: generated.uppercase_token(), status.STARTED_AT: started}) == started


def test_control_a_gate_with_no_times_says_nothing() -> None:
    assert status.gate_when({status.VERDICT: generated.uppercase_token()}) is None


def test_must_list_a_gates_steps_that_did_not_pass_in_its_row() -> None:
    steps = [generated.text(), generated.text()]
    gate = {status.REPO: generated.repo_name(), status.NOT_PASSED: steps}
    assert status.ROW_JOIN.join(steps) in status.gate_row(gate)


def test_must_show_a_gates_detail_when_every_step_passed() -> None:
    detail = generated.text()
    assert detail in status.gate_row({status.REPO: generated.repo_name(), status.DETAIL: detail})


def test_must_show_a_session_cards_stuck_detail() -> None:
    row = session_row()
    detail = status.CARD_DETAIL.format(detail=status.esc(row[status.STUCK][status.DETAIL]))
    assert detail in status.session_card(row, Bench().now)


def test_control_a_session_card_with_no_detail_has_no_detail_paragraph() -> None:
    row = session_row(**{status.STUCK: {**stuck(), status.DETAIL: None}})
    assert picks.first(status.CARD_DETAIL.partition("{")) not in status.session_card(row, Bench().now)


def test_must_show_a_code_span_as_a_code_element() -> None:
    word = generated.lowercase_token()
    text = status.CODE_MARK + word + status.CODE_MARK
    assert status.code_spans(text) == status.CODE_OPEN + word + status.CODE_CLOSE


def test_must_escape_the_markup_around_a_code_span() -> None:
    assert status.CODE_OPEN not in status.code_spans(status.CODE_OPEN)


def test_must_show_no_value_as_none_shown() -> None:
    assert status.esc(None) == status.NONE_SHOWN


def test_must_label_a_met_goal() -> None:
    assert status.met_label(True) == status.CARD_MET


def test_must_label_a_goal_not_met() -> None:
    assert status.met_label(False) == status.CARD_NOT_MET


def test_control_a_goal_not_judged_has_no_label() -> None:
    assert status.met_label(None) is None


def test_must_give_a_bare_local_session_its_place_status_and_folder_rows() -> None:
    row = session_row()
    assert status.card_state_rows(row, Bench().now) == [
        (status.CARD_WHERE, status.CARD_LOCAL.format(pid=row[status.PID])),
        (status.CARD_STATUS, status.UNKNOWN_FIELD),
        (status.CARD_CWD, status.UNKNOWN_FIELD),
    ]


def test_must_place_another_machines_session_on_its_machine() -> None:
    row = session_row(**{status.LOCAL: False})
    rows = status.card_state_rows(row, Bench().now)
    assert picks.first(rows) == (status.CARD_WHERE, status.CARD_REMOTE.format(machine=row[status.MACHINE]))


def test_must_show_the_registry_status_what_it_waits_for_and_its_folder() -> None:
    state, waiting, folder = generated.lowercase_token(), generated.text(), place()
    row = session_row(**{status.STATUS: state, status.WAITING_FOR: waiting, status.CWD: folder})
    waits = status.CARD_WAITS.format(waiting=waiting)
    _, *rows = status.card_state_rows(row, Bench().now)
    assert rows == [
        (status.CARD_STATUS, state + waits),
        (status.CARD_CWD, folder),
    ]


def test_must_show_the_goal_stop_blocks_open_call_denial_and_timeouts() -> None:
    now, signal, seconds = Bench().now, generated.lowercase_token(), generated.number(largest=status.MINUTE)
    source, text, blocks, timeouts = generated.text(), generated.text(), generated.number(), generated.number()
    call = {status.TOOL: generated.uppercase_token(), status.AGE: generated.text()}
    deny = {status.TOOL: generated.uppercase_token(), status.CHECK: None, status.REASON: generated.text()}
    row = session_row(
        **{
            status.GOAL: {status.SOURCE: source, status.TEXT: text, claude_code_protocol.GOAL_MET: True},
            status.LAST_STOP: {status.SIGNAL: signal, status.AT: before(now, seconds)},
            status.BLOCKS_THIS_TURN: blocks,
            status.TAIL: {status.IN_FLIGHT: call, status.DENIES: [{}, deny], status.HOOK_TIMEOUTS: timeouts},
        }
    )
    age = status.AGE_SECONDS.format(seconds)
    assert status.card_state_rows(row, now) == [
        (status.CARD_WHERE, status.CARD_LOCAL.format(pid=row[status.PID])),
        (status.CARD_STATUS, status.UNKNOWN_FIELD),
        (status.CARD_CWD, status.UNKNOWN_FIELD),
        (status.CARD_GOAL.format(source=source) + status.CARD_MET, text),
        (status.CARD_LAST_STOP, status.CARD_LAST_STOP_VALUE.format(signal=signal, age=age)),
        (status.CARD_BLOCKS, str(blocks)),
        (status.CARD_OPEN_CALL, status.CARD_OPEN_CALL_VALUE.format(tool=call[status.TOOL], age=call[status.AGE])),
        (
            status.CARD_DENIAL,
            status.CARD_DENIAL_VALUE.format(tool=deny[status.TOOL], check=status.A_CHECK, reason=deny[status.REASON]),
        ),
        (status.CARD_TIMEOUTS, str(timeouts)),
    ]


def test_must_name_the_check_of_the_newest_denial() -> None:
    check = generated.text()
    deny = {status.TOOL: generated.uppercase_token(), status.CHECK: check, status.REASON: generated.text()}
    row = session_row(**{status.TAIL: {status.DENIES: [deny]}})
    expected = (
        status.CARD_DENIAL,
        status.CARD_DENIAL_VALUE.format(tool=deny[status.TOOL], check=check, reason=deny[status.REASON]),
    )
    assert expected in status.card_state_rows(row, Bench().now)


def test_control_a_session_with_no_work_has_no_work_rows() -> None:
    assert status.card_work_rows(session_row()) == []


def test_must_show_an_unreadable_work_product() -> None:
    error = generated.text()
    row = session_row(**{status.WORK_PRODUCT: {status.UNREADABLE: error}})
    assert status.card_work_rows(row) == [(status.CARD_WORK, status.CARD_WORK_UNREADABLE.format(error=error))]


def work_row(items: list[Record]) -> tuple[Record, int, int]:
    open_count, done = generated.number(), generated.number()
    row = session_row(**{status.WORK_PRODUCT: {status.ITEMS: items, status.OPEN: open_count, status.DONE: done}})
    return row, open_count, done


def test_must_show_the_work_products_counts_and_a_done_item() -> None:
    item = {status.DONE: True, status.REPO: generated.repo_name(), status.ITEM: generated.text()}
    row, open_count, done = work_row([item])
    shown = status.CARD_ITEM.format(state=status.CARD_DONE, repo=item[status.REPO], item=item[status.ITEM])
    assert status.card_work_rows(row) == [
        (status.CARD_WORK, status.CARD_WORK_VALUE.format(open=open_count, done=done, items=shown))
    ]


def test_must_show_an_open_item_as_open() -> None:
    item = {status.DONE: False, status.REPO: generated.repo_name(), status.ITEM: generated.text()}
    row, open_count, done = work_row([item])
    shown = status.CARD_ITEM.format(state=status.CARD_OPEN, repo=item[status.REPO], item=item[status.ITEM])
    assert status.card_work_rows(row) == [
        (status.CARD_WORK, status.CARD_WORK_VALUE.format(open=open_count, done=done, items=shown))
    ]


def test_must_show_no_more_items_than_the_card_holds() -> None:
    item = {status.DONE: True, status.REPO: generated.repo_name(), status.ITEM: generated.text()}
    row, open_count, done = work_row([item] * (status.CARD_ITEMS + generated.count()))
    line = status.CARD_ITEM.format(state=status.CARD_DONE, repo=item[status.REPO], item=item[status.ITEM])
    shown = status.ROW_JOIN.join([line] * status.CARD_ITEMS)
    assert status.card_work_rows(row) == [
        (status.CARD_WORK, status.CARD_WORK_VALUE.format(open=open_count, done=done, items=shown))
    ]


def test_must_carry_the_newest_pending_ask_and_the_page_link() -> None:
    ask, url = generated.text(), status.HTTPS + generated.host()
    row = session_row(**{status.PENDING_ASKS: [generated.text(), ask], status.PARKING_LOT: url})
    assert status.card_work_rows(row) == [
        (status.CARD_PENDING_ASK, ask),
        (status.CARD_PARKING_LOT, status.CARD_PAGE_LINK.format(url)),
    ]


def test_must_show_the_running_gates_step() -> None:
    gate = running_gate()
    row = session_row(**{status.GATE_RUNNING: gate})
    value = status.CARD_GATE_VALUE.format(repo=gate[status.REPO], step=gate[status.PROGRESS][status.CURRENT])
    assert status.card_work_rows(row) == [(status.CARD_GATE, value)]


def test_must_show_a_running_gate_between_steps() -> None:
    gate = {**running_gate(), status.PROGRESS: None}
    row = session_row(**{status.GATE_RUNNING: gate})
    value = status.CARD_GATE_VALUE.format(repo=gate[status.REPO], step=status.BETWEEN_STEPS_WORDS)
    assert status.card_work_rows(row) == [(status.CARD_GATE, value)]


def test_must_link_the_parking_lot_on_the_card_unescaped() -> None:
    url = status.HTTPS + generated.host()
    card = status.session_card(session_row(**{status.PARKING_LOT: url}), Bench().now)
    assert status.CARD_PAGE_LINK.format(url) in card


def test_must_show_how_long_ago_the_last_record_was() -> None:
    now, seconds = Bench().now, generated.number(largest=status.MINUTE)
    card = status.session_card(session_row(**{status.LAST_ACTIVITY: before(now, seconds)}), now)
    assert status.CARD_ACTIVITY_AGO.format(age=status.AGE_SECONDS.format(seconds)) in card


def test_control_a_card_with_no_record_read_says_so() -> None:
    assert status.CARD_NO_ACTIVITY in status.session_card(session_row(), Bench().now)


def test_must_escape_what_a_session_is_stuck_on() -> None:
    row = session_row(**{status.STUCK: {**stuck(), status.DETAIL: status.CODE_OPEN}})
    assert status.CODE_OPEN not in status.session_card(row, Bench().now)


@pytest.mark.parametrize("hook_table_heading", status.HOOK_TABLE_HEADINGS)
@pytest.mark.parametrize("hook_table_field", status.HOOK_TABLE_FIELDS)
def test_must_list_every_hook_table_row_and_heading(hook_table_heading: str, hook_table_field: str) -> None:
    row = {field: generated.text() for field in status.HOOK_TABLE_FIELDS}
    table = status.hooks_table([row])
    heading = hook_table_heading
    assert (row[hook_table_field] in table, heading in table) == (True, True)


def test_must_count_this_machines_sessions_blocks_denials_waits_and_gates() -> None:
    blocked = [session_row(**{status.STUCK: stuck(status.SERIOUS, status.BLOCKED_PREFIX + generated.text())})]
    denied = [session_row(**{status.STUCK: stuck(status.SERIOUS, status.DENIED_PREFIX + generated.text())})]
    warned = [session_row(**{status.STUCK: stuck(status.WARNING)})]
    running = [running_gate()]
    sessions = [*blocked, *denied, *warned]
    gates = [*running, {status.VERDICT: generated.uppercase_token()}]
    assert status.page_counts(sessions, gates) == (len(sessions), len(blocked), len(denied), len(warned), len(running))


def test_must_load_mermaid_and_the_page_skeleton_on_the_full_page() -> None:
    page = status.render_html(report_of(Bench()), page_data())
    assert (status.MERMAID_TAGS in page, status.DOCTYPE in page, status.BODY_CLOSE in page) == (True, True, True)


def test_must_leave_the_mermaid_script_and_skeleton_off_the_artifact_page() -> None:
    page = status.render_html(report_of(Bench()), page_data(), for_artifact=True)
    assert (status.MERMAID_SCRIPT in page, status.DOCTYPE in page, status.BODY_OPEN in page) == (False, False, False)


def test_must_draw_one_mermaid_block_per_flowchart() -> None:
    page = status.render_html(report_of(Bench()), page_data())
    assert page.count(status.MERMAID_BLOCK) == len(status.DIAGRAM_TITLES)


@pytest.mark.parametrize("title", status.DIAGRAM_TITLES)
def test_must_show_every_flowcharts_title_and_source(title: str) -> None:
    data = page_data()
    source = dict(data.charts)[title]
    page = status.render_html(report_of(Bench()), data)
    assert (status.esc(title) in page, status.esc(source) in page) == (True, True)


@pytest.mark.parametrize("hook_table_field", status.HOOK_TABLE_FIELDS)
def test_must_list_the_hook_tables_rows_on_the_page(hook_table_field: str) -> None:
    data = page_data()
    page = status.render_html(report_of(Bench()), data)
    assert picks.first(data.rows)[hook_table_field] in page


def test_must_show_every_session_on_the_page() -> None:
    first, second = session_row(), session_row()
    page = status.render_html(report_of(Bench(), sessions=[first, second]), page_data())
    assert (first[status.NAME] in page, second[status.NAME] in page) == (True, True)


def test_must_say_no_session_and_no_quarantine_on_an_empty_page() -> None:
    page = status.render_html(report_of(Bench()), page_data())
    assert (status.NO_SESSION in page, status.NO_QUARANTINE in page) == (True, True)


def test_must_list_a_quarantined_session_on_the_page() -> None:
    session_id, why = generated.session_id(), generated.text()
    entry = {status.QUARANTINE_SESSION: session_id, status.QUARANTINE_WHY: why}
    page = status.render_html(report_of(Bench(), quarantine=[entry]), page_data())
    assert (session_id in page, why in page, status.NO_QUARANTINE in page) == (True, True, False)


@pytest.mark.parametrize("tile_label", status.TILE_LABELS)
def test_must_show_the_machine_moment_tiles_slot_and_places(tile_label: str) -> None:
    bench = Bench()
    report = report_of(bench)
    page = status.render_html(report, page_data())
    assert (
        bench.places.machine in page,
        bench.now.isoformat(timespec=utc_marks.SECONDS) in page,
        tile_label in page,
        report[status.SLOT][status.NOTE] in page,
        bench.places.registry in page,
        bench.places.projects in page,
        bench.places.stop_state in page,
        bench.places.slot in page,
        bench.places.quarantine in page,
    ) == (True, True, True, True, True, True, True, True, True)


def test_must_show_every_gates_row_on_the_page() -> None:
    gate = {status.REPO: generated.repo_name(), status.VERDICT: generated.uppercase_token()}
    page = status.render_html(report_of(Bench(), gates=[gate]), page_data())
    assert (gate[status.REPO] in page, gate[status.VERDICT] in page) == (True, True)


def test_must_print_every_flowchart_titled_and_fenced() -> None:
    title, source = generated.text(), generated.text()
    assert status.diagram_lines([(title, source)]) == [
        text_lines.LINE_END.join(
            (status.DIAGRAM_HEADING.format(title=title), status.FENCE_OPEN, source, plain_words.FENCE)
        )
        + text_lines.LINE_END
    ]


def test_control_the_parser_reads_no_option_as_the_text_report() -> None:
    options = status.parser().parse_args([])
    assert (options.json, options.out, options.for_artifact, options.diagrams) == (False, None, False, False)


def test_must_print_the_report_as_json() -> None:
    report = report_of(Bench())
    lines = status.report_lines(report, as_json=True)
    assert json.loads(picks.first(lines)) == status.jsonable(report)


def test_must_print_the_report_as_text() -> None:
    report = report_of(Bench())
    assert status.report_lines(report, as_json=False) == [status.render_text(report)]


class CountedStatus:
    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self.asked: list[status.Status] = []

    def __call__(self) -> status.Status:
        built = self.bench.status()
        self.asked.append(built)
        return built


def test_must_print_the_flowcharts_and_read_no_status() -> None:
    data, counted = page_data(), CountedStatus(Bench())
    options = status.parser().parse_args([status.DIAGRAMS_OPTION])
    lines, page = status.run(options, counted, lambda: data)
    assert (lines, page, counted.asked) == (status.diagram_lines(data.charts), None, [])


def test_must_write_the_page_where_asked() -> None:
    bench, data, out = Bench(), page_data(), place()
    options = status.parser().parse_args([status.OUT_OPTION, out, status.ARTIFACT_OPTION])
    lines, page = status.run(options, bench.status, lambda: data)
    expected = status.render_html(status.collect(bench.status()), data, for_artifact=True)
    assert (lines, page) == ([status.WROTE.format(path=out)], expected)


def test_must_print_the_text_report_by_default() -> None:
    bench = Bench()
    lines, page = status.run(status.parser().parse_args([]), bench.status, page_data)
    assert (lines, page) == ([status.render_text(status.collect(bench.status()))], None)


def test_must_print_the_json_report_when_asked() -> None:
    bench = Bench()
    lines, page = status.run(status.parser().parse_args([status.JSON_OPTION]), bench.status, page_data)
    assert (json.loads(picks.first(lines))[status.GENERATED_AT], page) == (bench.now.isoformat(), None)
