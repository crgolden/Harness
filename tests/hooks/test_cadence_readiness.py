import json
import os
from datetime import UTC, datetime, timedelta

import pytest

from harness.hooks import gate_cadence_check as gate
from harness.hooks import transcript_index, transcript_scan
from harness.shared import (
    claude_code_protocol,
    exit_codes,
    gate_status,
    git_args,
    messages,
    python_args,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from tests import picks
from tests.fakes import RefusingAppends
from tests.hooks.cadence_bench import COMMA, Bench, single_quoted
from tests.words import line, quoted, status_code, word


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def later(at: datetime) -> datetime:
    return at + timedelta(seconds=generated.number())


def earlier(at: datetime) -> datetime:
    return at - timedelta(seconds=generated.number())


def python_file(checkout: str) -> str:
    return os.path.join(checkout, word(), generated.file_name(workspace_names.PYTHON_SUFFIX))


def landed(bench: Bench, transcript: str, tool: str, tool_input: dict[str, str], at: datetime, said: str) -> str:
    call = bench.called(transcript, tool, tool_input, at.isoformat())
    block = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: call,
        claude_code_protocol.CONTENT: said,
    }
    bench.recorded(transcript, claude_code_protocol.USER, block, at.isoformat())
    return call


def edited(bench: Bench, transcript: str, path: str, at: datetime) -> None:
    landed(bench, transcript, claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: path}, at, word())


def read(bench: Bench, transcript: str, path: str, at: datetime) -> None:
    landed(bench, transcript, claude_code_protocol.READ, {claude_code_protocol.FILE_PATH: path}, at, word())


def ran(bench: Bench, transcript: str, command: str, at: datetime) -> None:
    said(bench, transcript, command, at, word())


def said(bench: Bench, transcript: str, command: str, at: datetime, result: str) -> None:
    landed(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: command}, at, result)


def formatted(target: str) -> str:
    return line(
        gate.PYTHON, python_args.MODULE_OPTION, transcript_scan.RUFF, transcript_scan.FORMAT_WORD, quoted(target)
    )


def imports_fixed(target: str) -> str:
    rules = transcript_scan.IMPORT_SORT_RULE + transcript_scan.RULE_SEPARATOR + transcript_scan.UNUSED_IMPORT_RULE
    return line(
        gate.PYTHON,
        python_args.MODULE_OPTION,
        transcript_scan.RUFF,
        transcript_scan.CHECK_WORD,
        transcript_scan.FIX_OPTION,
        transcript_scan.SELECT_OPTION,
        rules,
        quoted(target),
    )


def diffed(checkout: str, *paths: str) -> str:
    named = (gate.PATHSPEC_SEPARATOR, *paths) if paths else ()
    return line(git_args.GIT, gate.GIT_DIRECTORY_OPTION, quoted(checkout), gate.DIFF, *named)


def ruffed_manifest(bench: Bench, checkout: str) -> None:
    run = COMMA.join(map(single_quoted, (gate.PYTHON, python_args.MODULE_OPTION, transcript_scan.RUFF)))
    bench.files.write_text(os.path.join(checkout, gate.GATE_MANIFEST), line(word(), run, word()))


def dirty(bench: Bench, checkout: str, *paths: str) -> None:
    entries = [status_code() + os.path.relpath(path, checkout) for path in paths]
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, gate.READING_SEPARATOR.join(entries))


def untracked(bench: Bench, checkout: str, *paths: str) -> None:
    listed = gate.READING_SEPARATOR.join(os.path.relpath(path, checkout) for path in paths)
    bench.replies[gate.LS_FILES] = (exit_codes.SUCCEEDED, listed)


def ruff_world() -> tuple[Bench, str, str, str]:
    bench = Bench()
    transcript = bench.transcript()
    command, checkout = bench.workspace_gate(generated.repo_name())
    ruffed_manifest(bench, checkout)
    return bench, transcript, command, checkout


