import json
from collections.abc import Callable
from typing import Any

from harness.hooks import parking_lot_fields, transcript_view
from harness.hooks.declaration_fields import ASKS
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import narrowed

type Record = dict[str, Any]


def question_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def call(tool: str, tool_id: str, tool_input: Record) -> Record:
    return {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.TOOL_NAME_FIELD: tool,
        protocol.BLOCK_ID: tool_id,
        protocol.TOOL_INPUT_FIELD: tool_input,
    }


def page_call(tool_id: str, action: str, collection: str, data: Record | None = None) -> Record:
    tool_input: Record = {protocol.ACTION: action, protocol.COLLECTION: collection}
    if data is not None:
        tool_input[protocol.DOCUMENT_DATA] = data
    return call(protocol.ARTIFACT_DATA, tool_id, tool_input)


def result(tool_id: str, content: str) -> Record:
    return {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: tool_id,
        protocol.IS_ERROR: False,
        protocol.CONTENT: content,
    }


def text(words: str | None) -> Record:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: words}


def message(kind: str, content: list[Record]) -> Record:
    return {protocol.TYPE: kind, protocol.MESSAGE: {protocol.CONTENT: content}}


def data() -> Record:
    return {generated.lowercase_token(): generated.text()}


def line(record: object) -> bytes:
    return json.dumps(record).encode()


class LineFold:
    def __init__(self, lines: list[bytes]) -> None:
        self.lines = lines
        self.handed: list[tuple[str, str]] = []

    def __call__(
        self, path: str, kind: str, initial: Callable[[], Record], step: transcript_view.LineStep, digest: str
    ) -> Record:
        self.handed.append((kind, digest))
        state, offset = initial(), text_lines.FILE_START
        for raw in self.lines:
            state = step(state, raw, offset)
            offset += len(raw)
        return state


def collected(records: list[bytes]) -> list[Record]:
    def step(found: list[Record], projected: Record) -> list[Record]:
        return [*found, projected]

    return narrowed(
        transcript_view.folded(
            generated.lowercase_token(),
            generated.lowercase_token(),
            list,
            step,
            generated.hex_token(),
            fold=LineFold(records),
        ),
        list,
    )


def test_must_need_the_content_of_a_read_of_the_asks() -> None:
    assert transcript_view.call_needs_content({protocol.ACTION: protocol.ARTIFACT_GET, protocol.COLLECTION: ASKS})


def test_must_need_the_content_of_a_read_of_the_questions() -> None:
    read = {protocol.ACTION: protocol.ARTIFACT_LIST, protocol.COLLECTION: parking_lot_fields.QUESTIONS}
    assert transcript_view.call_needs_content(read)


def test_control_a_read_of_another_collection_needs_no_content() -> None:
    read = {protocol.ACTION: protocol.ARTIFACT_LIST, protocol.COLLECTION: generated.lowercase_token()}
    assert not transcript_view.call_needs_content(read)


def test_control_a_write_to_the_questions_needs_no_content() -> None:
    write = {protocol.ACTION: protocol.ARTIFACT_UPDATE, protocol.COLLECTION: parking_lot_fields.QUESTIONS}
    assert not transcript_view.call_needs_content(write)


def test_must_drop_the_data_of_a_write_outside_the_questions_and_asks() -> None:
    collection = generated.lowercase_token()
    write = {protocol.COLLECTION: collection, protocol.DOCUMENT_DATA: data()}
    assert transcript_view.trimmed_write(write) == {protocol.COLLECTION: collection}


def test_must_keep_the_data_of_a_write_to_the_questions() -> None:
    write = {protocol.COLLECTION: parking_lot_fields.QUESTIONS, protocol.DOCUMENT_DATA: data()}
    assert transcript_view.trimmed_write(write) == write


def test_must_trim_every_write_of_a_batch() -> None:
    collection = generated.lowercase_token()
    batch = {protocol.WRITES: [{protocol.COLLECTION: collection, protocol.DOCUMENT_DATA: data()}]}
    assert transcript_view.trimmed_input(batch) == {protocol.WRITES: [{protocol.COLLECTION: collection}]}


def test_control_an_input_that_is_no_mapping_is_kept_as_it_is() -> None:
    raw = generated.text()
    assert transcript_view.trimmed_input(raw) == raw


def test_must_record_whether_a_page_call_reads_the_questions() -> None:
    read, write = generated.lowercase_token(), generated.lowercase_token()
    calls: dict[str, Any] = {}
    transcript_view.project_part(page_call(read, protocol.ARTIFACT_QUERY, ASKS), calls, True)
    transcript_view.project_part(page_call(write, protocol.ARTIFACT_UPDATE, ASKS), calls, True)
    assert calls == {read: True, write: False}


def test_must_keep_a_page_call_with_its_trimmed_input() -> None:
    tool_id, collection = generated.lowercase_token(), generated.lowercase_token()
    part = page_call(tool_id, protocol.ARTIFACT_UPDATE, collection, data())
    expected = page_call(tool_id, protocol.ARTIFACT_UPDATE, collection)
    assert transcript_view.project_part(part, {}, True) == expected


def test_control_a_call_of_another_tool_is_dropped() -> None:
    part = call(generated.lowercase_token(), generated.lowercase_token(), data())
    assert transcript_view.project_part(part, {}, True) is None


def test_must_keep_the_content_of_a_result_of_a_read() -> None:
    tool_id, content = generated.lowercase_token(), generated.text()
    assert transcript_view.project_part(result(tool_id, content), {tool_id: True}, False) == result(tool_id, content)


