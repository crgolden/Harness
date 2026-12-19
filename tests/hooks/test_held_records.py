import json
from collections.abc import Callable, Sequence
from typing import Any

import pytest

from harness.hooks import held_records, operator_words
from harness.hooks import stop_check as gate
from harness.hooks.queued_commands import NOT_OPERATOR_INPUT
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests import picks
from tests.words import folder, word

type Record = dict[str, Any]

EDIT_TOOL = picks.first(gate.WRITE_TOOLS)


class ReplayFold:
    def __init__(self, records: Sequence[Record]) -> None:
        self.records = list(records)
        self.asked: list[tuple[str, str, Any]] = []

    def __call__(self, path: str, kind: str, needles: Any, initial: Callable[[], Any], step: Callable[..., Any]) -> Any:
        self.asked.append((path, kind, needles))
        state = initial()
        for record in self.records:
            state = step(state, record)
        return state


class ReplayLines:
    def __init__(self, lines: Sequence[bytes]) -> None:
        self.lines = list(lines)
        self.asked: list[tuple[str, str, Any]] = []

    def __call__(
        self,
        path: str,
        kind: str,
        initial: Callable[[], Any],
        step: Callable[..., Any],
        groups: Any = None,
    ) -> Any:
        self.asked.append((path, kind, groups))
        state = initial()
        for offset, line in enumerate(self.lines):
            state = step(state, line, offset)
        return state


def raw(record: Record) -> bytes:
    return json.dumps(record).encode()


def operator(*records: Record) -> Record:
    return held_records.operator_state(folder(word()), fold_lines=ReplayLines([raw(record) for record in records]))


def work(*records: Record) -> int:
    return held_records.work_total(folder(word()), fold=ReplayFold(records))


def held(*records: Record) -> list[Record]:
    return held_records.held_calls(folder(word()), fold=ReplayFold(records))


def call(path: str) -> Record:
    return {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: word(),
        protocol.TOOL_NAME_FIELD: EDIT_TOOL,
        protocol.TOOL_INPUT_FIELD: {protocol.FILE_PATH: path},
    }


def made(block: Record, sidechain: bool = False) -> Record:
    record: Record = {
        protocol.TYPE: protocol.ASSISTANT,
        protocol.MESSAGE: {protocol.ROLE: protocol.ASSISTANT, protocol.CONTENT: [block]},
    }
    if sidechain:
        record[protocol.IS_SIDECHAIN] = True
    return record


def blob(block: Record, role: str = protocol.ASSISTANT) -> Record:
    return {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: role, protocol.CONTENT: [block]},
    }


def request() -> Record:
    return {protocol.TYPE: protocol.API_REQUEST, protocol.QUERY_SOURCE: protocol.MAIN_THREAD_QUERY}


def shape() -> Record:
    return {protocol.TYPE: protocol.API_REQUEST_SHAPE}


def queued(operation: str, content: str | None = None) -> Record:
    record: Record = {protocol.TYPE: protocol.QUEUE_OPERATION, protocol.OPERATION: operation}
    if content is not None:
        record[protocol.CONTENT] = content
    return record


def typed(text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: word(),
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def carried(text: str) -> Record:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.UUID: word(),
        protocol.ATTACHMENT: {
            protocol.TYPE: protocol.QUEUED_COMMAND,
            protocol.PROMPT: text,
            protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        },
    }


def held_turn(edited: str) -> list[Record]:
    return [made(call(word())), request(), blob(call(edited)), request()]


def test_must_count_a_held_call_as_work() -> None:
    made_records = [made(call(word()))]
    turn = [*made_records, request(), blob(call(word())), request()]
    assert work(*turn) == len(made_records) + len(held(*turn))


def test_control_a_transcript_with_no_held_call_holds_none() -> None:
    assert held(made(call(word())), request()) == []


def test_must_skip_the_blobs_a_compaction_re_sends() -> None:
    assert held(made(call(word())), shape(), blob(call(word()))) == []


def test_control_a_blob_after_the_re_send_ends_is_held() -> None:
    after = [blob(call(word()))]
    assert len(held(shape(), blob(call(word())), request(), *after)) == len(after)


def test_must_not_hold_the_blob_of_a_call_its_record_already_carries() -> None:
    block = call(word())
    assert held(made(block), blob(block), request()) == []


def test_must_keep_the_work_total_across_the_flush() -> None:
    block = call(word())
    before = work(request(), blob(block))
    after = (request(), blob(block), made(block))
    assert (work(*after), held(*after)) == (before, [])


