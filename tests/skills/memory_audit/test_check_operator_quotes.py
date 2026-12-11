import json
import os
from collections.abc import Iterator

from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.memory_audit import check_operator_quotes as check
from harness.skills.memory_audit import validate_memory
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles

SPACE = " "
COLON = ":"
COMMA = ", "
PERIOD = "."
BULLET = "- "
TAG_END = ">"
FRONTMATTER_MARK = "---"
NOT_MARKDOWN = generated.extension()


def date() -> str:
    return generated.calendar_day().isoformat()


def quoted(quote: str) -> str:
    return plain_words.DOUBLE_QUOTE + quote + plain_words.DOUBLE_QUOTE


def dated(quote: str) -> str:
    return (
        BULLET + check.OPEN_PARENTHESIS + quoted(quote) + COMMA + date() + check.CLOSE_PARENTHESIS + text_lines.LINE_END
    )


def operator_sentence(quote: str) -> str:
    return (
        generated.lowercase_token() + SPACE + check.OPERATOR_WORD + SPACE + quoted(quote) + PERIOD + text_lines.LINE_END
    )


def record(content: object, origin: str | None = None) -> dict[str, object]:
    made: dict[str, object] = {check.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: content}}
    if origin is not None:
        made[protocol.ORIGIN] = {check.KIND: origin}
    return made


def result(content: object, error: bool = False) -> dict[str, object]:
    block: dict[str, object] = {check.TYPE: protocol.TOOL_RESULT, protocol.CONTENT: content}
    if error:
        block[protocol.IS_ERROR] = True
    return block


def text_block(text: str) -> dict[str, object]:
    return {check.TYPE: check.TEXT, check.TEXT: text}


def rejected(text: str) -> dict[str, object]:
    said = (
        picks.first(check.REJECTION_LEADS)
        + SPACE
        + protocol.REJECTION_SAID
        + text_lines.LINE_END
        + text
        + text_lines.LINE_END
        + text_lines.LINE_END
        + check.REJECTION_TRAILER
    )
    return record([result(said, error=True)])


def answered(text: str) -> dict[str, object]:
    return record([result([text_block(picks.last(check.ANSWER_LEADS) + COLON + SPACE + text)])])


def rider(text: str, origin: str | None = None) -> dict[str, object]:
    return record([result(generated.lowercase_token()), text_block(text)], origin)


def pasted(text: str) -> str:
    attribute = generated.lowercase_token() + "=" + quoted(generated.lowercase_token())
    opening = "<" + protocol.PASTED_CONTENT + SPACE + attribute + TAG_END
    return opening + text + "</" + protocol.PASTED_CONTENT + TAG_END


