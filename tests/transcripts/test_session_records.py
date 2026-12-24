from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.shared import hook_marks, plain_words, text_lines
from harness.testing import generated
from harness.transcripts import columns, session
from tests.words import line, word


def sentence() -> str:
    return line(word(), word()) + plain_words.FULL_STOP


def refusal(body: str | None = None) -> str:
    return hook_marks.STOP_HOOK_MARK + plain_words.SPACE + (body or sentence())


def context_attachment(text: str, event: str = protocol.STOP_EVENT) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {
            protocol.TYPE: protocol.HOOK_ADDITIONAL_CONTEXT,
            protocol.HOOK_NAME: event,
            protocol.HOOK_EVENT: event,
            protocol.CONTENT: [text],
        },
    }


def user_message(content: str, meta: bool = False) -> dict[str, Any]:
    record: dict[str, Any] = {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.ROLE: protocol.USER}}
    record[protocol.MESSAGE][protocol.CONTENT] = content
    if meta:
        record[protocol.IS_META] = True
    return record


def feedback_record(text: str) -> dict[str, Any]:
    return user_message(protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + text, meta=True)


def test_must_fire_the_feedback_record_hands_back_its_reason() -> None:
    reason = refusal()
    assert columns.feedback_text(feedback_record(reason)) == reason


def test_must_fire_a_stop_context_attachment_hands_back_its_reason() -> None:
    reason = refusal()
    assert columns.feedback_text(context_attachment(reason)) == reason


def test_control_a_session_start_context_is_no_refusal() -> None:
    assert columns.feedback_text(context_attachment(refusal(), event=protocol.SESSION_START)) is None


def test_control_another_attachment_is_no_refusal() -> None:
    attachment = {protocol.TYPE: word(), protocol.HOOK_EVENT: protocol.STOP_EVENT, protocol.STDOUT: refusal()}
    assert columns.feedback_text({protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}) is None


def test_control_an_operator_message_is_no_refusal() -> None:
    assert columns.feedback_text(user_message(refusal())) is None


def uses_of(tools: int, work: int) -> tuple[session.Used, ...]:
    return tuple(session.Used(word(), None, None, None, None, index < work) for index in range(tools))


def latched(record: dict[str, Any], tools: int, work: int) -> tuple[int | None, int | None]:
    facts, _ = session._facts_step(session.TurnFacts(uses=uses_of(tools, work)), record)
    return facts.uses_before_block, facts.work_before_block


def test_must_fire_an_attachment_refusal_latches_the_counts_since_the_block() -> None:
    work = generated.number()
    tools = work + generated.number()
    assert latched(context_attachment(refusal()), tools, work) == (tools, work)


def test_control_a_session_start_attachment_latches_nothing() -> None:
    record = context_attachment(refusal(), event=protocol.SESSION_START)
    assert latched(record, generated.number(), generated.number()) == (None, None)


def test_must_fire_an_attachment_refusal_starts_an_unprompted_turn() -> None:
    assert session._opener_of(context_attachment(refusal())) == session._Opener.UNPROMPTED


def test_control_a_session_start_attachment_starts_no_unprompted_turn() -> None:
    assert session._opener_of(context_attachment(refusal(), event=protocol.SESSION_START)) is None
