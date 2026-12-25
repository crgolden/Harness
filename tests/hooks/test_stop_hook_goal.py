from harness.hooks import parked_questions
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import hook_marks, plain_words, stop_tokens, text_lines
from harness.testing import generated
from tests.hooks.stop_bench import written
from tests.words import line, phrase, quoted, word


def goal() -> str:
    return phrase(generated.count())


def said(token: str, *words: str) -> str:
    return token + stop_tokens.TOKEN_COLON + plain_words.SPACE + line(*words)


def lines(*texts: str) -> str:
    return text_lines.LINE_END.join(texts)


def asked(*words: str) -> str:
    return line(*words) + stop_tokens.QUESTION_MARK


def shouted(text: str) -> str:
    return plain_words.SPACE.join(each.upper() + plain_words.FULL_STOP for each in text.split())


def verified(claim: str) -> str:
    return lines(claim, said(stop_tokens.VERIFIED, word()))


def test_a_done_line_restating_the_goal_passes() -> None:
    pinned = goal()
    assert not check.misstates_the_goal(verified(said(stop_tokens.DONE, pinned)), pinned)


def test_a_done_line_naming_a_subtask_misstates_it() -> None:
    assert check.misstates_the_goal(verified(said(stop_tokens.DONE, word())), goal())


def test_case_and_punctuation_do_not_break_the_echo() -> None:
    pinned = goal()
    assert not check.misstates_the_goal(verified(said(stop_tokens.DONE, shouted(pinned))), pinned)


def test_a_waiting_line_naming_none_of_the_goal_misstates_it() -> None:
    assert check.misstates_the_goal(said(stop_tokens.WAITING, word()), goal())


def test_control_a_waiting_line_carrying_the_goal_passes() -> None:
    pinned = goal()
    assert not check.misstates_the_goal(said(stop_tokens.WAITING, word(), pinned), pinned)


def test_a_queued_line_must_carry_the_goal_too() -> None:
    assert check.misstates_the_goal(said(stop_tokens.QUEUED, word()), goal())


def test_a_goal_line_beside_the_claim_does_not_count_for_it() -> None:
    pinned = goal()
    text = lines(said(stop_tokens.GOAL_TOKEN, pinned), verified(said(stop_tokens.DONE, word())))
    assert check.misstates_the_goal(text, pinned)


def test_control_a_message_with_no_claim_is_not_judged() -> None:
    assert not check.misstates_the_goal(line(word(), word()), goal())


def test_control_a_claim_inside_a_fence_is_not_judged() -> None:
    fenced = lines(word(), plain_words.FENCE, said(stop_tokens.DONE, word()), plain_words.FENCE)
    assert not check.misstates_the_goal(fenced, goal())


def test_control_no_pinned_goal_judges_nothing() -> None:
    assert not check.misstates_the_goal(said(stop_tokens.DONE, word()), None)


def test_a_needed_line_carrying_the_goal_passes() -> None:
    pinned = goal()
    assert not check.ask_misstates_the_goal(said(stop_tokens.NEEDED, word(), pinned), pinned)


def test_a_goal_line_beside_an_ask_counts_for_it() -> None:
    pinned = goal()
    text = lines(said(stop_tokens.GOAL_TOKEN, pinned), said(stop_tokens.NEEDED, word()))
    assert not check.ask_misstates_the_goal(text, pinned)


def test_a_closing_question_carrying_the_goal_passes() -> None:
    pinned = goal()
    assert not check.ask_misstates_the_goal(asked(word(), pinned), pinned)


def test_an_ask_naming_none_of_the_goal_misstates_it() -> None:
    assert check.ask_misstates_the_goal(said(stop_tokens.NEEDED, word()), goal())


def test_a_closing_question_naming_none_of_the_goal_misstates_it() -> None:
    assert check.ask_misstates_the_goal(asked(word(), word()), goal())


def test_a_goal_line_beside_a_closing_question_counts_for_it() -> None:
    pinned = goal()
    text = lines(said(stop_tokens.GOAL_TOKEN, pinned), asked(word()))
    assert not check.ask_misstates_the_goal(text, pinned)


def test_must_find_the_closing_question() -> None:
    question = asked(word(), word())
    assert stop_tokens.closing_question(lines(word(), question)) == question


def test_must_find_a_question_below_a_goal_line() -> None:
    question = asked(word())
    assert stop_tokens.closing_question(lines(said(stop_tokens.GOAL_TOKEN, asked(word())), question)) == question


def test_control_a_goal_line_ending_in_a_question_mark_is_no_question() -> None:
    assert (
        stop_tokens.closing_question(lines(line(word(), word()), said(stop_tokens.GOAL_TOKEN, asked(word())))) is None
    )


def window_past(question: str) -> str:
    return lines(question, *(line(word()) for _ in range(stop_tokens.CLOSING_WINDOW)))


def test_control_a_question_above_the_closing_window_is_no_question() -> None:
    assert stop_tokens.closing_question(window_past(asked(word()))) is None


def test_the_goal_reason_quotes_the_goal_on_one_line() -> None:
    first, second, third = word(), word(), word()
    reason = check.goal_reason(
        line(first, second) + text_lines.LINE_END + plain_words.SPACE + plain_words.SPACE + third
    )
    assert quoted(line(first, second, third)) in reason


def test_an_ended_stop_writes_continue_false() -> None:
    parsed = written(check.envelope(parked_questions.BLOCKER_SIGNAL, None, end_turn=True))
    shown = (
        parsed.get(check.CONTINUE),
        check.BLOCKER_TOKEN in parsed[protocol.STOP_REASON],
        protocol.DECISION in parsed,
    )
    assert shown == (False, True, False)


def test_control_a_stop_not_ended_does_not_end_the_turn() -> None:
    assert check.CONTINUE not in written(check.envelope(parked_questions.BLOCKER_SIGNAL, None))


def test_control_a_refusal_asked_to_end_still_continues_as_stop_hook_feedback() -> None:
    reason = hook_marks.STOP_HOOK_MARK + plain_words.SPACE + line(word(), word())
    parsed = written(
        check.envelope(check.block_signal(check.REPEAT_QUESTION_TAG, check.ONE_REFUSAL), reason, end_turn=True)
    )
    context = parsed[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    assert (check.CONTINUE in parsed, context) == (False, check.unearned_text(reason, None))


def test_a_failure_to_judge_keeps_decision_block() -> None:
    parsed = written(check.envelope(check.ERROR_SIGNAL, line(word(), word())))
    assert parsed.get(protocol.DECISION) == protocol.DECISION_BLOCK
