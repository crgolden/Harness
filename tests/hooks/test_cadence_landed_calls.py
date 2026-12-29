import os
from datetime import UTC, datetime

import pytest

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as check
from harness.shared import claude_code_protocol, git_args
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.hooks.cadence_bench import Bench, python_script
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, quoted, word


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def target() -> str:
    return folder(word(), python_script())


def landed(
    bench: Bench, transcript: handle.Session, tool: str, tool_input: dict[str, str], at: str | None = None
) -> str:
    call = bench.called(transcript, tool, tool_input, at)
    answer(bench, transcript, call, word())
    return call


def answer(bench: Bench, transcript: handle.Session, call: str, content: str) -> None:
    block = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: call,
        claude_code_protocol.CONTENT: content,
    }
    bench.recorded(transcript, claude_code_protocol.USER, block, word())


def rejection_block(call: str) -> dict[str, object]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: call,
        claude_code_protocol.CONTENT: line(claude_code_protocol.REJECTION_RESULT, word()),
        claude_code_protocol.IS_ERROR: True,
    }


def rejected(bench: Bench, transcript: handle.Session, call: str) -> None:
    bench.recorded(transcript, claude_code_protocol.USER, rejection_block(call), word())


def edited(bench: Bench, transcript: handle.Session, path: str, at: str | None = None) -> str:
    return landed(bench, transcript, claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: path}, at)


def git_changing(checkout: str, git_changing_verb: str = picks.first(check.GIT_CHANGING_VERBS)) -> str:
    return line(git_args.GIT, check.GIT_DIRECTORY_OPTION, quoted(checkout), git_changing_verb, word())


def landed_times(bench: Bench, transcript: handle.Session) -> dict[str, float | None]:
    past = check.session_edits_past(transcript, {}, cadence=bench.cadence)
    return {file.path: None if file.at is None else file.at.timestamp() for file in past.landed.values()}


def ran(bench: Bench, transcript: handle.Session, command: str) -> str:
    return landed(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: command})


def workspace_repo(bench: Bench) -> str:
    return bench.repo(os.path.join(bench.workspace, generated.repo_name()))


def test_must_list_a_landed_edit() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    edited(bench, transcript, path)
    assert check.session_file_edits(transcript, cadence=bench.cadence) == [path]


def test_must_list_a_write_a_multi_edit_and_a_notebook_edit() -> None:
    bench, written, multi, notebook = Bench(), target(), target(), target()
    transcript = bench.transcript()
    landed(bench, transcript, claude_code_protocol.WRITE, {claude_code_protocol.FILE_PATH: written})
    landed(bench, transcript, claude_code_protocol.MULTI_EDIT, {claude_code_protocol.FILE_PATH: multi})
    landed(bench, transcript, claude_code_protocol.NOTEBOOK_EDIT, {claude_code_protocol.NOTEBOOK_PATH: notebook})
    assert check.session_file_edits(transcript, cadence=bench.cadence) == [written, multi, notebook]


def test_control_an_edit_whose_result_is_an_error_is_not_listed() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.wrote(transcript, target(), word())
    bench.refused(transcript, call, word())
    assert check.session_file_edits(transcript, cadence=bench.cadence) == []


def test_must_drop_an_edit_whose_failed_result_lands_after_an_earlier_read() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    call = bench.wrote(transcript, path, word())
    assert check.session_file_edits(transcript, cadence=bench.cadence) == [path]
    bench.refused(transcript, call, word())
    assert check.session_file_edits(transcript, cadence=bench.cadence) == []


def test_control_an_edit_whose_result_succeeds_after_an_earlier_read_stays_listed() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    call = bench.wrote(transcript, path, word())
    assert check.session_file_edits(transcript, cadence=bench.cadence) == [path]
    answer(bench, transcript, call, word())
    assert check.session_file_edits(transcript, cadence=bench.cadence) == [path]


def test_control_an_edit_the_operator_rejected_is_not_listed() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.wrote(transcript, target(), word())
    rejected(bench, transcript, call)
    assert check.session_file_edits(transcript, cadence=bench.cadence) == []


