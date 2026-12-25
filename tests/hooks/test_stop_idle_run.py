import types

import pytest

from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests import picks
from tests.hooks.stop_bench import written
from tests.hooks.test_stop_hook_facts import call, facts, meta
from tests.transcript_records import assistant, user
from tests.words import phrase, word


def stopping(marker: str, work_since: int, since_block: int = check.NO_COUNT) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        operator_marker=marker, work_since=work_since, since_block=since_block, stop_made=word()
    )


def carried(marker: str, streak: int) -> dict[str, object]:
    return {check.STREAKMARKER: marker, check.STREAK: streak}


def counts(stop: types.SimpleNamespace, state: dict[str, object], active: bool = False) -> tuple[int, int, int, int]:
    return check.refused_counts(stop, state, active, False)


def streak_of(stop: types.SimpleNamespace, state: dict[str, object]) -> int:
    _, _, streak, _ = counts(stop, state)
    return streak


def test_must_carry_the_refusal_streak_across_turns_under_one_operator_message() -> None:
    marker, streak = word(), generated.number()
    assert streak_of(stopping(marker, check.NO_COUNT), carried(marker, streak)) == streak + check.ONE_REFUSAL


def test_control_a_working_call_since_the_streak_adds_nothing_to_it() -> None:
    marker, streak = word(), generated.number()
    assert streak_of(stopping(marker, generated.number()), carried(marker, streak)) == streak


def test_control_an_operator_message_starts_the_streak_again() -> None:
    assert streak_of(stopping(word(), check.NO_COUNT), carried(word(), generated.number())) == check.ONE_REFUSAL


def test_must_start_the_idle_count_again_on_a_stop_the_hook_did_not_hold() -> None:
    marker = word()
    state = {**carried(marker, generated.number()), check.STATE_IDLE: generated.number()}
    assert picks.second(counts(stopping(marker, check.NO_COUNT), state)) == check.ONE_REFUSAL


def test_must_carry_the_idle_count_while_the_hook_holds_the_stop() -> None:
    marker, idle = word(), generated.number()
    state = {**carried(marker, generated.number()), check.BLOCKS: generated.number(), check.STATE_IDLE: idle}
    assert picks.second(counts(stopping(marker, check.NO_COUNT), state, active=True)) == idle + check.ONE_REFUSAL


def test_must_start_the_idle_count_again_once_the_operator_writes_while_the_hook_holds_the_stop() -> None:
    held = {check.BLOCKS: generated.number(), check.STATE_IDLE: generated.number()}
    state = {**carried(word(), generated.number()), **held}
    assert picks.second(counts(stopping(word(), check.NO_COUNT), state, active=True)) == check.ONE_REFUSAL


@pytest.mark.parametrize("wording_only_remedy", check.WORDING_ONLY_REMEDIES)
def test_control_a_stop_that_followed_a_wording_remedy_starts_the_idle_count_again(wording_only_remedy: str) -> None:
    marker = word()
    tag = word() + wording_only_remedy
    state = {**carried(marker, generated.number()), check.STATE_IDLE: generated.number(), check.STATE_TAG: tag}
    assert picks.second(counts(stopping(marker, check.NO_COUNT), state, active=True)) == check.ONE_REFUSAL


def test_control_an_answering_stop_counts_no_streak_and_no_idle() -> None:
    marker, streak = word(), generated.number()
    found = check.refused_counts(stopping(marker, check.NO_COUNT), carried(marker, streak), False, True)
    _, idle, kept, run = found
    assert (idle, kept, run) == (check.NO_COUNT, streak, check.NO_COUNT)


def test_must_end_the_turn_on_a_filler_streak_naming_the_count_since_the_operator_wrote() -> None:
    name, streak = word(), generated.number()
    tag = name + check.TAG_END
    ending = check.turn_ending(tag, check.FILLER_STREAK_LIMIT, streak, generated.positive_below(check.IDLE_RUN_LIMIT))
    reason = check.said(check.FILLER_STREAK_REASON, count=check.FILLER_STREAK_LIMIT, streak=streak, tag=name)
    assert ending == check.Ending(check.FILLER_STREAK_TAG + tag, check.ENDED_HEAD + reason, streak)


