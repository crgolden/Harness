import dataclasses
import json
import os
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

import pytest

from harness.hooks import gate_cadence_check as gate
from harness.hooks import transcript_fold, transcript_scan
from harness.shared import claude_code_protocol, git_args, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.cadence_bench import Bench, python_script
from tests.words import folder, line, quoted, word


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def target() -> str:
    return folder(word(), python_script())


def landed(bench: Bench, transcript: str, tool: str, tool_input: dict[str, str], at: str | None = None) -> str:
    call = bench.called(transcript, tool, tool_input, at)
    answer(bench, transcript, call, word())
    return call


def answer(bench: Bench, transcript: str, call: str, content: str) -> None:
    block = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: call,
        claude_code_protocol.CONTENT: content,
    }
    bench.recorded(transcript, claude_code_protocol.USER, block, word())


def edited(bench: Bench, transcript: str, path: str, at: str | None = None) -> str:
    return landed(bench, transcript, claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: path}, at)


def git_changing(checkout: str, git_changing_verb: str = picks.first(gate.GIT_CHANGING_VERBS)) -> str:
    return line(git_args.GIT, gate.GIT_DIRECTORY_OPTION, quoted(checkout), git_changing_verb, word())


def ran(bench: Bench, transcript: str, command: str) -> str:
    return landed(bench, transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: command})


def workspace_repo(bench: Bench) -> str:
    return bench.repo(os.path.join(bench.workspace, generated.repo_name()))


def test_must_list_a_landed_edit() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    edited(bench, transcript, path)
    assert gate.session_file_edits(transcript, cadence=bench.cadence) == [path]


def test_must_list_a_write_a_multi_edit_and_a_notebook_edit() -> None:
    bench, written, multi, notebook = Bench(), target(), target(), target()
    transcript = bench.transcript()
    landed(bench, transcript, claude_code_protocol.WRITE, {claude_code_protocol.FILE_PATH: written})
    landed(bench, transcript, claude_code_protocol.MULTI_EDIT, {claude_code_protocol.FILE_PATH: multi})
    landed(bench, transcript, claude_code_protocol.NOTEBOOK_EDIT, {claude_code_protocol.NOTEBOOK_PATH: notebook})
    assert gate.session_file_edits(transcript, cadence=bench.cadence) == [written, multi, notebook]


def test_control_an_edit_whose_result_is_an_error_is_not_listed() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.wrote(transcript, target(), word())
    bench.refused(transcript, call, word())
    assert gate.session_file_edits(transcript, cadence=bench.cadence) == []


def stored_edits(bench: Bench, transcript: str, files: FakeFiles, folds: transcript_fold.Folds, root: str) -> list[str]:
    files.write_text(
        transcript, "".join(json.dumps(record) + text_lines.LINE_END for record in bench.lines[transcript])
    )

    def fold(
        path: str,
        kind: str,
        needles: Sequence[Any],
        initial: Callable[[], dict[str, Any]],
        step: gate.FoldStep,
        readers: Sequence[Callable[..., Any]],
    ) -> dict[str, Any]:
        digest = transcript_fold.reader_digest(*readers)
        folded: dict[str, Any] = transcript_fold.fold(
            path, kind, tuple(needles), initial, step, digest, root, folds=folds
        )
        return folded

    return gate.session_file_edits(transcript, cadence=dataclasses.replace(bench.cadence, fold=fold))


def test_must_drop_an_edit_whose_failed_result_lands_after_a_saved_fold() -> None:
    bench, path, files, root = Bench(), target(), FakeFiles(), folder(word())
    transcript = bench.transcript()
    call = bench.wrote(transcript, path, word())
    assert stored_edits(bench, transcript, files, transcript_fold.Folds(files=files, memo={}, root=root), root) == [
        path
    ]
    bench.refused(transcript, call, word())
    assert stored_edits(bench, transcript, files, transcript_fold.Folds(files=files, memo={}, root=root), root) == []


def test_control_an_edit_whose_result_succeeds_after_a_saved_fold_stays_listed() -> None:
    bench, path, files, root = Bench(), target(), FakeFiles(), folder(word())
    transcript = bench.transcript()
    call = bench.wrote(transcript, path, word())
    assert stored_edits(bench, transcript, files, transcript_fold.Folds(files=files, memo={}, root=root), root) == [
        path
    ]
    answer(bench, transcript, call, word())
    assert stored_edits(bench, transcript, files, transcript_fold.Folds(files=files, memo={}, root=root), root) == [
        path
    ]


