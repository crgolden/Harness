import dataclasses
from datetime import datetime
from typing import Any

from harness.hooks import operator_words as words
from harness.hooks.operator_words import Scan
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, text_lines, utc_marks
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.parked_bench import later, moment
from tests.transcript_records import compact_lines, rejection
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

type Record = dict[str, Any]


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.path = transcript_fixtures.placed(folder(word()), generated.lowercase_token())
        self.records: list[Record] = []
        self.stamps: dict[handle.Session, session.TranscriptStamp] = {}
        self.page: list[tuple[str, Any]] = []
        self.scans: dict[tuple[handle.Session, session.TranscriptStamp], words.Scan] = {}
        transcript_fixtures.write_bytes(self.files, self.path, b"")
        self.handled = words.process_words(fake_adapters(self.files))

    def add(self, *records: Record) -> None:
        self.records += records
        transcript_fixtures.write_bytes(self.files, self.path, compact_lines(*self.records))

    def stamp(self) -> session.TranscriptStamp:
        self.stamps[self.path] = session.TranscriptStamp((generated.number(), generated.number()))
        return self.stamps[self.path]

    def words(self) -> words.Words:
        return dataclasses.replace(
            self.handled,
            transcript_stamp=self.stamps.get,
            answers=lambda transcript: self.page if transcript == self.path else [],
            scans=self.scans,
        )

    def scan(self) -> Scan:
        return session.known(words.timed_operator_texts(self.path, words=self.words()))

    def texts(self, **window: Any) -> list[str]:
        return session.known(words.operator_texts(self.path, words=self.words(), **window))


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
    return {protocol.TYPE: protocol.USER, protocol.TOOL_USE_RESULT: result}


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
    text = generated.text()
    assert said(typed(text, moment())) == [text]


def test_must_read_a_queued_message_of_human_origin_as_the_operators() -> None:
    text = generated.text()
    assert said(queued(text, at=moment())) == [text]


def test_control_a_peers_message_is_not_the_operators() -> None:
    record = typed(generated.text(), moment())
    record[protocol.ORIGIN] = origin(protocol.PEER)
    assert said(record) == []


def test_control_an_attachment_that_is_no_queued_message_is_not_the_operators() -> None:
    assert said(queued(generated.text(), at=moment(), kind_of=generated.lowercase_token())) == []


def test_control_a_record_with_no_origin_is_not_the_operators() -> None:
    record = typed(generated.text(), moment())
    del record[protocol.ORIGIN]
    assert said(record) == []


def test_must_read_the_feedback_typed_on_a_rejected_tool_call() -> None:
    feedback = generated.text()
    assert said(rejected(feedback, moment())) == [feedback]


def test_control_a_tool_error_that_is_no_rejection_is_not_the_operators() -> None:
    assert said(errored(generated.text(), moment())) == []


def test_control_a_rejection_with_no_feedback_reads_as_nothing() -> None:
    assert said(rejected(generated.blank(), moment())) == []


def test_must_read_each_option_the_operator_chose_on_a_question_prompt() -> None:
    bench, chosen = Bench(), [generated.text(), generated.text()]
    bench.add(stamped(asked({generated.text(): text for text in chosen}), moment()))
    assert [text for _, _, text in words.answered_records(bench.path, words=bench.words())] == chosen


def test_control_a_blank_answer_is_no_text() -> None:
    bench = Bench()
    bench.add(stamped(asked({generated.text(): generated.blank()}), moment()))
    assert words.answered_records(bench.path, words=bench.words()) == []


def test_control_a_tool_result_that_is_no_question_prompt_answers_nothing() -> None:
    bench = Bench()
    bench.add(stamped(asked({generated.text(): generated.text()}, prompts=generated.text()), moment()))
    assert words.answered_records(bench.path, words=bench.words()) == []


def test_control_a_question_prompt_with_no_answer_map_answers_nothing() -> None:
    bench = Bench()
    bench.add(stamped(asked([generated.text()]), moment()))
    assert words.answered_records(bench.path, words=bench.words()) == []


def test_must_fold_a_last_prompts_whitespace_and_drop_its_ellipsis() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    text = first + generated.blank() + text_lines.LINE_END + second + protocol.LAST_PROMPT_ELLIPSIS
    assert said(last_prompt(text)) == [first + plain_words.SPACE + second]


