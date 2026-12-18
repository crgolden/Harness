import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from harness.hooks import mid_turn
from harness.hooks import operator_words as words
from harness.hooks.operator_words import Scan
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from tests import picks
from tests.hooks.parked_bench import later, moment

type Record = dict[str, Any]


def compact(record: object) -> bytes:
    return json.dumps(record, separators=protocol.RECORD_SEPARATORS).encode()


class Bench:
    def __init__(self) -> None:
        self.path = generated.lowercase_token() + protocol.TRANSCRIPT_SUFFIX
        self.transcripts: dict[str, list[Record]] = {self.path: []}
        self.chains: dict[str, list[str]] = {}
        self.stamps: dict[str, tuple[int, int]] = {}
        self.page: list[tuple[str, Any]] = []
        self.folds: list[tuple[str, str, list[bytes]]] = []
        self.scans: dict[tuple[str, int, int], words.Scan] = {}

    def add(self, *records: Record) -> None:
        self.transcripts[self.path] += records

    def fold(
        self, transcript: str, kind: str, initial: Callable[[], words.Folded], step: words.Step, needles: list[bytes]
    ) -> words.Folded:
        self.folds.append((transcript, kind, needles))
        state = initial()
        for offset, record in enumerate(self.transcripts.get(transcript, [])):
            state = step(state, compact(record), offset)
        return state

    def chain(self, transcript: str | None) -> list[str]:
        return self.chains.get(transcript, [transcript]) if transcript else []

    def stamp(self) -> tuple[int, int]:
        self.stamps[self.path] = (generated.number(), generated.number())
        return self.stamps[self.path]

    def words(self) -> words.Words:
        return words.Words(
            stamp=self.stamps.get,
            chain=self.chain,
            fold=self.fold,
            answers=lambda transcript: self.page if transcript == self.path else [],
            scans=self.scans,
        )

    def scan(self) -> Scan:
        return words.timed_operator_texts(self.path, words=self.words())

    def texts(self, **window: Any) -> list[str]:
        return words.operator_texts(self.path, words=self.words(), **window)


def origin(kind: str = protocol.HUMAN) -> Record:
    return {protocol.ORIGIN_KIND: kind}


def stamped(record: Record, at: datetime | None) -> Record:
    if at is not None:
        record[protocol.TIMESTAMP] = at.isoformat()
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


def rejected(feedback: str, at: datetime | None = None, prefix: str = words.REJECTION_PREFIX) -> Record:
    result = (
        prefix
        + generated.blank()
        + generated.text()
        + generated.blank()
        + protocol.REJECTION_SAID
        + text_lines.LINE_END
        + feedback
        + words.REJECTION_NOTE
        + generated.text()
    )
    return stamped({protocol.TYPE: protocol.USER, protocol.TOOL_USE_RESULT: result}, at)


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
            mid_turn.REASON: mid_turn.ABSORBED_MID_TURN,
        },
        at,
    )


def surfaced(text: str) -> Record:
    block = {protocol.TYPE: protocol.TEXT, protocol.TEXT: mid_turn.MID_TURN_PREFIX + text + mid_turn.MID_TURN_SUFFIX}
    message = {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]}
    return {protocol.TYPE: protocol.API_REQUEST_BLOB, protocol.MESSAGE: message}


def test_must_read_a_typed_turn_as_the_operators() -> None:
    text = generated.text()
    assert words.human_text(typed(text)) == text


def test_must_read_a_queued_message_of_human_origin_as_the_operators() -> None:
    text = generated.text()
    assert words.human_text(queued(text)) == text


def test_control_a_peers_message_is_not_the_operators() -> None:
    record = typed(generated.text())
    record[protocol.ORIGIN] = origin(protocol.PEER)
    assert words.human_text(record) is None


def test_control_a_turn_whose_content_is_blocks_is_not_read_as_text() -> None:
    assert words.human_text(typed(generated.text(), content=[generated.text()])) is None


def test_control_an_attachment_that_is_no_queued_message_is_not_the_operators() -> None:
    assert words.human_text(queued(generated.text(), kind_of=generated.lowercase_token())) is None


def test_control_a_record_with_no_origin_is_not_the_operators() -> None:
    record = typed(generated.text())
    del record[protocol.ORIGIN]
    assert words.human_text(record) is None


def test_must_read_the_feedback_typed_on_a_rejected_tool_call() -> None:
    feedback = generated.text()
    assert words.rejection_text(rejected(feedback)) == feedback


