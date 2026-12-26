import copy
import dataclasses
import os
from typing import Any

from harness.hooks import stop_check as check
from harness.shared import plain_words
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder, open_item
from tests.words import folder, line, word


@dataclasses.dataclass
class Bench:
    cadence: FakeCadence
    running: Recorder
    holds: Recorder
    gate_runs: Recorder
    covers: Recorder
    declaration: Recorder
    closure: Recorder
    pending: Recorder
    files: FakeFiles
    errors: list[BaseException]
    workspace: str
    waits: check.Waits


def bench(
    cadence: FakeCadence | None = None,
    running: bool = True,
    holds: bool = False,
    gate_runs: bool = False,
    covers: bool = False,
    declaration: tuple[str, str] | None = None,
    closure: str | None = None,
    pending: Any = None,
) -> Bench:
    hook = FakeCadence() if cadence is None else cadence
    running_check, holds_check, gate_check = Recorder(running), Recorder(holds), Recorder(gate_runs)
    covers_check, declaration_check, closure_check = Recorder(covers), Recorder(declaration), Recorder(closure)
    pending_check, files = Recorder(pending), FakeFiles()
    errors: list[BaseException] = []
    workspace = folder(word())
    waits = check.Waits(
        cadence_module=lambda: hook,
        own_work_running=running_check,
        own_gate_holds_slot=holds_check,
        own_gate_running=gate_check,
        own_gate_covers_open_items=covers_check,
        declaration_problem=declaration_check,
        closure_problem=closure_check,
        pending_items=pending_check,
        files=files,
        workspace_root=lambda: workspace,
        record=errors.append,
    )
    return Bench(
        hook,
        running_check,
        holds_check,
        gate_check,
        covers_check,
        declaration_check,
        closure_check,
        pending_check,
        files,
        errors,
        workspace,
        waits,
    )


def replaced(found: Bench, **checks: Any) -> Bench:
    return copy.replace(found, waits=copy.replace(found.waits, **checks))


def waiting_line(*words: str) -> str:
    return check.WAITING_TOKEN + plain_words.SPACE + line(*words)


def queued_line(*words: str) -> str:
    return check.QUEUED_TOKEN + plain_words.SPACE + line(*words)


def fenced(text: str) -> str:
    return os.linesep.join((plain_words.FENCE, text, plain_words.FENCE))


def waiting(text: str, found: Bench, **options: Any) -> bool:
    return check.waiting_on_own_gate(text, handle.named(folder(word())), waits=found.waits, **options)


def test_must_earn_a_waiting_stop_while_its_own_work_runs_and_the_work_product_is_closed() -> None:
    assert waiting(waiting_line(word()), bench()) is True


def test_control_nothing_of_its_own_running_earns_nothing() -> None:
    assert waiting(waiting_line(word()), bench(running=False)) is False


def test_control_nothing_of_its_own_running_never_asks_the_declaration() -> None:
    found = bench(running=False)
    waiting(waiting_line(word()), found)
    assert found.declaration.asked is False


def test_control_a_waiting_token_mid_line_earns_nothing() -> None:
    assert waiting(line(word(), check.WAITING_TOKEN, word()), bench()) is False


def test_control_a_fenced_waiting_line_earns_nothing() -> None:
    assert waiting(fenced(waiting_line(word())), bench()) is False


def test_control_no_transcript_earns_nothing() -> None:
    assert check.waiting_on_own_gate(waiting_line(word()), handle.EMPTY, waits=bench().waits) is False


def test_control_a_cadence_hook_that_cannot_load_earns_nothing() -> None:
    assert waiting(waiting_line(word()), replaced(bench(), cadence_module=lambda: None)) is False


def test_must_judge_its_own_gate_holding_the_slot_as_a_gate_wait() -> None:
    found = bench(holds=True)
    waiting(waiting_line(word()), found)
    assert picks.last(found.closure.args) is True


def test_must_judge_its_own_running_gate_as_a_gate_wait() -> None:
    found = bench(gate_runs=True)
    waiting(waiting_line(word()), found)
    assert picks.last(found.closure.args) is True


