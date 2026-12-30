import os
from datetime import UTC, datetime, timedelta

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as check
from harness.shared import (
    claude_code_protocol,
    exit_codes,
    git_args,
    messages,
    python_args,
    workspace_names,
)
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import NOTHING_COUNTED, FakeFiles, FakeStores
from tests.hooks.cadence_bench import COMMA, Bench, CountingFiles, LinkedFiles, single_quoted
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, quoted, status_printed, word


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def later(at: datetime) -> datetime:
    return at + timedelta(seconds=generated.number())


def earlier(at: datetime) -> datetime:
    return at - timedelta(seconds=generated.number())


def python_file(checkout: str) -> str:
    return os.path.join(checkout, word(), generated.file_name(workspace_names.PYTHON_SUFFIX))


def landed(
    bench: Bench, transcript: handle.Session, tool: str, tool_input: dict[str, str], at: datetime, said: str
) -> str:
    call = bench.called(transcript, tool, tool_input, at.isoformat())
    block = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: call,
        claude_code_protocol.CONTENT: said,
    }
    bench.recorded(transcript, claude_code_protocol.USER, block, at.isoformat())
    return call


def edited(bench: Bench, transcript: handle.Session, path: str, at: datetime) -> None:
    landed(bench, transcript, claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: path}, at, word())


def ran(bench: Bench, transcript: handle.Session, command: str, at: datetime) -> None:
    said(bench, transcript, command, at, word())


def said(bench: Bench, transcript: handle.Session, command: str, at: datetime, result: str) -> None:
    landed(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: command}, at, result)


def formatted(target: str) -> str:
    return line(
        check.PYTHON, python_args.MODULE_OPTION, command_history.RUFF, command_history.FORMAT_WORD, quoted(target)
    )


def imports_fixed(target: str) -> str:
    rules = command_history.IMPORT_SORT_RULE + command_history.RULE_SEPARATOR + command_history.UNUSED_IMPORT_RULE
    return line(
        check.PYTHON,
        python_args.MODULE_OPTION,
        command_history.RUFF,
        command_history.CHECK_WORD,
        command_history.FIX_OPTION,
        command_history.SELECT_OPTION,
        rules,
        quoted(target),
    )


def ruffed_manifest(bench: Bench, checkout: str) -> None:
    run = COMMA.join(map(single_quoted, (check.PYTHON, python_args.MODULE_OPTION, command_history.RUFF)))
    bench.files.write_text(os.path.join(checkout, check.GATE_MANIFEST), line(word(), run, word()))


def dirty(bench: Bench, checkout: str, *paths: str) -> None:
    changed = [os.path.relpath(path, checkout) for path in paths]
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, status_printed(*changed))


def ruff_world(files: FakeFiles | None = None) -> tuple[Bench, handle.Session, str, str]:
    bench = Bench(files=files)
    transcript = bench.transcript()
    command, checkout = bench.workspace_gate(generated.repo_name())
    ruffed_manifest(bench, checkout)
    return bench, transcript, command, checkout


def test_must_read_a_manifest_running_ruff_as_a_module() -> None:
    bench, _, _, checkout = ruff_world()
    assert check.manifest_runs_ruff(checkout, cadence=bench.cadence) is True


def test_control_a_manifest_naming_ruff_without_the_module_option_runs_no_ruff() -> None:
    bench, checkout = Bench(), os.path.join(word(), word())
    bench.files.write_text(
        os.path.join(checkout, check.GATE_MANIFEST), line(word(), single_quoted(command_history.RUFF))
    )
    assert check.manifest_runs_ruff(checkout, cadence=bench.cadence) is False


def test_control_a_checkout_with_no_manifest_runs_no_ruff_and_records_nothing() -> None:
    bench = Bench()
    assert check.manifest_runs_ruff(os.path.join(word(), word()), cadence=bench.cadence) is False
    assert bench.errors == []


def test_must_list_an_edited_python_file_no_ruff_ran_over() -> None:
    bench, transcript, _, checkout = ruff_world()
    path = python_file(checkout)
    dirty(bench, checkout, path)
    edited(bench, transcript, path, moment())
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == [os.path.normcase(path)]


