import functools
import json
import os
from datetime import UTC, datetime

from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_temp, exit_codes, git_args, plain_words, text_lines, workspace_names
from harness.testing import generated
from tests import words
from tests.fakes import FakeFiles
from tests.hooks.cadence_bench import Bench, powershell_command, python_harness, source
from tests.words import SPACE, folder, line, word

INTEGRATION_MARKER = line(gate.COMMENT_MARK, gate.INTEGRATION_MARK)


class FolderAtTheLock(FakeFiles):
    def read_first_byte(self, path: str) -> bytes:
        raise IsADirectoryError(path)


def gate_command(checkout: str) -> str:
    return powershell_command(os.path.join(checkout, workspace_names.GATE_PS1))


def moment(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def holder() -> dict[str, object]:
    return {
        claude_temp.GATE_SLOT_OWNER: word(),
        gate.SLOT_PID: generated.number(),
        claude_temp.GATE_SLOT_ACQUIRED_AT: word(),
    }


def status_entry(path: str) -> str:
    return generated.uppercase_token(git_args.STATUS_PATH_START - len(SPACE)) + SPACE + path


def test_must_read_the_record_of_the_checkout_whose_gate_a_command_runs() -> None:
    bench = Bench()
    record = {gate.VERDICT: word()}
    bench.record(bench.checkout, record)
    assert gate.gate_record(gate_command(bench.checkout), cadence=bench.cadence) == record


def test_must_read_a_record_written_with_a_byte_order_mark() -> None:
    bench = Bench()
    record = {gate.VERDICT: word()}
    bench.files.write_text(bench.record_file(bench.checkout), plain_words.BYTE_ORDER_MARK + json.dumps(record))
    assert gate.gate_record(gate_command(bench.checkout), cadence=bench.cadence) == record


def test_control_a_command_running_another_script_reads_no_record() -> None:
    bench = Bench()
    bench.record(bench.checkout, {gate.VERDICT: word()})
    command = powershell_command(os.path.join(bench.checkout, python_harness()))
    assert gate.gate_record(command, cadence=bench.cadence) is None


def test_control_a_record_that_is_no_mapping_is_none() -> None:
    bench = Bench()
    bench.record(bench.checkout, [word()])
    assert gate.gate_record(gate_command(bench.checkout), cadence=bench.cadence) is None


def test_control_a_record_that_is_no_json_is_none() -> None:
    bench = Bench()
    bench.files.write_text(bench.record_file(bench.checkout), word())
    assert gate.gate_record(gate_command(bench.checkout), cadence=bench.cadence) is None


def test_control_a_missing_record_is_none() -> None:
    assert gate.gate_record(gate_command(folder(word())), cadence=Bench().cadence) is None


def test_must_read_a_running_gate_that_gave_its_slot_back_as_holding_none() -> None:
    bench = Bench()
    bench.record(bench.checkout, {gate.VERDICT: gate.RUNNING, gate.SLOTRELEASED: True})
    assert gate.slot_released(gate_command(bench.checkout), cadence=bench.cadence) is True


def test_control_a_running_gate_still_holding_its_slot_holds_it() -> None:
    bench = Bench()
    bench.record(bench.checkout, {gate.VERDICT: gate.RUNNING, gate.SLOTRELEASED: False})
    assert gate.slot_released(gate_command(bench.checkout), cadence=bench.cadence) is False


def test_control_a_running_gate_whose_record_says_nothing_of_its_slot_holds_it() -> None:
    bench = Bench()
    bench.record(bench.checkout, {gate.VERDICT: gate.RUNNING})
    assert gate.slot_released(gate_command(bench.checkout), cadence=bench.cadence) is False


def test_control_a_finished_gate_marked_released_holds_nothing_to_give_back() -> None:
    bench = Bench()
    bench.record(bench.checkout, {gate.VERDICT: word(), gate.SLOTRELEASED: True})
    assert gate.slot_released(gate_command(bench.checkout), cadence=bench.cadence) is False


def test_control_a_gate_whose_record_cannot_be_read_holds_its_slot() -> None:
    assert gate.slot_released(gate_command(folder(word())), cadence=Bench().cadence) is False


def test_must_read_when_the_newest_gate_started_from_its_record() -> None:
    bench = Bench()
    seconds = generated.number()
    bench.record(bench.checkout, {gate.STARTED_AT: moment(seconds)})
    assert gate.gate_started_at(gate_command(bench.checkout), cadence=bench.cadence) == seconds


def test_control_no_record_says_no_start() -> None:
    assert gate.gate_started_at(gate_command(folder(word())), cadence=Bench().cadence) is None


def test_must_read_a_record_with_no_completion_as_a_gate_that_never_finished() -> None:
    bench = Bench()
    bench.record(bench.checkout, {gate.STARTED_AT: moment(generated.number()), gate.COMPLETED_AT: None})
    assert gate.gate_never_finished(gate_command(bench.checkout), cadence=bench.cadence) is True


def test_control_a_completed_record_finished() -> None:
    bench = Bench()
    bench.record(bench.checkout, {gate.COMPLETED_AT: moment(generated.number())})
    assert gate.gate_never_finished(gate_command(bench.checkout), cadence=bench.cadence) is False


def test_control_no_record_is_no_unfinished_gate() -> None:
    assert gate.gate_never_finished(gate_command(folder(word())), cadence=Bench().cadence) is False


def test_must_read_a_held_lock_as_a_held_slot() -> None:
    bench = Bench()
    bench.hold_slot()
    assert gate.gate_slot_locked(bench.slot, cadence=bench.cadence) is True


def test_control_a_free_lock_is_no_held_slot() -> None:
    bench = Bench()
    bench.files.write_bytes(os.path.join(bench.slot, claude_temp.GATE_SLOT_LOCK), generated.text().encode())
    assert gate.gate_slot_locked(bench.slot, cadence=bench.cadence) is False


def test_control_no_lock_is_no_held_slot() -> None:
    assert gate.gate_slot_locked(folder(word()), cadence=Bench().cadence) is False


def test_control_a_lock_that_fails_to_open_otherwise_is_no_held_slot() -> None:
    bench = Bench(files=FolderAtTheLock())
    assert gate.gate_slot_locked(bench.slot, cadence=bench.cadence) is False


def test_must_name_the_holder_its_record_names_while_the_lock_is_held() -> None:
    bench = Bench()
    bench.hold_slot()
    named = holder()
    bench.files.write_text(os.path.join(bench.slot, claude_temp.GATE_SLOT_RECORD), json.dumps(named))
    assert gate.gate_slot_holder(cadence=bench.cadence) == named


def test_must_name_a_holder_that_left_no_record_while_the_lock_is_held() -> None:
    bench = Bench()
    bench.hold_slot()
    assert gate.gate_slot_holder(cadence=bench.cadence) == gate.UNRECORDED_HOLDER


def test_must_name_a_holder_whose_record_is_no_mapping_as_one_that_left_none() -> None:
    bench = Bench()
    bench.hold_slot()
    bench.files.write_text(os.path.join(bench.slot, claude_temp.GATE_SLOT_RECORD), json.dumps([word()]))
    assert gate.gate_slot_holder(cadence=bench.cadence) == gate.UNRECORDED_HOLDER


def test_must_name_a_holder_whose_record_is_no_json_as_one_that_left_none() -> None:
    bench = Bench()
    bench.hold_slot()
    bench.files.write_text(os.path.join(bench.slot, claude_temp.GATE_SLOT_RECORD), word())
    assert gate.gate_slot_holder(cadence=bench.cadence) == gate.UNRECORDED_HOLDER


def test_control_a_lock_held_outside_the_slot_root_is_not_this_accounts_slot() -> None:
    bench = Bench()
    lock = os.path.join(folder(word()), claude_temp.GATE_SLOT_LOCK)
    bench.files.write_bytes(lock, generated.text().encode())
    bench.files.held.add(os.path.normpath(lock))
    assert gate.gate_slot_holder(cadence=bench.cadence) is None


def test_control_a_record_beside_a_free_lock_names_no_holder() -> None:
    bench = Bench()
    bench.files.write_text(os.path.join(bench.slot, claude_temp.GATE_SLOT_RECORD), json.dumps(holder()))
    assert gate.gate_slot_holder(cadence=bench.cadence) is None


def test_must_read_the_slot_in_the_folder_handed_in() -> None:
    bench = Bench()
    other = folder(word())
    lock = os.path.join(other, claude_temp.GATE_SLOT_LOCK)
    bench.files.write_bytes(lock, generated.text().encode())
    bench.files.held.add(os.path.normpath(lock))
    assert gate.gate_slot_holder(other, cadence=bench.cadence) == gate.UNRECORDED_HOLDER


def test_must_refuse_a_gate_while_the_slot_is_held_naming_its_holder() -> None:
    bench = Bench()
    bench.hold_slot()
    named = holder()
    bench.files.write_text(os.path.join(bench.slot, claude_temp.GATE_SLOT_RECORD), json.dumps(named))
    classifier = functools.partial(gate.classify, cadence=bench.cadence)
    decision = gate.machine_busy([], word(), generated.number(), word(), classifier, cadence=bench.cadence)
    reason = gate.GATE_PROTOCOL_HEAD + gate.SLOT_REASON.format(
        owner=named[claude_temp.GATE_SLOT_OWNER],
        pid=named[gate.SLOT_PID],
        since=named[claude_temp.GATE_SLOT_ACQUIRED_AT],
    )
    assert decision == (gate.DENY, reason)


def test_must_read_a_harness_whose_header_carries_the_integration_marker_as_integration() -> None:
    bench = Bench()
    path = bench.script(python_harness(), line(word(), word()), INTEGRATION_MARKER, word())
    assert gate.integration_marked(path, cadence=bench.cadence) is True


def test_control_a_harness_with_no_marker_is_no_integration_suite() -> None:
    bench = Bench()
    path = bench.script(python_harness(), line(word(), word()), word())
    assert gate.integration_marked(path, cadence=bench.cadence) is False


def test_control_the_marker_named_mid_line_marks_nothing() -> None:
    bench = Bench()
    path = bench.script(python_harness(), line(word(), INTEGRATION_MARKER, word()))
    assert gate.integration_marked(path, cadence=bench.cadence) is False


def test_control_a_marker_past_the_header_marks_nothing() -> None:
    bench = Bench()
    header = text_lines.LINE_END.join([word()] * gate.INTEGRATION_HEADER_LINES)
    path = bench.script(python_harness(), header, INTEGRATION_MARKER)
    assert gate.integration_marked(path, cadence=bench.cadence) is False


def test_control_a_harness_that_cannot_be_read_is_no_integration_suite() -> None:
    assert gate.integration_marked(folder(word(), python_harness()), cadence=Bench().cadence) is False


def test_must_read_a_head_committed_after_the_gate_as_a_change() -> None:
    bench = Bench()
    root = bench.repo(folder(word()))
    since = generated.number()
    bench.replies[gate.LOG] = (exit_codes.SUCCEEDED, str(since + generated.number()) + text_lines.LINE_END)
    assert gate.checkout_changed_since(gate_command(root), since, cadence=bench.cadence) is True


def test_must_read_a_file_written_after_the_gate_as_a_change() -> None:
    bench = Bench()
    root = bench.repo(folder(word()))
    since, name = generated.number(), word()
    path = os.path.join(root, name)
    bench.files.write_text(path, word())
    bench.files.stamps[os.path.normpath(path)] = since + generated.number()
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, status_entry(name) + text_lines.LINE_END)
    assert gate.checkout_changed_since(gate_command(root), since, cadence=bench.cadence) is True