def test_control_a_running_task_that_is_no_gate_is_no_gate_wait() -> None:
    found = bench()
    waiting(waiting_line(word()), found)
    assert picks.last(found.closure.args) is False


def test_must_tell_the_closure_its_own_gate_runs() -> None:
    found = bench(gate_runs=True)
    waiting(waiting_line(word()), found)
    assert found.closure.handed == (True,)


def test_control_a_running_task_that_is_no_gate_tells_the_closure_none_runs() -> None:
    found = bench()
    waiting(waiting_line(word()), found)
    assert found.closure.handed == (False,)


def test_must_excuse_open_items_its_own_gate_covers() -> None:
    found = bench(holds=True, covers=True)
    waiting(waiting_line(word()), found)
    assert found.declaration.handed == (True,)


def test_control_open_items_its_own_gate_does_not_cover_are_not_excused() -> None:
    found = bench(holds=True)
    waiting(waiting_line(word()), found)
    assert found.declaration.handed == (False,)


def test_control_with_no_gate_of_its_own_the_cover_is_never_asked() -> None:
    found = bench(covers=True)
    waiting(waiting_line(word()), found)
    assert (found.covers.asked, found.declaration.handed) == (False, (False,))


def test_must_refuse_a_waiting_stop_while_the_declaration_is_open() -> None:
    assert waiting(waiting_line(word()), bench(declaration=open_item())) is False


def test_must_refuse_a_waiting_stop_with_a_closure_problem() -> None:
    assert waiting(waiting_line(word()), bench(closure=word())) is False


def test_must_record_a_read_that_raised_and_earn_nothing() -> None:
    found = replaced(bench(), own_work_running=Raising())
    assert (waiting(waiting_line(word()), found), found.errors) == (False, [picks.first(found.errors)])


def test_must_judge_the_declaration_in_the_workspace_the_caller_names() -> None:
    found, workspace = bench(), folder(word())
    waiting(waiting_line(word()), found, workspace=workspace)
    assert workspace in found.declaration.args


def test_must_judge_the_declaration_in_the_live_workspace_by_default() -> None:
    found = bench()
    waiting(waiting_line(word()), found)
    assert found.workspace in found.declaration.args


def claim(text: str, found: Bench, **options: Any) -> str | None:
    return check.unmeasured_gate_wait(text, handle.named(folder(word())), waits=found.waits, **options)


def claim_line() -> str:
    return line(word(), check.GATE_WAIT_QUEUED, word(), check.GATE_WAIT_GATE)


def long_claim() -> str:
    return claim_line() + plain_words.SPACE + word() * check.GATE_WAIT_CLAIM_WIDTH


def shown(text: str) -> str:
    return text[: check.GATE_WAIT_CLAIM_WIDTH]


def test_must_name_a_gate_wait_claim_nothing_measured_holds() -> None:
    text = claim_line()
    assert claim(text, bench()) == check.said(check.UNHELD_GATE_WAIT, claim=text)


def test_must_read_a_claim_of_waiting_behind_the_slot() -> None:
    text = line(word(), check.GATE_WAIT_BEHIND, word(), check.GATE_WAIT_SLOT)
    assert claim(text, bench()) == check.said(check.UNHELD_GATE_WAIT, claim=text)


def test_must_read_a_claim_that_the_slot_is_taken() -> None:
    text = line(word(), check.GATE_WAIT_SLOT, picks.last(check.GATE_WAIT_SLOT_STATES))
    assert claim(text, bench()) == check.said(check.UNHELD_GATE_WAIT, claim=text)


def test_must_cut_the_claim_it_quotes_at_its_width() -> None:
    text = long_claim()
    assert claim(text, bench()) == check.said(check.UNHELD_GATE_WAIT, claim=shown(text))


def test_control_a_held_slot_measures_the_claim_true() -> None:
    assert claim(claim_line(), bench(cadence=FakeCadence(holder=word()))) is None


def test_control_a_live_peer_gate_measures_the_claim_true() -> None:
    assert claim(claim_line(), bench(cadence=FakeCadence(live=word()))) is None


