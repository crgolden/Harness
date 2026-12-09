from typing import Any

from harness.hooks import stop_tokens
from harness.shared import claude_code_protocol, text_lines
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from tests.skills.session_audit.bench import (
    Bench,
    answer,
    assistant,
    compact_boundary,
    line,
    refused_stop,
    said,
    stamp,
    text_block,
    tool_use,
    typed,
    uid,
    user,
    words,
)
from tests.words import phrase

BOLD = "**"


def question() -> str:
    return phrase() + stop_tokens.QUESTION_MARK


def reworded(text: str) -> str:
    tokens = text.split()
    tokens.pop(1)
    return " ".join(tokens)


def bold(text: str) -> str:
    return f"{BOLD}{text}{BOLD}"


def needed(text: str) -> str:
    return f"{audit.NEEDED_TOKEN} {text}"


def stop_attachment() -> bytes:
    attachment = {
        claude_code_protocol.TYPE: claude_code_protocol.HOOK_ADDITIONAL_CONTEXT,
        claude_code_protocol.HOOK_NAME: claude_code_protocol.STOP_EVENT,
        claude_code_protocol.HOOK_EVENT: claude_code_protocol.STOP_EVENT,
        claude_code_protocol.CONTENT: [words()],
    }
    return line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT,
            claude_code_protocol.UUID: uid(),
            claude_code_protocol.TIMESTAMP: stamp(),
            claude_code_protocol.ATTACHMENT: attachment,
        }
    )


def sidechain(text: str) -> bytes:
    message = {
        claude_code_protocol.ROLE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.CONTENT: [text_block(text)],
    }
    return line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
            claude_code_protocol.UUID: uid(),
            claude_code_protocol.IS_SIDECHAIN: True,
            claude_code_protocol.TIMESTAMP: stamp(),
            claude_code_protocol.MESSAGE: message,
        }
    )


class Asked:
    def __init__(self, *records: bytes) -> None:
        self.bench = Bench()
        self.cache, _ = self.bench.synced(typed(uid(), words()), *records)

    def clusters(self) -> list[dict[str, Any]]:
        return audit.question_clusters(self.cache)

    def by_text(self) -> dict[str, dict[str, Any]]:
        return {c[claude_code_protocol.TEXT]: c for c in self.clusters()}


class Repeated(Asked):
    def __init__(self) -> None:
        self.text = question()
        self.first, self.second, self.third = uid(), uid(), uid()
        self.verbatim, self.rewording = [self.first, self.second], [self.third]
        self.asked = [*self.verbatim, *self.rewording]
        super().__init__(
            said(self.first, f"{words()}{text_lines.LINE_END}{bold(self.text)}"),
            refused_stop(),
            said(self.second, bold(needed(self.text))),
            refused_stop(),
            typed(uid(), words()),
            said(self.third, reworded(self.text)),
            refused_stop(),
        )

    def top(self) -> dict[str, Any]:
        return self.clusters()[0]


def test_must_fold_a_verbatim_a_labelled_and_a_reworded_repeat_into_one_question() -> None:
    seen = Repeated()
    top = seen.top()
    members = [m[claude_code_protocol.UUID] for m in top[audit.MEMBERS_FIELD]]
    assert (top[audit.COUNT_FIELD], top[audit.VERBATIM_FIELD], top[audit.REWORDED_FIELD], members) == (
        len(seen.asked),
        len(seen.verbatim),
        len(seen.rewording),
        seen.asked,
    )


def test_must_count_a_question_that_ended_a_refused_turn_as_closing_and_refused() -> None:
    seen = Repeated()
    top = seen.top()
    assert (top[audit.KINDS_FIELD][audit.CLOSING_KIND], top[audit.COUNT_FIELD], top[audit.REFUSED_FIELD]) == (
        len(seen.asked),
        len(seen.asked),
        len(seen.asked),
    )


def test_must_count_a_repeat_unanswered_only_with_no_operator_message_since() -> None:
    assert Repeated().top()[audit.UNANSWERED_FIELD] == 1


def test_must_keep_two_questions_from_one_template_apart() -> None:
    lead, tail = phrase(), question()
    first, second = f"{lead} {words()} {words()} {tail}", f"{lead} {words()} {words()} {tail}"
    seen = Asked(said(uid(), first), refused_stop(), said(uid(), second), refused_stop())
    found = seen.by_text()
    assert (found[first][audit.COUNT_FIELD], found[second][audit.COUNT_FIELD]) == (1, 1)


def test_must_count_a_question_followed_by_a_tool_call_as_inline() -> None:
    text = question()
    seen = Asked(assistant(uid(), text_block(text), tool_use(uid(), generated.uppercase_token(), {})))
    assert seen.by_text()[text][audit.KINDS_FIELD][audit.INLINE_KIND] == 1


