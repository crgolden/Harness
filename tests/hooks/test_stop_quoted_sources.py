from collections.abc import Sequence
from typing import Any

from harness.hooks import stop_check
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated

type Record = dict[str, Any]


class Since:
    def __init__(self, records: Sequence[Record] = (), error: Exception | None = None) -> None:
        self.records, self.error = list(records), error
        self.asked: list[str] = []

    def __call__(self, path: str) -> list[Record]:
        self.asked.append(path)
        if self.error is not None:
            raise self.error
        return self.records


def user(content: object) -> Record:
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: content}}


def result(body: object) -> Record:
    return {protocol.TYPE: protocol.TOOL_RESULT, protocol.CONTENT: body}


def peer_message() -> str:
    return protocol.PEER_MESSAGE_OPEN + protocol.TAG_CLOSE + generated.text()


def sources(*records: Record) -> list[str]:
    return stop_check.quoted_sources(generated.lowercase_token(), since=Since(records))


def test_must_quote_every_tool_result_since_the_operator_in_order() -> None:
    first, second = generated.text(), generated.text()
    assert sources(user([result(first)]), user([result(second)])) == [first, second]


def test_must_read_the_records_of_the_transcript_it_is_handed() -> None:
    since, transcript = Since(), generated.lowercase_token()
    stop_check.quoted_sources(transcript, since=since)
    assert since.asked == [transcript]


def test_must_join_the_text_pieces_of_a_listed_result_body() -> None:
    first, second = generated.text(), generated.text()
    body = [{protocol.TEXT: first}, generated.text(), {protocol.TEXT: second}]
    assert sources(user([result(body)])) == [text_lines.LINE_END.join([first, second])]


def test_must_quote_a_peer_message_typed_as_the_content() -> None:
    message = peer_message()
    assert sources(user(message)) == [message]


def test_must_quote_a_peer_message_carried_as_the_attachments_prompt() -> None:
    message = peer_message()
    assert sources({protocol.ATTACHMENT: {protocol.PROMPT: message}}) == [message]


def test_control_operator_text_that_is_no_peer_message_is_not_a_source() -> None:
    assert sources(user(generated.text())) == []


def test_control_a_block_that_is_no_tool_result_is_not_a_source() -> None:
    assert sources(user([{protocol.TYPE: protocol.TEXT, protocol.TEXT: generated.text()}])) == []


def test_control_no_transcript_reads_nothing() -> None:
    since = Since()
    assert (stop_check.quoted_sources(None, since=since), since.asked) == ([], [])


def test_control_an_unreadable_transcript_quotes_nothing() -> None:
    since = Since(error=OSError(generated.text()))
    assert stop_check.quoted_sources(generated.lowercase_token(), since=since) == []
