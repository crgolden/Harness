import types

from harness.hooks import stop_check as check
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import fake_adapters
from tests.hooks.test_session_quarantine import Bench, eject_record
from tests.words import phrase, word


def halted(bench: Bench) -> tuple[str, str] | None:
    return check.quarantine_halt(bench.session, None, bench.opened, adapters=fake_adapters(), place=bench.place())


def unloadable() -> types.ModuleType:
    raise ImportError(word())


def test_must_halt_a_quarantined_session_at_its_stop_with_the_records_reason() -> None:
    bench, why = Bench(), word()
    bench.transcript.append(eject_record(bench.moment, why))
    found = halted(bench)
    assert found is not None
    assert (picks.first(found), why in picks.second(found)) == (check.EJECT_QUARANTINED, True)


def test_control_a_session_with_no_quarantine_is_judged_as_usual() -> None:
    assert halted(Bench()) is None


def test_must_refuse_the_stop_when_the_quarantine_module_cannot_load() -> None:
    found = check.quarantine_halt(generated.session_id(), None, handle.EMPTY, adapters=fake_adapters(), load=unloadable)
    assert found is not None
    assert picks.first(found) == check.BLOCK_QUARANTINE_UNLOADABLE_1


def test_must_open_a_second_refused_stop_with_no_work_between_as_a_repeat() -> None:
    reason, tag = phrase(), word()
    repeated = check.repeated_stop(reason, tag, check.REPEATED_IDLE, False, False)
    assert repeated == (check.refused(check.REPEAT_REFUSED_OPENING) + reason, check.REPEAT_REFUSED_TAG + tag)


def test_control_a_first_refused_stop_is_no_repeat() -> None:
    reason, tag = phrase(), word()
    assert check.repeated_stop(reason, tag, generated.natural_below(check.REPEATED_IDLE), False, False) == (reason, tag)


def test_control_a_token_switch_is_refused_as_a_switch_not_a_repeat() -> None:
    reason, tag = phrase(), word()
    assert check.repeated_stop(reason, tag, check.REPEATED_IDLE, True, False) == (reason, tag)


def test_control_an_owed_eject_is_refused_as_owed_not_a_repeat() -> None:
    reason, tag = phrase(), word()
    assert check.repeated_stop(reason, tag, check.REPEATED_IDLE, False, True) == (reason, tag)


def test_must_tag_a_stop_refused_at_its_budget_as_past_it() -> None:
    tag, budget = word(), generated.number()
    assert check.budget_tag(tag, budget, budget) == check.PAST_BUDGET_TAG + tag


def test_control_a_stop_refused_under_its_budget_keeps_its_tag() -> None:
    tag, budget = word(), generated.number()
    assert check.budget_tag(tag, generated.natural_below(budget), budget) == tag


def stopping(owed_eject: bool = False) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        operator_marker=word(), stop_made=word(), owed_eject=owed_eject, work_mark=[generated.number()]
    )


def under_filler_limit() -> int:
    return generated.positive_below(check.FILLER_STREAK_LIMIT)


def under_idle_run_limit() -> int:
    return generated.positive_below(check.IDLE_RUN_LIMIT)


def test_must_save_the_counts_the_next_stop_reads() -> None:
    stop, blocks, tag, streak = stopping(), generated.number(), word(), generated.number()
    idle, run = under_filler_limit(), under_idle_run_limit()
    state = check.refused_state(stop, blocks, tag, idle, streak, run)
    expected = {
        check.BLOCKS: blocks + check.ONE_REFUSAL,
        check.STATE_TAG: tag,
        check.STATE_IDLE: idle,
        check.STREAK: streak,
        check.STREAKMARKER: stop.operator_marker,
        check.STATE_KIND: stop.stop_made,
        check.EJECTED: False,
        check.EJECTMARKER: stop.operator_marker,
        check.IDLE_RUN: run,
        check.WORK_MARK: stop.work_mark,
    }
    assert state == expected


def test_must_save_a_filler_streak_at_its_limit_as_ejected() -> None:
    state = check.refused_state(
        stopping(), generated.number(), word(), check.FILLER_STREAK_LIMIT, generated.number(), under_idle_run_limit()
    )
    assert state[check.EJECTED] is True


def test_must_save_an_idle_run_at_its_limit_as_ejected() -> None:
    state = check.refused_state(
        stopping(), generated.number(), word(), under_filler_limit(), generated.number(), check.IDLE_RUN_LIMIT
    )
    assert state[check.EJECTED] is True


def test_must_save_an_owed_eject_as_ejected() -> None:
    state = check.refused_state(
        stopping(owed_eject=True),
        generated.number(),
        word(),
        under_filler_limit(),
        generated.number(),
        under_idle_run_limit(),
    )
    assert state[check.EJECTED] is True