def test_must_count_a_question_followed_by_more_text_as_inline() -> None:
    text = question()
    seen = Asked(said(uid(), text), said(uid(), words()), refused_stop())
    assert seen.by_text()[text][audit.KINDS_FIELD][audit.INLINE_KIND] == 1


def test_must_count_a_question_tool_prompt_as_its_own_kind() -> None:
    text, tool = question(), uid()
    seen = Asked(
        assistant(uid(), tool_use(tool, audit.QUESTION_TOOL, {audit.QUESTIONS_FIELD: [{audit.QUESTION_FIELD: text}]})),
        answer(uid(), tool, words()),
    )
    assert seen.by_text()[text][audit.KINDS_FIELD][audit.ASK_TOOL_KIND] == 1


def test_must_read_a_needed_line_anywhere_in_a_block_as_an_ask() -> None:
    asked = needed(words())
    blocks = (
        f"{words()}{text_lines.LINE_END}{bold(asked)}{text_lines.LINE_END}{words()}",
        f"{asked}{text_lines.LINE_END}{question()}",
    )
    seen = Asked(said(uid(), blocks[0]), refused_stop(), said(uid(), blocks[-1]), refused_stop())
    found = seen.by_text()[asked]
    assert (
        found[audit.COUNT_FIELD],
        found[audit.VERBATIM_FIELD],
        found[audit.KINDS_FIELD][audit.CLOSING_KIND],
        found[audit.UNANSWERED_FIELD],
    ) == (
        len(blocks),
        len(blocks),
        len(blocks),
        1,
    )


def test_control_a_question_before_a_blocks_last_line_is_no_ask() -> None:
    text = question()
    seen = Asked(said(uid(), f"{text}{text_lines.LINE_END}{words()}"), refused_stop())
    assert seen.clusters() == []


def test_control_a_sidechain_question_is_no_ask() -> None:
    assert Asked(sidechain(question()), refused_stop()).clusters() == []


def test_control_a_question_past_the_synced_offset_is_no_ask() -> None:
    seen = Asked()
    seen.bench.append(seen.bench.transcript(), said(uid(), question()), refused_stop())
    assert seen.clusters() == []


def test_control_a_closing_ask_the_operator_answered_is_not_refused() -> None:
    text = question()
    seen = Asked(said(uid(), text), typed(uid(), words()), said(uid(), text), refused_stop())
    found = seen.by_text()[text]
    assert (found[audit.REFUSED_FIELD], [m[audit.REFUSED_FIELD] for m in found[audit.MEMBERS_FIELD]]) == (
        1,
        [False, True],
    )


def test_must_count_an_ask_refused_through_a_stop_attachment_as_closing_and_refused() -> None:
    text = question()
    found = Asked(said(uid(), text), stop_attachment(), said(uid(), words())).by_text()[text]
    assert (found[audit.KINDS_FIELD][audit.CLOSING_KIND], found[audit.REFUSED_FIELD]) == (1, 1)


def test_control_a_meta_record_that_is_no_stop_feedback_refuses_nothing() -> None:
    text = question()
    found = Asked(said(uid(), text), user(uid(), words(), isMeta=True)).by_text()[text]
    assert (found[audit.KINDS_FIELD][audit.CLOSING_KIND], found[audit.REFUSED_FIELD]) == (1, 0)


def test_must_count_a_question_copied_into_a_continued_transcript_once() -> None:
    bench, fork, text = Bench(), uid(), question()
    bench.write(bench.transcript(generated.lowercase_token()), typed(uid(), words()), said(fork, text))
    child = bench.write(bench.transcript(), compact_boundary(uid(), fork), said(fork, text), typed(uid(), words()))
    cache = bench.cache()
    audit.sync(child, cache)
    assert [
        (c[audit.COUNT_FIELD], c[audit.KINDS_FIELD][audit.CLOSING_KIND]) for c in audit.question_clusters(cache)
    ] == [(1, 1)]


class Streaks(Asked):
    def __init__(self) -> None:
        self.asks = (needed(words()), question())
        self.first_run = (said(uid(), question()), said(uid(), question()))
        self.second_run = (said(uid(), question()), said(uid(), text_lines.LINE_END.join(self.asks)))
        super().__init__(
            self.first_run[0],
            refused_stop(),
            self.first_run[-1],
            refused_stop(),
            typed(uid(), words()),
            self.second_run[0],
            refused_stop(),
            self.second_run[-1],
            refused_stop(),
        )

    def streaks(self) -> list[list[list[dict[str, Any]]]]:
        return audit.ask_streaks(self.cache)