def test_must_read_a_result_with_no_content_beside_a_rejected_one_without_failing() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    kept, refused = bench.wrote(transcript, path, word()), bench.wrote(transcript, target(), word())
    blocks = [
        {claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT, claude_code_protocol.TOOL_USE_ID: kept},
        rejection_block(refused),
    ]
    bench.lines[transcript].append(
        {
            claude_code_protocol.TYPE: claude_code_protocol.USER,
            claude_code_protocol.TIMESTAMP: word(),
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: blocks},
        }
    )
    assert check.session_file_edits(transcript, cadence=bench.cadence) == [path]


def test_control_a_read_is_no_edit() -> None:
    bench = Bench()
    transcript = bench.transcript()
    landed(bench, transcript, claude_code_protocol.READ, {claude_code_protocol.FILE_PATH: target()})
    assert check.session_file_edits(transcript, cadence=bench.cadence) == []


def test_control_an_edit_naming_a_blank_path_is_not_listed() -> None:
    bench = Bench()
    transcript = bench.transcript()
    edited(bench, transcript, generated.blank())
    assert check.session_file_edits(transcript, cadence=bench.cadence) == []


def test_must_list_a_subagent_s_landed_edit() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    subagent = transcript_fixtures.write_bytes(bench.files, transcript_fixtures.subagent(transcript), b"")
    edited(bench, subagent, path)
    assert check.session_file_edits(transcript, cadence=bench.cadence) == [path]


def test_must_keep_the_latest_landed_edit_time_of_a_file() -> None:
    bench, path, first = Bench(), target(), moment()
    later = datetime.fromtimestamp(first.timestamp() + generated.number(), UTC)
    transcript = bench.transcript()
    edited(bench, transcript, path, first.isoformat())
    edited(bench, transcript, path, later.isoformat())
    assert landed_times(bench, transcript) == {path: later.timestamp()}


def test_must_take_the_time_of_the_newest_landed_edit_of_a_file_whatever_an_older_one_is_stamped() -> None:
    bench, path, first = Bench(), target(), moment()
    later = datetime.fromtimestamp(first.timestamp() + generated.number(), UTC)
    transcript = bench.transcript()
    edited(bench, transcript, path, later.isoformat())
    edited(bench, transcript, path, first.isoformat())
    assert landed_times(bench, transcript) == {path: first.timestamp()}


def test_must_list_a_file_edited_twice_once() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    edited(bench, transcript, path)
    edited(bench, transcript, path)
    assert check.session_file_edits(transcript, cadence=bench.cadence) == [path]


def test_control_a_rejected_later_edit_keeps_the_earlier_time() -> None:
    bench, path, first = Bench(), target(), moment()
    later = datetime.fromtimestamp(first.timestamp() + generated.number(), UTC)
    transcript = bench.transcript()
    edited(bench, transcript, path, first.isoformat())
    call = bench.wrote(transcript, path, later.isoformat())
    rejected(bench, transcript, call)
    assert landed_times(bench, transcript) == {path: first.timestamp()}


def test_must_list_a_landed_edit_with_no_time_as_timed_none() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    edited(bench, transcript, path, word())
    assert landed_times(bench, transcript) == {path: None}


def test_must_give_the_newest_landed_edit_time_of_a_file_an_item_names() -> None:
    bench, path, first = Bench(), target(), moment()
    later = datetime.fromtimestamp(first.timestamp() + generated.number(), UTC)
    transcript = bench.transcript()
    edited(bench, transcript, path, first.isoformat())
    edited(bench, transcript, path, later.isoformat())
    expected = {os.path.normcase(os.path.abspath(path)): later.timestamp()}
    assert check.item_edit_times(transcript, [os.path.basename(path)], cadence=bench.cadence) == expected