def test_control_an_edit_the_operator_rejected_is_not_listed() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.wrote(transcript, target(), word())
    answer(bench, transcript, call, line(word(), gate.TOOL_USE_REJECTED, word()))
    assert gate.session_file_edits(transcript, cadence=bench.cadence) == []


def test_must_read_a_result_with_no_content_beside_a_rejected_one_without_failing() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    kept, rejected = bench.wrote(transcript, path, word()), bench.wrote(transcript, target(), word())
    blocks = [
        {claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT, claude_code_protocol.TOOL_USE_ID: kept},
        {
            claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
            claude_code_protocol.TOOL_USE_ID: rejected,
            claude_code_protocol.CONTENT: gate.TOOL_USE_REJECTED,
        },
    ]
    bench.lines[transcript].append(
        {
            claude_code_protocol.TYPE: claude_code_protocol.USER,
            claude_code_protocol.TIMESTAMP: word(),
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: blocks},
        }
    )
    assert gate.session_file_edits(transcript, cadence=bench.cadence) == [path]


def test_control_a_read_is_no_edit() -> None:
    bench = Bench()
    transcript = bench.transcript()
    landed(bench, transcript, claude_code_protocol.READ, {claude_code_protocol.FILE_PATH: target()})
    assert gate.session_file_edits(transcript, cadence=bench.cadence) == []


def test_control_an_edit_naming_a_blank_path_is_not_listed() -> None:
    bench = Bench()
    transcript = bench.transcript()
    edited(bench, transcript, generated.blank())
    assert gate.session_file_edits(transcript, cadence=bench.cadence) == []


def test_must_list_a_subagent_s_landed_edit() -> None:
    bench, path = Bench(), target()
    transcript = bench.transcript()
    subagent = os.path.join(
        picks.first(os.path.splitext(transcript)),
        claude_code_protocol.SUBAGENTS,
        word() + claude_code_protocol.TRANSCRIPT_SUFFIX,
    )
    bench.files.write_bytes(subagent, b"")
    edited(bench, subagent, path)
    assert gate.session_file_edits(transcript, cadence=bench.cadence) == [path]


def test_must_fold_each_transcript_for_its_calls_and_failed_results() -> None:
    bench = Bench()
    transcript = bench.transcript()
    gate.session_file_edits(transcript, cadence=bench.cadence)
    assert [path for path, _ in bench.folds] == [transcript]


def test_must_keep_the_latest_landed_edit_time_of_a_file() -> None:
    bench, path, first = Bench(), target(), moment()
    later = datetime.fromtimestamp(first.timestamp() + generated.number(), UTC)
    transcript = bench.transcript()
    edited(bench, transcript, path, later.isoformat())
    edited(bench, transcript, path, first.isoformat())
    expected = {os.path.normcase(os.path.abspath(path)): later.timestamp()}
    assert gate.session_file_edit_times(transcript, cadence=bench.cadence) == expected


def test_control_a_rejected_later_edit_keeps_the_earlier_time() -> None:
    bench, path, first = Bench(), target(), moment()
    later = datetime.fromtimestamp(first.timestamp() + generated.number(), UTC)
    transcript = bench.transcript()
    edited(bench, transcript, path, first.isoformat())
    call = bench.wrote(transcript, path, later.isoformat())
    answer(bench, transcript, call, gate.TOOL_USE_REJECTED)
    expected = {os.path.normcase(os.path.abspath(path)): first.timestamp()}
    assert gate.session_file_edit_times(transcript, cadence=bench.cadence) == expected


def test_control_an_edit_with_no_time_has_no_edit_time() -> None:
    bench = Bench()
    transcript = bench.transcript()
    edited(bench, transcript, target(), word())
    assert gate.session_file_edit_times(transcript, cadence=bench.cadence) == {}


