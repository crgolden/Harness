import dataclasses
from datetime import datetime
from typing import Any

from harness.hooks import operator_words as words
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, text_lines, utc_marks
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.parked_bench import later, moment
from tests.transcript_records import compact_lines, rejection, tool_result, tool_use
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word

type Record = dict[str, Any]

KEY = generated.lowercase_token()
PROMPT_ID = generated.lowercase_token()


def says_anything(text: str, key: str) -> bool:
    return True


def spoken() -> str:
    return line(KEY, generated.text())


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.path = transcript_fixtures.placed(folder(word()), generated.lowercase_token())
        self.records: list[Record] = []
        self.page: list[tuple[str, Any]] = []
        transcript_fixtures.write_bytes(self.files, self.path, b"")
        self.handled = words.process_words(fake_adapters(self.files))

    def add(self, *records: Record) -> None:
        self.records += records
        transcript_fixtures.write_bytes(self.files, self.path, compact_lines(*self.records))

    def words(self) -> words.Words:
        return dataclasses.replace(
            self.handled, answers=lambda transcript: self.page if transcript == self.path else []
        )

    def found(self) -> list[session.OperatorMessage]:
        return session.known(self.words().saying(self.path, says_anything, KEY))

    def timed(self, kinds: frozenset[session.Said]) -> list[tuple[float | None, str]]:
        return words.timed(self.found(), kinds)

    def texts(self, **window: Any) -> list[str]:
        return session.known(words.operator_texts(self.path, says_anything, KEY, words=self.words(), **window))

    def wrote(self, at: datetime) -> bool:
        return words.wrote_since(self.path, at.timestamp(), words=self.words())


def origin(kind: str = protocol.HUMAN) -> Record:
    return {protocol.ORIGIN_KIND: kind}


def stamped(record: Record, at: datetime | None) -> Record:
    if at is not None:
        record[protocol.TIMESTAMP] = utc_marks.record_stamp(at)
    return record


def typed(text: str, at: datetime | None = None, content: object = None) -> Record:
    record: Record = {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: origin(),
        protocol.MESSAGE: {protocol.CONTENT: text if content is None else content},
    }
    return stamped(record, at)


def queued(text: object, kind: str = protocol.HUMAN, at: datetime | None = None, kind_of: str | None = None) -> Record:
    attachment = {
        protocol.TYPE: kind_of or protocol.QUEUED_COMMAND,
        protocol.PROMPT: text,
        protocol.ORIGIN: origin(kind),
    }
    return stamped({protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}, at)


def rejected(feedback: str, at: datetime | None = None) -> Record:
    return stamped(rejection(feedback, generated.lowercase_token()), at)


def errored(text: str, at: datetime | None = None) -> Record:
    block = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: generated.lowercase_token(),
        protocol.CONTENT: text,
        protocol.IS_ERROR: True,
    }
    record = {
        protocol.TYPE: protocol.USER,
        protocol.MESSAGE: {protocol.CONTENT: [block]},
        protocol.TOOL_USE_RESULT: text,
    }
    return stamped(record, at)


def pinned(condition: object, at: datetime | None = None, sentinel: bool = True, kind_of: str | None = None) -> Record:
    attachment = {
        protocol.TYPE: kind_of or protocol.GOAL_STATUS,
        protocol.GOAL_SENTINEL: sentinel,
        protocol.GOAL_CONDITION: condition,
    }
    return stamped({protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}, at)


def last_prompt(text: object) -> Record:
    return {protocol.TYPE: protocol.LAST_PROMPT_RECORD, protocol.LAST_PROMPT: text}


def asked(answers: object, prompts: object = None) -> Record:
    result = {
        protocol.QUESTION_PROMPTS: [generated.text()] if prompts is None else prompts,
        protocol.QUESTION_ANSWERS: answers,
    }
    return tool_result(generated.text(), PROMPT_ID, **{protocol.TOOL_USE_RESULT: result})


def prompt() -> Record:
    return tool_use(protocol.ASK_USER_QUESTION, None, PROMPT_ID)


def absorbed(text: str, at: datetime) -> Record:
    return stamped(
        {
            protocol.TYPE: protocol.QUEUE_OPERATION,
            protocol.OPERATION: protocol.REMOVE,
            protocol.CONTENT: text,
            protocol.OPERATION_REASON: protocol.ABSORBED_MID_TURN,
        },
        at,
    )