def test_control_a_file_no_item_names_has_no_edit_time() -> None:
    bench, named, other, at = Bench(), target(), target(), moment()
    transcript = bench.transcript()
    edited(bench, transcript, named, at.isoformat())
    edited(bench, transcript, other, at.isoformat())
    expected = {os.path.normcase(os.path.abspath(named)): at.timestamp()}
    assert check.item_edit_times(transcript, [os.path.basename(named)], cadence=bench.cadence) == expected


def test_control_items_naming_no_file_have_no_edit_times() -> None:
    bench = Bench()
    transcript = bench.transcript()
    edited(bench, transcript, target(), moment().isoformat())
    assert check.item_edit_times(transcript, [word(), None], cadence=bench.cadence) == {}


def test_must_name_a_workspace_repo_an_edit_lies_in() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    path = os.path.join(main, python_script())
    transcript = bench.transcript()
    edited(bench, transcript, path)
    assert check.session_repo_edits(transcript, bench.workspace, cadence=bench.cadence) == [
        (os.path.basename(main), path)
    ]


def test_must_name_the_repo_of_a_worktree_an_edit_lies_in() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    repo, worktree = os.path.basename(main), folder(word(), word())
    bench.worktrees[repo] = [main, worktree]
    path = os.path.join(worktree, python_script())
    transcript = bench.transcript()
    edited(bench, transcript, path)
    assert check.session_repo_edits(transcript, bench.workspace, cadence=bench.cadence) == [(repo, path)]


def test_control_an_edit_in_a_sibling_sharing_a_repo_s_name_is_no_repo_edit() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    edited(bench, transcript, os.path.join(main + word(), python_script()))
    assert check.session_repo_edits(transcript, bench.workspace, cadence=bench.cadence) == []


def test_control_an_edit_outside_every_checkout_is_no_repo_edit() -> None:
    bench = Bench()
    workspace_repo(bench)
    transcript = bench.transcript()
    edited(bench, transcript, target())
    assert check.session_repo_edits(transcript, bench.workspace, cadence=bench.cadence) == []


def missing_transcript() -> handle.Session:
    return transcript_fixtures.placed(folder(word()), word())


def test_control_a_workspace_holding_no_repo_reads_no_transcript() -> None:
    bench = Bench()
    assert check.session_repo_edits(missing_transcript(), bench.workspace, cadence=bench.cadence) == []


def test_must_refuse_an_empty_declaration_naming_the_repo_and_file_a_session_edited() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    path = os.path.join(main, python_script())
    transcript = bench.transcript()
    edited(bench, transcript, path)
    path_named = bench.declaration_path(word())
    reason = check.GATE_PROTOCOL_HEAD + check.EMPTY_DECLARATION_EDITED_REASON.format(
        approval_route=check.APPROVAL_ROUTE, path=path_named, repo=os.path.basename(main), edited=path
    )
    problem = check.empty_declaration_problem(transcript, bench.workspace, path_named, cadence=bench.cadence)
    assert problem == (os.path.basename(main), reason)


def test_must_refuse_an_empty_declaration_naming_the_checkout_a_changing_command_ran_in() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    ran(bench, transcript, git_changing(main))
    path_named = bench.declaration_path(word())
    repo = os.path.basename(main)
    reason = check.GATE_PROTOCOL_HEAD + check.EMPTY_DECLARATION_EDITED_REASON.format(
        approval_route=check.APPROVAL_ROUTE, path=path_named, repo=repo, edited=os.path.normcase(main)
    )
    assert check.empty_declaration_problem(transcript, bench.workspace, path_named, cadence=bench.cadence) == (
        repo,
        reason,
    )


def test_must_count_the_edits_past_the_first_an_empty_declaration_names() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    first, second = os.path.join(main, python_script()), os.path.join(main, python_script())
    later = [second]
    transcript = bench.transcript()
    edited(bench, transcript, first)
    edited(bench, transcript, second)
    path_named = bench.declaration_path(word())
    repo = os.path.basename(main)
    problem = check.empty_declaration_problem(transcript, bench.workspace, path_named, cadence=bench.cadence)
    more = check.MORE_EDITS.format(more=len(later))
    assert problem == (
        repo,
        check.GATE_PROTOCOL_HEAD
        + check.EMPTY_DECLARATION_EDITED_REASON.format(
            approval_route=check.APPROVAL_ROUTE, path=path_named, repo=repo, edited=first + more
        ),
    )