def test_control_a_last_prompt_that_is_only_its_ellipsis_reads_as_nothing() -> None:
    assert said(last_prompt(protocol.LAST_PROMPT_ELLIPSIS)) == []


def test_control_a_last_prompt_starting_a_known_text_adds_nothing() -> None:
    text, rest = generated.text(), generated.text()
    assert said(typed(text + plain_words.SPACE + rest, moment()), last_prompt(text)) == [
        text + plain_words.SPACE + rest
    ]


def test_control_a_slash_command_last_prompt_is_no_operator_text() -> None:
    assert said(last_prompt(protocol.COMMAND_SLASH + generated.text())) == []


def test_control_a_harness_tagged_last_prompt_is_no_operator_text() -> None:
    assert said(last_prompt(protocol.TAG_OPEN + generated.text())) == []


def test_control_a_repeated_last_prompt_is_kept_once() -> None:
    prompt = generated.text()
    assert said(last_prompt(prompt), last_prompt(prompt)) == [prompt]


def test_must_read_the_condition_of_a_pinned_goal() -> None:
    bench, condition, at = Bench(), generated.text(), moment()
    bench.add(pinned(condition, at))
    assert picks.second(bench.scan()) == [(at.timestamp(), condition)]


def test_control_a_goal_status_that_is_no_sentinel_pins_nothing() -> None:
    bench = Bench()
    bench.add(pinned(generated.text(), moment(), sentinel=False))
    assert picks.second(bench.scan()) == []


def test_control_a_blank_goal_condition_pins_nothing() -> None:
    bench = Bench()
    bench.add(pinned(generated.blank(), moment()))
    assert picks.second(bench.scan()) == []


def test_control_an_attachment_that_is_no_goal_status_pins_nothing() -> None:
    bench = Bench()
    bench.add(pinned(generated.text(), moment(), kind_of=generated.lowercase_token()))
    assert picks.second(bench.scan()) == []


def test_must_keep_a_mid_turn_message_the_harness_surfaced() -> None:
    at, text = moment(), generated.text()
    assert said(absorbed(text, at), surfaced(text)) == [text]


def test_control_an_absorbed_text_never_surfaced_is_not_the_operators() -> None:
    assert said(absorbed(generated.text(), moment())) == []


def test_control_a_mid_turn_message_its_attachment_recorded_counts_once() -> None:
    at, text = moment(), generated.text()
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
        generated.text(),
        generated.text(),
        generated.text(),
        generated.text(),
        generated.text(),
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
    assert picks.first(bench.scan()) == expected


def test_control_the_session_s_own_text_is_no_operator_text() -> None:
    record = typed(generated.text(), moment())
    record[protocol.TYPE] = protocol.ASSISTANT
    assert said(record) == []


def test_control_a_last_prompt_repeating_a_typed_turn_adds_nothing() -> None:
    text = generated.text()
    assert said(typed(text, moment()), last_prompt(text)) == [text]


def test_control_a_last_prompt_repeating_a_prompt_claude_code_sent_adds_nothing() -> None:
    text = generated.text()
    assert said(queued(text, kind=protocol.AUTO_CONTINUATION, at=moment()), last_prompt(text)) == []


def test_must_time_the_page_answers_this_session_read_back() -> None:
    bench, answer, at = Bench(), generated.text(), moment()
    bench.page = [(at.isoformat(), answer)]
    assert picks.last(bench.scan()) == [(at.timestamp(), answer)]


def test_must_scan_a_transcript_once_per_stamp() -> None:
    bench = Bench()
    bench.stamp()
    bench.scan()
    bench.add(typed(generated.text(), moment()))
    assert bench.scan() == ([], [], [])


def test_must_scan_again_once_the_stamp_changes() -> None:
    bench, text, at = Bench(), generated.text(), moment()
    size, modified = bench.stamp()
    bench.scan()
    bench.add(typed(text, at))
    bench.stamps[bench.path] = session.TranscriptStamp((size + generated.number(), modified))
    assert picks.first(bench.scan()) == [(at.timestamp(), text)]


