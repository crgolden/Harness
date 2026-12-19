import types

import pytest

from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests import picks
from tests.hooks.stop_bench import written
from tests.words import line, word


def stopping(marker: str, work_since: int, since_block: int = gate.NO_COUNT) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        operator_marker=marker, work_since=work_since, since_block=since_block, stop_made=word()
    )


def carried(marker: str, streak: int) -> dict[str, object]:
    return {gate.STREAKMARKER: marker, gate.STREAK: streak}


def counts(stop: types.SimpleNamespace, state: dict[str, object], active: bool = False) -> tuple[int, int, int, int]:
    return gate.refused_counts(stop, state, active, False)


def streak_of(stop: types.SimpleNamespace, state: dict[str, object]) -> int:
    _, _, streak, _ = counts(stop, state)
    return streak


def test_must_carry_the_refusal_streak_across_turns_under_one_operator_message() -> None:
    marker, streak = word(), generated.number()
    assert streak_of(stopping(marker, gate.NO_COUNT), carried(marker, streak)) == streak + gate.ONE_REFUSAL


def test_control_a_working_call_since_the_streak_adds_nothing_to_it() -> None:
    marker, streak = word(), generated.number()
    assert streak_of(stopping(marker, generated.number()), carried(marker, streak)) == streak


def test_control_an_operator_message_starts_the_streak_again() -> None:
    assert streak_of(stopping(word(), gate.NO_COUNT), carried(word(), generated.number())) == gate.ONE_REFUSAL


def test_must_start_the_idle_count_again_on_a_stop_the_hook_did_not_hold() -> None:
    marker = word()
    state = {**carried(marker, generated.number()), gate.STATE_IDLE: generated.number()}
    assert picks.second(counts(stopping(marker, gate.NO_COUNT), state)) == gate.ONE_REFUSAL


def test_must_carry_the_idle_count_while_the_hook_holds_the_stop() -> None:
    marker, idle = word(), generated.number()
    state = {**carried(marker, generated.number()), gate.BLOCKS: generated.number(), gate.STATE_IDLE: idle}
    assert picks.second(counts(stopping(marker, gate.NO_COUNT), state, active=True)) == idle + gate.ONE_REFUSAL


def test_must_start_the_idle_count_again_once_the_operator_writes_while_the_hook_holds_the_stop() -> None:
    held = {gate.BLOCKS: generated.number(), gate.STATE_IDLE: generated.number()}
    state = {**carried(word(), generated.number()), **held}
    assert picks.second(counts(stopping(word(), gate.NO_COUNT), state, active=True)) == gate.ONE_REFUSAL


@pytest.mark.parametrize("wording_only_remedy", gate.WORDING_ONLY_REMEDIES)
def test_control_a_stop_that_followed_a_wording_remedy_starts_the_idle_count_again(wording_only_remedy: str) -> None:
    marker = word()
    tag = word() + wording_only_remedy
    state = {**carried(marker, generated.number()), gate.STATE_IDLE: generated.number(), gate.STATE_TAG: tag}
    assert picks.second(counts(stopping(marker, gate.NO_COUNT), state, active=True)) == gate.ONE_REFUSAL


def test_control_an_answering_stop_counts_no_streak_and_no_idle() -> None:
    marker, streak = word(), generated.number()
    found = gate.refused_counts(stopping(marker, gate.NO_COUNT), carried(marker, streak), False, True)
    _, idle, kept, run = found
    assert (idle, kept, run) == (gate.NO_COUNT, streak, gate.NO_COUNT)


def test_must_end_the_turn_on_a_filler_streak_naming_the_count_since_the_operator_wrote() -> None:
    name, streak = word(), generated.number()
    tag = name + gate.TAG_END
    ending = gate.turn_ending(tag, gate.FILLER_STREAK_LIMIT, streak, generated.positive_below(gate.IDLE_RUN_LIMIT))
    reason = gate.said(gate.FILLER_STREAK_REASON, count=gate.FILLER_STREAK_LIMIT, streak=streak, tag=name)
    assert ending == gate.Ending(gate.FILLER_STREAK_TAG + tag, gate.ENDED_HEAD + reason, streak)


def test_must_name_no_stop_for_a_filler_streak_whose_tag_is_blank() -> None:
    run = generated.positive_below(gate.IDLE_RUN_LIMIT)
    ending = gate.turn_ending(gate.TAG_END, gate.FILLER_STREAK_LIMIT, generated.number(), run)
    assert ending is not None
    assert gate.NO_STOP_TAG in ending.reason


