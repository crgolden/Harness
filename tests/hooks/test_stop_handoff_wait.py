import json
from collections.abc import Collection
from typing import Any

from harness.hooks import audit_findings, parking_lot_fields
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import hook_marks
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.artifact_results import as_text, fetched, listed, tagged, text_block
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures
from tests.words import line, word

Record = dict[str, Any]


class Reads:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.board = word()
        self.transcript = transcript_fixtures.placed(self.files.temp, word())
        self.records: list[Record] = []
        self.asked: list[handle.Session] = []

    def read(self, url: str | None = None, action: str = protocol.ARTIFACT_GET, **call: Any) -> tuple[str, Record]:
        doc, data = word(), {word(): word()}
        self.add(call_record(doc, url or self.board, action, **call), result_record(call_id(doc), document(doc, data)))
        return doc, data

    def add(self, *records: Record) -> None:
        self.records.extend(records)

    def results(
        self, transcript: handle.Session, names: Collection[str], wanted: session.InputTest
    ) -> list[session.CallResult]:
        self.asked.append(transcript)
        transcript_fixtures.write_bytes(self.files, transcript, compact_lines(*self.records))
        return check.process_turn_results(fake_adapters(self.files))(transcript, names, wanted)

    def rows(self) -> dict[str, Any]:
        return check.handoff_rows_read(self.transcript, self.board, results=self.results)


def call_id(doc: str) -> str:
    return protocol.TOOL_USE + doc


def call_record(doc: str, url: str, action: str, **call: Any) -> Record:
    return {
        protocol.TYPE: protocol.ASSISTANT,
        protocol.MESSAGE: {
            protocol.CONTENT: [
                {
                    protocol.TYPE: protocol.TOOL_USE,
                    protocol.BLOCK_ID: call_id(doc),
                    protocol.TOOL_NAME_FIELD: protocol.ARTIFACT_DATA,
                    protocol.TOOL_INPUT_FIELD: {
                        protocol.ACTION: action,
                        protocol.ARTIFACT_URL: url,
                        protocol.COLLECTION: check.HANDOFFS_COLLECTION,
                        protocol.DOC_ID: doc,
                        **call,
                    },
                }
            ]
        },
    }


def result_record(for_call: str, content: Any, **part: Any) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.MESSAGE: {
            protocol.CONTENT: [
                {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: for_call, protocol.CONTENT: content, **part}
            ]
        },
    }


def document(doc: str, data: Any) -> str:
    return as_text(listed([(doc, data)]))


def refused_stop() -> Record:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {
            protocol.TYPE: protocol.HOOK_ADDITIONAL_CONTEXT,
            protocol.HOOK_EVENT: protocol.STOP_EVENT,
            protocol.CONTENT: [line(hook_marks.STOP_HOOK_MARK, word())],
        },
    }


def typed_message() -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.CONTENT: word()},
    }


def queued_message() -> Record:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}},
    }


def woken_turn() -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.TASK_NOTIFICATION},
        protocol.MESSAGE: {protocol.CONTENT: protocol.NOTIFICATION_OPEN + word() + protocol.NOTIFICATION_CLOSE},
    }


def short_question() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def test_must_find_a_get_of_a_board_row() -> None:
    reads = Reads()
    doc, data = reads.read()
    assert reads.rows() == {doc: data}


def test_must_find_a_list_of_the_board_rows() -> None:
    reads = Reads()
    doc, data = reads.read(action=protocol.ARTIFACT_LIST)
    assert reads.rows() == {doc: data}


def test_must_find_a_query_of_the_board_rows() -> None:
    reads = Reads()
    doc, data = reads.read(action=protocol.ARTIFACT_QUERY)
    assert reads.rows() == {doc: data}


def test_control_a_write_of_a_board_row_is_no_read() -> None:
    reads = Reads()
    reads.read(action=protocol.ARTIFACT_SET)
    assert reads.rows() == {}


def test_control_a_read_of_another_artifact_is_no_board_read() -> None:
    reads = Reads()
    reads.read(url=word())
    assert reads.rows() == {}


def test_control_a_read_of_another_collection_is_no_board_read() -> None:
    reads = Reads()
    reads.read(**{protocol.COLLECTION: word()})
    assert reads.rows() == {}


def test_must_read_a_board_url_ending_in_a_slash_as_the_board() -> None:
    reads = Reads()
    doc, data = reads.read(url=reads.board + check.URL_END)
    assert reads.rows() == {doc: data}


def test_control_the_result_of_another_call_holds_no_row() -> None:
    reads = Reads()
    doc = word()
    reads.add(call_record(doc, reads.board, protocol.ARTIFACT_GET), result_record(word(), document(doc, {})))
    assert reads.rows() == {}


def test_control_a_result_that_errored_holds_no_row() -> None:
    reads = Reads()
    doc = word()
    reads.add(
        call_record(doc, reads.board, protocol.ARTIFACT_GET),
        result_record(call_id(doc), document(doc, {word(): word()}), **{protocol.IS_ERROR: True}),
    )
    assert reads.rows() == {}


