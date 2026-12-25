import pytest

from harness.hooks import parked_questions, parking_lot_fields
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, stop_tokens, text_lines
from harness.testing import generated
from tests import picks
from tests.words import QUOTE, line, word

BULLET = "-"
BOLD = "**"
SENTENCE_END = "."


def token(name: str, *payload: str) -> str:
    return line(name + stop_tokens.TOKEN_COLON, *payload)


def words(count: int) -> str:
    return line(*(word() for _ in range(count)))


def question(count: int = check.TAG_QUESTION_MAX_WORDS + generated.count()) -> str:
    return words(count) + stop_tokens.QUESTION_MARK


def status() -> str:
    return generated.text()


def filler(count: int) -> list[str]:
    return [status() for _ in range(count)]


APOSTROPHED_PROMISES = tuple(phrase for phrase in check.ANNOUNCE_PHRASES if plain_words.APOSTROPHE in phrase)
APOSTROPHED_GRANTS = tuple(phrase for phrase in check.GRANT_PHRASES if plain_words.APOSTROPHE in phrase)


def unapostrophed(phrase: str) -> str:
    return phrase.replace(plain_words.APOSTROPHE, "")


def text(*lines: str) -> str:
    return text_lines.LINE_END.join(lines)


def fenced(*lines: str) -> str:
    return text(plain_words.FENCE, *lines, plain_words.FENCE)


def promise(announce_phrase: str = picks.first(check.ANNOUNCE_PHRASES)) -> str:
    return announce_phrase


def grant(grant_phrase: str = picks.first(check.GRANT_PHRASES)) -> str:
    return grant_phrase


def sentence(*parts: str) -> str:
    return line(*parts) + SENTENCE_END


def pasted(body: str) -> str:
    return (
        protocol.TAG_OPEN
        + protocol.PASTED_CONTENT
        + protocol.TAG_CLOSE
        + body
        + protocol.CLOSING_TAG_OPEN
        + protocol.PASTED_CONTENT
        + protocol.TAG_CLOSE
    )


def test_must_earn_the_blocker_for_a_needed_line_naming_something() -> None:
    assert (
        check.continuing_is_impossible(text(status(), token(stop_tokens.NEEDED, word(), word()))) == check.BLOCKER_TOKEN
    )


def test_must_earn_the_blocker_for_a_needed_line_in_bold() -> None:
    assert (
        check.continuing_is_impossible(
            BOLD + stop_tokens.NEEDED + stop_tokens.TOKEN_COLON + BOLD + plain_words.SPACE + word()
        )
        == check.BLOCKER_TOKEN
    )


def test_control_a_needed_line_saying_nothing_is_needed_earns_nothing() -> None:
    assert check.continuing_is_impossible(token(stop_tokens.NEEDED, parked_questions.NEGATED_WORD, word())) is None


def test_must_earn_the_blocker_for_one_real_needed_beside_a_negated_one() -> None:
    message = text(
        token(stop_tokens.NEEDED, parked_questions.NEGATED_WORD, word()), token(stop_tokens.NEEDED, word(), word())
    )
    assert check.continuing_is_impossible(message) == check.BLOCKER_TOKEN


def test_control_a_needed_line_not_in_capitals_earns_nothing() -> None:
    assert check.continuing_is_impossible(token(stop_tokens.NEEDED.lower(), word(), word())) is None


def test_control_a_needed_line_inside_a_fence_earns_nothing() -> None:
    assert check.continuing_is_impossible(text(status(), fenced(token(stop_tokens.NEEDED, word())), status())) is None


def test_must_earn_the_refusal_for_a_refusing_line() -> None:
    assert (
        check.continuing_is_impossible(text(status(), token(stop_tokens.REFUSING, word(), word())))
        == check.REFUSAL_TOKEN
    )


def test_control_a_refusing_line_inside_a_fence_earns_nothing() -> None:
    assert check.continuing_is_impossible(fenced(token(stop_tokens.REFUSING, word()))) is None


def test_control_a_refusing_word_mid_line_earns_nothing() -> None:
    assert check.continuing_is_impossible(line(word(), token(stop_tokens.REFUSING, word()))) is None