class Store:
    def __init__(self) -> None:
        root = generated.upper_letter() + COLON + os.sep
        self.memory = os.path.join(root, generated.lowercase_token())
        self.projects = os.path.join(root, generated.lowercase_token())
        folder = os.path.join(self.projects, generated.lowercase_token())
        self.transcript = os.path.join(folder, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.files = FakeFiles()
        self.said: dict[str, list[str]] = {}
        self.records: list[dict[str, object]] = []

    def say(self, *texts: str) -> None:
        self.said.setdefault(self.transcript, []).extend(texts)
        self.write()

    def add(self, *records: dict[str, object]) -> None:
        self.records.extend(records)
        self.write()

    def write(self) -> None:
        self.files.write_text(self.transcript, "".join(json.dumps(made) + text_lines.LINE_END for made in self.records))

    def note(self, text: str, extension: str = workspace_names.MARKDOWN_SUFFIX) -> str:
        name = generated.file_name(extension)
        self.files.write_text(os.path.join(self.memory, name), text)
        return name

    def operator_texts(self, path: str) -> list[str]:
        return self.said.get(path, [])

    def flagged(self) -> set[str]:
        corpus = check.operator_corpus(self.projects, self.files, self.operator_texts)
        return {name for name, _, _ in check.unsourced(self.memory, corpus, self.files)}

    def run(self) -> tuple[int, list[str]]:
        return check.run(self.memory, self.projects, self.files, self.operator_texts)


def test_control_a_dated_quote_the_operator_typed_is_not_flagged() -> None:
    store, said = Store(), generated.text()
    store.say(said)
    assert store.note(dated(said)) not in store.flagged()


def test_must_flag_a_dated_quote_the_operator_never_wrote() -> None:
    store = Store()
    store.say(generated.text())
    assert store.note(dated(generated.text())) in store.flagged()


def test_control_case_and_punctuation_do_not_unsource_a_quote() -> None:
    store, said = Store(), generated.text()
    store.say(said + PERIOD)
    assert store.note(dated(said.upper())) not in store.flagged()


def test_control_a_sentence_naming_the_operator_attributes_its_typed_quote() -> None:
    store, said = Store(), generated.text()
    store.say(said)
    assert store.note(operator_sentence(said)) not in store.flagged()


def test_must_flag_an_unsourced_quote_in_a_sentence_naming_the_operator() -> None:
    store = Store()
    store.say(generated.text())
    assert store.note(operator_sentence(generated.text())) in store.flagged()


def test_control_a_quote_nobody_is_said_to_have_said_is_never_judged() -> None:
    store = Store()
    store.say(generated.text())
    line = generated.lowercase_token() + SPACE + quoted(generated.text()) + PERIOD + text_lines.LINE_END
    assert store.note(line) not in store.flagged()


def test_control_an_ellipsis_splits_a_quote_into_fragments_each_typed() -> None:
    store, first, second = Store(), generated.text(), generated.text()
    store.say(first + SPACE + generated.text() + SPACE + second)
    assert store.note(dated(first + SPACE + picks.first(check.ELLIPSES) + SPACE + second)) not in store.flagged()


def test_must_flag_a_quote_whose_one_fragment_was_never_typed() -> None:
    store, first = Store(), generated.text()
    store.say(first)
    assert store.note(dated(first + SPACE + picks.last(check.ELLIPSES) + SPACE + generated.text())) in store.flagged()


def test_control_a_quote_of_nothing_but_ellipses_is_never_flagged() -> None:
    store = Store()
    store.say(generated.text())
    assert store.note(dated("".join(check.ELLIPSES))) not in store.flagged()


def yaml_description(quote: str) -> str:
    escaped = check.ESCAPED_QUOTE + quote + check.ESCAPED_QUOTE
    value = generated.lowercase_token() + SPACE + check.OPEN_PARENTHESIS + escaped + COMMA + date()
    line = validate_memory.DESCRIPTION_KEY + validate_memory.KEY_END + SPACE + quoted(value + check.CLOSE_PARENTHESIS)
    return FRONTMATTER_MARK + text_lines.LINE_END + line + text_lines.LINE_END + FRONTMATTER_MARK + text_lines.LINE_END


def test_control_a_yaml_escaped_quote_of_typed_words_is_read_as_one_quote() -> None:
    store, said = Store(), generated.text()
    store.say(said)
    assert store.note(yaml_description(said)) not in store.flagged()


def test_must_flag_a_yaml_escaped_quote_the_operator_never_wrote() -> None:
    store = Store()
    store.say(generated.text())
    assert store.note(yaml_description(generated.text())) in store.flagged()


def test_must_flag_the_index_form_with_text_between_the_quote_and_its_date() -> None:
    store = Store()
    store.say(generated.text())
    between = COMMA + generated.lowercase_token() + COMMA + date() + check.CLOSE_PARENTHESIS
    assert (
        store.note(BULLET + check.OPEN_PARENTHESIS + quoted(generated.text()) + between + text_lines.LINE_END)
        in store.flagged()
    )


def test_control_a_short_quoted_token_earlier_in_the_line_keeps_the_pairing() -> None:
    store, said = Store(), generated.text()
    store.say(said)
    short = quoted(generated.lowercase_token(generated.positive_below(check.MIN_QUOTE_LENGTH)))
    assert store.note(short + SPACE + dated(said)) not in store.flagged()


def test_must_flag_words_the_operator_only_pasted_from_another_author() -> None:
    store, other = Store(), generated.text()
    store.say(generated.text() + SPACE + pasted(other))
    assert store.note(dated(other)) in store.flagged()


def test_control_words_typed_when_rejecting_a_tool_call_source_a_quote() -> None:
    store, said = Store(), generated.text()
    store.add(rejected(said))
    assert store.note(dated(said)) not in store.flagged()


def test_control_the_operators_answer_to_a_question_sources_a_quote() -> None:
    store, said = Store(), generated.text()
    store.add(answered(said))
    assert store.note(dated(said)) not in store.flagged()


def test_must_flag_a_quote_only_a_tool_result_carries() -> None:
    store, said = Store(), generated.text()
    store.say(generated.text())
    store.add(record([result(said)]))
    assert store.note(dated(said)) in store.flagged()


def test_must_flag_a_phrase_only_quoted_inside_a_read_result() -> None:
    store, said = Store(), generated.text()
    store.say(generated.text())
    store.add(
        record([result(generated.text() + text_lines.LINE_END + protocol.REJECTION_SAID + SPACE + said, error=True)])
    )
    assert store.note(dated(said)) in store.flagged()


def test_control_words_sent_while_a_tool_ran_source_a_quote() -> None:
    store, said = Store(), generated.text()
    store.add(rider(said))
    assert store.note(operator_sentence(said)) not in store.flagged()


def test_control_a_rider_of_human_origin_sources_a_quote() -> None:
    store, said = Store(), generated.text()
    store.add(rider(said, check.HUMAN))
    assert store.note(dated(said)) not in store.flagged()


def test_must_flag_a_rider_that_opens_as_a_harness_notice() -> None:
    store, said = Store(), generated.text()
    store.say(generated.text())
    store.add(rider(check.HARNESS_NOTICE + generated.lowercase_token() + TAG_END + said))
    assert store.note(dated(said)) in store.flagged()


def test_must_flag_a_rider_in_a_record_with_another_origin() -> None:
    store, said = Store(), generated.text()
    store.say(generated.text())
    store.add(rider(said, generated.lowercase_token()))
    assert store.note(dated(said)) in store.flagged()


def test_control_a_file_that_is_not_markdown_is_never_judged() -> None:
    store = Store()
    store.say(generated.text())
    store.note(dated(generated.text()), NOT_MARKDOWN)
    assert store.flagged() == set()


def test_control_only_transcripts_are_read_for_operator_words() -> None:
    store, said = Store(), generated.text()
    store.files.write_text(os.path.join(store.projects, generated.file_name(NOT_MARKDOWN)), json.dumps(rejected(said)))
    store.say(generated.text())
    assert store.note(dated(said)) in store.flagged()


def test_must_exit_1_naming_an_unsourced_quote_beside_real_operator_text() -> None:
    store, quote = Store(), generated.text()
    store.say(generated.text())
    name = store.note(dated(quote))
    unsourced = [check.UNSOURCED.format(name=name, number=text_lines.FIRST_LINE, quote=quote)]
    assert store.run() == (exit_codes.FAILED, [*unsourced, check.FLAGGED.format(count=len(unsourced))])


def test_control_exit_0_when_every_attributed_quote_was_typed() -> None:
    store, said = Store(), generated.text()
    store.say(said)
    store.note(dated(said))
    assert store.run() == (exit_codes.SUCCEEDED, [check.OK])


def test_must_fail_a_store_with_no_operator_text_at_all() -> None:
    store = Store()
    store.note(generated.text() + text_lines.LINE_END)
    assert store.run() == (exit_codes.FAILED, [check.NO_OPERATOR_TEXT.format(projects=store.projects)])


def test_must_report_the_line_number_of_an_unsourced_quote() -> None:
    store, quote = Store(), generated.text()
    store.say(generated.text())
    note = (generated.text(), dated(quote))
    name = store.note(text_lines.LINE_END.join(note))
    _, lines = store.run()
    assert check.UNSOURCED.format(name=name, number=len(note), quote=quote) in lines


def test_control_a_parenthetical_closed_before_the_quote_does_not_attribute_it() -> None:
    aside = check.OPEN_PARENTHESIS + generated.lowercase_token() + check.CLOSE_PARENTHESIS
    line = aside + SPACE + quoted(generated.text()) + SPACE + generated.lowercase_token() + SPACE + date()
    assert check.attributed_quotes(line) == []


def test_control_a_parenthetical_never_closed_does_not_attribute_its_quote() -> None:
    opened = check.OPEN_PARENTHESIS + quoted(generated.text())
    assert check.attributed_quotes(opened + SPACE + generated.lowercase_token() + SPACE + date()) == []


class FailingStream(FakeFiles):
    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]:
        first, *_ = super().stream_lines(path, errors)
        yield first
        raise OSError(path)