def test_must_read_a_manifest_running_ruff_as_a_module() -> None:
    bench, _, _, checkout = ruff_world()
    assert gate.manifest_runs_ruff(checkout, cadence=bench.cadence) is True


def test_control_a_manifest_naming_ruff_without_the_module_option_runs_no_ruff() -> None:
    bench, checkout = Bench(), os.path.join(word(), word())
    bench.files.write_text(
        os.path.join(checkout, gate.GATE_MANIFEST), line(word(), single_quoted(transcript_scan.RUFF))
    )
    assert gate.manifest_runs_ruff(checkout, cadence=bench.cadence) is False


def test_control_a_checkout_with_no_manifest_runs_no_ruff_and_records_nothing() -> None:
    bench = Bench()
    assert gate.manifest_runs_ruff(os.path.join(word(), word()), cadence=bench.cadence) is False
    assert bench.errors == []


def test_must_list_an_edited_python_file_no_ruff_ran_over() -> None:
    bench, transcript, _, checkout = ruff_world()
    path = python_file(checkout)
    dirty(bench, checkout, path)
    edited(bench, transcript, path, moment())
    assert gate.unruffed_files(checkout, transcript, cadence=bench.cadence) == [os.path.normcase(path)]


def test_control_both_ruff_runs_after_the_edit_clear_the_file() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    ran(bench, transcript, formatted(path), later(at))
    ran(bench, transcript, imports_fixed(path), later(at))
    assert gate.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_must_clear_a_file_whose_ruff_runs_are_held_only_in_request_copies_after_its_edit() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    requested(bench, transcript, later(at), claude_code_protocol.MAIN_THREAD_QUERY)
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: formatted(path)})
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: imports_fixed(path)})
    assert gate.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_control_ruff_runs_held_in_copies_timed_before_the_edit_leave_the_file_listed() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    requested(bench, transcript, earlier(at), claude_code_protocol.MAIN_THREAD_QUERY)
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: formatted(path)})
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: imports_fixed(path)})
    edited(bench, transcript, path, at)
    assert gate.unruffed_files(checkout, transcript, cadence=bench.cadence) == [os.path.normcase(path)]


def test_must_list_a_file_only_formatted_after_its_edit() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    ran(bench, transcript, formatted(path), later(at))
    assert gate.unruffed_files(checkout, transcript, cadence=bench.cadence) == [os.path.normcase(path)]


def test_must_list_a_file_edited_again_after_its_ruff_runs() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    ran(bench, transcript, formatted(path), earlier(at))
    ran(bench, transcript, imports_fixed(path), earlier(at))
    edited(bench, transcript, path, at)
    assert gate.unruffed_files(checkout, transcript, cadence=bench.cadence) == [os.path.normcase(path)]


def test_control_ruff_runs_over_the_files_folder_clear_it() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    ran(bench, transcript, formatted(os.path.dirname(path)), later(at))
    ran(bench, transcript, imports_fixed(os.path.dirname(path)), later(at))
    assert gate.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_control_an_edited_file_the_checkout_holds_clean_is_not_judged() -> None:
    bench, transcript, _, checkout = ruff_world()
    edited(bench, transcript, python_file(checkout), moment())
    assert gate.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_control_an_edited_file_that_is_not_python_is_not_judged() -> None:
    bench, transcript, _, checkout = ruff_world()
    path = os.path.join(checkout, generated.file_name(generated.extension()))
    dirty(bench, checkout, path)
    edited(bench, transcript, path, moment())
    assert gate.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_must_read_a_ruff_format_run() -> None:
    assert transcript_scan.ruff_run_kind(formatted(os.path.join(word(), word()))) == transcript_scan.FORMAT_WORD


def test_must_read_an_import_only_ruff_fix() -> None:
    assert transcript_scan.ruff_run_kind(imports_fixed(os.path.join(word(), word()))) == transcript_scan.CHECK_WORD


