from typing import Any

import pytest

from harness.hooks import (
    parked_questions,
    parking_lot_fields,
    question_mentions,
)
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import hook_marks, plain_words, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import written
from tests.transcript_records import compact_lines, tool_use, user
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, quoted, word

ROUTINE = check.block_signal(None, check.ONE_REFUSAL)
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
    return check.UNEARNED_LINE.format(
        head=hook_marks.STOP_HOOK_MARK, mark=check.UNEARNED_MARK, claimed=claimed, body=body
    )


def earned(claimed: str) -> str:
    return check.EARNED_LINE.format(mark=check.EARNED_MARK, claimed=claimed)


def feedback(reason: str, text: str | None = None, reason_file: str | None = None) -> str:
    out = written(check.envelope(ROUTINE, reason, text=text, reason_file=reason_file))
    context = out[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    assert isinstance(context, str)
    return context


def test_must_fire_a_routine_refusal_is_sent_as_stop_feedback() -> None:
    body = sentence()
    out = written(
        check.envelope(
            check.block_signal(check.WAIT_CLAIM, check.ONE_REFUSAL),
            refusal(body),
            text=said(stop_tokens.QUEUED, word()),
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
    assert feedback(refusal(body), sentence()) == unearned(check.NO_STOP_TOKEN, body)


def test_must_fire_a_saved_reason_reaches_the_screen_as_its_first_sentence_and_the_file() -> None:
    opening, reason_file = line(word(), word()), word()
    asked = plain_words.SPACE + plain_words.SPACE + quoted(word() + stop_tokens.QUESTION_MARK)
    reason = refusal(text_lines.LINE_END.join([opening + check.HEADING_COLON, asked, sentence()]))
    body = opening + plain_words.FULL_STOP + plain_words.SPACE + check.FULL_REASON_LEAD + reason_file
    assert feedback(reason, sentence(), reason_file) == unearned(check.NO_STOP_TOKEN, body)


def test_must_fire_a_long_first_sentence_is_cut_to_the_line_limit() -> None:
    cut = check.first_sentence(generated.lowercase_token(check.REASON_LINE_CHARS + check.REASON_LINE_CHARS))
    assert (len(cut), cut.endswith(check.ELLIPSIS)) == (check.REASON_LINE_CHARS, True)


def test_control_no_reason_file_leaves_the_full_reason_in_the_feedback() -> None:
    body = line(sentence(), sentence())
    assert feedback(refusal(body), sentence(), None).endswith(body)


def boilerplate_shown(sent: str) -> list[str]:
    return [shown for shown in (check.said(each) for each in check.STOP_BOILERPLATE) if shown in sent]


def test_must_fire_the_repeated_boilerplate_never_reaches_the_screen() -> None:
    sent = feedback(check.refused(check.UNEARNED_REASON), sentence())
    assert (boilerplate_shown(sent), check.said(check.UNEARNED_REASON_ACTION) in sent) == ([], True)


def multi_line_reasons(reason_file: str) -> list[str]:
    reasons = sorted(
        (name, value)
        for name, value in vars(check).items()
        if name.endswith(stop_tokens.REASON_SUFFIX) and isinstance(value, str)
    )
    return [name for name, reason in reasons if text_lines.LINE_END in feedback(reason, sentence(), reason_file)]


def test_must_fire_every_refusal_reaches_the_screen_as_one_line() -> None:
    assert multi_line_reasons(word()) == []


def test_control_the_reason_constants_keep_their_help_text() -> None:
    assert check.said(check.HOOK_HELPS) in check.refused(check.UNEARNED_REASON)


def test_must_fire_an_allowed_stop_tells_the_operator_it_was_earned() -> None:
    out = written(check.envelope(check.QUEUED_GATE_SIGNAL, None, text=said(stop_tokens.QUEUED, word())))
    assert out == {protocol.SYSTEM_MESSAGE: earned(stop_tokens.QUEUED)}


def signal_kind(signal: str) -> str:
    _, _, kind = signal.partition(check.SIGNAL_KIND_SEPARATOR)
    return kind


def test_must_fire_a_stop_earned_by_no_token_names_the_rule_that_allowed_it() -> None:
    out = written(check.envelope(check.QUIET_WAKE_SIGNAL, None, text=sentence()))
    assert out == {protocol.SYSTEM_MESSAGE: earned(signal_kind(check.QUIET_WAKE_SIGNAL))}


def test_control_a_signal_with_no_kind_separator_is_named_whole() -> None:
    signal = generated.lowercase_token()
    assert check.earned_text(sentence(), signal) == earned(signal)


def test_must_fire_an_end_over_the_goal_opens_with_earned() -> None:
    text = said(stop_tokens.NEEDED, word())
    out = written(check.envelope(parked_questions.BLOCKER_SIGNAL, None, end_turn=True, text=text))
    opening = earned(stop_tokens.NEEDED) + check.ENDED_JOIN
    assert (out[check.CONTINUE], out[protocol.STOP_REASON].startswith(opening)) == (False, True)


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
    texts = [(check.YOUR_MESSAGE, line(claimed, said(stop_tokens.GOAL_TOKEN, goal)))]
    found = check.answered_question_claimed_open(texts, lambda: settled_as(short), goal=goal)
    assert [picks.first(each) for each in found] == [short]


@pytest.mark.parametrize("plain_claim", PLAIN_CLAIMS)
def test_control_the_goal_alone_is_no_open_claim(plain_claim: str) -> None:
    short = short_id()
    goal = goal_naming(short)
    text = (
        said(stop_tokens.WAITING, word(), goal) + plain_words.FULL_STOP + plain_words.SPACE + line(word(), plain_claim)
    )
    assert (
        check.answered_question_claimed_open([(check.YOUR_MESSAGE, text)], lambda: settled_as(short), goal=goal) == []
    )


def test_control_a_failure_to_judge_stays_a_visible_block() -> None:
    reason = refusal()
    out = written(check.envelope(check.ERROR_SIGNAL + check.SIGNAL_KIND_SEPARATOR + word(), reason))
    assert out == {protocol.DECISION: protocol.DECISION_BLOCK, check.REASON: reason}


def test_control_an_eject_still_halts_the_session() -> None:
    reason = sentence()
    out = written(check.envelope(check.EJECT_PREFIX + word(), reason))
    assert out == {check.CONTINUE: False, protocol.STOP_REASON: reason}


def test_control_a_signal_that_is_no_stop_verdict_writes_nothing() -> None:
    assert check.envelope(None, None) is None


def test_must_fire_the_envelope_the_hook_writes_is_read_back_as_a_refusal() -> None:
    files, transcript = FakeFiles(), handle.named(folder(word()))
    records = (user(word()), context_attachment(feedback(refusal(), sentence())), tool_use(word(), {}, word()))
    transcript_fixtures.write_bytes(files, transcript, compact_lines(*records))
    facts = session.known(session.turn_facts(transcript, transcripts=fake_adapters(files)))
    assert facts.uses_before_block == len(facts.uses)