def test_must_earn_the_question_for_a_closing_question() -> None:
    assert check.continuing_is_impossible(text(status(), question())) == check.QUESTION_MARK


def test_must_earn_the_question_for_a_closing_question_ending_in_a_quote() -> None:
    assert check.continuing_is_impossible(text(status(), question() + QUOTE)) == check.QUESTION_MARK


def test_must_earn_the_question_for_a_question_with_context_beneath_it() -> None:
    assert check.continuing_is_impossible(text(question(), status(), status())) == check.QUESTION_MARK


def test_control_a_question_above_the_closing_window_earns_nothing() -> None:
    message = text(question(), *filler(stop_tokens.CLOSING_WINDOW))
    assert check.continuing_is_impossible(message) is None


def test_control_a_question_mark_mid_line_earns_nothing() -> None:
    assert check.continuing_is_impossible(line(question(), word())) is None


def test_control_a_restated_goal_line_ending_in_a_question_mark_earns_nothing() -> None:
    assert check.continuing_is_impossible(token(stop_tokens.GOAL_TOKEN, question())) is None


@pytest.mark.parametrize("announce_phrase", check.ANNOUNCE_PHRASES)
def test_control_a_question_promising_the_next_step_on_its_line_earns_nothing(announce_phrase: str) -> None:
    assert check.continuing_is_impossible(line(promise(announce_phrase=announce_phrase), question())) is None


def test_control_a_promise_in_capitals_still_cancels_its_question() -> None:
    assert check.continuing_is_impossible(line(promise().upper(), question())) is None


@pytest.mark.parametrize("apostrophed", APOSTROPHED_PROMISES)
def test_control_a_promise_without_its_apostrophe_still_cancels_its_question(apostrophed: str) -> None:
    assert check.continuing_is_impossible(line(unapostrophed(apostrophed), question())) is None


def test_must_earn_the_question_when_a_promise_runs_into_a_word() -> None:
    assert check.continuing_is_impossible(line(promise() + word(), question())) == check.QUESTION_MARK


def test_control_a_bare_tag_under_a_promise_earns_nothing() -> None:
    message = text(line(word(), promise(), word()), question(check.TAG_QUESTION_MAX_WORDS))
    assert check.continuing_is_impossible(message) is None


def test_must_earn_the_question_for_a_full_question_under_a_promise() -> None:
    assert check.continuing_is_impossible(text(line(word(), promise(), word()), question())) == check.QUESTION_MARK


def test_control_no_message_earns_nothing() -> None:
    assert check.continuing_is_impossible(None) is None


@pytest.mark.parametrize("grant_phrase", check.GRANT_PHRASES)
def test_must_read_a_grant_in_a_sentence_that_tells(grant_phrase: str) -> None:
    assert check.operator_granted_stop(sentence(word(), grant(grant_phrase=grant_phrase))) is True


def test_must_read_a_grant_in_capitals() -> None:
    assert check.operator_granted_stop(sentence(grant().upper())) is True


@pytest.mark.parametrize("apostrophed", APOSTROPHED_GRANTS)
def test_must_read_a_grant_without_its_apostrophe(apostrophed: str) -> None:
    assert check.operator_granted_stop(sentence(unapostrophed(apostrophed))) is True


def test_must_read_a_grant_after_a_sentence_that_asks() -> None:
    assert check.operator_granted_stop(line(question(), sentence(grant()))) is True


def test_control_a_grant_in_a_sentence_that_asks_grants_nothing() -> None:
    assert check.operator_granted_stop(line(word(), grant()) + stop_tokens.QUESTION_MARK) is False


def test_control_a_grant_the_operator_quotes_grants_nothing() -> None:
    assert check.operator_granted_stop(sentence(word(), QUOTE + grant() + QUOTE, word())) is False


def test_control_a_grant_in_curly_quotes_grants_nothing() -> None:
    assert (
        check.operator_granted_stop(sentence(word(), plain_words.CURLY_OPEN + grant() + plain_words.CURLY_CLOSE))
        is False
    )


