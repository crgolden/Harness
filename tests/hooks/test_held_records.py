import pytest

from harness.hooks import held_records
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import Record, compact_line, compact_lines
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

EDIT_TOOL = picks.first(gate.WRITE_TOOLS)


def written(*records: Record) -> tuple[handle.Session, Adapters]:
    files, transcript = FakeFiles(), handle.named(folder(word()))
    return transcript_fixtures.write_bytes(files, transcript, compact_lines(*records)), fake_adapters(files)


def work(*records: Record) -> int | None:
    path, adapters = written(*records)
    return held_records.work_total(path, counted=adapters)


def held(*records: Record) -> list[session.HeldCall]:
    path, adapters = written(*records)
    return session.known(session.held_calls(path, transcripts=adapters))


def operator(*records: Record) -> session.OperatorInput | None:
    path, adapters = written(*records)
    return session.known(session.newest_operator_input(path, transcripts=adapters))


def waiting(*records: Record) -> bool:
    path, adapters = written(*records)
    return session.known(session.operator_input_waiting(path, transcripts=adapters))


def peer_text() -> str:
    return protocol.PEER_MESSAGE_OPEN + word()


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


def ridden(text: str) -> Record:
    result = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: word()}
    said = {protocol.TYPE: protocol.TEXT, protocol.TEXT: text}
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: word(),
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [result, said]},
    }


def held_turn(edited: str) -> list[Record]:
    return [made(call(word())), request(), blob(call(edited)), request()]


def marker(found: session.OperatorInput | None) -> str | None:
    return None if found is None else found.marker


def uuid_of(record: Record) -> str:
    return str(record[protocol.UUID])


def test_must_count_a_held_call_as_work() -> None:
    made_records = [made(call(word()))]
    turn = [*made_records, request(), blob(call(word())), request()]
    assert work(*turn) == len(made_records) + len(held(*turn))


def test_control_a_transcript_with_no_held_call_holds_none() -> None:
    assert held(made(call(word())), request()) == []


def test_must_skip_the_blobs_a_compaction_re_sends() -> None:
    assert held(made(call(word())), shape(), blob(call(word()))) == []


def test_must_skip_the_blobs_re_sent_after_a_compact_boundary() -> None:
    boundary = {protocol.TYPE: protocol.SYSTEM, protocol.SUBTYPE: protocol.COMPACT_BOUNDARY}
    assert held(request(), boundary, blob(call(word()))) == []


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
    [found] = held(*held_turn(edited))
    assert found.used.target == edited


def test_control_no_transcript_counts_no_work() -> None:
    assert held_records.work_total(handle.EMPTY, counted=fake_adapters()) == held_records.NO_WORK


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


def test_must_take_a_message_riding_a_tool_result_as_the_operator_s_newest() -> None:
    first, text = typed(word()), word()
    found = operator(first, ridden(text))
    assert found is not None
    assert (found.text, found.marker == uuid_of(first)) == (text, False)


def test_control_a_tagged_rider_is_no_operator_message() -> None:
    first = typed(word())
    assert marker(operator(first, ridden(protocol.TAG_OPEN + word()))) == uuid_of(first)


def test_must_take_a_delivered_queued_message_as_the_operator_s_newest() -> None:
    first, text = typed(word()), word()
    found = operator(first, queued(protocol.ENQUEUE, text), queued(protocol.REMOVE, text))
    assert found is not None
    assert (found.text, found.marker == uuid_of(first)) == (text, False)


def test_control_a_message_still_waiting_in_the_queue_is_not_the_newest() -> None:
    first = typed(word())
    assert marker(operator(first, queued(protocol.ENQUEUE, word()))) == uuid_of(first)


def test_must_take_a_message_its_record_carries_before_any_delivery() -> None:
    text = word()
    found = operator(typed(word()), queued(protocol.ENQUEUE, text), carried(text))
    assert found is not None
    assert found.text == text


@pytest.mark.parametrize("not_operator_input", protocol.NOT_OPERATOR_QUEUE_OPENS)
def test_control_a_queued_task_notification_is_no_operator_message(not_operator_input: str) -> None:
    first = typed(word())
    notice = not_operator_input + word()
    found = operator(first, queued(protocol.ENQUEUE, notice), queued(protocol.DEQUEUE))
    assert marker(found) == uuid_of(first)