def test_control_an_empty_declaration_of_a_session_that_edited_only_outside_every_repo_passes() -> None:
    bench = Bench()
    workspace_repo(bench)
    transcript = bench.transcript()
    edited(bench, transcript, target())
    assert (
        check.empty_declaration_problem(
            transcript, bench.workspace, bench.declaration_path(word()), cadence=bench.cadence
        )
        is None
    )


@pytest.mark.parametrize("git_changing_verb", check.GIT_CHANGING_VERBS)
def test_must_name_a_checkout_a_landed_changing_command_ran_in(git_changing_verb: str) -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    ran(bench, transcript, git_changing(main, git_changing_verb=git_changing_verb))
    assert check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == {
        os.path.normcase(main)
    }


def test_must_name_a_checkout_a_command_changed_under_one_of_its_folders() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    ran(bench, transcript, git_changing(os.path.join(main, word())))
    assert check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == {
        os.path.normcase(main)
    }


def test_must_read_a_changing_command_a_bash_call_ran() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    landed(bench, transcript, claude_code_protocol.BASH, {claude_code_protocol.COMMAND: git_changing(main)})
    assert check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == {
        os.path.normcase(main)
    }


def test_control_a_changing_command_whose_result_is_an_error_names_no_checkout() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    call = bench.called(transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: git_changing(main)})
    bench.refused(transcript, call, word())
    assert check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == set()


def test_must_drop_a_changing_command_whose_failed_result_lands_after_an_earlier_read() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    call = bench.called(transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: git_changing(main)})
    assert check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == {
        os.path.normcase(main)
    }
    bench.refused(transcript, call, word())
    assert check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == set()


def test_must_read_the_command_checkouts_once_within_one_decision() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    check.begin_decision(cadence=bench.cadence)
    first = check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence)
    ran(bench, transcript, git_changing(main))
    again = check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence)
    check.end_decision(cadence=bench.cadence)
    assert (first, again) == (set(), set())


def test_control_the_next_decision_reads_the_command_checkouts_again() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    check.begin_decision(cadence=bench.cadence)
    check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence)
    ran(bench, transcript, git_changing(main))
    check.begin_decision(cadence=bench.cadence)
    again = check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence)
    check.end_decision(cadence=bench.cadence)
    assert again == {os.path.normcase(main)}


def test_control_another_tool_naming_a_changing_command_names_no_checkout() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    landed(bench, transcript, word(), {claude_code_protocol.COMMAND: git_changing(main)})
    assert check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == set()


def test_control_a_command_changing_a_folder_outside_every_checkout_names_none() -> None:
    bench = Bench()
    workspace_repo(bench)
    transcript = bench.transcript()
    ran(bench, transcript, git_changing(folder(word())))
    assert check.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == set()


def test_control_a_workspace_holding_no_repo_has_no_command_checkout() -> None:
    bench = Bench()
    assert check.session_command_checkouts(missing_transcript(), bench.workspace, cadence=bench.cadence) == set()


def test_must_take_a_quoted_checkout_from_a_changing_git_command() -> None:
    checkout = folder(word(), line(word(), word()))
    assert check.command_changed_checkout(git_changing(checkout)) == checkout


@pytest.mark.parametrize("git_changing_verb", check.GIT_CHANGING_VERBS)
def test_must_take_a_bare_checkout_from_a_changing_git_command(git_changing_verb: str) -> None:
    checkout = folder(word())
    command = line(git_args.GIT, check.GIT_DIRECTORY_OPTION, checkout, git_changing_verb)
    assert check.command_changed_checkout(command) == checkout