def test_control_a_tool_error_that_is_no_rejection_is_not_the_operators() -> None:
    assert words.rejection_text(rejected(generated.text(), prefix=generated.text())) is None


def test_control_a_rejection_with_no_feedback_reads_as_none() -> None:
    assert words.rejection_text(rejected(generated.blank())) is None


def test_control_a_rejection_naming_no_feedback_reads_as_none() -> None:
    record = {protocol.TYPE: protocol.USER, protocol.TOOL_USE_RESULT: words.REJECTION_PREFIX}
    assert words.rejection_text(record) is None


def test_control_a_rejection_on_a_record_that_is_no_user_turn_reads_as_none() -> None:
    record = rejected(generated.text())
    record[protocol.TYPE] = protocol.ASSISTANT
    assert words.rejection_text(record) is None


def test_must_read_each_option_the_operator_chose_on_a_question_prompt() -> None:
    chosen = [generated.text(), generated.text()]
    answers = {generated.text(): text for text in chosen}
    assert words.answer_texts(asked(answers)) == chosen


def test_control_a_blank_answer_is_no_text() -> None:
    assert words.answer_texts(asked({generated.text(): generated.blank()})) == []


def test_control_a_tool_result_that_is_no_question_prompt_answers_nothing() -> None:
    assert words.answer_texts(asked({generated.text(): generated.text()}, prompts=generated.text())) == []


def test_control_a_question_prompt_with_no_answer_map_answers_nothing() -> None:
    assert words.answer_texts(asked([generated.text()])) == []


def test_must_name_the_answer_records_by_their_compact_json() -> None:
    assert all(needle in compact(asked({})) for needle in words.ANSWER_NEEDLES)


def test_must_fold_a_last_prompts_whitespace_and_drop_its_ellipsis() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    text = first + generated.blank() + text_lines.LINE_END + second + protocol.LAST_PROMPT_ELLIPSIS
    assert words.last_prompt_text(last_prompt(text)) == first + words.WORD_JOIN + second


def test_control_a_last_prompt_that_is_only_its_ellipsis_reads_as_none() -> None:
    assert words.last_prompt_text(last_prompt(protocol.LAST_PROMPT_ELLIPSIS)) is None


def test_control_a_record_that_is_no_last_prompt_reads_as_none() -> None:
    record = last_prompt(generated.text())
    record[protocol.TYPE] = protocol.USER
    assert words.last_prompt_text(record) is None


def test_must_keep_a_prompt_recorded_only_as_a_last_prompt() -> None:
    prompt = generated.text()
    assert words.prompt_only_texts([prompt], []) == [prompt]


def test_control_a_last_prompt_starting_a_known_text_adds_nothing() -> None:
    prompt, rest = generated.text(), generated.text()
    known = prompt.replace(words.WORD_JOIN, generated.blank()) + words.WORD_JOIN + rest
    assert words.prompt_only_texts([prompt], [known]) == []


def test_control_a_slash_command_last_prompt_is_no_operator_text() -> None:
    assert words.prompt_only_texts([picks.first(words.COMMAND_LEADS) + generated.text()], []) == []


def test_control_a_harness_tagged_last_prompt_is_no_operator_text() -> None:
    assert words.prompt_only_texts([picks.last(words.COMMAND_LEADS) + generated.text()], []) == []


def test_control_a_repeated_last_prompt_is_kept_once() -> None:
    prompt = generated.text()
    assert words.prompt_only_texts([prompt, None, prompt], []) == [prompt]


def test_must_read_a_prompt_claude_code_sent_on_its_own() -> None:
    text = generated.text()
    assert words.auto_continuation_text(queued(text, kind=protocol.AUTO_CONTINUATION)) == text


def test_control_a_human_queued_message_was_not_sent_by_claude_code() -> None:
    assert words.auto_continuation_text(queued(generated.text())) is None


def test_control_a_sent_prompt_that_is_no_text_reads_as_none() -> None:
    assert words.auto_continuation_text(queued(generated.number(), kind=protocol.AUTO_CONTINUATION)) is None


def test_must_read_the_condition_of_a_pinned_goal() -> None:
    condition = generated.text()
    assert words.pinned_condition(pinned(condition)) == condition


def test_control_a_goal_status_that_is_no_sentinel_pins_nothing() -> None:
    assert words.pinned_condition(pinned(generated.text(), sentinel=False)) is None


def test_control_a_blank_goal_condition_pins_nothing() -> None:
    assert words.pinned_condition(pinned(generated.blank())) is None


