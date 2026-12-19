from collections.abc import Callable
from typing import Any, cast

from harness.hooks import parking_lot_fields, transcript_view
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.transcripts import folding
from tests.artifact_results import as_text, fetched, listed
from tests.words import word


def page() -> str:
    return protocol.ARTIFACT_PAGE_URL + word()


def question_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + word()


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


def found(records: list[dict[str, Any]], own: str) -> dict[str, str]:
    state = gate.fresh_peer_reads()
    for record in records:
        state = gate.fold_peer_question_reads(state, record)
    return gate.read_from_peers(state[gate.PEER_FOUND], own)


def test_must_name_a_question_read_from_another_page_with_that_page() -> None:
    call, peer, doc_id = word(), page(), question_id()
    assert found([read(call, peer), result(call, doc_id)], page()) == {doc_id.lower(): peer}


def test_must_name_a_question_a_get_of_another_page_returned() -> None:
    call, peer, doc_id = word(), page(), question_id()
    records = [
        read(call, peer, protocol.ARTIFACT_GET, **{protocol.DOC_ID: doc_id}),
        result_of(call, as_text(fetched(status()))),
    ]
    assert found(records, page()) == {doc_id.lower(): peer}


def test_must_name_a_question_a_query_of_another_page_returned() -> None:
    call, peer, doc_id = word(), page(), question_id()
    assert found([read(call, peer, protocol.ARTIFACT_QUERY), result(call, doc_id)], page()) == {doc_id.lower(): peer}


def test_must_name_a_question_a_db_list_of_another_page_returned() -> None:
    call, peer, doc_id = word(), page(), question_id()
    tool_input = {protocol.DB_SLUG: peer, protocol.COLLECTION: parking_lot_fields.QUESTIONS}
    records = [call_record(call, protocol.DB_LIST, tool_input), result(call, doc_id)]
    assert found(records, page()) == {doc_id.lower(): peer}


def test_must_keep_the_first_page_a_question_was_read_from() -> None:
    first_call, second_call, first, second, doc_id = word(), word(), page(), page(), question_id()
    records = [
        read(first_call, first),
        result(first_call, doc_id),
        read(second_call, second),
        result(second_call, doc_id),
    ]
    assert found(records, page()) == {doc_id.lower(): first}


def test_control_a_read_of_this_sessions_own_page_names_no_peer_question() -> None:
    call, own = word(), page()
    assert found([read(call, own), result(call, question_id())], own) == {}


def test_must_name_the_peer_page_of_a_question_first_read_from_this_sessions_own_page() -> None:
    own_call, peer_call, own, peer, doc_id = word(), word(), page(), page(), question_id()
    records = [read(own_call, own), result(own_call, doc_id), read(peer_call, peer), result(peer_call, doc_id)]
    assert found(records, own) == {doc_id.lower(): peer}


class KindFold:
    def __init__(self) -> None:
        self.kinds: list[str] = []

    def __call__(self, path: str, kind: str, fresh: Callable[[], Any], step: Any) -> Any:
        self.kinds.append(kind)
        return fresh()


def test_must_fold_the_questions_reads_once_whatever_page_this_session_holds() -> None:
    fold, path = KindFold(), word()
    gate.peer_page_questions(path, page(), adapters=cast(Any, fold))
    gate.peer_page_questions(path, page(), adapters=cast(Any, fold))
    viewed = transcript_view.VIEW_KIND + folding.KIND_SEPARATOR + gate.PEER_QUESTIONS_KIND
    assert fold.kinds == [viewed, viewed]


def test_control_a_write_to_another_page_names_no_peer_question() -> None:
    call = word()
    assert found([read(call, page(), protocol.ARTIFACT_SET), result(call, question_id())], page()) == {}


def test_control_another_tool_names_no_peer_question() -> None:
    call = word()
    assert found([read(call, page(), tool=protocol.ARTIFACT), result(call, question_id())], page()) == {}


def test_control_an_errored_result_names_no_peer_question() -> None:
    call = word()
    assert found([read(call, page()), result(call, question_id(), error=True)], page()) == {}


def test_control_a_result_of_another_call_names_no_peer_question() -> None:
    assert found([read(word(), page()), result(word(), question_id())], page()) == {}