def test_control_a_result_of_any_other_call_keeps_no_content() -> None:
    tool_id = generated.lowercase_token()
    projected = transcript_view.project_part(result(tool_id, generated.text()), {tool_id: False}, False)
    assert projected == {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: tool_id, protocol.IS_ERROR: False}


def test_must_drop_assistant_text_naming_no_question() -> None:
    assert transcript_view.project_part(text(generated.text()), {}, True) == text(None)


def test_must_keep_assistant_text_naming_a_question() -> None:
    words = generated.text() + generated.blank() + question_id()
    assert transcript_view.project_part(text(words), {}, True) == text(words)


def test_must_keep_text_that_is_no_assistant_s() -> None:
    words = generated.text()
    assert transcript_view.project_part(text(words), {}, False) == text(words)


def test_control_a_block_of_another_kind_is_dropped() -> None:
    assert transcript_view.project_part({protocol.TYPE: protocol.IMAGE}, {}, False) is None


def test_must_read_a_lone_result_of_an_unseen_call_as_bare() -> None:
    assert transcript_view.bare_result([result(generated.lowercase_token(), generated.text())], {})


def test_control_a_result_with_text_riding_beside_it_is_not_bare() -> None:
    content = [result(generated.lowercase_token(), generated.text()), text(generated.text())]
    assert not transcript_view.bare_result(content, {})


def test_control_a_result_of_a_seen_call_is_not_bare() -> None:
    tool_id = generated.lowercase_token()
    assert not transcript_view.bare_result([result(tool_id, generated.text())], {tool_id: False})


def test_control_content_holding_no_result_is_not_bare() -> None:
    assert not transcript_view.bare_result([text(generated.text())], {})


def test_must_keep_only_the_record_marks_the_view_reads() -> None:
    origin = {protocol.ORIGIN_KIND: protocol.HUMAN}
    record = {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: origin,
        protocol.IS_META: True,
        protocol.UUID: generated.lowercase_token(),
    }
    expected = {protocol.TYPE: protocol.USER, protocol.ORIGIN: origin, protocol.IS_META: True}
    assert transcript_view.project(record, {}) == expected


def test_must_keep_only_the_attachment_fields_the_view_reads() -> None:
    prompt = generated.text()
    attachment = {protocol.TYPE: protocol.QUEUED_COMMAND, protocol.PROMPT: prompt, protocol.UUID: generated.text()}
    projected = transcript_view.project({protocol.ATTACHMENT: attachment}, {})
    assert projected == {protocol.ATTACHMENT: {protocol.TYPE: protocol.QUEUED_COMMAND, protocol.PROMPT: prompt}}


def test_must_keep_message_content_that_is_plain_text() -> None:
    words = generated.text()
    projected = transcript_view.project({protocol.MESSAGE: {protocol.CONTENT: words}}, {})
    assert projected == {protocol.MESSAGE: {protocol.CONTENT: words}}


def test_must_empty_the_content_of_a_bare_result() -> None:
    record = message(protocol.USER, [result(generated.lowercase_token(), generated.text())])
    assert transcript_view.project(record, {}) == message(protocol.USER, [])


def test_control_content_holding_only_emptied_text_carries_nothing() -> None:
    projected = transcript_view.project(message(protocol.ASSISTANT, [text(generated.text())]), {})
    assert not transcript_view.carries_anything(projected)


def test_must_carry_a_record_holding_only_a_mark() -> None:
    assert transcript_view.carries_anything({protocol.IS_COMPACT_SUMMARY: True})


def test_must_want_a_line_holding_a_view_needle() -> None:
    assert transcript_view.wanted(transcript_view.OPERATOR_NEEDLE, {})


def test_must_want_the_result_line_of_a_seen_call() -> None:
    tool_id = generated.lowercase_token()
    assert transcript_view.wanted(line(result(tool_id, generated.text())), {tool_id: False})


def test_control_the_result_line_of_an_unseen_call_is_not_wanted() -> None:
    assert not transcript_view.wanted(line(result(generated.lowercase_token(), generated.text())), {})


def test_must_fold_nothing_with_no_transcript() -> None:
    initial = data()
    assert (
        transcript_view.folded(
            None, generated.text(), lambda: initial, dict.__or__, generated.hex_token(), fold=LineFold([])
        )
        == initial
    )


def test_must_hand_the_fold_its_kind_and_digest() -> None:
    kind, digest, fold = generated.text(), generated.hex_token(), LineFold([])
    transcript_view.folded(
        generated.lowercase_token(), kind, list, lambda state, record: [*state, record], digest, fold=fold
    )
    assert fold.handed == [(kind, digest)]


def test_must_fold_the_result_of_a_read_seen_on_an_earlier_line() -> None:
    tool_id, content = generated.lowercase_token(), generated.text()
    records = [
        line(message(protocol.ASSISTANT, [page_call(tool_id, protocol.ARTIFACT_GET, ASKS)])),
        line(message(protocol.USER, [result(tool_id, content)])),
    ]
    assert picks.second(collected(records)) == message(protocol.USER, [result(tool_id, content)])


def test_must_pass_over_a_line_that_is_no_json_object() -> None:
    operator = {protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}}
    records = [
        transcript_view.OPERATOR_NEEDLE + transcript_view.OPERATOR_NEEDLE,
        line([protocol.HUMAN]),
        line(operator),
    ]
    assert collected(records) == [operator]


def test_control_a_record_carrying_nothing_is_not_folded() -> None:
    assert collected([line(message(protocol.ASSISTANT, [text(generated.text())]))]) == []