def test_control_a_ruff_lint_run_is_no_ruff_run_kind() -> None:
    assert transcript_scan.ruff_run_kind(line(transcript_scan.RUFF, transcript_scan.CHECK_WORD, word())) is None


def test_must_refuse_a_launch_over_an_unruffed_python_file() -> None:
    bench, transcript, command, checkout = ruff_world()
    path = python_file(checkout)
    dirty(bench, checkout, path)
    edited(bench, transcript, path, moment())
    found = gate.ruff_refusal(command, transcript, bench.workspace, cadence=bench.cadence)
    listed = gate.listed_files([os.path.normcase(path)], checkout)
    assert found == (gate.DENY, gate.protocol_reason(gate.UNRUFFED_REASON, checkout=checkout, files=listed))


def test_control_a_checkout_whose_manifest_runs_no_ruff_owes_no_ruff_run() -> None:
    bench = Bench()
    transcript = bench.transcript()
    command, checkout = bench.workspace_gate(generated.repo_name())
    path = python_file(checkout)
    dirty(bench, checkout, path)
    edited(bench, transcript, path, moment())
    assert gate.ruff_refusal(command, transcript, bench.workspace, cadence=bench.cadence) is None


def test_must_list_the_first_files_and_count_the_rest() -> None:
    checkout = os.path.join(word(), word())
    paths = [python_file(checkout) for _ in range(gate.LISTED_FILES + generated.count())]
    shown = gate.FILE_JOIN.join(os.path.relpath(path, checkout) for path in paths[: gate.LISTED_FILES])
    more = messages.text(gate.MORE_FILES, more=len(paths) - gate.LISTED_FILES)
    assert gate.listed_files(paths, checkout) == messages.concatenated(messages.Text(shown), more)


def gate_record(bench: Bench, transcript: str, verdict: str, started: datetime) -> dict[str, str]:
    return {
        gate_status.SESSION: bench.sessions[transcript],
        gate.VERDICT: verdict,
        gate.STARTED_AT: started.isoformat(),
        gate.COMPLETED_AT: later(started).isoformat(),
    }


def brake_world() -> tuple[Bench, str, str, str, str]:
    bench = Bench()
    transcript = bench.transcript()
    repo = generated.repo_name()
    command, checkout = bench.workspace_gate(repo)
    return bench, transcript, command, repo, checkout


def observe(bench: Bench, transcript: str, repo: str, checkout: str, record: dict[str, str]) -> list[dict[str, object]]:
    bench.gate_records[(repo, checkout)] = record
    return gate.observed_reds(repo, checkout, transcript, cadence=bench.cadence)


def two_reds(bench: Bench, transcript: str, repo: str, checkout: str) -> datetime:
    first = gate_record(bench, transcript, gate_status.VERDICT_FAILED, moment())
    second = gate_record(
        bench, transcript, gate_status.VERDICT_FAILED, later(datetime.fromisoformat(first[gate.COMPLETED_AT]))
    )
    observe(bench, transcript, repo, checkout, first)
    observe(bench, transcript, repo, checkout, second)
    return datetime.fromisoformat(second[gate.COMPLETED_AT])


def test_must_count_two_failed_records_in_a_row() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    two_reds(bench, transcript, repo, checkout)
    assert len(gate.observed_reds(repo, checkout, transcript, cadence=bench.cadence)) == gate.REDS_BEFORE_BRAKE


def test_control_a_passed_record_ends_the_run_of_reds() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    assert observe(bench, transcript, repo, checkout, gate_record(bench, transcript, gate.PASSED, later(second))) == []


def test_control_another_sessions_record_is_not_counted() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    record = gate_record(bench, transcript, gate_status.VERDICT_FAILED, moment())
    assert observe(bench, transcript, repo, checkout, {**record, gate_status.SESSION: generated.session_id()}) == []