def test_control_both_ruff_runs_after_the_edit_clear_the_file() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    ran(bench, transcript, formatted(path), later(at))
    ran(bench, transcript, imports_fixed(path), later(at))
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_must_clear_a_file_whose_ruff_runs_are_held_only_in_request_copies_after_its_edit() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    requested(bench, transcript, later(at), claude_code_protocol.MAIN_THREAD_QUERY)
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: formatted(path)})
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: imports_fixed(path)})
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_control_ruff_runs_held_in_copies_timed_before_the_edit_leave_the_file_listed() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    requested(bench, transcript, earlier(at), claude_code_protocol.MAIN_THREAD_QUERY)
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: formatted(path)})
    copied(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: imports_fixed(path)})
    edited(bench, transcript, path, at)
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == [os.path.normcase(path)]


def test_must_list_a_file_only_formatted_after_its_edit() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    ran(bench, transcript, formatted(path), later(at))
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == [os.path.normcase(path)]


def test_must_list_a_file_edited_again_after_its_ruff_runs() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    ran(bench, transcript, formatted(path), earlier(at))
    ran(bench, transcript, imports_fixed(path), earlier(at))
    edited(bench, transcript, path, at)
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == [os.path.normcase(path)]


def test_must_judge_a_checkout_again_over_the_store_an_earlier_call_built() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    before = check.unruffed_files(checkout, transcript, cadence=bench.cadence)
    ran(bench, transcript, formatted(path), later(at))
    ran(bench, transcript, imports_fixed(path), later(at))
    assert (before, check.unruffed_files(checkout, transcript, cadence=bench.cadence)) == ([os.path.normcase(path)], [])


def test_control_ruff_runs_over_the_files_folder_clear_it() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    ran(bench, transcript, formatted(os.path.dirname(path)), later(at))
    ran(bench, transcript, imports_fixed(os.path.dirname(path)), later(at))
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_must_clear_a_file_its_ruff_runs_spell_without_resolving_it() -> None:
    files = CountingFiles()
    bench, transcript, _, checkout = ruff_world(files)
    path, at = python_file(checkout), moment()
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    ran(bench, transcript, formatted(path), later(at))
    ran(bench, transcript, imports_fixed(path), later(at))
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == []
    assert os.path.normcase(path) not in map(os.path.normcase, files.resolutions)


def test_control_ruff_runs_through_a_link_to_the_checkout_clear_the_file() -> None:
    link = folder(word())
    files = LinkedFiles(link, folder(word()))
    bench, transcript, _, checkout = ruff_world(files)
    files.target = checkout
    path, at = python_file(checkout), moment()
    linked = os.path.join(link, os.path.relpath(path, checkout))
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    ran(bench, transcript, formatted(linked), later(at))
    ran(bench, transcript, imports_fixed(linked), later(at))
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def helper_opens(bench: Bench, checkout: str, transcript: handle.Session, helper: handle.Session) -> int:
    stores = bench.adapters.stores
    assert isinstance(stores, FakeStores)
    held = transcript_fixtures.store_of(bench.adapters, helper)
    before = stores.snapshots.count(held)
    check.unruffed_files(checkout, transcript, cadence=bench.cadence)
    return stores.snapshots.count(held) - before


def test_must_open_no_finished_subagent_again_when_an_older_edit_joins_the_unlanded_ones() -> None:
    bench, transcript, _, checkout = ruff_world()
    first, second, at = python_file(checkout), python_file(checkout), moment()
    helper = bench.subagent(transcript)
    dirty(bench, checkout, first)
    edited(bench, transcript, first, at)
    ran(bench, helper, formatted(python_file(checkout)), later(at))
    opened = [helper_opens(bench, checkout, transcript, helper) for _ in range(transcript_fixtures.READS_UNTIL_KEPT)]
    dirty(bench, checkout, first, second)
    edited(bench, transcript, second, earlier(at))
    assert (max(opened) > NOTHING_COUNTED, helper_opens(bench, checkout, transcript, helper)) == (True, NOTHING_COUNTED)


