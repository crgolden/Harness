import os

from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.memory_audit import check_operator_quotes as check
from harness.skills.memory_audit import validate_memory
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles
from tests.transcript_records import compact_line, user
from tests.transcripts import transcript_fixtures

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
        generated.lowercase_token()
        + plain_words.SPACE
        + check.OPERATOR_WORD
        + plain_words.SPACE
        + quoted(quote)
        + PERIOD
        + text_lines.LINE_END
    )


def pasted(text: str) -> str:
    attribute = generated.lowercase_token() + "=" + quoted(generated.lowercase_token())
    opening = "<" + protocol.PASTED_CONTENT + plain_words.SPACE + attribute + TAG_END
    return opening + text + "</" + protocol.PASTED_CONTENT + TAG_END


class Store:
    def __init__(self) -> None:
        root = generated.upper_letter() + COLON + os.sep
        self.memory = os.path.join(root, generated.lowercase_token())
        self.projects = os.path.join(root, generated.lowercase_token())
        folder = os.path.join(self.projects, generated.lowercase_token())
        self.session_id = generated.session_id()
        self.transcript = transcript_fixtures.placed(folder, self.session_id)
        self.files = FakeFiles()
        self.said: dict[handle.Session, list[str] | session.Unavailable] = {}

    def say(self, *texts: str, transcript: handle.Session = handle.EMPTY) -> None:
        held = transcript or self.transcript
        self.said[held] = [*session.otherwise(self.said.get(held, []), []), *texts]
        transcript_fixtures.write_text(self.files, held, generated.text())

    def unavailable(self, why: session.Unavailable) -> None:
        self.said[self.transcript] = why
        transcript_fixtures.write_text(self.files, self.transcript, generated.text())

    def note(self, text: str, extension: str = workspace_names.MARKDOWN_SUFFIX) -> str:
        name = generated.file_name(extension)
        self.files.write_text(os.path.join(self.memory, name), text)
        return name

    def operator_texts(self, transcript: handle.Session) -> list[str] | session.Unavailable:
        return self.said.get(transcript, [])

    def flagged(self) -> set[str]:
        corpus, _ = check.operator_corpus(self.projects, self.files, self.operator_texts)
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
    line = generated.lowercase_token() + plain_words.SPACE + quoted(generated.text()) + PERIOD + text_lines.LINE_END
    assert store.note(line) not in store.flagged()


def test_control_an_ellipsis_splits_a_quote_into_fragments_each_typed() -> None:
    store, first, second = Store(), generated.text(), generated.text()
    store.say(first + plain_words.SPACE + generated.text() + plain_words.SPACE + second)
    assert (
        store.note(dated(first + plain_words.SPACE + picks.first(check.ELLIPSES) + plain_words.SPACE + second))
        not in store.flagged()
    )


def test_must_flag_a_quote_whose_one_fragment_was_never_typed() -> None:
    store, first = Store(), generated.text()
    store.say(first)
    assert (
        store.note(dated(first + plain_words.SPACE + picks.last(check.ELLIPSES) + plain_words.SPACE + generated.text()))
        in store.flagged()
    )


def test_control_a_quote_of_nothing_but_ellipses_is_never_flagged() -> None:
    store = Store()
    store.say(generated.text())
    assert store.note(dated("".join(check.ELLIPSES))) not in store.flagged()


def yaml_description(quote: str) -> str:
    escaped = check.ESCAPED_QUOTE + quote + check.ESCAPED_QUOTE
    value = generated.lowercase_token() + plain_words.SPACE + check.OPEN_PARENTHESIS + escaped + COMMA + date()
    line = (
        validate_memory.DESCRIPTION_KEY
        + validate_memory.KEY_END
        + plain_words.SPACE
        + quoted(value + check.CLOSE_PARENTHESIS)
    )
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
    assert store.note(short + plain_words.SPACE + dated(said)) not in store.flagged()


def test_must_flag_words_the_operator_only_pasted_from_another_author() -> None:
    store, other = Store(), generated.text()
    store.say(generated.text() + plain_words.SPACE + pasted(other))
    assert store.note(dated(other)) in store.flagged()


def test_control_a_file_that_is_not_markdown_is_never_judged() -> None:
    store = Store()
    store.say(generated.text())
    store.note(dated(generated.text()), NOT_MARKDOWN)
    assert store.flagged() == set()


def test_control_only_transcripts_are_read_for_operator_words() -> None:
    store, said = Store(), generated.text()
    store.say(said, transcript=transcript_fixtures.misnamed(store.projects, NOT_MARKDOWN))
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


def test_must_fail_naming_a_transcript_whose_words_could_not_be_read() -> None:
    store, said = Store(), generated.text()
    store.say(said, transcript=transcript_fixtures.placed(store.projects))
    store.unavailable(session.Unavailable.UNREADABLE)
    store.note(dated(said))
    why = session.Unavailable.UNREADABLE.value
    assert store.run() == (exit_codes.FAILED, [check.UNREAD.format(session=store.session_id, why=why)])


def test_control_a_transcript_gone_since_it_was_listed_adds_no_words_and_fails_nothing() -> None:
    store, said = Store(), generated.text()
    store.say(said, transcript=transcript_fixtures.placed(store.projects))
    store.unavailable(session.Unavailable.MISSING)
    store.note(dated(said))
    assert store.run() == (exit_codes.SUCCEEDED, [check.OK])


def test_must_read_the_words_a_transcript_holds() -> None:
    files, path, said = (
        FakeFiles(),
        transcript_fixtures.placed(generated.lowercase_token()),
        generated.text(),
    )
    transcript_fixtures.write_bytes(files, path, compact_line(user(said)))
    assert check.operator_said(path, files=files) == [said]


def test_must_answer_missing_for_a_transcript_that_is_gone() -> None:
    gone = transcript_fixtures.placed(generated.lowercase_token())
    assert check.operator_said(gone, files=FakeFiles()) is session.Unavailable.MISSING


def test_must_report_the_line_number_of_an_unsourced_quote() -> None:
    store, quote = Store(), generated.text()
    store.say(generated.text())
    note = (generated.text(), dated(quote))
    name = store.note(text_lines.LINE_END.join(note))
    _, lines = store.run()
    assert check.UNSOURCED.format(name=name, number=len(note), quote=quote) in lines


def test_control_a_parenthetical_closed_before_the_quote_does_not_attribute_it() -> None:
    aside = check.OPEN_PARENTHESIS + generated.lowercase_token() + check.CLOSE_PARENTHESIS
    line = (
        aside
        + plain_words.SPACE
        + quoted(generated.text())
        + plain_words.SPACE
        + generated.lowercase_token()
        + plain_words.SPACE
        + date()
    )
    assert check.attributed_quotes(line) == []


def test_control_a_parenthetical_never_closed_does_not_attribute_its_quote() -> None:
    opened = check.OPEN_PARENTHESIS + quoted(generated.text())
    assert (
        check.attributed_quotes(opened + plain_words.SPACE + generated.lowercase_token() + plain_words.SPACE + date())
        == []
    )
