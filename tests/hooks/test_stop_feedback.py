from typing import Any

import pytest

from harness.hooks import (
    parked_questions,
    parking_lot_fields,
    question_mentions,
    stop_tokens,
)
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import hook_marks, plain_words, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import written
from tests.transcript_records import compact_lines, tool_use, user
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, quoted, word

ROUTINE = gate.block_signal(None, gate.ONE_REFUSAL)
PLAIN_CLAIMS = [claim for claim in question_mentions.OPEN_CLAIM_PHRASES if question_mentions.claims_open(claim)]


def sentence() -> str:
    return line(word(), word()) + plain_words.FULL_STOP


def refusal(body: str | None = None) -> str:
    return hook_marks.STOP_HOOK_MARK + plain_words.SPACE + (body or sentence())


def said(token: str, *words: str) -> str:
    return token + stop_tokens.TOKEN_COLON + plain_words.SPACE + line(*words)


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


def unearned(claimed: str, body: str) -> str:
    return gate.UNEARNED_LINE.format(
        head=hook_marks.STOP_HOOK_MARK, mark=gate.UNEARNED_MARK, claimed=claimed, body=body
    )


def earned(claimed: str) -> str:
    return gate.EARNED_LINE.format(mark=gate.EARNED_MARK, claimed=claimed)