def test_control_its_own_running_gate_measures_the_claim_true() -> None:
    assert claim(claim_line(), bench(gate_runs=True)) is None


def test_control_a_queued_line_is_left_to_its_own_check() -> None:
    assert claim(queued_line(check.GATE_WAIT_QUEUED, word(), check.GATE_WAIT_GATE), bench()) is None


def test_control_prose_claiming_no_wait_is_no_problem() -> None:
    assert claim(line(word(), word()), bench()) is None


def test_control_a_fenced_claim_is_no_problem() -> None:
    assert claim(fenced(claim_line()), bench()) is None


def test_control_a_cadence_hook_that_cannot_load_judges_nothing() -> None:
    assert claim(claim_line(), replaced(bench(), cadence_module=lambda: None)) is None


def test_must_say_the_claim_could_not_be_measured_when_a_read_raised() -> None:
    text = claim_line()
    found = replaced(bench(), own_gate_running=Raising())
    assert claim(text, found) == check.said(check.UNMEASURED_GATE_WAIT, claim=text, error=RuntimeError.__name__)


def test_must_read_the_slot_folder_the_caller_names() -> None:
    found, slot = bench(), folder(word())
    claim(claim_line(), found, slot_directory=slot)
    assert found.cadence.slot_reads == [slot]


def judged(found: Bench, token: str = check.WAITING_TOKEN) -> tuple[str, str] | None:
    wait = check.WaitClaim(
        found.cadence,
        token,
        waiting_line(word()),
        handle.named(folder(word())),
        folder(word()),
        found.workspace,
        waits=found.waits,
        queues=fake_adapters(),
    )
    return check.waiting_claim_problem(wait, folder(word()))


def test_must_refuse_a_waiting_line_with_nothing_of_its_own_running() -> None:
    assert judged(bench(running=False)) == (check.WAITING_TOKEN, check.said(check.NOTHING_RUNNING_REASON))


def test_control_the_refusal_for_nothing_running_never_asks_the_declaration() -> None:
    found = bench(running=False)
    judged(found)
    assert found.declaration.asked is False


def test_control_its_own_gate_with_the_work_product_closed_is_no_problem() -> None:
    assert judged(bench(holds=True)) is None


def test_must_name_the_open_declaration_a_waiting_line_missed() -> None:
    problem = open_item()
    reason = check.said(check.OPEN_DECLARATION_REASON, file=picks.first(problem), problem=picks.second(problem))
    assert judged(bench(declaration=problem)) == (check.WAITING_TOKEN, reason)


def test_must_name_the_closure_problem_a_waiting_line_missed() -> None:
    reason = word()
    assert judged(bench(closure=reason)) == (check.WAITING_TOKEN, reason)


def test_must_excuse_the_open_items_its_own_gate_covers_in_the_refusal_too() -> None:
    found = bench(gate_runs=True, covers=True)
    judged(found)
    assert found.declaration.handed == (True, False)


def test_must_tell_the_closure_its_own_gate_runs_in_the_refusal_too() -> None:
    found = bench(gate_runs=True)
    judged(found)
    assert found.closure.handed == (True,)


def test_control_a_queued_line_never_claims_its_own_gate() -> None:
    found = bench(gate_runs=True)
    judged(found, check.QUEUED_TOKEN)
    assert found.closure.handed == (False,)


def test_must_look_past_a_pending_approval_for_a_queued_line_alone() -> None:
    found = bench()
    judged(found, check.QUEUED_TOKEN)
    assert picks.last(found.declaration.handed) is True


def rejected(text: str, found: Bench, transcriptless: bool = False) -> tuple[str, str] | None:
    transcript = handle.EMPTY if transcriptless else handle.named(folder(word()))
    return check.unaccepted_wait_claim(
        text, False, transcript, waits=found.waits, queues=fake_adapters(), peer_waits=fake_adapters()
    )


def test_must_name_nothing_running_for_a_refused_waiting_line() -> None:
    assert rejected(waiting_line(word()), bench(running=False)) == (
        check.WAITING_TOKEN,
        check.said(check.NOTHING_RUNNING_REASON),
    )