def surfaced(text: str) -> Record:
    block = {protocol.TYPE: protocol.TEXT, protocol.TEXT: protocol.MID_TURN_PREFIX + text + protocol.MID_TURN_SUFFIX}
    message = {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]}
    return {protocol.TYPE: protocol.API_REQUEST_BLOB, protocol.MESSAGE: message}


def said(*records: Record) -> list[str]:
    bench = Bench()
    bench.add(*records)
    return bench.texts()


def test_must_read_a_typed_turn_as_the_operators() -> None:
    text = spoken()
    assert said(typed(text, moment())) == [text]


def test_must_read_a_queued_message_of_human_origin_as_the_operators() -> None:
    text = spoken()
    assert said(queued(text, at=moment())) == [text]


def test_control_a_peers_message_is_not_the_operators() -> None:
    record = typed(spoken(), moment())
    record[protocol.ORIGIN] = origin(protocol.PEER)
    assert said(record) == []


def test_control_an_attachment_that_is_no_queued_message_is_not_the_operators() -> None:
    assert said(queued(spoken(), at=moment(), kind_of=generated.lowercase_token())) == []


def test_control_a_record_with_no_origin_is_not_the_operators() -> None:
    record = typed(spoken(), moment())
    del record[protocol.ORIGIN]
    assert said(record) == []


def test_must_read_the_feedback_typed_on_a_rejected_tool_call() -> None:
    feedback = spoken()
    assert said(rejected(feedback, moment())) == [feedback]


def test_control_a_tool_error_that_is_no_rejection_is_not_the_operators() -> None:
    assert said(errored(spoken(), moment())) == []


def test_control_a_rejection_with_no_feedback_reads_as_nothing() -> None:
    assert said(rejected(generated.blank(), moment())) == []


def test_must_read_each_option_the_operator_chose_on_a_question_prompt() -> None:
    bench, first, second, at = Bench(), spoken(), spoken(), moment()
    bench.add(prompt(), stamped(asked({spoken(): first, spoken(): second}), at))
    seconds = at.timestamp()
    assert bench.timed(frozenset({session.Said.ANSWERED})) == [(seconds, first), (seconds, second)]


def test_control_a_blank_answer_is_no_text() -> None:
    bench = Bench()
    bench.add(prompt(), stamped(asked({spoken(): generated.blank()}), moment()))
    assert bench.found() == []


def test_control_a_tool_result_that_is_no_question_prompt_answers_nothing() -> None:
    bench = Bench()
    bench.add(prompt(), stamped(asked({spoken(): spoken()}, prompts=spoken()), moment()))
    assert bench.found() == []


def test_control_a_question_prompt_with_no_answer_map_answers_nothing() -> None:
    bench = Bench()
    bench.add(prompt(), stamped(asked([spoken()]), moment()))
    assert bench.found() == []


def test_control_a_question_answer_is_no_said_text() -> None:
    bench = Bench()
    bench.add(prompt(), stamped(asked({spoken(): spoken()}), moment()))
    assert bench.texts() == []


def test_must_fold_a_last_prompts_whitespace_and_drop_its_ellipsis() -> None:
    first, second = KEY, generated.lowercase_token()
    text = first + generated.blank() + text_lines.LINE_END + second + protocol.LAST_PROMPT_ELLIPSIS
    assert said(last_prompt(text)) == [first + plain_words.SPACE + second]


def test_control_a_last_prompt_that_is_only_its_ellipsis_reads_as_nothing() -> None:
    assert said(last_prompt(protocol.LAST_PROMPT_ELLIPSIS)) == []


def test_control_a_last_prompt_starting_a_known_text_adds_nothing() -> None:
    text, rest = spoken(), spoken()
    assert said(typed(text + plain_words.SPACE + rest, moment()), last_prompt(text)) == [
        text + plain_words.SPACE + rest
    ]


def test_control_a_slash_command_last_prompt_is_no_operator_text() -> None:
    assert said(last_prompt(protocol.COMMAND_SLASH + spoken())) == []


def test_control_a_harness_tagged_last_prompt_is_no_operator_text() -> None:
    assert said(last_prompt(protocol.TAG_OPEN + spoken())) == []


def test_control_a_repeated_last_prompt_is_kept_once() -> None:
    prompt = spoken()
    assert said(last_prompt(prompt), last_prompt(prompt)) == [prompt]


def test_must_read_the_condition_of_a_pinned_goal() -> None:
    bench, condition, at = Bench(), spoken(), moment()
    bench.add(pinned(condition, at))
    assert bench.timed(words.GOAL_KINDS) == [(at.timestamp(), condition)]