def test_must_key_a_row_by_its_id_in_lowercase() -> None:
    reads = Reads()
    doc, data = word(), {word(): word()}
    reads.add(
        call_record(doc, reads.board, protocol.ARTIFACT_GET), result_record(call_id(doc), document(doc.upper(), data))
    )
    assert reads.rows() == {doc: data}


def test_must_read_the_rows_in_every_text_block_of_a_result() -> None:
    reads = Reads()
    doc, first, second = word(), word(), word()
    blocks = [
        {protocol.TYPE: protocol.TEXT, protocol.TEXT: document(first, {word(): word()})},
        {protocol.TYPE: protocol.TEXT, protocol.TEXT: document(second, {word(): word()})},
    ]
    reads.add(call_record(doc, reads.board, protocol.ARTIFACT_LIST), result_record(call_id(doc), blocks))
    assert reads.rows().keys() == {first, second}


def test_control_a_document_whose_data_is_no_mapping_holds_no_row() -> None:
    reads = Reads()
    doc = word()
    reads.add(call_record(doc, reads.board, protocol.ARTIFACT_GET), result_record(call_id(doc), document(doc, word())))
    assert reads.rows() == {}


def test_control_a_document_cut_short_holds_no_row() -> None:
    reads = Reads()
    doc = word()
    whole = json.dumps({protocol.BLOCK_ID: doc, protocol.DOCUMENT_DATA: {word(): word()}})
    cut = whole.removesuffix(picks.last(whole))
    result = as_text([text_block(word()), text_block(tagged([cut]))])
    reads.add(call_record(doc, reads.board, protocol.ARTIFACT_LIST), result_record(call_id(doc), result))
    assert reads.rows() == {}


def test_must_read_a_fetched_row_under_the_id_its_read_asked_for() -> None:
    reads = Reads()
    doc, data = word(), {word(): word()}
    reads.add(call_record(doc, reads.board, protocol.ARTIFACT_GET), result_record(call_id(doc), fetched(data)))
    assert reads.rows() == {doc: data}


def test_must_hold_a_board_read_across_refused_stops() -> None:
    reads = Reads()
    doc, data = reads.read()
    reads.add(refused_stop(), refused_stop())
    assert reads.rows() == {doc: data}


def test_must_start_the_reads_over_when_the_operator_types_a_message() -> None:
    reads = Reads()
    reads.read()
    reads.add(typed_message())
    assert reads.rows() == {}


def test_must_start_the_reads_over_when_the_operator_queues_a_message() -> None:
    reads = Reads()
    reads.read()
    reads.add(queued_message())
    assert reads.rows() == {}


def test_must_start_the_reads_over_when_a_notification_wakes_a_turn() -> None:
    reads = Reads()
    reads.read()
    reads.add(woken_turn())
    assert reads.rows() == {}


def test_must_find_a_read_made_after_a_new_turn_started() -> None:
    reads = Reads()
    reads.read()
    reads.add(typed_message())
    doc, data = reads.read()
    assert reads.rows() == {doc: data}


def test_must_ask_the_sessions_own_transcript_for_the_reads() -> None:
    reads = Reads()
    reads.rows()
    assert reads.asked == [reads.transcript]


def test_must_read_nothing_with_no_board() -> None:
    reads = Reads()
    assert (check.handoff_rows_read(reads.transcript, None, results=reads.results), reads.asked) == ({}, [])


def test_must_read_nothing_with_no_transcript() -> None:
    reads = Reads()
    assert (check.handoff_rows_read(handle.EMPTY, reads.board, results=reads.results), reads.asked) == ({}, [])


def unreadable(*_: Any) -> Any:
    raise OSError(word())


def test_must_read_no_rows_from_a_transcript_that_cannot_be_read() -> None:
    reads = Reads()
    assert check.handoff_rows_read(reads.transcript, reads.board, results=unreadable) == {}


def test_control_a_closed_row_holds_no_deferral() -> None:
    reads = Reads()
    doc = word()
    reads.add(
        call_record(doc, reads.board, protocol.ARTIFACT_GET),
        result_record(call_id(doc), document(doc, {parking_lot_fields.STATUS: word()})),
    )
    assert not check.deferral_holder_check(reads.rows(), {})(audit_findings.HANDOFF_PREFIX + doc)


def test_must_hold_a_deferral_on_an_open_row() -> None:
    reads = Reads()
    doc = word()
    reads.add(
        call_record(doc, reads.board, protocol.ARTIFACT_GET),
        result_record(call_id(doc), document(doc, {parking_lot_fields.STATUS: parking_lot_fields.OPEN})),
    )
    assert check.deferral_holder_check(reads.rows(), {})(audit_findings.HANDOFF_PREFIX + doc)


def test_must_pass_a_deferral_held_by_an_unsettled_parked_question_with_no_page_read() -> None:
    short = short_question()
    assert check.deferral_holder_check({}, {}, {short})(short)


def test_control_a_deferral_naming_no_parked_question_and_no_read_holds_nothing() -> None:
    assert not check.deferral_holder_check({}, {}, set())(short_question())