def test_control_a_record_read_again_is_logged_once() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    record = gate_record(bench, transcript, gate_status.VERDICT_FAILED, moment())
    observe(bench, transcript, repo, checkout, record)
    assert observe(bench, transcript, repo, checkout, record) == [
        {
            gate.LOGGED_CHECKOUT: gate.checkout_key(checkout),
            gate.STARTED_AT: record[gate.STARTED_AT],
            gate.COMPLETED_AT: record[gate.COMPLETED_AT],
            gate.VERDICT: gate_status.VERDICT_FAILED,
            gate_status.FIELD_TREE: None,
        }
    ]


def test_control_a_log_that_cannot_be_written_records_the_error_and_still_counts_the_record() -> None:
    bench = Bench(files=RefusingAppends())
    transcript = bench.transcript()
    repo = generated.repo_name()
    _, checkout = bench.workspace_gate(repo)
    record = gate_record(bench, transcript, gate_status.VERDICT_FAILED, moment())
    assert [entry[gate.STARTED_AT] for entry in observe(bench, transcript, repo, checkout, record)] == [
        record[gate.STARTED_AT]
    ]
    assert [type(error) for error in bench.errors] == [FileNotFoundError]


def test_control_a_log_line_that_is_no_mapping_is_passed_over() -> None:
    bench, transcript, _, _, _ = brake_world()
    log = gate.verdict_log(transcript, cadence=bench.cadence)
    entry = {gate.VERDICT: gate_status.VERDICT_FAILED}
    bench.files.write_text(log, text_lines.LINE_END.join((json.dumps(word()), word(), json.dumps(entry))))
    assert gate.logged_verdicts(log, cadence=bench.cadence) == [entry]


def test_must_refuse_a_third_launch_while_a_changed_file_is_unread() -> None:
    bench, transcript, command, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    path = python_file(checkout)
    dirty(bench, checkout, path)
    found = gate.brake_refusal(command, transcript, bench.workspace, cadence=bench.cadence)
    listed = gate.listed_files([os.path.normcase(path)], checkout)
    reason = gate.protocol_reason(
        gate.BRAKE_REASON,
        reds=gate.REDS_BEFORE_BRAKE,
        checkout=checkout,
        at=second.isoformat(),
        tree=git_args.HEAD,
        files=listed,
    )
    assert found == (gate.DENY, reason)


def test_must_credit_a_diff_against_the_red_tree_naming_the_file() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    path = python_file(checkout)
    dirty(bench, checkout, path)
    command = line(
        git_args.GIT,
        gate.GIT_DIRECTORY_OPTION,
        quoted(checkout),
        gate.DIFF,
        generated.hex_token(),
        gate.PATHSPEC_SEPARATOR,
        os.path.relpath(path, checkout),
    )
    landed(
        bench,
        transcript,
        claude_code_protocol.POWERSHELL,
        {claude_code_protocol.COMMAND: command},
        later(second),
        word(),
    )
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == []


def test_must_name_the_red_tree_a_small_diff_reads_against() -> None:
    bench, transcript, command, repo, checkout = brake_world()
    first = gate_record(bench, transcript, gate_status.VERDICT_FAILED, moment())
    second = gate_record(
        bench, transcript, gate_status.VERDICT_FAILED, later(datetime.fromisoformat(first[gate.COMPLETED_AT]))
    )
    tree = word()
    observe(bench, transcript, repo, checkout, first)
    observe(bench, transcript, repo, checkout, {**second, gate_status.FIELD_TREE: tree})
    path = python_file(checkout)
    dirty(bench, checkout, path)
    bench.replies[gate.LS_TREE] = (exit_codes.FAILED, word())
    found = gate.brake_refusal(command, transcript, bench.workspace, cadence=bench.cadence)
    reason = gate.protocol_reason(
        gate.BRAKE_REASON,
        reds=gate.REDS_BEFORE_BRAKE,
        checkout=checkout,
        at=second[gate.COMPLETED_AT],
        tree=tree,
        files=gate.listed_files([os.path.normcase(path)], checkout),
    )
    assert found == (gate.DENY, reason)