def test_must_name_the_open_declaration_a_refused_waiting_line_missed() -> None:
    problem = open_item()
    found = bench(declaration=problem)
    reason = check.said(check.OPEN_DECLARATION_REASON, file=picks.first(problem), problem=picks.second(problem))
    assert rejected(waiting_line(word()), found) == (check.WAITING_TOKEN, reason)


def test_must_judge_a_refused_waiting_line_at_the_workspace_the_waits_name() -> None:
    found = bench(declaration=open_item())
    rejected(waiting_line(word()), found)
    assert found.workspace in found.declaration.args


def test_must_call_a_refused_wait_unreadable_with_no_transcript() -> None:
    assert rejected(waiting_line(word()), bench(), transcriptless=True) == (
        check.WAITING_TOKEN,
        check.said(check.UNREADABLE_WAIT_REASON),
    )


def test_must_call_a_refused_wait_unreadable_when_the_cadence_hook_cannot_load() -> None:
    found = replaced(bench(), cadence_module=lambda: None)
    assert rejected(waiting_line(word()), found) == (check.WAITING_TOKEN, check.said(check.UNREADABLE_WAIT_REASON))


def test_must_name_the_exception_a_check_of_a_refused_wait_raised() -> None:
    raising = Raising()
    found = replaced(bench(), own_work_running=raising)
    reason = check.UNREADABLE_WAIT_ERROR.format(
        reason=check.said(check.UNREADABLE_WAIT_REASON), kind=RuntimeError.__name__, error=raising.message
    )
    assert rejected(waiting_line(word()), found) == (check.WAITING_TOKEN, reason)


def test_control_a_waiting_line_on_its_own_running_work_with_the_work_closed_names_nothing() -> None:
    assert rejected(waiting_line(word()), bench()) is None


def test_control_a_message_with_no_wait_line_names_nothing() -> None:
    assert rejected(line(word(), word()), bench(running=False)) is None


def test_control_a_fenced_waiting_line_names_nothing() -> None:
    assert rejected(fenced(waiting_line(word())), bench(running=False)) is None


def work_left(found: Bench, **options: Any) -> bool:
    return check.own_work_left(handle.named(folder(word())), waits=found.waits, **options)


def test_must_count_an_open_item_as_work_left_without_asking_what_runs() -> None:
    found = bench(running=False, pending=([open_item()], []))
    assert (work_left(found), found.running.asked) == (True, False)


def test_must_count_a_declaration_file_it_cannot_read_as_work_left() -> None:
    found = bench(running=False)
    found.files.write_text(found.cadence.declaration, word())
    assert work_left(found) is True


def test_control_no_declaration_file_and_nothing_running_is_no_work_left() -> None:
    assert work_left(bench(running=False)) is False


def test_control_a_read_declaration_with_nothing_open_reads_no_file() -> None:
    found = bench(running=False, pending=([], []))
    found.files.write_text(found.cadence.declaration, word())
    assert work_left(found) is False


def test_must_count_its_own_running_work_as_work_left() -> None:
    assert work_left(bench(running=True)) is True


def test_must_hand_the_running_check_the_cadence_hook_and_the_slot_named() -> None:
    found, transcript, slot = bench(), handle.named(folder(word())), folder(word())
    check.own_work_left(transcript, slot, waits=found.waits)
    assert found.running.args == (found.cadence, transcript, slot)


def test_must_hand_the_running_check_no_slot_when_none_is_named() -> None:
    found, transcript = bench(), handle.named(folder(word()))
    check.own_work_left(transcript, waits=found.waits)
    assert found.running.args == (found.cadence, transcript, None)


def test_control_no_cadence_hook_is_no_work_left() -> None:
    found = bench()
    found = replaced(found, cadence_module=lambda: None)
    assert work_left(found) is False


def test_control_no_transcript_is_no_work_left() -> None:
    found = bench()
    assert check.own_work_left(handle.EMPTY, waits=found.waits) is False


def test_must_record_a_running_check_that_raised_and_count_no_work_left() -> None:
    raising = Raising()
    found = replaced(bench(), own_work_running=raising)
    assert (work_left(found), str(picks.last(found.errors))) == (False, raising.message)
