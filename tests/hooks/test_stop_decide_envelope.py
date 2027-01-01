from harness.hooks import parked_questions
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol, hook_marks, plain_words, stop_tokens, text_lines
from tests.hooks.stop_bench import written
from tests.words import phrase, word

CONTROL = "\x1b"
BELL = "\x07"


def refusal() -> str:
    return hook_marks.STOP_HOOK_MARK + plain_words.SPACE + phrase()


def test_must_halt_the_session_on_an_eject_and_never_say_block() -> None:
    reason = phrase()
    out = written(check.envelope(check.EJECT_PREFIX + word(), reason))
    assert out == {check.CONTINUE: False, claude_code_protocol.STOP_REASON: reason}


def test_must_hand_a_routine_refusal_back_as_context_marked_unearned() -> None:
    reason, text = refusal(), phrase()
    out = written(check.envelope(check.block_signal(None, check.ONE_REFUSAL), reason, text=text))
    context = out[claude_code_protocol.HOOK_SPECIFIC_OUTPUT][claude_code_protocol.ADDITIONAL_CONTEXT]
    assert context == check.unearned_text(reason, text)


def test_must_show_an_earned_stop_as_a_system_message_marked_earned() -> None:
    text = phrase() + stop_tokens.QUESTION_MARK
    out = written(check.envelope(parked_questions.QUESTION_SIGNAL, None, text=text))
    assert out == {claude_code_protocol.SYSTEM_MESSAGE: check.earned_text(text, parked_questions.QUESTION_SIGNAL)}


def test_must_never_let_a_control_character_reach_a_quoted_item() -> None:
    first, second = word(), word()
    quoted = check.quotable_line(first + CONTROL + second + BELL)
    assert (CONTROL in quoted, BELL in quoted, quoted) == (False, False, first + plain_words.SPACE + second)


def test_must_flatten_an_item_of_several_lines_into_one() -> None:
    first, second = word(), word()
    assert check.quotable_line(first + text_lines.LINE_END + second) == first + plain_words.SPACE + second


def test_must_turn_a_double_quote_in_an_item_into_an_apostrophe() -> None:
    first, second = word(), word()
    quoted = check.quotable_line(first + plain_words.DOUBLE_QUOTE + second)
    assert quoted == first + plain_words.APOSTROPHE + second