@pytest.mark.parametrize("git_changing_verb", check.GIT_CHANGING_VERBS)
def test_must_read_git_with_its_extension_in_any_case(git_changing_verb: str) -> None:
    checkout = folder(word())
    program = (git_args.GIT + check.EXE_SUFFIX).upper()
    command = line(program, check.GIT_DIRECTORY_OPTION, checkout, git_changing_verb)
    assert check.command_changed_checkout(command) == checkout


@pytest.mark.parametrize("dry_run_option", check.DRY_RUN_OPTIONS)
def test_control_a_dry_run_changes_no_checkout(dry_run_option: str) -> None:
    command = line(git_changing(folder(word())), dry_run_option)
    assert check.command_changed_checkout(command) is None


@pytest.mark.parametrize("dry_run_option", check.DRY_RUN_OPTIONS)
def test_must_take_a_later_changing_command_past_a_dry_run(dry_run_option: str) -> None:
    checkout = folder(word())
    dry = line(git_changing(folder(word())), dry_run_option)
    command = dry + os.linesep + git_changing(checkout)
    assert check.command_changed_checkout(command) == checkout


@pytest.mark.parametrize("git_changing_verb", check.GIT_CHANGING_VERBS)
@pytest.mark.parametrize("git_changing_verb_member", check.GIT_CHANGING_VERBS)
def test_control_a_git_verb_running_into_a_word_changes_no_checkout(
    git_changing_verb: str, git_changing_verb_member: str
) -> None:
    verb = git_changing_verb + git_changing_verb_member
    command = line(git_args.GIT, check.GIT_DIRECTORY_OPTION, folder(word()), verb)
    assert check.command_changed_checkout(command) is None


def test_control_a_git_query_changes_no_checkout() -> None:
    command = line(git_args.GIT, check.GIT_DIRECTORY_OPTION, folder(word()), word())
    assert check.command_changed_checkout(command) is None


@pytest.mark.parametrize("npm_changing_verb", check.NPM_CHANGING_VERBS)
def test_must_take_the_prefix_of_a_changing_npm_command(npm_changing_verb: str) -> None:
    checkout = folder(word(), line(word(), word()))
    verb = npm_changing_verb
    command = line(command_history.NPM, verb, command_history.PREFIX_OPTION, quoted(checkout))
    assert check.command_changed_checkout(command) == checkout


@pytest.mark.parametrize("npm_changing_verb", check.NPM_CHANGING_VERBS)
def test_control_an_npm_command_with_no_prefix_changes_no_checkout(npm_changing_verb: str) -> None:
    command = line(command_history.NPM, npm_changing_verb, word())
    assert check.command_changed_checkout(command) is None


def test_control_no_command_changes_no_checkout() -> None:
    assert check.command_changed_checkout(None) is None


def test_must_target_the_checkout_a_changing_git_command_names() -> None:
    checkout = folder(word())
    assert check.written_targets(git_changing(checkout)) == [checkout]


def test_must_target_each_full_path_a_python_script_is_given() -> None:
    first, second = folder(word(), line(word(), word())), folder(word())
    command = line(check.PYTHON, quoted(target()), quoted(first), word(), second)
    assert check.written_targets(command) == [first, second]


def test_must_target_the_full_path_a_powershell_script_is_given() -> None:
    checkout = folder(word())
    command = line(check.PWSH, check.FILE_OPTION, quoted(target()), quoted(checkout))
    assert check.written_targets(command) == [checkout]


def test_must_target_the_full_path_a_formatter_run_rewrites() -> None:
    checkout = folder(word())
    command = line(command_history.RUFF, command_history.FORMAT_WORD, quoted(checkout))
    assert check.written_targets(command) == [checkout]


def test_control_a_script_given_no_full_path_targets_nothing() -> None:
    assert check.written_targets(line(check.PYTHON, quoted(target()), word())) == []


def test_control_a_command_that_runs_no_script_targets_nothing() -> None:
    assert check.written_targets(line(word(), quoted(folder(word())))) == []


def test_control_no_command_targets_nothing() -> None:
    assert check.written_targets(None) == []