def test_control_an_attachment_that_is_no_goal_status_pins_nothing() -> None:
    assert words.pinned_condition(pinned(generated.text(), kind_of=protocol.QUEUED_COMMAND)) is None


def test_must_keep_a_mid_turn_message_the_harness_surfaced() -> None:
    at, text = moment().timestamp(), generated.text()
    assert words.mid_turn_texts([(at, text)], [text], []) == [(at, text)]


def test_control_an_absorbed_text_never_surfaced_is_not_the_operators() -> None:
    assert words.mid_turn_texts([(moment().timestamp(), generated.text())], [], []) == []


def test_control_a_mid_turn_message_its_attachment_recorded_counts_once() -> None:
    text = generated.text()
    assert words.mid_turn_texts([(moment().timestamp(), text)], [text], [text]) == []


def test_must_read_an_iso_timestamp_as_posix_seconds() -> None:
    at = moment()
    assert words.parse_timestamp(at.isoformat()) == at.timestamp()


def test_control_a_timestamp_that_is_no_text_reads_as_none() -> None:
    assert words.parse_timestamp(generated.number()) is None


def test_control_a_blank_timestamp_reads_as_none() -> None:
    assert words.parse_timestamp(generated.blank()) is None


def test_control_a_timestamp_that_is_no_date_reads_as_none() -> None:
    assert words.parse_timestamp(generated.text()) is None


def test_must_read_a_records_time() -> None:
    at = moment()
    assert words.record_time(typed(generated.text(), at)) == at.timestamp()


def test_control_a_record_with_no_time_reads_as_none() -> None:
    assert words.record_time(typed(generated.text())) is None


def test_must_read_a_line_holding_a_json_object() -> None:
    record = typed(generated.text())
    assert words.line_record(compact(record)) == record


def test_control_a_line_holding_no_object_reads_as_none() -> None:
    assert words.line_record(compact([generated.text()])) is None


def test_control_a_line_that_is_no_json_reads_as_none() -> None:
    assert words.line_record(generated.text().encode()) is None


def test_must_append_each_text_of_a_list_answer() -> None:
    held: list[Any] = []
    texts = [generated.text(), generated.text()]
    words.fold_read(held, texts, moment().timestamp(), True)
    assert held == texts


def test_must_time_a_timed_readers_answer() -> None:
    held: list[Any] = []
    at, text = moment().timestamp(), generated.text()
    words.fold_read(held, text, at, True)
    assert held == [[at, text]]


def test_must_keep_an_untimed_readers_answer_bare() -> None:
    held: list[Any] = []
    text = generated.text()
    words.fold_read(held, text, moment().timestamp(), False)
    assert held == [text]


def test_control_no_answer_adds_nothing() -> None:
    held: list[Any] = []
    words.fold_read(held, None, moment().timestamp(), True)
    assert held == []


def test_control_a_needled_line_that_is_no_json_folds_nothing() -> None:
    line = picks.first(words.OPERATOR_NEEDLES) + generated.text().encode()
    assert words.fold_step(words.empty_fold(), line, generated.number()) == words.empty_fold()


def test_control_a_line_no_reader_needles_folds_nothing() -> None:
    line = compact(typed(generated.text()) | {protocol.ORIGIN: origin(protocol.PEER)})
    assert words.fold_step(words.empty_fold(), line, generated.number()) == words.empty_fold()


def test_must_fold_each_transcript_over_every_readers_needles_once() -> None:
    bench = Bench()
    words.operator_fold(bench.path, words=bench.words())
    needles = [
        *words.OPERATOR_NEEDLES,
        *words.REJECTION_NEEDLES,
        *words.ANSWER_NEEDLES,
        *words.GOAL_NEEDLES,
        *words.AUTO_CONTINUATION_NEEDLES,
        *words.LAST_PROMPT_NEEDLES,
        *mid_turn.ABSORBED_NEEDLES,
        *mid_turn.MID_TURN_NEEDLES,
    ]
    assert bench.folds == [(bench.path, words.FOLD_KIND, needles)]


def test_must_read_every_kind_of_operator_message_in_order() -> None:
    bench, at = Bench(), moment()
    first, second, rejection, mid, prompt = (
        generated.text(),
        generated.text(),
        generated.text(),
        generated.text(),
        generated.text(),
    )
    bench.add(
        typed(first, at),
        queued(second, at=at),
        rejected(rejection, at),
        absorbed(mid, at),
        surfaced(mid),
        last_prompt(prompt),
    )
    seconds = at.timestamp()
    expected = [(seconds, first), (seconds, second), (seconds, rejection), (seconds, mid), (None, prompt)]
    assert picks.first(bench.scan()) == expected