def test_must_end_a_filler_streak_of_untagged_refusals_under_the_bare_streak_signal() -> None:
    streak = generated.number()
    ending = gate.turn_ending(None, gate.FILLER_STREAK_LIMIT, streak, generated.positive_below(gate.IDLE_RUN_LIMIT))
    reason = gate.said(gate.FILLER_STREAK_REASON, count=gate.FILLER_STREAK_LIMIT, streak=streak, tag=gate.NO_STOP_TAG)
    assert ending == gate.Ending(gate.FILLER_STREAK_TAG, gate.ENDED_HEAD + reason, streak)


def test_must_end_the_turn_on_an_idle_run_counted_since_the_operator_wrote() -> None:
    tag = word()
    idle = generated.positive_below(gate.FILLER_STREAK_LIMIT)
    ending = gate.turn_ending(tag, idle, generated.number(), gate.IDLE_RUN_LIMIT)
    run_reason = gate.refused(gate.IDLE_RUN_REASON, count=gate.IDLE_RUN_LIMIT)
    assert ending == gate.Ending(gate.IDLE_RUN_TAG + tag, run_reason, gate.IDLE_RUN_LIMIT)


def test_must_end_a_filler_run_before_claude_codes_block_cap() -> None:
    assert gate.ONE_REFUSAL < gate.FILLER_STREAK_LIMIT < protocol.STOP_BLOCK_CAP


def test_control_a_count_short_of_every_limit_ends_nothing() -> None:
    idle, run = generated.natural_below(gate.FILLER_STREAK_LIMIT), generated.natural_below(gate.IDLE_RUN_LIMIT)
    assert gate.turn_ending(word(), idle, generated.number(), run) is None


def facts() -> dict[str, object]:
    return {gate.TOOL_USES: generated.number(), gate.WORK_USES: generated.number(), gate.TOOL_USES_SINCE_BLOCK: None}


def test_must_latch_goal_feedback_as_a_refused_stop() -> None:
    found = facts()
    latched = gate.latch_refusal(found, protocol.STOP_FEEDBACK_PREFIX + word())
    assert (latched, found[gate.WORK_USES_SINCE_BLOCK]) == (True, found[gate.WORK_USES])


def test_control_operator_text_is_no_refused_stop() -> None:
    assert gate.latch_refusal(facts(), line(word(), word())) is False


def test_must_count_on_a_run_with_no_work_since_the_last_block() -> None:
    marker, run = word(), generated.number()
    assert (
        gate.idle_run({gate.STREAKMARKER: marker, gate.IDLE_RUN: run}, marker, gate.NO_COUNT) == run + gate.ONE_REFUSAL
    )


def test_control_a_working_call_since_the_last_block_restarts_the_run() -> None:
    marker = word()
    state = {gate.STREAKMARKER: marker, gate.IDLE_RUN: generated.number()}
    assert gate.idle_run(state, marker, generated.number()) == gate.ONE_REFUSAL


def test_control_an_operator_message_restarts_the_run() -> None:
    state = {gate.STREAKMARKER: word(), gate.IDLE_RUN: gate.IDLE_RUN_LIMIT}
    assert gate.idle_run(state, word(), gate.NO_COUNT) == gate.ONE_REFUSAL


def test_control_a_run_that_is_no_number_restarts_the_run() -> None:
    marker = word()
    assert gate.idle_run({gate.STREAKMARKER: marker, gate.IDLE_RUN: word()}, marker, gate.NO_COUNT) == gate.ONE_REFUSAL


def test_must_end_the_turn_on_a_run_at_its_limit() -> None:
    assert gate.idle_run_ended(gate.IDLE_RUN_LIMIT, generated.natural_below(gate.FILLER_STREAK_LIMIT)) is True


def test_control_a_run_one_short_of_its_limit_ends_nothing() -> None:
    assert gate.idle_run_ended(generated.natural_below(gate.IDLE_RUN_LIMIT), gate.NO_COUNT) is False


def test_control_a_filler_streak_at_its_limit_outranks_the_run() -> None:
    assert gate.idle_run_ended(gate.IDLE_RUN_LIMIT, gate.FILLER_STREAK_LIMIT) is False


def test_must_end_the_turn_on_an_idle_run_signal_even_while_a_goal_decides() -> None:
    signal = gate.IDLE_RUN_TAG + word()
    out = written(gate.envelope(signal, gate.refused(gate.IDLE_RUN_REASON, count=gate.IDLE_RUN_LIMIT), deferred=True))
    assert out.get(gate.CONTINUE) is False