def feedback(reason: str, text: str | None = None, reason_file: str | None = None) -> str:
    out = written(gate.envelope(ROUTINE, reason, text=text, reason_file=reason_file))
    context = out[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    assert isinstance(context, str)
    return context


def test_must_fire_a_routine_refusal_is_sent_as_stop_feedback() -> None:
    body = sentence()
    out = written(
        gate.envelope(
            gate.block_signal(gate.WAIT_CLAIM, gate.ONE_REFUSAL), refusal(body), text=said(stop_tokens.QUEUED, word())
        )
    )
    assert out == {
        protocol.HOOK_SPECIFIC_OUTPUT: {
            protocol.HOOK_EVENT_NAME_OUTPUT: protocol.STOP_EVENT,
            protocol.ADDITIONAL_CONTEXT: unearned(stop_tokens.QUEUED, body),
        }
    }


def test_must_fire_a_refusal_opens_with_unearned_and_the_claimed_token() -> None:
    body = sentence()
    text = text_lines.LINE_END.join([sentence(), said(stop_tokens.WAITING, word())])
    assert feedback(refusal(body), text) == unearned(stop_tokens.WAITING, body)


def test_must_fire_a_refusal_names_a_closing_question() -> None:
    body = sentence()
    assert feedback(refusal(body), word() + stop_tokens.QUESTION_MARK) == unearned(parking_lot_fields.QUESTION, body)


def test_must_fire_a_refusal_names_no_token_at_all() -> None:
    body = sentence()
    assert feedback(refusal(body), sentence()) == unearned(gate.NO_STOP_TOKEN, body)


def test_must_fire_a_saved_reason_reaches_the_screen_as_its_first_sentence_and_the_file() -> None:
    opening, reason_file = line(word(), word()), word()
    asked = plain_words.SPACE + plain_words.SPACE + quoted(word() + stop_tokens.QUESTION_MARK)
    reason = refusal(text_lines.LINE_END.join([opening + gate.HEADING_COLON, asked, sentence()]))
    body = opening + plain_words.FULL_STOP + plain_words.SPACE + gate.FULL_REASON_LEAD + reason_file
    assert feedback(reason, sentence(), reason_file) == unearned(gate.NO_STOP_TOKEN, body)


def test_must_fire_a_long_first_sentence_is_cut_to_the_line_limit() -> None:
    cut = gate.first_sentence(generated.lowercase_token(gate.REASON_LINE_CHARS + gate.REASON_LINE_CHARS))
    assert (len(cut), cut.endswith(gate.ELLIPSIS)) == (gate.REASON_LINE_CHARS, True)


def test_control_no_reason_file_leaves_the_full_reason_in_the_feedback() -> None:
    body = line(sentence(), sentence())
    assert feedback(refusal(body), sentence(), None).endswith(body)


def boilerplate_shown(sent: str) -> list[str]:
    return [shown for shown in (gate.said(each) for each in gate.STOP_BOILERPLATE) if shown in sent]


def test_must_fire_the_repeated_boilerplate_never_reaches_the_screen() -> None:
    sent = feedback(gate.refused(gate.GATE_REASON), sentence())
    assert (boilerplate_shown(sent), gate.said(gate.GATE_REASON_ACTION) in sent) == ([], True)


def multi_line_reasons(reason_file: str) -> list[str]:
    reasons = sorted(
        (name, value)
        for name, value in vars(gate).items()
        if name.endswith(stop_tokens.REASON_SUFFIX) and isinstance(value, str)
    )
    return [name for name, reason in reasons if text_lines.LINE_END in feedback(reason, sentence(), reason_file)]


def test_must_fire_every_refusal_reaches_the_screen_as_one_line() -> None:
    assert multi_line_reasons(word()) == []


def test_control_the_reason_constants_keep_their_help_text() -> None:
    assert gate.said(gate.GATE_HELPS) in gate.refused(gate.GATE_REASON)


def test_must_fire_an_allowed_stop_tells_the_operator_it_was_earned() -> None:
    out = written(gate.envelope(gate.QUEUED_GATE_SIGNAL, None, text=said(stop_tokens.QUEUED, word())))
    assert out == {protocol.SYSTEM_MESSAGE: earned(stop_tokens.QUEUED)}


def signal_kind(signal: str) -> str:
    _, _, kind = signal.partition(gate.SIGNAL_KIND_SEPARATOR)
    return kind


def test_must_fire_a_stop_earned_by_no_token_names_the_rule_that_allowed_it() -> None:
    out = written(gate.envelope(gate.QUIET_WAKE_SIGNAL, None, text=sentence()))
    assert out == {protocol.SYSTEM_MESSAGE: earned(signal_kind(gate.QUIET_WAKE_SIGNAL))}


def test_control_a_signal_with_no_kind_separator_is_named_whole() -> None:
    signal = generated.lowercase_token()
    assert gate.earned_text(sentence(), signal) == earned(signal)


def test_must_fire_an_end_over_the_goal_opens_with_earned() -> None:
    text = said(stop_tokens.NEEDED, word())
    out = written(gate.envelope(parked_questions.BLOCKER_SIGNAL, None, end_turn=True, text=text))
    opening = earned(stop_tokens.NEEDED) + gate.ENDED_JOIN
    assert (out[gate.CONTINUE], out[protocol.STOP_REASON].startswith(opening)) == (False, True)


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def goal_naming(short: str) -> str:
    return line(word(), short, word())


def test_control_the_goal_restated_names_no_question() -> None:
    short, lead = short_id(), said(stop_tokens.WAITING, word())
    goal = goal_naming(short)
    stripped = parked_questions.without_goal_text(line(lead, goal), goal)
    assert (short in stripped, stripped.startswith(lead)) == (False, True)


def test_must_block_a_question_id_written_outside_the_goal_still_counts() -> None:
    short = short_id()
    goal = goal_naming(short)
    text = line(short, sentence(), said(stop_tokens.GOAL_TOKEN, goal))
    assert short in parked_questions.without_goal_text(text, goal)


def settled_as(short: str) -> set[str]:
    return {short + parking_lot_fields.ID_JOIN + word()}


@pytest.mark.parametrize("plain_claim", PLAIN_CLAIMS)
def test_must_block_an_open_claim_outside_the_goal_is_still_charged(plain_claim: str) -> None:
    short = short_id()
    goal = goal_naming(short)
    claimed = line(short, plain_claim) + plain_words.FULL_STOP
    texts = [(gate.YOUR_MESSAGE, line(claimed, said(stop_tokens.GOAL_TOKEN, goal)))]
    found = gate.answered_question_claimed_open(texts, lambda: settled_as(short), goal=goal)
    assert [picks.first(each) for each in found] == [short]


@pytest.mark.parametrize("plain_claim", PLAIN_CLAIMS)
def test_control_the_goal_alone_is_no_open_claim(plain_claim: str) -> None:
    short = short_id()
    goal = goal_naming(short)
    text = (
        said(stop_tokens.WAITING, word(), goal) + plain_words.FULL_STOP + plain_words.SPACE + line(word(), plain_claim)
    )
    assert gate.answered_question_claimed_open([(gate.YOUR_MESSAGE, text)], lambda: settled_as(short), goal=goal) == []


def test_control_a_failure_to_judge_stays_a_visible_block() -> None:
    reason = refusal()
    out = written(gate.envelope(gate.ERROR_SIGNAL + gate.SIGNAL_KIND_SEPARATOR + word(), reason))
    assert out == {protocol.DECISION: protocol.DECISION_BLOCK, gate.REASON: reason}


def test_control_an_eject_still_halts_the_session() -> None:
    reason = sentence()
    out = written(gate.envelope(gate.EJECT_PREFIX + word(), reason))
    assert out == {gate.CONTINUE: False, protocol.STOP_REASON: reason}


def test_control_a_signal_that_is_no_stop_verdict_writes_nothing() -> None:
    assert gate.envelope(None, None) is None


def test_must_fire_the_envelope_the_gate_writes_is_read_back_as_a_refusal() -> None:
    files, transcript = FakeFiles(), handle.named(folder(word()))
    records = (user(word()), context_attachment(feedback(refusal(), sentence())), tool_use(word(), {}, word()))
    transcript_fixtures.write_bytes(files, transcript, compact_lines(*records))
    facts = session.known(session.turn_facts(transcript, transcripts=fake_adapters(files)))
    assert facts.uses_before_block == len(facts.uses)
