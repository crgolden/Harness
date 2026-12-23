from harness import launch_prompt
from harness.hooks import stop_tokens
from harness.shared import plain_words, text_lines
from harness.testing import generated

BOLD = launch_prompt.BOLD + launch_prompt.BOLD


def goal_line() -> str:
    return generated.text() + text_lines.LINE_END + launch_prompt.GOAL_LINE + plain_words.SPACE + generated.text()


def bold_goal_line() -> str:
    return (
        generated.text()
        + text_lines.LINE_END
        + BOLD
        + launch_prompt.GOAL_LINE
        + BOLD
        + plain_words.SPACE
        + generated.text()
    )


def test_must_hold_back_a_goal_command() -> None:
    prompt = launch_prompt.GOAL_COMMAND + plain_words.SPACE + generated.text()
    assert launch_prompt.holds_back(prompt, launch_prompt.fallback_pins(prompt)) is True


def test_must_hold_back_whatever_the_reading_pins() -> None:
    assert launch_prompt.holds_back(generated.text(), True) is True


def test_control_a_plain_prompt_is_never_held_back() -> None:
    prompt = generated.text()
    assert launch_prompt.holds_back(prompt, launch_prompt.fallback_pins(prompt)) is False


def test_must_find_a_plain_goal_line_without_stop_tokens() -> None:
    assert launch_prompt.fallback_pins(goal_line()) is True


def test_must_find_a_bold_goal_line_without_stop_tokens() -> None:
    assert launch_prompt.fallback_pins(bold_goal_line()) is True


def test_control_a_goal_word_mid_line_pins_nothing_without_stop_tokens() -> None:
    prompt = generated.text() + plain_words.SPACE + launch_prompt.GOAL_LINE + plain_words.SPACE + generated.text()
    assert launch_prompt.fallback_pins(prompt) is False


def test_must_find_a_bold_goal_line_through_stop_tokens() -> None:
    assert launch_prompt.token_pins(bold_goal_line(), stop_tokens.token_line) is True


def test_control_a_goal_line_with_no_payload_pins_nothing_through_stop_tokens() -> None:
    assert launch_prompt.token_pins(launch_prompt.GOAL_LINE, stop_tokens.token_line) is False


def test_must_read_the_same_goal_word_stop_tokens_reads() -> None:
    assert launch_prompt.GOAL_TOKEN == stop_tokens.GOAL_TOKEN
