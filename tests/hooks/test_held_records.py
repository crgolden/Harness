from collections.abc import Callable

import pytest

from harness.hooks import held_records
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, text_lines
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import Record, compact_line, compact_lines
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

EDIT_TOOL = picks.first(check.WRITE_TOOLS)


def written(*records: Record) -> tuple[handle.Session, Adapters]:
    files, transcript = FakeFiles(), handle.named(folder(word()))
    return transcript_fixtures.write_bytes(files, transcript, compact_lines(*records)), fake_adapters(files)


def work(*records: Record, after: session.WorkMark = session.NO_WORK) -> int | None:
    path, adapters = written(*records)
    found = held_records.work_since(path, after, counted=adapters)
    return None if found is None else found.moved


def mark(*records: Record) -> session.WorkMark | None:
    path, adapters = written(*records)
    found = held_records.work_since(path, None, counted=adapters)
    return None if found is None else found.mark


def held(*records: Record) -> list[session.HeldCall]:
    path, adapters = written(*records)
    return session.known(session.held_calls(path, transcripts=adapters))


def operator(*records: Record) -> session.OperatorInput | None:
    path, adapters = written(*records)
    return session.known(session.newest_operator_input(path, transcripts=adapters))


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


def unmarked(text: str) -> Record:
    return {name: value for name, value in typed(text).items() if name != protocol.ORIGIN}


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


def test_must_count_no_work_when_a_held_call_flushes_into_its_record() -> None:
    block = call(word())
    before = mark(request(), blob(block))
    assert before is not None
    after = (request(), blob(block), made(block))
    assert (work(*after, after=before), held(*after)) == (check.NO_COUNT, [])


def test_control_a_call_made_after_the_mark_counts_as_work() -> None:
    turn, made_records = [request(), blob(call(word()))], [made(call(word()))]
    before = mark(*turn)
    assert before is not None
    assert work(*turn, *made_records, after=before) == len(made_records)


def test_control_an_unmoved_transcript_counts_no_work_since_its_mark() -> None:
    turn = [made(call(word())), request(), blob(call(word()))]
    before = mark(*turn)
    assert before is not None
    assert work(*turn, after=before) == 0


def test_must_round_trip_a_saved_work_mark() -> None:
    found = session.WorkMark(generated.number(), (word(), word()))
    assert session.saved_work_mark(found.saved()) == found


@pytest.mark.parametrize("saved", [None, [], [True], [word()], [len(word()), len(word())]])
def test_control_a_saved_value_that_is_no_mark_reads_as_none(saved: object) -> None:
    assert session.saved_work_mark(saved) is None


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
    assert held_records.work_since(handle.EMPTY, None, counted=fake_adapters()) == session.WorkSince(
        session.NO_WORK, check.NO_COUNT
    )


def test_must_note_a_held_edit_as_edited() -> None:
    edited, facts = word(), check.fresh_facts()
    check.note_held_calls(facts, held(*held_turn(edited)))
    assert edited in facts[check.EDITED]


def test_control_no_held_call_notes_no_edit() -> None:
    facts = check.fresh_facts()
    check.note_held_calls(facts, [])
    assert (facts[check.EDITED], facts[check.HELD_CALLS]) == (set(), check.NO_COUNT)


def test_must_count_a_held_call_among_the_tool_and_work_uses() -> None:
    facts, calls = check.fresh_facts(), held(*held_turn(word()))
    check.note_held_calls(facts, calls)
    assert (facts[check.TOOL_USES], facts[check.WORK_USES], facts[check.HELD_CALLS]) == (
        len(calls),
        len(calls),
        len(calls),
    )


def saved_mark() -> session.WorkMark:
    return session.WorkMark(generated.number())


def test_must_count_work_since_the_saved_mark_when_the_transcript_shows_none() -> None:
    moved = generated.number()
    found = session.WorkSince(saved_mark(), moved)
    assert check.work_since_saved_mark((check.NO_COUNT, check.NO_COUNT), saved_mark(), found) == (moved, moved)


def test_control_no_work_since_the_mark_leaves_the_transcript_count() -> None:
    unmoved = (check.NO_COUNT, check.NO_COUNT)
    assert (
        check.work_since_saved_mark(unmoved, saved_mark(), session.WorkSince(saved_mark(), check.NO_COUNT)) == unmoved
    )


def test_must_keep_the_transcript_count_when_it_shows_work() -> None:
    since = len(word())
    found = session.WorkSince(saved_mark(), since + generated.number())
    assert check.work_since_saved_mark((since, since), saved_mark(), found) == (since, since)


def test_must_ignore_work_when_no_mark_was_saved() -> None:
    unmoved = (check.NO_COUNT, check.NO_COUNT)
    assert check.work_since_saved_mark(unmoved, None, session.WorkSince(saved_mark(), generated.number())) == unmoved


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


type Seen = tuple[str | None, str, int] | None


def seen(found: session.OperatorInput | None) -> Seen:
    return None if found is None else (found.text, found.marker, found.start)