def test_control_a_grant_the_operator_pasted_grants_nothing() -> None:
    assert check.operator_granted_stop(text(pasted(sentence(grant())), question())) is False


def test_control_a_grant_running_on_from_a_word_grants_nothing() -> None:
    assert check.operator_granted_stop(sentence(word() + grant())) is False


@pytest.mark.parametrize("grant_phrase", check.GRANT_PHRASES)
def test_control_a_grant_phrase_a_word_carries_on_from_grants_nothing(grant_phrase: str) -> None:
    assert check.operator_granted_stop(sentence(grant(grant_phrase=grant_phrase), word(), word())) is False


def test_must_read_a_grant_ending_its_clause_before_more_words() -> None:
    clause_break = picks.first(check.CLAUSE_BREAKS)
    assert check.operator_granted_stop(sentence(grant() + clause_break, word(), word())) is True


def test_control_a_sentence_holding_no_grant_grants_nothing() -> None:
    assert check.operator_granted_stop(sentence(word(), word())) is False


def test_control_no_operator_text_grants_nothing() -> None:
    assert check.operator_granted_stop(None) is False


def test_must_read_a_done_and_verified_pair_with_a_call_as_complete() -> None:
    message = text(status(), token(stop_tokens.DONE, word()), token(stop_tokens.VERIFIED, word()))
    assert check.work_is_complete(message, generated.number()) is True


def test_control_the_pair_in_a_turn_with_no_call_is_incomplete() -> None:
    assert (
        check.work_is_complete(
            text(token(stop_tokens.DONE, word()), token(stop_tokens.VERIFIED, word())), check.NO_COUNT
        )
        is False
    )


def test_control_a_done_line_alone_is_incomplete() -> None:
    assert check.work_is_complete(token(stop_tokens.DONE, word()), generated.number()) is False


def test_control_a_verified_line_alone_is_incomplete() -> None:
    assert check.work_is_complete(token(stop_tokens.VERIFIED, word()), generated.number()) is False


def test_control_the_pair_inside_a_fence_is_incomplete() -> None:
    assert (
        check.work_is_complete(
            fenced(token(stop_tokens.DONE, word()), token(stop_tokens.VERIFIED, word())), generated.number()
        )
        is False
    )


def test_control_the_pair_not_in_capitals_is_incomplete() -> None:
    message = text(token(stop_tokens.DONE.lower(), word()), token(stop_tokens.VERIFIED.lower(), word()))
    assert check.work_is_complete(message, generated.number()) is False


def test_control_the_pair_mid_line_is_incomplete() -> None:
    message = line(word(), token(stop_tokens.DONE, word()), token(stop_tokens.VERIFIED, word()))
    assert check.work_is_complete(message, generated.number()) is False


def test_control_no_message_is_incomplete() -> None:
    assert check.work_is_complete(None, generated.number()) is False


def test_must_read_a_done_payload_outside_fences_only() -> None:
    payload = status()
    message = text(
        token(stop_tokens.DONE, payload),
        fenced(token(stop_tokens.DONE, word())),
        line(word(), token(stop_tokens.DONE, word())),
    )
    assert check.completion_claims(message) == [payload]


def test_must_read_a_queued_payload() -> None:
    payload = status()
    assert check.queued_claims(text(token(stop_tokens.QUEUED, payload), token(stop_tokens.WAITING, word()))) == [
        payload
    ]


def test_must_read_a_waiting_payload() -> None:
    payload = status()
    assert check.waiting_claims(text(token(stop_tokens.QUEUED, word()), token(stop_tokens.WAITING, payload))) == [
        payload
    ]


def test_control_a_queued_token_mid_sentence_is_no_claim() -> None:
    assert check.queued_claims(line(word(), token(stop_tokens.QUEUED, word()))) == []


def test_control_no_message_holds_no_claim() -> None:
    assert check.completion_claims(None) == []


def test_must_name_the_first_token_opening_a_line_as_the_stop_kind() -> None:
    message = text(status(), token(stop_tokens.WAITING, word()), token(stop_tokens.NEEDED, word()))
    assert check.stop_kind(message) == stop_tokens.WAITING