def test_control_a_whole_diff_and_a_read_of_each_new_file_release_the_brake() -> None:
    bench, transcript, command, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    tracked, new = python_file(checkout), python_file(checkout)
    dirty(bench, checkout, tracked, new)
    untracked(bench, checkout, new)
    ran(bench, transcript, diffed(checkout), later(second))
    read(bench, transcript, new, later(second))
    assert gate.brake_refusal(command, transcript, bench.workspace, cadence=bench.cadence) is None


def test_must_hold_the_brake_for_a_new_file_the_diff_cannot_show() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    new = python_file(checkout)
    dirty(bench, checkout, new)
    untracked(bench, checkout, new)
    ran(bench, transcript, diffed(checkout), later(second))
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == [
        os.path.normcase(new)
    ]


def test_must_hold_the_brake_when_the_diff_was_saved_to_a_file() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    path = python_file(checkout)
    dirty(bench, checkout, path)
    said(bench, transcript, diffed(checkout), later(second), claude_code_protocol.PERSISTED_OPEN + word())
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == [
        os.path.normcase(path)
    ]


def test_must_hold_the_brake_for_a_diff_read_before_the_newest_red() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    path = python_file(checkout)
    dirty(bench, checkout, path)
    ran(bench, transcript, diffed(checkout), earlier(second))
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == [
        os.path.normcase(path)
    ]


def test_must_hold_the_brake_for_a_file_a_narrowed_diff_left_out() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    shown, left = python_file(checkout), python_file(checkout)
    dirty(bench, checkout, shown, left)
    ran(bench, transcript, diffed(checkout, os.path.relpath(shown, checkout)), later(second))
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == [
        os.path.normcase(left)
    ]


def requested(bench: Bench, transcript: str, at: datetime, source: str) -> None:
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST,
        claude_code_protocol.TIMESTAMP: at.isoformat(),
        claude_code_protocol.QUERY_SOURCE: source,
    }
    bench.lines.setdefault(transcript, []).append(record)


def copied(bench: Bench, transcript: str, tool: str, tool_input: dict[str, str]) -> str:
    return copied_call(bench, transcript, tool, tool_input, generated.hex_token())


def copied_call(bench: Bench, transcript: str, tool: str, tool_input: dict[str, str], call: str) -> str:
    block = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: call,
        gate.BLOCK_NAME: tool,
        gate.BLOCK_INPUT: tool_input,
    }
    message = {claude_code_protocol.ROLE: claude_code_protocol.ASSISTANT, claude_code_protocol.CONTENT: [block]}
    record = {claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST_BLOB, claude_code_protocol.MESSAGE: message}
    bench.lines.setdefault(transcript, []).append(record)
    return call


def test_control_a_request_copy_repeating_a_recorded_call_keeps_its_recorded_time() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    path = python_file(checkout)
    dirty(bench, checkout, path)
    tool_input = {claude_code_protocol.COMMAND: diffed(checkout)}
    call = bench.called(transcript, claude_code_protocol.POWERSHELL, tool_input, earlier(second).isoformat())
    requested(bench, transcript, later(second), claude_code_protocol.MAIN_THREAD_QUERY)
    copied_call(bench, transcript, claude_code_protocol.POWERSHELL, tool_input, call)
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == [
        os.path.normcase(path)
    ]


def test_must_credit_a_diff_held_only_in_a_request_copy_after_a_main_request_since_the_red() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    path = python_file(checkout)
    dirty(bench, checkout, path)
    requested(bench, transcript, later(second), claude_code_protocol.MAIN_THREAD_QUERY)
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: diffed(checkout)})
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == []


def test_must_credit_a_read_held_only_in_a_request_copy_after_a_main_request_since_the_red() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    new = python_file(checkout)
    dirty(bench, checkout, new)
    untracked(bench, checkout, new)
    requested(bench, transcript, later(second), claude_code_protocol.MAIN_THREAD_QUERY)
    copied(bench, transcript, claude_code_protocol.READ, {claude_code_protocol.FILE_PATH: new})
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == []


def test_control_a_request_copy_after_a_main_request_before_the_red_holds_the_brake() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    path = python_file(checkout)
    dirty(bench, checkout, path)
    requested(bench, transcript, earlier(second), claude_code_protocol.MAIN_THREAD_QUERY)
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: diffed(checkout)})
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == [
        os.path.normcase(path)
    ]


def test_control_a_request_from_another_thread_does_not_time_a_request_copy() -> None:
    bench, transcript, _, repo, checkout = brake_world()
    second = two_reds(bench, transcript, repo, checkout)
    path = python_file(checkout)
    dirty(bench, checkout, path)
    requested(bench, transcript, earlier(second), claude_code_protocol.MAIN_THREAD_QUERY)
    requested(bench, transcript, later(second), word())
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: diffed(checkout)})
    assert gate.unread_changes(checkout, transcript, second.timestamp(), None, cadence=bench.cadence) == [
        os.path.normcase(path)
    ]


def test_must_select_a_request_line_as_claude_code_writes_it() -> None:
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST,
        claude_code_protocol.TIMESTAMP: moment().isoformat(),
        claude_code_protocol.QUERY_SOURCE: claude_code_protocol.MAIN_THREAD_QUERY,
    }
    written = json.dumps(record, separators=claude_code_protocol.RECORD_SEPARATORS).encode(text_lines.UTF8)
    assert transcript_index.matches(written, gate.REQUEST_NEEDLES) is True


def test_control_the_request_needle_skips_a_request_copy_line() -> None:
    record = {claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST_BLOB, claude_code_protocol.MESSAGE: {}}
    written = json.dumps(record, separators=claude_code_protocol.RECORD_SEPARATORS).encode(text_lines.UTF8)
    assert transcript_index.matches(written, gate.REQUEST_NEEDLES) is False


def kept_file(bench: Bench, checkout: str) -> str:
    path = python_file(checkout)
    bench.files.write_text(path, word())
    return path


def red_tree(bench: Bench, checkout: str, blobs: dict[str, str]) -> None:
    entries = [
        gate.TREE_ENTRY_SEPARATOR.join(
            (gate.TREE_META_SEPARATOR.join((word(), word(), blob)), os.path.relpath(path, checkout))
        )
        for path, blob in blobs.items()
    ]
    bench.replies[gate.LS_TREE] = (exit_codes.SUCCEEDED, gate.READING_SEPARATOR.join(entries))


def hashed(bench: Bench, blob: str) -> None:
    bench.replies[git_args.HASH_OBJECT] = (exit_codes.SUCCEEDED, blob)


def unread_since_red(bench: Bench, transcript: str, checkout: str, tree: str | None) -> list[str]:
    return gate.unread_changes(checkout, transcript, moment().timestamp(), tree, cadence=bench.cadence)


def test_must_hold_the_brake_for_a_covered_file_whose_content_differs_from_the_red_tree() -> None:
    bench, transcript, _, _, checkout = brake_world()
    path = kept_file(bench, checkout)
    dirty(bench, checkout, path)
    red_tree(bench, checkout, {path: word()})
    hashed(bench, word())
    assert unread_since_red(bench, transcript, checkout, word()) == [os.path.normcase(path)]


def test_control_a_file_unchanged_since_the_red_tree_holds_no_brake() -> None:
    bench, transcript, command, repo, checkout = brake_world()
    first = gate_record(bench, transcript, gate_status.VERDICT_FAILED, moment())
    second = gate_record(
        bench, transcript, gate_status.VERDICT_FAILED, later(datetime.fromisoformat(first[gate.COMPLETED_AT]))
    )
    observe(bench, transcript, repo, checkout, first)
    observe(bench, transcript, repo, checkout, {**second, gate_status.FIELD_TREE: word()})
    path, blob = kept_file(bench, checkout), word()
    dirty(bench, checkout, path)
    red_tree(bench, checkout, {path: blob})
    hashed(bench, blob)
    assert gate.brake_refusal(command, transcript, bench.workspace, cadence=bench.cadence) is None