def test_must_name_a_workspace_repo_an_edit_lies_in() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    path = os.path.join(main, python_script())
    transcript = bench.transcript()
    edited(bench, transcript, path)
    assert gate.session_repo_edits(transcript, bench.workspace, cadence=bench.cadence) == [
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
    assert gate.session_repo_edits(transcript, bench.workspace, cadence=bench.cadence) == [(repo, path)]


def test_control_an_edit_in_a_sibling_sharing_a_repo_s_name_is_no_repo_edit() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    edited(bench, transcript, os.path.join(main + word(), python_script()))
    assert gate.session_repo_edits(transcript, bench.workspace, cadence=bench.cadence) == []


def test_control_an_edit_outside_every_checkout_is_no_repo_edit() -> None:
    bench = Bench()
    workspace_repo(bench)
    transcript = bench.transcript()
    edited(bench, transcript, target())
    assert gate.session_repo_edits(transcript, bench.workspace, cadence=bench.cadence) == []


def test_control_a_workspace_holding_no_repo_reads_no_transcript() -> None:
    bench = Bench()
    transcript = bench.transcript()
    edited(bench, transcript, os.path.join(bench.workspace, word(), python_script()))
    assert (gate.session_repo_edits(transcript, bench.workspace, cadence=bench.cadence), bench.folds) == ([], [])


def test_must_refuse_an_empty_declaration_naming_the_repo_and_file_a_session_edited() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    path = os.path.join(main, python_script())
    transcript = bench.transcript()
    edited(bench, transcript, path)
    path_named = bench.declaration_path(word())
    reason = gate.GATE_PROTOCOL_HEAD + gate.EMPTY_DECLARATION_EDITED_REASON.format(
        approval_route=gate.APPROVAL_ROUTE, path=path_named, repo=os.path.basename(main), edited=path
    )
    problem = gate.empty_declaration_problem(transcript, bench.workspace, path_named, cadence=bench.cadence)
    assert problem == (os.path.basename(main), reason)


def test_must_refuse_an_empty_declaration_naming_the_checkout_a_changing_command_ran_in() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    ran(bench, transcript, git_changing(main))
    path_named = bench.declaration_path(word())
    repo = os.path.basename(main)
    reason = gate.GATE_PROTOCOL_HEAD + gate.EMPTY_DECLARATION_EDITED_REASON.format(
        approval_route=gate.APPROVAL_ROUTE, path=path_named, repo=repo, edited=os.path.normcase(main)
    )
    assert gate.empty_declaration_problem(transcript, bench.workspace, path_named, cadence=bench.cadence) == (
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
    problem = gate.empty_declaration_problem(transcript, bench.workspace, path_named, cadence=bench.cadence)
    more = gate.MORE_EDITS.format(more=len(later))
    assert problem == (
        repo,
        gate.GATE_PROTOCOL_HEAD
        + gate.EMPTY_DECLARATION_EDITED_REASON.format(
            approval_route=gate.APPROVAL_ROUTE, path=path_named, repo=repo, edited=first + more
        ),
    )


def test_control_an_empty_declaration_of_a_session_that_edited_only_outside_every_repo_passes() -> None:
    bench = Bench()
    workspace_repo(bench)
    transcript = bench.transcript()
    edited(bench, transcript, target())
    assert (
        gate.empty_declaration_problem(
            transcript, bench.workspace, bench.declaration_path(word()), cadence=bench.cadence
        )
        is None
    )


@pytest.mark.parametrize("git_changing_verb", gate.GIT_CHANGING_VERBS)
def test_must_name_a_checkout_a_landed_changing_command_ran_in(git_changing_verb: str) -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    ran(bench, transcript, git_changing(main, git_changing_verb=git_changing_verb))
    assert gate.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == {
        os.path.normcase(main)
    }


def test_must_name_a_checkout_a_command_changed_under_one_of_its_folders() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    ran(bench, transcript, git_changing(os.path.join(main, word())))
    assert gate.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == {
        os.path.normcase(main)
    }


def test_must_read_a_changing_command_a_bash_call_ran() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    landed(bench, transcript, claude_code_protocol.BASH, {claude_code_protocol.COMMAND: git_changing(main)})
    assert gate.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == {
        os.path.normcase(main)
    }


def test_control_a_changing_command_whose_result_is_an_error_names_no_checkout() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    call = bench.called(transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: git_changing(main)})
    bench.refused(transcript, call, word())
    assert gate.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == set()


def test_control_another_tool_naming_a_changing_command_names_no_checkout() -> None:
    bench = Bench()
    main = workspace_repo(bench)
    transcript = bench.transcript()
    landed(bench, transcript, word(), {claude_code_protocol.COMMAND: git_changing(main)})
    assert gate.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == set()


def test_control_a_command_changing_a_folder_outside_every_checkout_names_none() -> None:
    bench = Bench()
    workspace_repo(bench)
    transcript = bench.transcript()
    ran(bench, transcript, git_changing(folder(word())))
    assert gate.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence) == set()