def test_must_name_a_closing_question_as_the_stop_kind() -> None:
    assert check.stop_kind(question()) == parking_lot_fields.QUESTION


def test_control_a_token_inside_a_fence_is_no_stop_kind() -> None:
    assert check.stop_kind(fenced(token(stop_tokens.NEEDED, word()))) is None


def test_control_a_line_claiming_no_stop_has_no_stop_kind() -> None:
    assert check.stop_kind(status()) is None


def test_must_name_a_done_with_no_verified_line() -> None:
    assert check.near_miss_note(token(stop_tokens.DONE, word())) == check.said(check.DONE_WITHOUT_VERIFIED_NOTE)


def test_must_name_a_verified_with_no_done_line() -> None:
    assert check.near_miss_note(token(stop_tokens.VERIFIED, word())) == check.said(check.VERIFIED_WITHOUT_DONE_NOTE)


def test_must_name_a_done_pair_that_needs_work() -> None:
    message = text(token(stop_tokens.DONE, word()), token(stop_tokens.VERIFIED, word()))
    assert check.near_miss_note(message) == check.said(check.DONE_WITHOUT_WORK_NOTE)


def test_must_name_a_needed_line_saying_nothing_is_needed() -> None:
    assert check.near_miss_note(token(stop_tokens.NEEDED, parked_questions.NEGATED_WORD, word())) == check.said(
        check.NEGATED_NEEDED_NOTE
    )


def test_must_name_a_token_after_a_list_marker() -> None:
    note = check.said(check.MARKED_TOKEN_NOTE, token=stop_tokens.QUEUED)
    assert check.near_miss_note(line(BULLET, token(stop_tokens.QUEUED, word()))) == note


def test_must_name_a_token_with_nothing_after_it() -> None:
    note = check.said(check.BLANK_TOKEN_NOTE, token=stop_tokens.WAITING)
    assert check.near_miss_note(text(stop_tokens.WAITING + stop_tokens.TOKEN_COLON, status())) == note


def test_control_a_marked_token_beside_a_token_opening_a_line_is_no_near_miss() -> None:
    assert (
        check.near_miss_note(text(token(stop_tokens.NEEDED, word()), line(BULLET, token(stop_tokens.QUEUED, word()))))
        is None
    )


def test_must_name_a_question_above_the_closing_window() -> None:
    note = check.said(check.EARLY_QUESTION_NOTE, window=stop_tokens.CLOSING_WINDOW)
    message = text(question(), *filler(stop_tokens.CLOSING_WINDOW))
    assert check.near_miss_note(message) == note


def test_must_name_a_closing_question_that_promises_the_next_step() -> None:
    phrase = promise()
    note = check.said(check.PROMISING_QUESTION_NOTE, promise=phrase)
    assert check.near_miss_note(line(phrase, question())) == note


def test_must_name_a_bare_tag_under_a_promise() -> None:
    phrase = promise()
    note = check.said(check.BARE_TAG_NOTE, promise=phrase)
    message = text(line(word(), phrase, word()), question(check.TAG_QUESTION_MAX_WORDS))
    assert check.near_miss_note(message) == note


def test_control_a_full_question_under_a_promise_is_no_near_miss() -> None:
    assert check.near_miss_note(text(line(word(), promise(), word()), question())) is None


def test_must_name_a_token_mid_line() -> None:
    note = check.said(check.MID_LINE_NOTE, token=stop_tokens.WAITING)
    assert check.near_miss_note(line(word(), token(stop_tokens.WAITING, word()))) == note


def test_must_name_a_token_not_in_capitals() -> None:
    spelled = stop_tokens.NEEDED.lower()
    note = check.said(check.WRONG_CASE_NOTE, token=spelled, capitals=stop_tokens.NEEDED)
    assert check.near_miss_note(token(spelled, word())) == note


def test_control_a_plain_status_line_is_no_near_miss() -> None:
    assert check.near_miss_note(sentence(word(), word())) is None


def test_control_no_message_is_no_near_miss() -> None:
    assert check.near_miss_note(None) is None