@pytest.mark.parametrize("not_operator_input", protocol.NOT_OPERATOR_QUEUE_OPENS)
def test_must_deliver_a_queued_notice_ahead_of_the_operator_message_behind_it(not_operator_input: str) -> None:
    first = typed(word())
    notice = not_operator_input + word()
    found = operator(
        first, queued(protocol.ENQUEUE, notice), queued(protocol.ENQUEUE, word()), queued(protocol.DEQUEUE)
    )
    assert marker(found) == uuid_of(first)


def test_must_cancel_a_waiting_message_the_operator_pulled_back() -> None:
    pulled, edited = word(), word()
    found = operator(
        typed(word()),
        queued(protocol.ENQUEUE, pulled),
        queued(protocol.POP_ALL, pulled),
        queued(protocol.ENQUEUE, edited),
        queued(protocol.DEQUEUE),
    )
    assert found is not None
    assert found.text == edited


def test_control_a_delivered_message_outlasts_a_pull_back() -> None:
    text = word()
    found = operator(
        typed(word()), queued(protocol.ENQUEUE, text), queued(protocol.REMOVE, text), queued(protocol.POP_ALL)
    )
    assert found is not None
    assert found.text == text


def test_must_keep_the_queued_identity_when_its_record_flushes() -> None:
    text = word()
    records = (typed(word()), queued(protocol.ENQUEUE, text), queued(protocol.REMOVE, text))
    assert marker(operator(*records, carried(text))) == marker(operator(*records))


def test_control_a_message_no_queue_explains_is_a_new_one() -> None:
    text = word()
    newest = typed(word())
    found = operator(queued(protocol.ENQUEUE, text), queued(protocol.REMOVE, text), carried(text), newest)
    assert marker(found) == uuid_of(newest)


def test_must_keep_the_newer_queued_message_when_an_older_one_flushes() -> None:
    older, newer = word(), word()
    records = (
        queued(protocol.ENQUEUE, older),
        queued(protocol.REMOVE, older),
        queued(protocol.ENQUEUE, newer),
        queued(protocol.REMOVE, newer),
    )
    before = operator(*records)
    found = operator(*records, carried(older))
    assert found is not None
    assert (found.marker, found.text) == (marker(before), newer)


def test_control_no_transcript_has_no_newest_input() -> None:
    assert session.newest_operator_input(handle.EMPTY, transcripts=fake_adapters()) is None


def test_must_take_nothing_from_an_operator_line_that_does_not_parse() -> None:
    files, transcript = FakeFiles(), handle.named(folder(word()))
    *kept, _ = compact_line(typed(word())).rstrip()
    transcript_fixtures.write_bytes(files, transcript, bytes(kept) + text_lines.LINE_END.encode())
    assert session.newest_operator_input(transcript, transcripts=fake_adapters(files)) is None


def test_must_see_operator_input_waiting_in_the_queue() -> None:
    assert waiting(queued(protocol.ENQUEUE, word()))


def test_control_operator_input_taken_by_its_text_is_no_longer_waiting() -> None:
    said = word()
    assert not waiting(queued(protocol.ENQUEUE, said), queued(protocol.REMOVE, said))


def test_control_a_queue_holding_only_a_peer_message_holds_no_operator_input() -> None:
    assert not waiting(queued(protocol.ENQUEUE, peer_text()))


def test_control_operator_input_is_gone_once_the_queue_is_emptied() -> None:
    assert not waiting(queued(protocol.ENQUEUE, word()), queued(protocol.POP_ALL))


def test_must_keep_operator_input_waiting_when_a_text_never_queued_is_removed() -> None:
    assert waiting(queued(protocol.ENQUEUE, word()), queued(protocol.REMOVE, peer_text()))


def test_must_keep_operator_input_waiting_when_the_peer_message_ahead_of_it_is_dequeued() -> None:
    assert waiting(queued(protocol.ENQUEUE, peer_text()), queued(protocol.ENQUEUE, word()), queued(protocol.DEQUEUE))


def test_control_a_dequeue_naming_no_text_takes_the_oldest_operator_input() -> None:
    assert not waiting(queued(protocol.ENQUEUE, word()), queued(protocol.DEQUEUE))
