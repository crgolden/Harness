from typing import Any

from harness.hooks import parking_lot_fields
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from harness.transcripts import handle
from tests.artifact_results import as_text, fetched, listed
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures
from tests.words import word


def page() -> str:
    return protocol.ARTIFACT_PAGE_URL + word()


def question_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number()) + parking_lot_fields.ID_JOIN + word()


def status() -> dict[str, Any]:
    return {parking_lot_fields.STATUS: word()}


def call_record(call_id: str, tool: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    part = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call_id,
        protocol.TOOL_NAME_FIELD: tool,
        protocol.TOOL_INPUT_FIELD: tool_input,
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def read(
    call_id: str, url: str, action: str = protocol.ARTIFACT_LIST, tool: str = protocol.ARTIFACT_DATA, **extra: Any
) -> dict[str, Any]:
    tool_input = {
        protocol.ACTION: action,
        protocol.ARTIFACT_URL: url,
        protocol.COLLECTION: parking_lot_fields.QUESTIONS,
        **extra,
    }
    return call_record(call_id, tool, tool_input)


def result_of(call_id: str, content: str, error: bool = False) -> dict[str, Any]:
    part = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: call_id,
        protocol.IS_ERROR: error,
        protocol.CONTENT: content,
    }
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def result(call_id: str, doc_id: str, error: bool = False) -> dict[str, Any]:
    return result_of(call_id, as_text(listed([(doc_id, status())])), error)


def found(records: list[dict[str, Any]], own: str, doc_id: str) -> dict[str, str]:
    files = FakeFiles()
    path = transcript_fixtures.placed(files.temp, word())
    transcript_fixtures.write_bytes(files, path, compact_lines(*records))
    shorts = {check.short_question_id(doc_id)}
    return check.peer_page_questions(path, own, shorts, adapters=fake_adapters(files))


def test_must_name_a_question_read_from_another_page_with_that_page() -> None:
    call, peer, doc_id = word(), page(), question_id()
    assert found([read(call, peer), result(call, doc_id)], page(), doc_id) == {doc_id.lower(): peer}


def test_must_name_a_question_a_get_of_another_page_returned() -> None:
    call, peer, doc_id = word(), page(), question_id()
    records = [
        read(call, peer, protocol.ARTIFACT_GET, **{protocol.DOC_ID: doc_id}),
        result_of(call, as_text(fetched(status()))),
    ]
    assert found(records, page(), doc_id) == {doc_id.lower(): peer}


def test_must_name_a_question_a_query_of_another_page_returned() -> None:
    call, peer, doc_id = word(), page(), question_id()
    records = [read(call, peer, protocol.ARTIFACT_QUERY), result(call, doc_id)]
    assert found(records, page(), doc_id) == {doc_id.lower(): peer}


def test_must_name_a_question_a_db_list_of_another_page_returned() -> None:
    call, peer, doc_id = word(), page(), question_id()
    tool_input = {protocol.DB_SLUG: peer, protocol.COLLECTION: parking_lot_fields.QUESTIONS}
    records = [call_record(call, protocol.DB_LIST, tool_input), result(call, doc_id)]
    assert found(records, page(), doc_id) == {doc_id.lower(): peer}


def test_must_keep_the_first_page_a_question_was_read_from() -> None:
    first_call, second_call, first, second, doc_id = word(), word(), page(), page(), question_id()
    records = [
        read(first_call, first),
        result(first_call, doc_id),
        read(second_call, second),
        result(second_call, doc_id),
    ]
    assert found(records, page(), doc_id) == {doc_id.lower(): first}


def test_control_a_read_of_this_sessions_own_page_names_no_peer_question() -> None:
    call, own, doc_id = word(), page(), question_id()
    assert found([read(call, own), result(call, doc_id)], own, doc_id) == {}


def test_must_name_the_peer_page_of_a_question_first_read_from_this_sessions_own_page() -> None:
    own_call, peer_call, own, peer, doc_id = word(), word(), page(), page(), question_id()
    records = [read(own_call, own), result(own_call, doc_id), read(peer_call, peer), result(peer_call, doc_id)]
    assert found(records, own, doc_id) == {doc_id.lower(): peer}


def test_control_a_question_the_stop_names_no_short_id_of_is_not_sought() -> None:
    call, peer, doc_id = word(), page(), question_id()
    assert found([read(call, peer), result(call, doc_id)], page(), question_id()) == {}


def test_control_a_longer_question_number_is_not_the_question_named() -> None:
    call, peer, doc_id = word(), page(), question_id()
    longer = check.short_question_id(doc_id) + str(generated.number()) + parking_lot_fields.ID_JOIN + word()
    assert found([read(call, peer), result(call, longer)], page(), doc_id) == {}


def test_control_no_transcript_names_no_peer_question() -> None:
    shorts = {check.short_question_id(question_id())}
    assert check.peer_page_questions(handle.EMPTY, page(), shorts, adapters=fake_adapters()) == {}


def test_control_a_write_to_another_page_names_no_peer_question() -> None:
    call, doc_id = word(), question_id()
    assert found([read(call, page(), protocol.ARTIFACT_SET), result(call, doc_id)], page(), doc_id) == {}


def test_control_another_tool_names_no_peer_question() -> None:
    call, doc_id = word(), question_id()
    assert found([read(call, page(), tool=protocol.ARTIFACT), result(call, doc_id)], page(), doc_id) == {}


def test_control_an_errored_result_names_no_peer_question() -> None:
    call, doc_id = word(), question_id()
    assert found([read(call, page()), result(call, doc_id, error=True)], page(), doc_id) == {}


def test_control_a_result_of_another_call_names_no_peer_question() -> None:
    doc_id = question_id()
    assert found([read(word(), page()), result(word(), doc_id)], page(), doc_id) == {}
