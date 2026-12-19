import json
import os
from datetime import UTC, datetime, timedelta

from harness.hooks import gate_cadence_check as gate
from harness.hooks import transcript_scan
from harness.shared import (
    claude_code_protocol,
    exit_codes,
    git_args,
    messages,
    python_args,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from harness.transcripts import folding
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


def ruffed_manifest(bench: Bench, checkout: str) -> None:
    run = COMMA.join(map(single_quoted, (gate.PYTHON, python_args.MODULE_OPTION, transcript_scan.RUFF)))
    bench.files.write_text(os.path.join(checkout, gate.GATE_MANIFEST), line(word(), run, word()))


def dirty(bench: Bench, checkout: str, *paths: str) -> None:
    entries = [status_code() + os.path.relpath(path, checkout) for path in paths]
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, gate.READING_SEPARATOR.join(entries))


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


def test_must_select_a_request_line_as_claude_code_writes_it() -> None:
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST,
        claude_code_protocol.TIMESTAMP: moment().isoformat(),
        claude_code_protocol.QUERY_SOURCE: claude_code_protocol.MAIN_THREAD_QUERY,
    }
    written = json.dumps(record, separators=claude_code_protocol.RECORD_SEPARATORS).encode(text_lines.UTF8)
    assert folding.matches(written, gate.REQUEST_NEEDLES) is True


def test_control_the_request_needle_skips_a_request_copy_line() -> None:
    record = {claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST_BLOB, claude_code_protocol.MESSAGE: {}}
    written = json.dumps(record, separators=claude_code_protocol.RECORD_SEPARATORS).encode(text_lines.UTF8)
    assert folding.matches(written, gate.REQUEST_NEEDLES) is False