def grown(records: list[Record]) -> list[Seen]:
    files, transcript = FakeFiles(), handle.named(folder(word()))
    adapters = fake_adapters(files)
    answers = []
    for count in range(1, len(records) + 1):
        transcript_fixtures.write_bytes(files, transcript, compact_lines(*records[:count]))
        answers.append(seen(session.known(session.newest_operator_input(transcript, transcripts=adapters))))
    return answers


def built_whole(records: list[Record]) -> list[Seen]:
    return [seen(operator(*records[:count])) for count in range(1, len(records) + 1)]


def pulled_back_then_edited() -> list[Record]:
    pulled = word()
    return [
        typed(word()),
        queued(protocol.ENQUEUE, pulled),
        queued(protocol.POP_ALL, pulled),
        queued(protocol.ENQUEUE, word()),
        queued(protocol.DEQUEUE),
    ]


def notice_ahead_of_a_message() -> list[Record]:
    notice = picks.first(protocol.NOT_OPERATOR_QUEUE_OPENS) + word()
    return [typed(word()), queued(protocol.ENQUEUE, notice), queued(protocol.ENQUEUE, word()), queued(protocol.DEQUEUE)]


def older_flushed_after_newer() -> list[Record]:
    older, newer = word(), word()
    return [
        queued(protocol.ENQUEUE, older),
        queued(protocol.REMOVE, older),
        queued(protocol.ENQUEUE, newer),
        queued(protocol.REMOVE, newer),
        carried(older),
        carried(newer),
    ]


def rider_between_messages() -> list[Record]:
    text = word()
    return [typed(word()), ridden(word()), queued(protocol.ENQUEUE, text), queued(protocol.REMOVE, text), typed(text)]


def same_text_queued_twice() -> list[Record]:
    text = word()
    return [
        queued(protocol.ENQUEUE, text),
        queued(protocol.ENQUEUE, text),
        queued(protocol.REMOVE, text),
        carried(text),
        queued(protocol.REMOVE, text),
        queued(protocol.POP_ALL),
    ]


QUEUE_CASES = (
    pulled_back_then_edited,
    notice_ahead_of_a_message,
    older_flushed_after_newer,
    rider_between_messages,
    same_text_queued_twice,
)


@pytest.mark.parametrize("case", QUEUE_CASES)
def test_must_answer_the_same_newest_input_whether_the_store_grew_or_was_built_whole(
    case: Callable[[], list[Record]],
) -> None:
    records = case()
    assert grown(records) == built_whole(records)


def test_control_no_transcript_has_no_newest_input() -> None:
    assert session.newest_operator_input(handle.EMPTY, transcripts=fake_adapters()) is None


def test_must_take_nothing_from_an_operator_line_that_does_not_parse() -> None:
    files, transcript = FakeFiles(), handle.named(folder(word()))
    *kept, _ = compact_line(typed(word())).rstrip()
    transcript_fixtures.write_bytes(files, transcript, bytes(kept) + text_lines.LINE_END.encode())
    assert session.newest_operator_input(transcript, transcripts=fake_adapters(files)) is None


def test_must_deliver_the_waiting_message_after_a_text_never_queued_is_removed() -> None:
    text = word()
    found = operator(queued(protocol.ENQUEUE, text), queued(protocol.REMOVE, peer_text()), queued(protocol.DEQUEUE))
    assert found is not None
    assert found.text == text


def peer_message(attributes: list[str], body: str) -> str:
    head = plain_words.SPACE.join([protocol.PEER_MESSAGE_OPEN, *attributes])
    return head + protocol.TAG_CLOSE + body


def attribute(name: str) -> str:
    return protocol.TAG_ATTRIBUTE.format(name, word())


def test_must_take_the_peer_message_whose_removal_drops_its_hops() -> None:
    address, name, body = attribute(protocol.PEER_FROM_ATTRIBUTE), attribute(protocol.PEER_NAME_ATTRIBUTE), word()
    arrived, text = peer_message([address, attribute(protocol.PEER_HOPS_ATTRIBUTE), name], body), word()
    found = operator(
        queued(protocol.ENQUEUE, arrived),
        queued(protocol.REMOVE, peer_message([address, name], body)),
        queued(protocol.ENQUEUE, text),
        queued(protocol.DEQUEUE),
    )
    assert found is not None
    assert found.text == text


def after_a_lost_entry(notice: str, delivered: str, text: str) -> session.OperatorInput | None:
    return operator(
        queued(protocol.ENQUEUE, peer_text()),
        queued(protocol.ENQUEUE, notice),
        queued(protocol.DEQUEUE),
        unmarked(delivered),
        queued(protocol.ENQUEUE, text),
        queued(protocol.DEQUEUE),
    )


def test_must_close_the_notice_its_record_delivers_when_a_lost_entry_took_its_dequeue() -> None:
    notice, text = peer_text(), word()
    found = after_a_lost_entry(notice, notice, text)
    assert found is not None
    assert found.text == text


def test_control_a_record_saying_another_text_leaves_the_notice_waiting() -> None:
    assert after_a_lost_entry(peer_text(), word(), word()) is None


def test_control_a_record_with_no_origin_leaves_the_taken_message_the_newest() -> None:
    text = word()
    found = operator(typed(word()), queued(protocol.ENQUEUE, text), queued(protocol.DEQUEUE), unmarked(word()))
    assert found is not None
    assert found.text == text