def test_control_a_transcript_with_no_stamp_is_scanned_every_time() -> None:
    bench, text, at = Bench(), generated.text(), moment()
    bench.scan()
    bench.add(typed(text, at))
    assert picks.first(bench.scan()) == [(at.timestamp(), text)]


def test_control_no_transcript_reads_nothing() -> None:
    assert words.operator_texts(handle.EMPTY, words=Bench().words()) == []


def test_must_answer_missing_for_a_transcript_never_written() -> None:
    bench = Bench()
    missing = transcript_fixtures.placed(folder(word()), word())
    assert words.operator_texts(missing, words=bench.words()) is session.Unavailable.MISSING


def test_must_count_only_messages_after_since() -> None:
    bench, at, kept = Bench(), moment(), generated.text()
    bench.add(typed(generated.text(), at), typed(kept, later(at)))
    assert bench.texts(since=at.timestamp()) == [kept]


def test_control_an_untimed_message_never_counts_after_since() -> None:
    bench = Bench()
    bench.add(last_prompt(generated.text()))
    assert bench.texts(since=moment().timestamp()) == []


def test_must_count_only_messages_at_or_before_until() -> None:
    bench, at, kept = Bench(), moment(), generated.text()
    bench.add(typed(kept, at), typed(generated.text(), later(at)))
    assert bench.texts(until=at.timestamp()) == [kept]


def test_control_an_untimed_message_never_counts_before_until() -> None:
    bench = Bench()
    bench.add(last_prompt(generated.text()))
    assert bench.texts(until=moment().timestamp()) == []


def test_must_count_a_pinned_goal_once_beside_its_typed_turn() -> None:
    condition, at = generated.text(), moment()
    assert said(typed(condition, at), pinned(condition, at)) == [condition]


def test_must_count_a_pinned_goal_typed_mid_turn() -> None:
    condition = generated.text()
    assert said(pinned(condition, moment())) == [condition]


def test_control_goals_left_out_leave_out_the_pinned_condition() -> None:
    bench = Bench()
    bench.add(pinned(generated.text(), moment()))
    assert bench.texts(goals=False) == []


def test_control_a_pinned_goal_outside_the_window_is_left_out() -> None:
    bench, at = Bench(), moment()
    bench.add(pinned(generated.text(), at))
    assert bench.texts(since=at.timestamp()) == []


def test_must_count_a_page_answer_within_the_window() -> None:
    bench, answer, at = Bench(), generated.text(), moment()
    bench.page = [(at.isoformat(), answer)]
    assert bench.texts(until=at.timestamp()) == [answer]


def test_control_a_page_answer_outside_the_window_is_left_out() -> None:
    bench, at = Bench(), moment()
    bench.page = [(at.isoformat(), generated.text())]
    assert bench.texts(since=at.timestamp()) == []


def identified(record: Record) -> tuple[str, str]:
    record[protocol.UUID] = generated.lowercase_token()
    return record[protocol.UUID], record[protocol.TIMESTAMP]


def test_must_read_each_typed_message_and_each_rejection_with_its_record_and_time() -> None:
    bench, spoken, feedback = Bench(), generated.text(), generated.text()
    at = moment()
    refusal, message = rejected(feedback, at), typed(spoken, later(at))
    (refused_id, refused_at), (said_id, said_at) = identified(refusal), identified(message)
    bench.add(refusal, message)
    assert words.typed_records(bench.path, words=bench.words()) == [
        (refused_id, refused_at, feedback),
        (said_id, said_at, spoken),
    ]


def test_must_read_each_answer_of_a_question_prompt_as_its_own_record() -> None:
    bench, first, second = Bench(), generated.text(), generated.text()
    answer = stamped(asked({generated.text(): first, generated.text(): second}), moment())
    uuid, at = identified(answer)
    bench.add(answer)
    assert words.answered_records(bench.path, words=bench.words()) == [(uuid, at, first), (uuid, at, second)]


def test_control_a_rejection_with_no_feedback_is_no_typed_record() -> None:
    bench, refusal = Bench(), rejected(generated.blank(), moment())
    identified(refusal)
    bench.add(refusal)
    assert words.typed_records(bench.path, words=bench.words()) == []