def test_control_a_goal_status_that_is_no_sentinel_pins_nothing() -> None:
    bench = Bench()
    bench.add(pinned(spoken(), moment(), sentinel=False))
    assert bench.timed(words.GOAL_KINDS) == []


def test_control_a_blank_goal_condition_pins_nothing() -> None:
    bench = Bench()
    bench.add(pinned(generated.blank(), moment()))
    assert bench.timed(words.GOAL_KINDS) == []


def test_control_an_attachment_that_is_no_goal_status_pins_nothing() -> None:
    bench = Bench()
    bench.add(pinned(spoken(), moment(), kind_of=generated.lowercase_token()))
    assert bench.timed(words.GOAL_KINDS) == []


def test_must_keep_a_mid_turn_message_the_harness_surfaced() -> None:
    at, text = moment(), spoken()
    assert said(absorbed(text, at), surfaced(text)) == [text]


def test_control_an_absorbed_text_never_surfaced_is_not_the_operators() -> None:
    assert said(absorbed(spoken(), moment())) == []


def test_control_a_mid_turn_message_its_attachment_recorded_counts_once() -> None:
    at, text = moment(), spoken()
    assert said(absorbed(text, at), surfaced(text), queued(text, at=at)) == [text]


def test_must_read_an_iso_timestamp_as_posix_seconds() -> None:
    at = moment()
    assert words.parse_timestamp(at.isoformat()) == at.timestamp()


def test_control_a_timestamp_that_is_no_text_reads_as_none() -> None:
    assert words.parse_timestamp(generated.number()) is None


def test_control_a_blank_timestamp_reads_as_none() -> None:
    assert words.parse_timestamp(generated.blank()) is None


def test_control_a_timestamp_that_is_no_date_reads_as_none() -> None:
    assert words.parse_timestamp(generated.text()) is None


def test_must_read_every_kind_of_operator_message_in_order() -> None:
    bench, at = Bench(), moment()
    first, second, refusal, mid, prompt = (
        spoken(),
        spoken(),
        spoken(),
        spoken(),
        spoken(),
    )
    bench.add(
        typed(first, at),
        queued(second, at=at),
        rejected(refusal, at),
        absorbed(mid, at),
        surfaced(mid),
        last_prompt(prompt),
    )
    seconds = at.timestamp()
    expected = [(seconds, first), (seconds, second), (seconds, refusal), (seconds, mid), (None, prompt)]
    assert bench.timed(words.SAID_KINDS) == expected


def test_control_the_session_s_own_text_is_no_operator_text() -> None:
    record = typed(spoken(), moment())
    record[protocol.TYPE] = protocol.ASSISTANT
    assert said(record) == []


def test_control_a_last_prompt_repeating_a_typed_turn_adds_nothing() -> None:
    text = spoken()
    assert said(typed(text, moment()), last_prompt(text)) == [text]


def test_control_a_last_prompt_repeating_a_prompt_claude_code_sent_adds_nothing() -> None:
    text = spoken()
    assert said(queued(text, kind=protocol.AUTO_CONTINUATION, at=moment()), last_prompt(text)) == []


def test_control_no_transcript_reads_nothing() -> None:
    assert words.operator_texts(handle.EMPTY, says_anything, KEY, words=Bench().words()) == []


def test_must_answer_missing_for_a_transcript_never_written() -> None:
    bench = Bench()
    missing = transcript_fixtures.placed(folder(word()), word())
    assert words.operator_texts(missing, says_anything, KEY, words=bench.words()) is session.Unavailable.MISSING


def test_must_count_only_messages_after_since() -> None:
    bench, at, kept = Bench(), moment(), spoken()
    bench.add(typed(spoken(), at), typed(kept, later(at)))
    assert bench.texts(since=at.timestamp()) == [kept]


def test_control_an_untimed_message_never_counts_after_since() -> None:
    bench = Bench()
    bench.add(last_prompt(spoken()))
    assert bench.texts(since=moment().timestamp()) == []


def test_must_count_only_messages_at_or_before_until() -> None:
    bench, at, kept = Bench(), moment(), spoken()
    bench.add(typed(kept, at), typed(spoken(), later(at)))
    assert bench.texts(until=at.timestamp()) == [kept]


def test_control_an_untimed_message_never_counts_before_until() -> None:
    bench = Bench()
    bench.add(last_prompt(spoken()))
    assert bench.texts(until=moment().timestamp()) == []


def test_must_count_a_pinned_goal_once_beside_its_typed_turn() -> None:
    condition, at = spoken(), moment()
    assert said(typed(condition, at), pinned(condition, at)) == [condition]