def test_must_not_clear_held_calls_at_a_sidechain_record() -> None:
    blobs = [blob(call(word()))]
    assert len(held(request(), *blobs, made(call(word()), sidechain=True))) == len(blobs)


def test_control_a_main_thread_record_clears_held_calls() -> None:
    assert held(request(), blob(call(word())), made(call(word()))) == []


def test_must_not_hold_a_user_blob() -> None:
    assert held(request(), blob(call(word()), role=protocol.USER)) == []


def test_must_hand_the_held_calls_the_input_they_were_made_with() -> None:
    edited = word()
    [block] = held(*held_turn(edited))
    assert block[protocol.TOOL_INPUT_FIELD] == {protocol.FILE_PATH: edited}


def test_must_ask_the_fold_for_its_kind_and_needles() -> None:
    fold, path = ReplayFold(()), folder(word())
    held_records.work_total(path, fold=fold)
    assert fold.asked == [(path, held_records.WORK_KIND, held_records.WORK_NEEDLES)]


def test_control_no_transcript_asks_the_fold_nothing() -> None:
    fold = ReplayFold(held_turn(word()))
    assert (held_records.work_total(None, fold=fold), fold.asked) == (held_records.NO_WORK, [])


def test_must_note_a_held_edit_as_edited() -> None:
    edited, facts = word(), gate.fresh_facts()
    gate.note_held_calls(facts, held(*held_turn(edited)))
    assert edited in facts[gate.EDITED]


def test_control_no_held_call_notes_no_edit() -> None:
    facts = gate.fresh_facts()
    gate.note_held_calls(facts, [])
    assert (facts[gate.EDITED], facts[gate.HELD_CALLS]) == (set(), gate.NO_COUNT)


def test_must_count_a_held_call_among_the_tool_and_work_uses() -> None:
    facts, calls = gate.fresh_facts(), held(*held_turn(word()))
    gate.note_held_calls(facts, calls)
    assert (facts[gate.TOOL_USES], facts[gate.WORK_USES], facts[gate.HELD_CALLS]) == (
        len(calls),
        len(calls),
        len(calls),
    )


def test_must_count_work_since_the_saved_total_when_the_transcript_shows_none() -> None:
    saved = len(word())
    moved = generated.number()
    assert gate.work_since_saved_total((gate.NO_COUNT, gate.NO_COUNT), saved, saved + moved) == (moved, moved)


def test_control_an_unmoved_total_leaves_the_transcript_count() -> None:
    saved = len(word())
    assert gate.work_since_saved_total((gate.NO_COUNT, gate.NO_COUNT), saved, saved) == (gate.NO_COUNT, gate.NO_COUNT)


def test_must_keep_the_transcript_count_when_it_shows_work() -> None:
    since = len(word())
    saved = len(word())
    assert gate.work_since_saved_total((since, since), saved, saved + since + generated.number()) == (since, since)


def test_must_ignore_a_saved_total_that_is_no_number() -> None:
    unmoved = (gate.NO_COUNT, gate.NO_COUNT)
    assert gate.work_since_saved_total(unmoved, word(), len(word())) == unmoved


def ridden(text: str) -> Record:
    result = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: word()}
    said = {protocol.TYPE: protocol.TEXT, protocol.TEXT: text}
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: word(),
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [result, said]},
    }


def test_must_take_a_message_riding_a_tool_result_as_the_operator_s_newest() -> None:
    rider = ridden(word())
    state = operator(typed(word()), rider)
    assert (state[held_records.RECORD], state[held_records.MARKER].startswith(held_records.RIDER_MARKER)) == (
        rider,
        True,
    )


def test_control_a_tagged_rider_is_no_operator_message() -> None:
    first = typed(word())
    state = operator(first, ridden(operator_words.RIDER_TAG_OPENING + word()))
    assert (state[held_records.RECORD], state[held_records.MARKER]) == (first, None)


def test_must_take_a_delivered_queued_message_as_the_operator_s_newest() -> None:
    text = word()
    enqueued = queued(protocol.ENQUEUE, text)
    state = operator(typed(word()), enqueued, queued(protocol.REMOVE, text))
    assert (state[held_records.RECORD], state[held_records.MARKER].startswith(held_records.QUEUED_MARKER)) == (
        enqueued,
        True,
    )