def test_must_name_no_stop_for_a_filler_streak_whose_tag_is_blank() -> None:
    run = generated.positive_below(check.IDLE_RUN_LIMIT)
    ending = check.turn_ending(check.TAG_END, check.FILLER_STREAK_LIMIT, generated.number(), run)
    assert ending is not None
    assert check.NO_STOP_TAG in ending.reason


def test_must_end_a_filler_streak_of_untagged_refusals_under_the_bare_streak_signal() -> None:
    streak = generated.number()
    ending = check.turn_ending(None, check.FILLER_STREAK_LIMIT, streak, generated.positive_below(check.IDLE_RUN_LIMIT))
    reason = check.said(
        check.FILLER_STREAK_REASON, count=check.FILLER_STREAK_LIMIT, streak=streak, tag=check.NO_STOP_TAG
    )
    assert ending == check.Ending(check.FILLER_STREAK_TAG, check.ENDED_HEAD + reason, streak)


def test_must_end_the_turn_on_an_idle_run_counted_since_the_operator_wrote() -> None:
    tag = word()
    idle = generated.positive_below(check.FILLER_STREAK_LIMIT)
    ending = check.turn_ending(tag, idle, generated.number(), check.IDLE_RUN_LIMIT)
    run_reason = check.refused(check.IDLE_RUN_REASON, count=check.IDLE_RUN_LIMIT)
    assert ending == check.Ending(check.IDLE_RUN_TAG + tag, run_reason, check.IDLE_RUN_LIMIT)


def test_must_end_a_filler_run_before_claude_codes_block_cap() -> None:
    assert check.ONE_REFUSAL < check.FILLER_STREAK_LIMIT < protocol.STOP_BLOCK_CAP


def test_control_a_count_short_of_every_limit_ends_nothing() -> None:
    idle, run = generated.natural_below(check.FILLER_STREAK_LIMIT), generated.natural_below(check.IDLE_RUN_LIMIT)
    assert check.turn_ending(word(), idle, generated.number(), run) is None


def test_must_latch_goal_feedback_as_a_refused_stop() -> None:
    after = [call()]
    found = facts(user(phrase()), call(), meta(protocol.STOP_FEEDBACK_PREFIX + word()), *after, assistant(phrase()))
    assert (found[check.TOOL_USES_SINCE_BLOCK], found[check.WORK_USES_SINCE_BLOCK]) == (len(after), len(after))


def test_must_count_on_a_run_with_no_work_since_the_last_block() -> None:
    marker, run = word(), generated.number()
    assert (
        check.idle_run({check.STREAKMARKER: marker, check.IDLE_RUN: run}, marker, check.NO_COUNT)
        == run + check.ONE_REFUSAL
    )


def test_control_a_working_call_since_the_last_block_restarts_the_run() -> None:
    marker = word()
    state = {check.STREAKMARKER: marker, check.IDLE_RUN: generated.number()}
    assert check.idle_run(state, marker, generated.number()) == check.ONE_REFUSAL


def test_control_an_operator_message_restarts_the_run() -> None:
    state = {check.STREAKMARKER: word(), check.IDLE_RUN: check.IDLE_RUN_LIMIT}
    assert check.idle_run(state, word(), check.NO_COUNT) == check.ONE_REFUSAL


def test_control_a_run_that_is_no_number_restarts_the_run() -> None:
    marker = word()
    assert (
        check.idle_run({check.STREAKMARKER: marker, check.IDLE_RUN: word()}, marker, check.NO_COUNT)
        == check.ONE_REFUSAL
    )


def test_must_end_the_turn_on_a_run_at_its_limit() -> None:
    assert check.idle_run_ended(check.IDLE_RUN_LIMIT, generated.natural_below(check.FILLER_STREAK_LIMIT)) is True


def test_control_a_run_one_short_of_its_limit_ends_nothing() -> None:
    assert check.idle_run_ended(generated.natural_below(check.IDLE_RUN_LIMIT), check.NO_COUNT) is False


def test_control_a_filler_streak_at_its_limit_outranks_the_run() -> None:
    assert check.idle_run_ended(check.IDLE_RUN_LIMIT, check.FILLER_STREAK_LIMIT) is False


def test_must_end_the_turn_on_an_idle_run_signal_even_while_a_goal_decides() -> None:
    signal = check.IDLE_RUN_TAG + word()
    out = written(
        check.envelope(signal, check.refused(check.IDLE_RUN_REASON, count=check.IDLE_RUN_LIMIT), deferred=True)
    )
    assert out.get(check.CONTINUE) is False