def test_must_count_a_pinned_goal_typed_mid_turn() -> None:
    condition = spoken()
    assert said(pinned(condition, moment())) == [condition]


def test_control_goals_left_out_leave_out_the_pinned_condition() -> None:
    bench = Bench()
    bench.add(pinned(spoken(), moment()))
    assert bench.texts(goals=False) == []


def test_control_a_pinned_goal_outside_the_window_is_left_out() -> None:
    bench, at = Bench(), moment()
    bench.add(pinned(spoken(), at))
    assert bench.texts(since=at.timestamp()) == []


def test_must_count_a_page_answer_within_the_window() -> None:
    bench, answer, at = Bench(), spoken(), moment()
    bench.page = [(at.isoformat(), answer)]
    assert bench.texts(until=at.timestamp()) == [answer]


def test_control_a_page_answer_outside_the_window_is_left_out() -> None:
    bench, at = Bench(), moment()
    bench.page = [(at.isoformat(), spoken())]
    assert bench.texts(since=at.timestamp()) == []


def test_must_keep_only_the_texts_saying_the_key() -> None:
    bench, kept = Bench(), line(word(), KEY, word())
    bench.add(typed(generated.text(), moment()), typed(kept, moment()))
    assert words.operator_texts(bench.path, words.says_phrase, KEY, words=bench.words()) == [kept]


def test_control_a_page_answer_not_saying_the_key_is_left_out() -> None:
    bench = Bench()
    bench.page = [(moment().isoformat(), generated.text())]
    assert words.operator_texts(bench.path, words.says_phrase, KEY, words=bench.words()) == []


def test_must_say_a_phrase_across_case_and_punctuation() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    text = line(word(), first.upper() + plain_words.FULL_STOP, second, word())
    assert words.says_phrase(text, line(first, second))


def test_control_words_apart_do_not_say_the_phrase() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    assert not words.says_phrase(line(first, word(), second), line(first, second))


def test_must_tell_the_operator_wrote_after_a_moment() -> None:
    bench, at = Bench(), moment()
    bench.add(typed(spoken(), later(at)))
    assert bench.wrote(at)


def test_control_a_message_at_the_moment_itself_is_not_after_it() -> None:
    bench, at = Bench(), moment()
    bench.add(typed(spoken(), at))
    assert not bench.wrote(at)


def test_control_a_message_before_the_moment_is_not_after_it() -> None:
    bench, at = Bench(), moment()
    bench.add(typed(spoken(), at))
    assert not bench.wrote(later(at))


def test_must_tell_a_page_answer_after_a_moment_is_the_operator_writing() -> None:
    bench, at = Bench(), moment()
    bench.page = [(later(at).isoformat(), spoken())]
    assert bench.wrote(at)


def test_control_a_pinned_goal_after_a_moment_is_no_operator_writing() -> None:
    bench, at = Bench(), moment()
    bench.add(pinned(spoken(), later(at)))
    assert not bench.wrote(at)


def test_control_an_untimed_message_is_no_writing_after_a_moment() -> None:
    bench, at = Bench(), moment()
    bench.add(typed(spoken(), at), last_prompt(spoken()))
    assert not bench.wrote(at)


def identified(record: Record) -> str:
    uuid = generated.lowercase_token()
    record[protocol.UUID] = uuid
    return uuid


def test_must_read_each_typed_message_and_each_rejection_with_its_record_and_time() -> None:
    bench, said, feedback = Bench(), spoken(), spoken()
    at = moment()
    said_at = later(at)
    refusal, message = rejected(feedback, at), typed(said, said_at)
    refused_id, said_id = identified(refusal), identified(message)
    bench.add(refusal, message)
    assert bench.found() == [
        session.OperatorMessage(session.Said.REJECTED, feedback, refused_id, at),
        session.OperatorMessage(session.Said.TYPED, said, said_id, said_at),
    ]


def test_must_read_each_answer_of_a_question_prompt_as_its_own_record() -> None:
    bench, first, second, at = Bench(), spoken(), spoken(), moment()
    answer = stamped(asked({spoken(): first, spoken(): second}), at)
    uuid = identified(answer)
    bench.add(prompt(), answer)
    assert bench.found() == [
        session.OperatorMessage(session.Said.ANSWERED, first, uuid, at),
        session.OperatorMessage(session.Said.ANSWERED, second, uuid, at),
    ]


def test_control_a_rejection_with_no_feedback_is_no_typed_record() -> None:
    bench, refusal = Bench(), rejected(generated.blank(), moment())
    identified(refusal)
    bench.add(refusal)
    assert bench.found() == []