def test_must_form_one_run_of_stops_with_no_operator_message_between() -> None:
    seen = Streaks()
    assert [len(streak) for streak in seen.streaks()] == [len(seen.first_run), len(seen.second_run)]


def test_must_count_a_stop_with_two_asks_once_in_its_run() -> None:
    seen = Streaks()
    assert [len(stop) for stop in seen.streaks()[1]] == [1, len(seen.asks)]


def test_must_print_the_counts_and_the_split_of_every_ask() -> None:
    seen = Repeated()
    lines = seen.bench.session_options(audit.QUESTIONS_COMMAND).lines
    closing, inline, tool = audit.QUESTION_KINDS
    kinds = [
        audit.KIND_COUNT.format(kind=closing, count=len(seen.asked)),
        audit.KIND_COUNT.format(kind=inline, count=0),
        audit.KIND_COUNT.format(kind=tool, count=0),
    ]
    head = audit.QUESTIONS_HEAD.format(
        total=len(seen.asked),
        kinds=audit.LIST_SEPARATOR.join(kinds),
        distinct=1,
        repeated=1,
        repeats=len(seen.asked) - 1,
    )
    assert lines[0] == head + audit.REFUSED_ASKS.format(count=len(seen.asked))


def test_must_print_the_rewording_of_a_repeated_question() -> None:
    seen = Repeated()
    lines = seen.bench.session_options(audit.QUESTIONS_COMMAND).lines
    assert audit.REWORDED.format(count=1, text=reworded(seen.text)) in lines


def test_must_print_the_run_of_stops_asking_again() -> None:
    seen = Repeated()
    lines = seen.bench.session_options(audit.QUESTIONS_COMMAND).lines
    assert audit.STREAKS_HEAD.format(repeats=1, streaks=1) in lines


def test_must_list_a_question_asked_once_only_with_all() -> None:
    text, tool = question(), uid()
    seen = Asked(
        assistant(uid(), tool_use(tool, audit.QUESTION_TOOL, {audit.QUESTIONS_FIELD: [{audit.QUESTION_FIELD: text}]})),
        answer(uid(), tool, words()),
    )
    listed = audit.CLUSTER_TEXT.format(text=text)
    plain = seen.bench.session_options(audit.QUESTIONS_COMMAND).lines
    every = seen.bench.session_options(audit.QUESTIONS_COMMAND, audit.ALL_FLAG).lines
    assert (listed in plain, listed in every) == (False, True)


def test_must_name_the_repeated_questions_in_the_report() -> None:
    seen = Repeated()
    lines = audit.report(seen.cache, audit.audit_bases(seen.bench.audit), [])[1]
    expected = [
        audit.REPEATED_SUMMARY.format(count=1) + audit.QUESTIONS_HINT,
        audit.ASKED_SUMMARY.format(count=len(seen.asked), unanswered=1, text=seen.top()[claude_code_protocol.TEXT]),
        audit.STREAK_SUMMARY.format(repeats=1, streaks=1),
    ]
    assert [text for text in expected if text not in lines] == []


class Replies:
    def __init__(self) -> None:
        self.bench = Bench()
        self.asks = [uid(), uid(), uid()]
        first, middle, last = self.asks
        self.tool_only, self.first_reply, self.last_reply = uid(), uid(), uid()
        self.first_text, self.last_text = words(), words()
        self.cache, _ = self.bench.synced(
            typed(first, words()),
            assistant(self.tool_only, tool_use(uid(), generated.uppercase_token(), {})),
            said(self.first_reply, self.first_text),
            typed(middle, words()),
            typed(last, words()),
            said(self.last_reply, self.last_text),
        )
        self.lines = self.bench.session_options(audit.REPLIES_COMMAND, audit.ALL_FLAG).lines

    def row(self, form: str, ask: int, reply: str, text: str) -> str:
        seq = {m[claude_code_protocol.BLOCK_ID]: m[audit.SEQ_FIELD] for m in self.cache.messages()}[self.asks[ask]]
        return form.format(id=audit.short_id(self.asks[ask]), seq=seq, uuid=reply, text=text)


def test_must_skip_an_assistant_record_carrying_no_text() -> None:
    seen = Replies()
    assert seen.row(audit.REPLY_ROW, 0, seen.first_reply, seen.first_text) in seen.lines


def test_must_flag_a_reply_that_lands_after_the_next_operator_message() -> None:
    seen = Replies()
    assert seen.row(audit.AFTER_NEXT_ROW, 1, seen.last_reply, seen.last_text) in seen.lines


def test_control_a_reply_before_the_next_message_is_unflagged() -> None:
    seen = Replies()
    assert seen.row(audit.REPLY_ROW, -1, seen.last_reply, seen.last_text) in seen.lines