def test_must_judge_a_renamed_file_by_its_new_name() -> None:
    bench = Bench()
    root = bench.repo(folder(word()))
    since, old, new = generated.number(), word(), word()
    path = os.path.join(root, new)
    bench.files.write_text(path, word())
    bench.files.stamps[os.path.normpath(path)] = since + generated.number()
    bench.replies[git_args.STATUS] = (
        exit_codes.SUCCEEDED,
        status_entry(old + gate.RENAME_ARROW + words.QUOTE + new + words.QUOTE) + text_lines.LINE_END,
    )
    assert gate.checkout_changed_since(gate_command(root), since, cadence=bench.cadence) is True


def test_control_an_older_head_and_older_files_are_no_change() -> None:
    bench = Bench()
    root = bench.repo(folder(word()))
    since, name = generated.number(), word()
    path = os.path.join(root, name)
    bench.files.write_text(path, word())
    bench.files.stamps[os.path.normpath(path)] = since
    bench.replies[gate.LOG] = (exit_codes.SUCCEEDED, str(since) + text_lines.LINE_END)
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, status_entry(name) + text_lines.LINE_END)
    assert gate.checkout_changed_since(gate_command(root), since, cadence=bench.cadence) is False


def test_control_a_deleted_file_is_no_change_written_after() -> None:
    bench = Bench()
    root = bench.repo(folder(word()))
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, status_entry(word()) + text_lines.LINE_END)
    assert gate.checkout_changed_since(gate_command(root), generated.number(), cadence=bench.cadence) is False