def test_control_a_workspace_holding_no_repo_has_no_command_checkout() -> None:
    bench = Bench()
    transcript = bench.transcript()
    ran(bench, transcript, git_changing(os.path.join(bench.workspace, word())))
    assert (gate.session_command_checkouts(transcript, bench.workspace, cadence=bench.cadence), bench.folds) == (
        set(),
        [],
    )


def test_must_take_a_quoted_checkout_from_a_changing_git_command() -> None:
    checkout = folder(word(), line(word(), word()))
    assert gate.command_changed_checkout(git_changing(checkout)) == checkout


@pytest.mark.parametrize("git_changing_verb", gate.GIT_CHANGING_VERBS)
def test_must_take_a_bare_checkout_from_a_changing_git_command(git_changing_verb: str) -> None:
    checkout = folder(word())
    command = line(git_args.GIT, gate.GIT_DIRECTORY_OPTION, checkout, git_changing_verb)
    assert gate.command_changed_checkout(command) == checkout


@pytest.mark.parametrize("git_changing_verb", gate.GIT_CHANGING_VERBS)
def test_must_read_git_with_its_extension_in_any_case(git_changing_verb: str) -> None:
    checkout = folder(word())
    program = (git_args.GIT + gate.EXE_SUFFIX).upper()
    command = line(program, gate.GIT_DIRECTORY_OPTION, checkout, git_changing_verb)
    assert gate.command_changed_checkout(command) == checkout


@pytest.mark.parametrize("dry_run_option", gate.DRY_RUN_OPTIONS)
def test_control_a_dry_run_changes_no_checkout(dry_run_option: str) -> None:
    command = line(git_changing(folder(word())), dry_run_option)
    assert gate.command_changed_checkout(command) is None


@pytest.mark.parametrize("dry_run_option", gate.DRY_RUN_OPTIONS)
def test_must_take_a_later_changing_command_past_a_dry_run(dry_run_option: str) -> None:
    checkout = folder(word())
    dry = line(git_changing(folder(word())), dry_run_option)
    command = dry + os.linesep + git_changing(checkout)
    assert gate.command_changed_checkout(command) == checkout


@pytest.mark.parametrize("git_changing_verb", gate.GIT_CHANGING_VERBS)
@pytest.mark.parametrize("git_changing_verb_member", gate.GIT_CHANGING_VERBS)
def test_control_a_git_verb_running_into_a_word_changes_no_checkout(
    git_changing_verb: str, git_changing_verb_member: str
) -> None:
    verb = git_changing_verb + git_changing_verb_member
    command = line(git_args.GIT, gate.GIT_DIRECTORY_OPTION, folder(word()), verb)
    assert gate.command_changed_checkout(command) is None


def test_control_a_git_query_changes_no_checkout() -> None:
    command = line(git_args.GIT, gate.GIT_DIRECTORY_OPTION, folder(word()), word())
    assert gate.command_changed_checkout(command) is None


@pytest.mark.parametrize("npm_changing_verb", gate.NPM_CHANGING_VERBS)
def test_must_take_the_prefix_of_a_changing_npm_command(npm_changing_verb: str) -> None:
    checkout = folder(word(), line(word(), word()))
    verb = npm_changing_verb
    command = line(transcript_scan.NPM, verb, transcript_scan.PREFIX_OPTION, quoted(checkout))
    assert gate.command_changed_checkout(command) == checkout


@pytest.mark.parametrize("npm_changing_verb", gate.NPM_CHANGING_VERBS)
def test_control_an_npm_command_with_no_prefix_changes_no_checkout(npm_changing_verb: str) -> None:
    command = line(transcript_scan.NPM, npm_changing_verb, word())
    assert gate.command_changed_checkout(command) is None


def test_control_no_command_changes_no_checkout() -> None:
    assert gate.command_changed_checkout(None) is None