def test_control_the_session_s_own_text_is_no_operator_text() -> None:
    bench = Bench()
    record = typed(generated.text(), moment())
    record[protocol.TYPE] = protocol.ASSISTANT
    bench.add(record)
    assert bench.texts() == []


def test_control_a_last_prompt_repeating_a_typed_turn_adds_nothing() -> None:
    bench, text = Bench(), generated.text()
    bench.add(typed(text, moment()), last_prompt(text))
    assert bench.texts() == [text]


def test_control_a_last_prompt_repeating_a_prompt_claude_code_sent_adds_nothing() -> None:
    bench, text = Bench(), generated.text()
    bench.add(queued(text, kind=protocol.AUTO_CONTINUATION), last_prompt(text))
    assert bench.texts() == []


def test_must_read_the_pinned_goals_with_their_times() -> None:
    bench, condition, at = Bench(), generated.text(), moment()
    bench.add(pinned(condition, at))
    assert picks.second(bench.scan()) == [(at.timestamp(), condition)]


def test_must_time_the_page_answers_this_session_read_back() -> None:
    bench, answer, at = Bench(), generated.text(), moment()
    bench.page = [(at.isoformat(), answer)]
    assert picks.last(bench.scan()) == [(at.timestamp(), answer)]


def test_must_read_every_transcript_of_the_chain_earliest_first() -> None:
    bench, earlier, text, newer = Bench(), generated.lowercase_token(), generated.text(), generated.text()
    bench.transcripts[earlier] = [typed(text, moment())]
    bench.add(typed(newer, moment()))
    bench.chains[bench.path] = [earlier, bench.path]
    assert bench.texts() == [text, newer]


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
    bench.stamps[bench.path] = (size + generated.number(), modified)
    assert picks.first(bench.scan()) == [(at.timestamp(), text)]


def test_control_a_transcript_with_no_stamp_is_scanned_every_time() -> None:
    bench, text, at = Bench(), generated.text(), moment()
    bench.scan()
    bench.add(typed(text, at))
    assert picks.first(bench.scan()) == [(at.timestamp(), text)]


def test_control_no_transcript_reads_nothing() -> None:
    assert words.operator_texts(None, words=Bench().words()) == []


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
    bench, condition, at = Bench(), generated.text(), moment()
    bench.add(typed(condition, at), pinned(condition, at))
    assert bench.texts() == [condition]


def test_must_count_a_pinned_goal_typed_mid_turn() -> None:
    bench, condition = Bench(), generated.text()
    bench.add(pinned(condition, moment()))
    assert bench.texts() == [condition]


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


def test_must_read_each_typed_message_then_each_rejection_with_its_record_and_time() -> None:
    bench, said, feedback = Bench(), generated.text(), generated.text()
    at = moment()
    refusal, message = rejected(feedback, at), typed(said, later(at))
    bench.add(refusal, message)
    (refused_id, refused_at), (said_id, said_at) = identified(refusal), identified(message)
    assert words.typed_records(bench.path, words=bench.words()) == [
        (said_id, said_at, said),
        (refused_id, refused_at, feedback),
    ]


def test_must_read_each_answer_of_a_question_prompt_as_its_own_record() -> None:
    bench, first, second = Bench(), generated.text(), generated.text()
    answer = stamped(asked({generated.text(): first, generated.text(): second}), moment())
    bench.add(answer)
    uuid, at = identified(answer)
    assert words.answered_records(bench.path, words=bench.words()) == [(uuid, at, first), (uuid, at, second)]


def test_control_a_rejection_with_no_feedback_is_no_typed_record() -> None:
    bench, refusal = Bench(), rejected(generated.blank(), moment())
    bench.add(refusal)
    identified(refusal)
    assert words.typed_records(bench.path, words=bench.words()) == []


def test_must_read_the_operators_records_from_every_transcript_of_the_chain() -> None:
    bench, earlier, said = Bench(), generated.lowercase_token() + protocol.TRANSCRIPT_SUFFIX, generated.text()
    message = typed(said, moment())
    bench.transcripts[earlier] = [message]
    bench.chains[bench.path] = [earlier, bench.path]
    uuid, at = identified(message)
    assert words.typed_records(bench.path, words=bench.words()) == [(uuid, at, said)]