def test_must_hold_the_brake_for_a_file_deleted_since_the_red_tree() -> None:
    bench, transcript, _, _, checkout = brake_world()
    path = python_file(checkout)
    dirty(bench, checkout, path)
    red_tree(bench, checkout, {path: word()})
    assert unread_since_red(bench, transcript, checkout, word()) == [os.path.normcase(path)]


def test_must_hold_the_brake_for_every_changed_file_when_the_red_tree_cannot_be_listed() -> None:
    bench, transcript, _, _, checkout = brake_world()
    path = kept_file(bench, checkout)
    dirty(bench, checkout, path)
    bench.replies[gate.LS_TREE] = (exit_codes.FAILED, word())
    assert unread_since_red(bench, transcript, checkout, word()) == [os.path.normcase(path)]


def test_control_a_file_the_gate_does_not_cover_holds_no_brake() -> None:
    bench, transcript, _, _, checkout = brake_world()
    path = kept_file(bench, checkout)
    dirty(bench, checkout, path)
    bench.uncovered.add(os.path.relpath(path, checkout))
    assert unread_since_red(bench, transcript, checkout, None) == []


def test_must_hold_the_brake_for_a_file_whose_coverage_cannot_be_read_and_record_the_error() -> None:
    bench, transcript, _, _, checkout = brake_world()
    path = kept_file(bench, checkout)
    dirty(bench, checkout, path)
    bench.coverage_error = OSError(word())
    assert unread_since_red(bench, transcript, checkout, None) == [os.path.normcase(path)]
    assert [type(error) for error in bench.errors] == [OSError]


@pytest.mark.parametrize("summary_option", gate.DIFF_SUMMARY_OPTIONS)
def test_control_a_diff_summary_shows_no_change(summary_option: str) -> None:
    command = line(
        git_args.GIT, gate.GIT_DIRECTORY_OPTION, quoted(os.path.join(word(), word())), gate.DIFF, summary_option
    )
    block = {
        gate.BLOCK_NAME: claude_code_protocol.POWERSHELL,
        gate.BLOCK_INPUT: {claude_code_protocol.COMMAND: command},
    }
    assert gate.diff_read(block, {claude_code_protocol.TIMESTAMP: moment().isoformat()}) is None


def test_control_one_red_holds_no_brake() -> None:
    bench, transcript, command, repo, checkout = brake_world()
    observe(bench, transcript, repo, checkout, gate_record(bench, transcript, gate_status.VERDICT_FAILED, moment()))
    dirty(bench, checkout, python_file(checkout))
    assert gate.brake_refusal(command, transcript, bench.workspace, cadence=bench.cadence) is None


def test_control_a_launch_of_no_checked_in_gate_holds_no_brake() -> None:
    bench = Bench()
    transcript = bench.transcript()
    assert gate.brake_refusal(word(), transcript, bench.workspace, cadence=bench.cadence) is None


def test_must_read_a_diff_of_the_named_checkout() -> None:
    checkout = os.path.join(word(), word())
    at = moment()
    block = {
        gate.BLOCK_NAME: claude_code_protocol.POWERSHELL,
        gate.BLOCK_INPUT: {claude_code_protocol.COMMAND: diffed(checkout)},
    }
    found = gate.diff_read(block, {claude_code_protocol.TIMESTAMP: at.isoformat()})
    assert found == (checkout, [], at.timestamp())


def test_must_read_the_paths_a_diff_names() -> None:
    checkout, named = os.path.join(word(), word()), word()
    block = {
        gate.BLOCK_NAME: claude_code_protocol.POWERSHELL,
        gate.BLOCK_INPUT: {claude_code_protocol.COMMAND: diffed(checkout, named)},
    }
    found = gate.diff_read(block, {claude_code_protocol.TIMESTAMP: moment().isoformat()})
    assert found is not None
    assert picks.second(found) == [named]
