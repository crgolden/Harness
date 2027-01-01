from harness.hooks import gate_cadence_check as cadence
from harness.hooks import master_session
from harness.shared import messages
from harness.transcripts import handle
from tests import picks
from tests.fakes import narrowed
from tests.hooks.cadence_bench import Bench
from tests.words import line, word


def master() -> dict[str, str]:
    return {master_session.MASTER_SESSION_VARIABLE: master_session.SET}


def said() -> messages.Text:
    return messages.Text(word())


def asking(_command: object, _transcript: object, *_arguments: object, **_options: object) -> cadence.Decision:
    return cadence.ASK, said()


def test_must_refuse_the_masters_ask() -> None:
    assert picks.first(cadence.unattended_decision(cadence.ASK, said(), master())) == cadence.DENY


def test_must_refuse_a_caretaker_runs_ask() -> None:
    environ = {master_session.CARETAKER_RUN_VARIABLE: master_session.SET}
    assert picks.first(cadence.unattended_decision(cadence.ASK, said(), environ)) == cadence.DENY


def test_control_another_session_is_still_asked() -> None:
    assert picks.first(cadence.unattended_decision(cadence.ASK, said(), {})) == cadence.ASK


def test_must_name_why_the_master_was_refused() -> None:
    reason = said()
    assert cadence.unattended_decision(cadence.ASK, reason, master()) == (
        cadence.DENY,
        reason + cadence.UNATTENDED_ASK_REASON,
    )


def test_control_a_deny_in_the_master_session_is_unchanged() -> None:
    reason = said()
    assert cadence.unattended_decision(cadence.DENY, reason, master()) == (cadence.DENY, reason)


def test_must_refuse_the_masters_ask_at_the_dispatcher_entry() -> None:
    bench = Bench()
    bench.environ.update(master())
    decided = cadence.timed_decide(word(), handle.EMPTY, cadence=bench.cadence, deciding=asking)
    assert picks.first(decided) == cadence.DENY


def test_control_the_dispatcher_entry_still_asks_another_session() -> None:
    decided = cadence.timed_decide(word(), handle.EMPTY, cadence=Bench().cadence, deciding=asking)
    assert picks.first(decided) == cadence.ASK


def test_must_name_the_exit_of_a_refused_relaunch_of_a_stopped_gate() -> None:
    reason = cadence.asked_reason(cadence.STOPPED_REASON, command=word())
    told = narrowed(picks.second(cadence.unattended_decision(cadence.ASK, reason, master())), str)
    assert told.endswith(cadence.OPERATOR_WRITES_EXIT)


def test_must_name_the_exit_of_a_refused_rerun_of_an_unchanged_tree() -> None:
    reason = cadence.asked_reason(cadence.UNCHANGED_REASON, timestamp=word())
    told = narrowed(picks.second(cadence.unattended_decision(cadence.ASK, reason, master())), str)
    assert told.endswith(cadence.OPERATOR_WRITES_EXIT)


def test_must_name_the_exit_of_a_refused_probe_of_an_unreadable_transcript() -> None:
    reason = cadence.protocol_reason(cadence.ONLY_PROBE_REASON, problem=word())
    assert narrowed(picks.second(cadence.unattended_decision(cadence.ASK, reason, master())), str).endswith(
        cadence.UNREADABLE_EXIT
    )


def test_must_name_the_exit_of_a_stopped_gate_whose_reason_is_overridden() -> None:
    override = line(word(), cadence.STOPPED_REASON, word())
    reason = cadence.asked_reason(cadence.STOPPED_REASON, command=word())
    decided = cadence.unattended_decision(cadence.ASK, reason, master())
    rendered = messages.render(narrowed(picks.second(decided), messages.Text), {cadence.STOPPED_REASON.key: override})
    assert rendered.endswith(cadence.OPERATOR_WRITES_EXIT)


def test_control_a_reason_holding_no_exits_message_gets_no_exit() -> None:
    reason = said()
    assert (
        picks.second(cadence.unattended_decision(cadence.ASK, reason, master()))
        == reason + cadence.UNATTENDED_ASK_REASON
    )