def test_control_a_failing_git_reads_no_change() -> None:
    bench = Bench()
    root = bench.repo(folder(word()))
    since = generated.number()
    bench.replies[gate.LOG] = (exit_codes.FAILED, str(since + generated.number()))
    assert gate.checkout_changed_since(gate_command(root), since, cadence=bench.cadence) is False


def test_control_a_folder_that_is_no_work_tree_starts_no_git() -> None:
    bench = Bench()
    changed = gate.checkout_changed_since(gate_command(folder(word())), generated.number(), cadence=bench.cadence)
    assert (changed, bench.git.calls) == (False, [])


def test_control_a_command_running_no_script_is_no_change() -> None:
    assert gate.checkout_changed_since(line(word(), word()), generated.number(), cadence=Bench().cadence) is False


def test_must_ask_git_for_the_head_time_and_the_changed_files() -> None:
    bench = Bench()
    root = bench.repo(folder(word()))
    gate.checkout_changed_since(gate_command(root), generated.number(), cadence=bench.cadence)
    assert bench.git.calls == [(root, gate.HEAD_TIME_ARGUMENTS), (root, gate.CHANGED_FILE_ARGUMENTS)]


def test_must_name_every_path_a_porcelain_status_lists() -> None:
    first, second = word(), word()
    assert gate.status_names(source(status_entry(first), status_entry(second))) == [first, second]
