from collections.abc import Sequence
from typing import Any

from harness.hooks import stop_check
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures

type Record = dict[str, Any]


class Asked:
    def __init__(self, texts: Sequence[str] = (), error: Exception | None = None) -> None:
        self.texts, self.error = list(texts), error
        self.asked: list[handle.Session] = []

    def __call__(self, transcript: handle.Session) -> list[str]:
        self.asked.append(transcript)
        if self.error is not None:
            raise self.error
        return self.texts


def user(content: object) -> Record:
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: content}}


def human(text: str) -> Record:
    return {**user(text), protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}}


def result(body: object) -> Record:
    return {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: generated.lowercase_token(),
        protocol.CONTENT: body,
    }


def queued(prompt: str) -> Record:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {protocol.TYPE: protocol.QUEUED_COMMAND, protocol.PROMPT: prompt},
    }


def peer_message() -> str:
    return protocol.PEER_MESSAGE_OPEN + protocol.TAG_CLOSE + generated.text()


def sources(*records: Record) -> list[str]:
    files = FakeFiles()
    path = transcript_fixtures.placed(files.temp)
    transcript_fixtures.write_bytes(files, path, compact_lines(*records))
    return stop_check.quoted_sources(path, since=fake_adapters(files))


def test_must_quote_every_tool_result_since_the_operator_in_order() -> None:
    first, second = generated.text(), generated.text()
    assert sources(human(generated.text()), user([result(first)]), user([result(second)])) == [first, second]


def test_must_quote_every_tool_result_of_a_transcript_holding_no_operator_line() -> None:
    first = generated.text()
    assert sources(user([result(first)])) == [first]


def test_control_a_tool_result_before_the_operators_newest_line_is_not_a_source() -> None:
    assert sources(user([result(generated.text())]), human(generated.text())) == []


def test_must_read_the_transcript_it_is_handed() -> None:
    since, transcript = Asked(), handle.named(generated.lowercase_token())
    stop_check.quoted_sources(transcript, since=since)
    assert since.asked == [transcript]


def test_must_join_the_text_pieces_of_a_listed_result_body() -> None:
    first, second = generated.text(), generated.text()
    body = [{protocol.TEXT: first}, generated.text(), {protocol.TEXT: second}]
    assert sources(user([result(body)])) == [text_lines.LINE_END.join([first, second])]


def test_must_quote_a_peer_message_typed_as_the_content() -> None:
    message = peer_message()
    assert sources(user(message)) == [message]


def test_must_quote_a_peer_message_carried_as_a_queued_prompt() -> None:
    message = peer_message()
    assert sources(queued(message)) == [message]


def test_control_operator_text_that_is_no_peer_message_is_not_a_source() -> None:
    assert sources(user(generated.text())) == []


def test_control_a_block_that_is_no_tool_result_is_not_a_source() -> None:
    assert sources(user([{protocol.TYPE: protocol.TEXT, protocol.TEXT: generated.text()}])) == []


def test_control_no_transcript_reads_nothing() -> None:
    since = Asked()
    assert (stop_check.quoted_sources(handle.EMPTY, since=since), since.asked) == ([], [])


def test_control_an_unreadable_transcript_quotes_nothing() -> None:
    since = Asked(error=OSError(generated.text()))
    assert stop_check.quoted_sources(handle.named(generated.lowercase_token()), since=since) == []