def test_must_keep_the_operator_texts_read_before_a_transcript_fails() -> None:
    path, said = generated.file_name(protocol.TRANSCRIPT_SUFFIX), generated.text()
    files = FailingStream()
    files.write_text(
        path,
        json.dumps(rejected(said)) + text_lines.LINE_END + json.dumps(answered(generated.text())) + text_lines.LINE_END,
    )
    assert [text.strip() for text in check.tool_result_operator_texts(path, files)] == [said]


def test_control_a_line_that_is_not_json_carries_no_operator_text() -> None:
    assert check.line_operator_texts(check.TOOL_RESULT_NEEDLE + COLON) == []


def test_control_a_message_that_is_not_an_object_carries_no_operator_text() -> None:
    made = {check.TYPE: protocol.USER, protocol.MESSAGE: protocol.TOOL_RESULT}
    assert check.line_operator_texts(json.dumps(made)) == []


def test_control_a_record_with_no_tool_result_block_carries_no_operator_text() -> None:
    assert check.line_operator_texts(json.dumps(record([text_block(protocol.TOOL_RESULT)]))) == []


def test_control_a_tool_result_whose_content_is_neither_text_nor_blocks_reads_as_no_text() -> None:
    assert check.result_text(result(generated.number())) is None


def test_control_a_tool_result_holding_no_text_carries_no_operator_text() -> None:
    made = record([result(generated.number())])
    assert check.line_operator_texts(json.dumps(made)) == []
