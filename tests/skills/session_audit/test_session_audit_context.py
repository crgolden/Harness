import os
from typing import Any

from harness.hooks import parking_lot_fields
from harness.shared import claude_code_protocol, exit_codes, workspace_names
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from tests import picks
from tests.skills.session_audit.bench import (
    PEER,
    Bench,
    assistant,
    folder,
    queued,
    said,
    text_block,
    tool_result,
    tool_use,
    typed,
    uid,
    user,
    words,
)


class Window:
    def __init__(self) -> None:
        self.bench = Bench()
        self.ask, self.next, self.before = uid(), uid(), uid()
        self.reply, self.long, self.after = uid(), uid(), uid()
        self.tool, self.tool_name = uid(), generated.uppercase_token()
        self.path = os.path.join(folder(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.reply_text, self.error_text, self.after_text = words(), words(), words()
        self.peer_name, self.peer_text, self.queued_text = generated.lowercase_token(), words(), words()
        self.next_text, self.phrase = words(), words()
        self.phrase_holders, self.after_holders = (self.long,), (self.after,)
        self.long_text = generated.lowercase_token(audit.ASSISTANT_WINDOW_TEXT) + f" {self.phrase.upper()} {words()}"
        peer = dict(PEER, name=self.peer_name)
        self.cache, _ = self.bench.synced(
            said(self.before, words()),
            typed(self.ask, words()),
            assistant(
                self.reply,
                text_block(self.reply_text),
                tool_use(self.tool, self.tool_name, {picks.first(audit.SUMMARY_KEYS): self.path}),
            ),
            user(uid(), [tool_result(self.tool, self.error_text, error=True)]),
            user(uid(), [text_block(picks.second(audit.INTERRUPT_MARKERS))]),
            user(uid(), self.peer_text, peer, claude_code_protocol.SYSTEM),
            queued(uid(), self.queued_text, peer),
            said(self.long, self.long_text),
            typed(self.next, self.next_text),
            said(self.after, self.after_text),
        )

    def lines(self, message: str | None = None, **options: Any) -> list[str]:
        return audit.context(self.cache, message or self.ask, audit.DEFAULT_MAX_CHARS, **options)

    def found(self, needle: str, through: str | None = None) -> list[str]:
        return self.lines(through=through, find=needle)

    def after_line(self) -> str:
        return audit.ASSISTANT_LINE.format(uuid=self.after, text=self.after_text)


def test_must_show_the_reply_text_with_its_uuid() -> None:
    seen = Window()
    assert audit.ASSISTANT_LINE.format(uuid=seen.reply, text=seen.reply_text) in seen.lines()


def test_must_show_the_tool_call() -> None:
    seen = Window()
    summary = audit.TOOL_SUMMARY.format(name=seen.tool_name, value=seen.path)
    assert audit.TOOL_LINE.format(summary=summary) in seen.lines()


def test_must_show_an_error_tool_result_against_its_tool() -> None:
    seen = Window()
    assert audit.ERROR_LINE.format(tool=seen.tool_name, text=seen.error_text) in seen.lines()


def test_must_show_residue_inside_the_window() -> None:
    seen = Window()
    assert audit.RESIDUE_LINE.format(text=picks.second(audit.INTERRUPT_MARKERS)) in seen.lines()


def test_must_show_a_peer_message() -> None:
    seen = Window()
    assert audit.PEER_LINE.format(name=seen.peer_name, text=seen.peer_text) in seen.lines()


def test_must_show_a_queued_peer_message() -> None:
    seen = Window()
    assert audit.PEER_LINE.format(name=seen.peer_name, text=seen.queued_text) in seen.lines()


def test_must_stop_at_the_next_operator_message_and_name_it() -> None:
    seen = Window()
    lines = seen.lines()
    assert (picks.last(lines), seen.after_line() in lines) == (
        audit.NEXT_MESSAGE.format(id=audit.short_id(seen.next)),
        False,
    )


def test_must_open_with_the_message_examined() -> None:
    seen = Window()
    message = {m[claude_code_protocol.BLOCK_ID]: m for m in seen.cache.messages()}[seen.ask]
    head = audit.MESSAGE_HEAD.format(
        id=seen.ask, seq=message[audit.SEQ_FIELD], ts=message[audit.TS_FIELD], channel=message[audit.CHANNEL_FIELD]
    )
    first, second, third, *_ = seen.lines()
    assert (first, second, third) == (head, message[claude_code_protocol.TEXT], audit.RULE)


def test_must_run_through_the_message_named_and_label_it() -> None:
    seen = Window()
    lines = seen.lines(through=seen.next)
    operator = audit.OPERATOR_LINE.format(
        id=audit.short_id(seen.next), channel=claude_code_protocol.TYPED_SOURCE, text=seen.next_text
    )
    assert (operator in lines, seen.after_line() in lines) == (True, True)


def test_must_run_through_the_count_of_messages_named() -> None:
    seen = Window()
    assert seen.after_line() in seen.lines(count=len((seen.ask, seen.next)))


def test_must_run_the_last_messages_window_to_the_end_of_the_transcript() -> None:
    seen = Window()
    lines = seen.lines(seen.next)
    assert (seen.after_line() in lines, picks.last(lines)) == (True, audit.END_OF_TRANSCRIPT)


def test_must_refuse_a_through_before_the_message_examined() -> None:
    seen = Window()
    outcome = seen.bench.session_options(audit.CONTEXT_COMMAND, seen.next, audit.THROUGH_FLAG, seen.ask)
    assert outcome == audit.Outcome(exit_codes.FAILED, [], audit.THROUGH_BEFORE)


def test_must_cut_the_window_at_max_chars() -> None:
    seen = Window()
    limit = generated.positive_below(len(seen.reply_text))
    lines = audit.context(seen.cache, seen.ask, limit)
    assert picks.last(lines) == audit.TRUNCATED.format(limit=limit)


def test_must_say_the_transcript_is_missing_and_show_only_the_cached_text() -> None:
    seen = Window()
    transcript = seen.bench.transcript()
    seen.bench.files.remove(transcript)
    assert picks.last(seen.lines()) == audit.CONTEXT_MISSING.format(path=transcript)


def test_must_cut_a_long_reply_before_its_late_phrase_in_the_plain_view() -> None:
    seen = Window()
    lines = seen.lines()
    shown = audit.ASSISTANT_LINE.format(uuid=seen.long, text=audit.excerpt(seen.long_text, audit.ASSISTANT_WINDOW_TEXT))
    assert (shown in lines, [text for text in lines if seen.phrase.upper() in text]) == (True, [])


def test_must_find_a_phrase_in_the_full_assistant_text_and_count_it() -> None:
    seen = Window()
    lines = seen.found(seen.phrase)
    assert (picks.last(lines), [text for text in lines if seen.long in text] != []) == (
        audit.FOUND_COUNT.format(found=len(seen.phrase_holders), needle=seen.phrase),
        True,
    )


def test_must_find_a_phrase_in_any_case() -> None:
    seen = Window()
    needle = seen.phrase.title()
    assert picks.last(seen.found(needle)) == audit.FOUND_COUNT.format(found=len(seen.phrase_holders), needle=needle)


def test_control_find_reports_no_match_for_a_tool_input() -> None:
    seen = Window()
    assert picks.last(seen.found(seen.path)) == audit.NO_MATCH.format(needle=seen.path)


def test_control_find_reports_no_match_for_a_user_record() -> None:
    seen = Window()
    needle = picks.second(audit.INTERRUPT_MARKERS)
    assert picks.last(seen.found(needle)) == audit.NO_MATCH.format(needle=needle)


def test_control_find_reports_no_match_past_the_next_operator_message() -> None:
    seen = Window()
    assert picks.last(seen.found(seen.after_text)) == audit.NO_MATCH.format(needle=seen.after_text)


def test_must_find_through_the_message_named() -> None:
    seen = Window()
    lines = seen.found(seen.after_text, through=seen.next)
    assert picks.last(lines) == audit.FOUND_COUNT.format(found=len(seen.after_holders), needle=seen.after_text)


def test_must_print_only_the_matches_when_finding() -> None:
    seen = Window()
    lines = seen.found(seen.phrase)
    summary = audit.TOOL_SUMMARY.format(name=seen.tool_name, value=seen.path)
    shown = [audit.TOOL_LINE.format(summary=summary), audit.PEER_LINE.format(name=seen.peer_name, text=seen.peer_text)]
    assert [text for text in shown if text in lines] == []


def test_must_refuse_answered_citing_a_user_record() -> None:
    seen = Window()
    problem = audit.record_verdict(seen.cache, seen.ask, parking_lot_fields.ANSWERED, f"{words()} {seen.next}", [])
    assert problem == audit.NO_LATER_REPLY