def test_control_a_message_still_waiting_in_the_queue_is_not_the_newest() -> None:
    first = typed(word())
    state = operator(first, queued(protocol.ENQUEUE, word()))
    assert (state[held_records.RECORD], state[held_records.MARKER]) == (first, None)


def test_must_take_a_message_its_record_carries_before_any_delivery() -> None:
    text = word()
    record = carried(text)
    state = operator(typed(word()), queued(protocol.ENQUEUE, text), record)
    assert state[held_records.RECORD] == record


@pytest.mark.parametrize("not_operator_input", NOT_OPERATOR_INPUT)
def test_control_a_queued_task_notification_is_no_operator_message(not_operator_input: str) -> None:
    first = typed(word())
    notice = not_operator_input + word()
    state = operator(first, queued(protocol.ENQUEUE, notice), queued(protocol.DEQUEUE))
    assert (state[held_records.RECORD], state[held_records.MARKER]) == (first, None)


@pytest.mark.parametrize("not_operator_input", NOT_OPERATOR_INPUT)
def test_must_deliver_a_queued_notice_ahead_of_the_operator_message_behind_it(not_operator_input: str) -> None:
    first = typed(word())
    notice = not_operator_input + word()
    state = operator(
        first, queued(protocol.ENQUEUE, notice), queued(protocol.ENQUEUE, word()), queued(protocol.DEQUEUE)
    )
    assert (state[held_records.RECORD], state[held_records.MARKER]) == (first, None)


def test_must_cancel_a_waiting_message_the_operator_pulled_back() -> None:
    pulled, edited = word(), word()
    kept = queued(protocol.ENQUEUE, edited)
    state = operator(
        typed(word()),
        queued(protocol.ENQUEUE, pulled),
        queued(protocol.POP_ALL, pulled),
        kept,
        queued(protocol.DEQUEUE),
    )
    assert state[held_records.RECORD] == kept


def test_control_a_delivered_message_outlasts_a_pull_back() -> None:
    text = word()
    enqueued = queued(protocol.ENQUEUE, text)
    state = operator(typed(word()), enqueued, queued(protocol.REMOVE, text), queued(protocol.POP_ALL))
    assert state[held_records.RECORD] == enqueued


def test_must_keep_the_queued_identity_when_its_record_flushes() -> None:
    text = word()
    records = (typed(word()), queued(protocol.ENQUEUE, text), queued(protocol.REMOVE, text))
    before = operator(*records)[held_records.MARKER]
    assert operator(*records, carried(text))[held_records.MARKER] == before


def test_control_a_message_no_queue_explains_is_a_new_one() -> None:
    text = word()
    newest = typed(word())
    state = operator(queued(protocol.ENQUEUE, text), queued(protocol.REMOVE, text), carried(text), newest)
    assert (state[held_records.RECORD], state[held_records.MARKER]) == (newest, None)


def test_must_keep_the_newer_queued_message_when_an_older_one_flushes() -> None:
    older, newer = word(), word()
    newer_enqueued = queued(protocol.ENQUEUE, newer)
    records = (
        queued(protocol.ENQUEUE, older),
        queued(protocol.REMOVE, older),
        newer_enqueued,
        queued(protocol.REMOVE, newer),
    )
    before = operator(*records)[held_records.MARKER]
    state = operator(*records, carried(older))
    assert (state[held_records.MARKER], state[held_records.RECORD]) == (before, newer_enqueued)


def test_must_ask_the_line_fold_for_its_kind_and_groups() -> None:
    lines, path = ReplayLines(()), folder(word())
    held_records.operator_state(path, fold_lines=lines)
    assert lines.asked == [(path, held_records.OPERATOR_KIND, held_records.OPERATOR_NEEDLES)]


def test_control_no_transcript_asks_the_line_fold_nothing() -> None:
    lines = ReplayLines([raw(typed(word()))])
    assert (held_records.operator_state(None, fold_lines=lines), lines.asked) == (held_records.fresh_operator(), [])


def test_must_take_nothing_from_an_operator_line_that_does_not_parse() -> None:
    state = held_records.fresh_operator()
    *kept, _ = raw(typed(word()))
    assert held_records.operator_step(state, bytes(kept), len(word())) == state


def test_control_an_operator_line_that_parses_is_the_newest_record() -> None:
    record = typed(word())
    assert (
        held_records.operator_step(held_records.fresh_operator(), raw(record), len(word()))[held_records.RECORD]
        == record
    )