def test_must_clear_a_file_a_finished_subagents_ruff_runs_cover() -> None:
    bench, transcript, _, checkout = ruff_world()
    path, at = python_file(checkout), moment()
    helper = bench.subagent(transcript)
    dirty(bench, checkout, path)
    edited(bench, transcript, path, at)
    ran(bench, helper, formatted(path), later(at))
    ran(bench, helper, imports_fixed(path), later(at))
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_control_an_edited_file_the_checkout_holds_clean_is_not_judged() -> None:
    bench, transcript, _, checkout = ruff_world()
    edited(bench, transcript, python_file(checkout), moment())
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_control_an_edited_file_that_is_not_python_is_not_judged() -> None:
    bench, transcript, _, checkout = ruff_world()
    path = os.path.join(checkout, generated.file_name(generated.extension()))
    dirty(bench, checkout, path)
    edited(bench, transcript, path, moment())
    assert check.unruffed_files(checkout, transcript, cadence=bench.cadence) == []


def test_must_read_a_ruff_format_run() -> None:
    assert command_history.ruff_run_kind(formatted(os.path.join(word(), word()))) == command_history.FORMAT_WORD


def test_must_read_an_import_only_ruff_fix() -> None:
    assert command_history.ruff_run_kind(imports_fixed(os.path.join(word(), word()))) == command_history.CHECK_WORD


def test_control_a_ruff_lint_run_is_no_ruff_run_kind() -> None:
    assert command_history.ruff_run_kind(line(command_history.RUFF, command_history.CHECK_WORD, word())) is None


def test_must_refuse_a_launch_over_an_unruffed_python_file() -> None:
    bench, transcript, command, checkout = ruff_world()
    path = python_file(checkout)
    dirty(bench, checkout, path)
    edited(bench, transcript, path, moment())
    found = check.ruff_refusal(command, transcript, bench.workspace, cadence=bench.cadence)
    listed = check.listed_files([os.path.normcase(path)], checkout)
    assert found == (check.DENY, check.protocol_reason(check.UNRUFFED_REASON, checkout=checkout, files=listed))


def test_control_a_checkout_whose_manifest_runs_no_ruff_owes_no_ruff_run() -> None:
    bench = Bench()
    transcript = bench.transcript()
    command, checkout = bench.workspace_gate(generated.repo_name())
    path = python_file(checkout)
    dirty(bench, checkout, path)
    edited(bench, transcript, path, moment())
    assert check.ruff_refusal(command, transcript, bench.workspace, cadence=bench.cadence) is None


def test_must_list_the_first_files_and_count_the_rest() -> None:
    checkout = os.path.join(word(), word())
    paths = [python_file(checkout) for _ in range(check.LISTED_FILES + generated.count())]
    shown = check.FILE_JOIN.join(os.path.relpath(path, checkout) for path in paths[: check.LISTED_FILES])
    more = messages.text(check.MORE_FILES, more=len(paths) - check.LISTED_FILES)
    assert check.listed_files(paths, checkout) == messages.concatenated(messages.Text(shown), more)


def requested(bench: Bench, transcript: handle.Session, at: datetime, source: str) -> None:
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST,
        claude_code_protocol.TIMESTAMP: at.isoformat(),
        claude_code_protocol.QUERY_SOURCE: source,
    }
    bench.lines.setdefault(transcript, []).append(record)


def copied(bench: Bench, transcript: handle.Session, tool: str, tool_input: dict[str, str]) -> str:
    return copied_call(bench, transcript, tool, tool_input, generated.hex_token())


def copied_call(bench: Bench, transcript: handle.Session, tool: str, tool_input: dict[str, str], call: str) -> str:
    block = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: call,
        claude_code_protocol.TOOL_NAME_FIELD: tool,
        claude_code_protocol.TOOL_INPUT_FIELD: tool_input,
    }
    message = {claude_code_protocol.ROLE: claude_code_protocol.ASSISTANT, claude_code_protocol.CONTENT: [block]}
    record = {claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST_BLOB, claude_code_protocol.MESSAGE: message}
    bench.lines.setdefault(transcript, []).append(record)
    return call
