import os
import types

from harness.hooks import stop_check as gate
from harness.hooks import stop_tokens
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, hook_marks
from harness.transcripts import session
from tests.fakes import FakeFiles, dropped, narrowed
from tests.hooks.stop_bench import written
from tests.hooks.test_session_quarantine import Bench
from tests.hooks.test_stop_allow_signal import Recorder, checks
from tests.words import folder, line, phrase, word


def deciding(queued: bool) -> tuple[types.SimpleNamespace, FakeFiles, gate.Allows]:
    bench, files = Bench(), FakeFiles()
    allows, _ = checks(operator_input_queued=queued)
    refused = gate.Refused(files=files, clock=lambda: bench.moment, record=dropped)
    stop = types.SimpleNamespace(
        decision=gate.Decision(files=files, refused=refused, allows=allows),
        adapters=None,
        transcript=bench.opened,
        state_root=folder(word()),
        safe_id=session.safe_id(bench.opened, bench.session),
        facts=gate.fresh_facts(),
    )
    return stop, files, allows


def decisions_log(stop: types.SimpleNamespace) -> str:
    return os.path.join(stop.state_root, claude_temp.DECISIONS_LOG)


def test_must_yield_a_refused_stop_with_its_refusal_while_operator_input_is_queued() -> None:
    stop, _, _ = deciding(True)
    unsaved = folder(word())
    signal, reason = narrowed(gate.queued_input_yield(stop, unsaved), tuple)
    assert (signal, unsaved in reason) == (gate.QUEUED_INPUT_SIGNAL, True)


def test_control_a_refused_stop_with_no_queued_input_is_left_to_be_refused() -> None:
    stop, _, _ = deciding(False)
    assert gate.queued_input_yield(stop, folder(word())) is None


def test_must_read_the_queue_when_the_refused_stop_is_decided() -> None:
    stop, _, allows = deciding(False)
    gate.queued_input_yield(stop, folder(word()))
    assert narrowed(allows.operator_input_queued, Recorder).asked == [(stop.transcript,)]


def test_must_log_the_yield_as_the_stop_s_decision() -> None:
    stop, files, _ = deciding(True)
    gate.queued_input_yield(stop, folder(word()))
    assert gate.QUEUED_INPUT_SIGNAL in files.read_text(decisions_log(stop))


def test_control_no_queued_input_logs_no_decision() -> None:
    stop, files, _ = deciding(False)
    gate.queued_input_yield(stop, folder(word()))
    assert files.is_file(decisions_log(stop)) is False


def saved_by_yield(earned: bool) -> tuple[list[types.SimpleNamespace], list[types.SimpleNamespace], bool]:
    stop, _, _ = deciding(True)
    saved: list[types.SimpleNamespace] = []
    verdict = gate.saved_then_yielded(stop, folder(word()), earned, save=saved.append)
    return saved, [stop], verdict is not None


def test_must_record_the_ask_of_an_unearned_stop_that_yields_to_queued_input() -> None:
    saved, stop, yielded_stop = saved_by_yield(False)
    assert (saved, yielded_stop) == (stop, True)


def test_control_an_earned_stop_that_yields_records_no_ask() -> None:
    saved, _, yielded_stop = saved_by_yield(True)
    assert (saved, yielded_stop) == ([], True)


def yielded(text: str) -> dict[str, str]:
    reason = hook_marks.STOP_HOOK_MARK + " " + phrase()
    shown: dict[str, str] = written(gate.envelope(gate.QUEUED_INPUT_SIGNAL, reason, text=text))
    return shown


def test_must_show_a_yielded_stop_as_unearned_and_never_earned() -> None:
    shown = yielded(line(word(), word()))
    message = shown[protocol.SYSTEM_MESSAGE]
    assert (list(shown), gate.UNEARNED_MARK in message, gate.EARNED_MARK in message) == (
        [protocol.SYSTEM_MESSAGE],
        True,
        False,
    )


def test_must_name_the_token_a_yielded_reply_claimed() -> None:
    text = stop_tokens.DONE + stop_tokens.TOKEN_COLON + " " + phrase()
    assert gate.claimed_stop(text) in yielded(text)[protocol.SYSTEM_MESSAGE]
