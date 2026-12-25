import os
import re
from collections.abc import Sequence

import pytest

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as check
from harness.shared import plain_words, pwsh_args, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import narrowed
from tests.hooks.cadence_bench import (
    ASSIGN,
    DOT,
    Bench,
    listed,
    powershell_command,
    powershell_harness,
    python_command,
    python_script,
    source,
)
from tests.words import folder, line, quoted, word

KEYS = check.TRIGGER_INDENT + check.TRIGGER_INDENT
ITEMS = KEYS + check.TRIGGER_INDENT
ITEM_KEYS = ITEMS + check.TRIGGER_INDENT
BLOCK = ITEM_KEYS + check.TRIGGER_INDENT


def header(indent: str | None, name: str) -> str:
    return "".join(part for part in (indent, name, check.YAML_KEY_END) if part)


def entry(indent: str | None, name: str, value: str) -> str:
    return header(indent, name) + plain_words.SPACE + value


def item(name: str, value: str) -> str:
    return ITEMS + check.LIST_ITEM + entry(None, name, value)


def run_step(command: str) -> str:
    return item(check.RUN_KEY, command)


def if_step(condition: str, command: str) -> str:
    return source(item(check.IF_KEY, condition), entry(ITEM_KEYS, check.RUN_KEY, command))


def against(operator: str, event: str) -> str:
    return line(word(), operator, check.EVENT_QUOTE + event + check.EVENT_QUOTE)


def workflow(event: str, *steps: str) -> str:
    return source(
        header(None, word()),
        header(check.TRIGGER_INDENT, event),
        header(None, word()),
        header(check.TRIGGER_INDENT, word()),
        header(KEYS, word()),
        *steps,
    )


def parsed(text: str) -> list[list[str]]:
    return [step[check.STEP_COMMANDS] for step in check.workflow_steps(text)]


def npm_step(npm_step_script: str = picks.first(check.NPM_STEP_SCRIPTS)) -> str:
    return line(command_history.NPM, command_history.RUN_WORD, npm_step_script)


def ruff_step() -> str:
    return line(command_history.RUFF, command_history.CHECK_WORD)


def tier_project() -> str:
    return word() + DOT + check.TESTS_PART + DOT + word()


def test_must_read_an_inline_run_step() -> None:
    command = line(word(), word())
    assert parsed(workflow(check.PUSH, run_step(command))) == [[command]]


def test_must_read_each_line_of_a_block_run_step_as_a_command() -> None:
    first, second = line(word(), word()), line(word(), word())
    block = source(run_step(picks.first(check.BLOCK_SCALAR_MARKS)), BLOCK + first, BLOCK + second)
    assert parsed(workflow(check.PUSH, block)) == [[first, second]]


def test_control_a_block_line_at_the_keys_own_indent_ends_the_block() -> None:
    first = line(word(), word())
    block = source(
        run_step(picks.first(check.BLOCK_SCALAR_MARKS)), BLOCK + first, ITEM_KEYS + entry(None, word(), word())
    )
    assert parsed(workflow(check.PUSH, block)) == [[first]]


def test_must_join_a_powershell_continuation_into_one_command() -> None:
    first, second = line(word(), word()), word()
    block = source(
        run_step(picks.first(check.BLOCK_SCALAR_MARKS)),
        BLOCK + first + plain_words.SPACE + check.PS_CONTINUATION,
        BLOCK + second,
    )
    assert parsed(workflow(check.PUSH, block)) == [[first + plain_words.SPACE + plain_words.SPACE + second]]


def test_must_join_a_posix_continuation_into_one_command() -> None:
    first, second = line(word(), word()), word()
    block = source(
        run_step(picks.first(check.BLOCK_SCALAR_MARKS)), BLOCK + first + check.POSIX_CONTINUATION, BLOCK + second
    )
    assert parsed(workflow(check.PUSH, block)) == [[first + plain_words.SPACE + plain_words.SPACE + second]]


def test_must_keep_a_continuation_left_open_at_the_end_as_its_own_command() -> None:
    first = line(word(), word())
    assert check.joined_commands([first + check.POSIX_CONTINUATION]) == [first]


def test_must_read_a_steps_own_condition() -> None:
    condition = line(word(), word())
    assert (
        picks.first(check.workflow_steps(workflow(check.PUSH, if_step(condition, word()))))[check.IF_KEY] == condition
    )


def test_must_carry_its_jobs_condition_onto_each_step() -> None:
    condition = line(word(), word())
    text = workflow(check.PUSH, entry(KEYS, check.IF_KEY, condition), run_step(word()))
    assert picks.first(check.workflow_steps(text))[check.STEP_JOB_IF] == condition


def test_control_a_new_job_starts_with_no_condition() -> None:
    text = source(
        workflow(check.PUSH, entry(KEYS, check.IF_KEY, word()), run_step(word())),
        header(check.TRIGGER_INDENT, word()),
        run_step(word()),
    )
    assert picks.last(check.workflow_steps(text))[check.STEP_JOB_IF] is None


def test_control_a_comment_line_is_no_step() -> None:
    commented = ITEMS + check.YAML_COMMENT + plain_words.SPACE + check.LIST_ITEM + entry(None, check.RUN_KEY, word())
    assert parsed(workflow(check.PUSH, commented)) == []


def test_must_run_every_step_of_a_pull_request_workflow() -> None:
    command = word()
    assert check.on_trigger_commands(workflow(check.PULL_REQUEST, run_step(command))) == [command]


def test_must_leave_off_a_step_kept_off_pull_requests() -> None:
    kept = word()
    text = workflow(check.PULL_REQUEST, if_step(against(check.NOT_EQUAL, check.PULL_REQUEST), word()), run_step(kept))
    assert check.on_trigger_commands(text) == [kept]


def test_must_leave_off_a_push_only_step_of_a_pull_request_workflow() -> None:
    text = workflow(check.PULL_REQUEST, if_step(against(check.EQUAL, check.PUSH), word()))
    assert check.on_trigger_commands(text) == []


def test_must_leave_off_a_job_run_only_on_a_branch_ref() -> None:
    condition = line(check.GITHUB_REF, check.EQUAL, word())
    text = workflow(check.PULL_REQUEST, entry(KEYS, check.IF_KEY, condition), run_step(word()))
    assert check.on_trigger_commands(text) == []


def test_must_run_a_push_workflows_steps_when_it_has_no_pull_request_trigger() -> None:
    kept = word()
    text = workflow(check.PUSH, if_step(against(check.EQUAL, check.PULL_REQUEST), word()), run_step(kept))
    assert check.on_trigger_commands(text) == [kept]


def test_must_leave_off_a_dispatch_only_step() -> None:
    text = workflow(check.PUSH, if_step(line(word(), check.DISPATCH), word()))
    assert check.on_trigger_commands(text) == []


def test_control_a_workflow_with_no_ordinary_trigger_runs_nothing() -> None:
    assert check.on_trigger_commands(workflow(check.SCHEDULE, run_step(word()))) == []


def test_must_identify_a_test_tier_by_its_project_and_trait() -> None:
    project, trait = tier_project(), word()
    command = line(command_history.DOTNET, check.TEST_WORD, project, check.CATEGORY_FILTER + trait)
    expected = frozenset({check.token_pattern(project, check.WORD_CHARACTER), re.escape(check.CATEGORY_FILTER + trait)})
    assert check.step_identity(command) == expected


def test_must_identify_an_npm_script_by_its_name() -> None:
    name = word()
    assert check.step_identity(line(command_history.NPM, command_history.RUN_WORD, name)) == frozenset(
        {check.token_pattern(name)}
    )


@pytest.mark.parametrize("npm_test_word", check.NPM_TEST_WORDS)
def test_must_identify_npm_test_by_its_own_pattern(npm_test_word: str) -> None:
    command = line(command_history.NPM, npm_test_word)
    assert check.step_identity(command) == frozenset({check.NPM_TEST_IDENTITY})


def test_must_identify_a_tool_step_by_its_tool() -> None:
    assert check.step_identity(ruff_step()) == frozenset(
        {check.tool_identity(command_history.RUFF, command_history.CHECK_WORD)}
    )


def test_must_identify_a_playwright_run_by_the_tool_alone() -> None:
    command = line(check.PLAYWRIGHT, check.TEST_WORD)
    assert check.step_identity(command) == frozenset({check.tool_identity(check.PLAYWRIGHT)})


def test_control_a_step_no_pattern_names_is_left_unchecked() -> None:
    assert check.step_identity(line(word(), word())) == frozenset()


def workflows_of(bench: Bench, repo: str) -> str:
    return os.path.join(bench.workspace, repo, workspace_names.GITHUB_FOLDER, workspace_names.WORKFLOWS_FOLDER)


def workflow_file(
    bench: Bench,
    repo: str,
    text: str,
    suffix: str | None = None,
    workflow_suffix: str = picks.first(check.WORKFLOW_SUFFIXES),
) -> str:
    name = generated.file_name(suffix or workflow_suffix)
    bench.files.write_text(os.path.join(workflows_of(bench, repo), name), text)
    return name


def required(bench: Bench, repo: str) -> list[tuple[str, frozenset[str], str]]:
    return check.required_steps(bench.workspace, repo, cadence=bench.cadence)


@pytest.mark.parametrize("workflow_suffix", check.WORKFLOW_SUFFIXES)
def test_must_require_each_gate_step_a_repos_workflow_runs_naming_its_file(workflow_suffix: str) -> None:
    bench = Bench()
    step, repo = ruff_step(), generated.repo_name()
    name = workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)), workflow_suffix=workflow_suffix)
    assert required(bench, repo) == [
        (step, frozenset({check.tool_identity(command_history.RUFF, command_history.CHECK_WORD)}), name)
    ]


def test_must_require_a_step_two_workflows_share_once() -> None:
    bench = Bench()
    step, repo = ruff_step(), generated.repo_name()
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    assert [required_step for required_step, _, _ in required(bench, repo)] == [step]


def test_must_require_a_plain_dotnet_build_step() -> None:
    bench = Bench()
    step, repo = line(command_history.DOTNET, command_history.BUILD_WORD), generated.repo_name()
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    assert picks.first(picks.first(required(bench, repo))) == step


def test_control_a_setup_step_is_not_required() -> None:
    bench = Bench()
    repo = generated.repo_name()
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(line(word(), word()))))
    assert required(bench, repo) == []


def test_control_a_file_that_is_no_workflow_is_not_read() -> None:
    bench = Bench()
    repo = generated.repo_name()
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(ruff_step())), DOT + word())
    assert required(bench, repo) == []


def test_control_a_repo_with_no_workflows_folder_requires_nothing() -> None:
    bench = Bench()
    assert required(bench, generated.repo_name()) == []


def gate_script(bench: Bench, repo: str, *lines: str) -> str:
    reaches = quoted(os.path.join(bench.workspace, repo))
    return powershell_command(bench.script(generated.file_name(workspace_names.POWERSHELL_SUFFIX), reaches, *lines))


def missing(bench: Bench, command: str) -> Sequence[str]:
    return check.missing_steps(command, bench.workspace, cadence=bench.cadence)


@pytest.mark.parametrize("npm_step_script", check.NPM_STEP_SCRIPTS)
def test_must_name_a_workflow_step_a_gate_script_naming_the_repo_leaves_out(npm_step_script: str) -> None:
    bench = Bench()
    step, repo = ruff_step(), generated.repo_name()
    name = workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    assert missing(bench, gate_script(bench, repo, npm_step(npm_step_script=npm_step_script))) == [
        check.MISSING_STEP.format(repo=repo, command=step, workflow=name)
    ]


def test_control_a_gate_script_running_every_step_misses_none() -> None:
    bench = Bench()
    step, repo = ruff_step(), generated.repo_name()
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    assert missing(bench, gate_script(bench, repo, step)) == []


@pytest.mark.parametrize("line_comment_mark", check.LINE_COMMENT_MARKS)
def test_must_count_a_step_named_only_in_a_comment_as_left_out(line_comment_mark: str) -> None:
    bench = Bench()
    step, repo = ruff_step(), generated.repo_name()
    name = workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    commented = line_comment_mark + plain_words.SPACE + step
    expected = [check.MISSING_STEP.format(repo=repo, command=step, workflow=name)]
    assert missing(bench, gate_script(bench, repo, commented)) == expected


def test_must_cut_a_missing_steps_command_to_its_width() -> None:
    bench = Bench()
    repo = generated.repo_name()
    step = line(ruff_step(), word() * check.MISSING_STEP_WIDTH)
    name = workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    cut = step[: check.MISSING_STEP_WIDTH]
    assert missing(bench, gate_script(bench, repo)) == [
        check.MISSING_STEP.format(repo=repo, command=cut, workflow=name)
    ]


def test_control_a_harness_names_repos_as_fixture_data() -> None:
    bench = Bench()
    repo = generated.repo_name()
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(ruff_step())))
    path = bench.script(powershell_harness(), os.path.join(bench.workspace, repo))
    assert missing(bench, powershell_command(path)) == []


def test_control_a_script_that_is_not_there_misses_nothing() -> None:
    bench = Bench()
    command = powershell_command(folder(word(), generated.file_name(workspace_names.POWERSHELL_SUFFIX)))
    assert missing(bench, command) == []


def test_control_a_named_repo_with_no_workflows_owes_no_step() -> None:
    bench = Bench()
    assert missing(bench, gate_script(bench, generated.repo_name())) == []


def bypassed(bench: Bench, command: str) -> list[str]:
    return check.bypassed_gates(command, bench.workspace, cadence=bench.cadence)


def test_must_name_the_checked_in_gate_a_scratch_gate_stands_in_for() -> None:
    bench = Bench()
    repo = generated.repo_name()
    checked_in = os.path.join(bench.workspace, repo, workspace_names.GATE_PS1)
    bench.files.write_text(checked_in, word())
    assert bypassed(bench, gate_script(bench, repo, npm_step())) == [checked_in]


def test_control_a_repo_with_no_checked_in_gate_is_bypassed_by_nothing() -> None:
    bench = Bench()
    assert bypassed(bench, gate_script(bench, generated.repo_name(), npm_step())) == []


def test_control_the_checked_in_gate_itself_bypasses_nothing() -> None:
    bench = Bench()
    repo = generated.repo_name()
    checked_in = os.path.join(bench.workspace, repo, workspace_names.GATE_PS1)
    bench.files.write_text(checked_in, os.path.join(bench.workspace, repo))
    assert bypassed(bench, powershell_command(checked_in)) == []


def test_control_a_harness_bypasses_no_checked_in_gate() -> None:
    bench = Bench()
    repo = generated.repo_name()
    bench.files.write_text(os.path.join(bench.workspace, repo, workspace_names.GATE_PS1), word())
    path = bench.script(powershell_harness(), os.path.join(bench.workspace, repo))
    assert bypassed(bench, powershell_command(path)) == []


def tier_step() -> tuple[str, str]:
    project = tier_project()
    return line(command_history.DOTNET, check.TEST_WORD, project, check.CATEGORY_FILTER + word()), project


def test_must_count_a_tier_run_without_its_trait_as_left_out() -> None:
    bench = Bench()
    (step, project), repo = tier_step(), generated.repo_name()
    name = workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    expected = [check.MISSING_STEP.format(repo=repo, command=step, workflow=name)]
    assert missing(bench, gate_script(bench, repo, line(command_history.DOTNET, check.TEST_WORD, project))) == expected


def test_control_a_tier_named_anywhere_in_the_code_with_its_trait_is_run() -> None:
    bench = Bench()
    (step, project), repo = tier_step(), generated.repo_name()
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    trait = narrowed(check.RE_TRAIT.search(step), re.Match).group()
    assert missing(bench, gate_script(bench, repo, quoted(folder(word(), project)), quoted(trait))) == []


@pytest.mark.parametrize("npm_test_word", check.NPM_TEST_WORDS)
def test_must_count_an_npm_script_of_the_test_family_as_no_npm_test(npm_test_word: str) -> None:
    bench = Bench()
    repo = generated.repo_name()
    step = line(command_history.NPM, npm_test_word)
    name = workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    family = line(command_history.NPM, command_history.RUN_WORD, check.TEST_WORD + check.YAML_KEY_END + word())
    expected = [check.MISSING_STEP.format(repo=repo, command=step, workflow=name)]
    assert missing(bench, gate_script(bench, repo, family)) == expected


@pytest.mark.parametrize("npm_test_word", check.NPM_TEST_WORDS)
def test_control_npm_test_in_the_code_runs_the_npm_test_step(npm_test_word: str) -> None:
    bench = Bench()
    repo = generated.repo_name()
    step = line(command_history.NPM, npm_test_word)
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    assert missing(bench, gate_script(bench, repo, line(command_history.NPM, check.TEST_WORD))) == []


def test_must_require_a_workflows_inspection_step() -> None:
    bench = Bench()
    repo = generated.repo_name()
    step = line(command_history.DOTNET, command_history.JB, check.INSPECTCODE, word())
    name = workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    expected = [check.MISSING_STEP.format(repo=repo, command=step, workflow=name)]
    assert (
        missing(bench, gate_script(bench, repo, line(command_history.DOTNET, command_history.BUILD_WORD))) == expected
    )


def python_gate(bench: Bench, repo: str, *lines: str) -> str:
    return python_command(bench.script(python_script(), quoted(os.path.join(bench.workspace, repo)), *lines))


def narrowed_to(value: str, filter_kind: str = picks.first(check.FILTER_KINDS)) -> str:
    return line(
        command_history.DOTNET,
        check.TEST_WORD,
        check.LONG_LEAD,
        check.FILTER_OPTION + filter_kind,
        value,
    )


def delta() -> str:
    return check.GATE_DELTA_NAME + ASSIGN + listed(quoted(check.PLANT_PREFIX + word()))


def script_refusal(bench: Bench, command: str) -> check.Decision | None:
    return check.gate_script_refusal(command, bench.workspace, handle.EMPTY, check.GateShape(command, bench.cadence))


def checked_in_gate(bench: Bench, repo: str) -> str:
    checked_in = os.path.join(bench.workspace, repo, workspace_names.GATE_PS1)
    bench.files.write_text(checked_in, word())
    return checked_in


def test_must_redirect_a_scratch_gate_to_the_checked_in_gate_it_stands_in_for() -> None:
    bench = Bench()
    repo = generated.repo_name()
    checked_in = checked_in_gate(bench, repo)
    reason = check.GATE_PROTOCOL_HEAD + check.CHECKED_IN_REASON.format(
        opt_out=check.OPT_OUT.format(listing=check.data_listing()), commands=pwsh_args.FILE_COMMAND.format(checked_in)
    )
    assert script_refusal(bench, python_gate(bench, repo, npm_step())) == (check.DENY, reason)


def test_must_redirect_a_script_declaring_a_delta_it_does_not_narrow_to() -> None:
    bench = Bench()
    repo = generated.repo_name()
    checked_in = checked_in_gate(bench, repo)
    reason = check.GATE_PROTOCOL_HEAD + check.CHECKED_IN_REASON.format(
        opt_out=check.OPT_OUT.format(listing=check.data_listing()), commands=pwsh_args.FILE_COMMAND.format(checked_in)
    )
    assert script_refusal(bench, python_gate(bench, repo, delta(), npm_step())) == (check.DENY, reason)


def test_must_refuse_a_gate_script_leaving_out_a_workflow_step() -> None:
    bench = Bench()
    step, repo = ruff_step(), generated.repo_name()
    name = workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    left_out = check.MISSING_STEP.format(repo=repo, command=step, workflow=name)
    reason = check.GATE_PROTOCOL_HEAD + check.MISSING_REASON.format(missing=left_out, listing=check.data_listing())
    expected = (check.DENY, reason)
    assert script_refusal(bench, python_gate(bench, repo, npm_step())) == expected


@pytest.mark.parametrize("filter_kind", check.FILTER_KINDS)
def test_must_refuse_a_narrowed_script_declaring_no_delta(filter_kind: str) -> None:
    bench = Bench()
    narrowed = narrowed_to(word(), filter_kind=filter_kind)
    command = python_gate(bench, generated.repo_name(), narrowed)
    expected = (
        check.DENY,
        check.GATE_PROTOCOL_HEAD
        + check.NARROWED_REASON.format(
            opt_out=check.OPT_OUT.format(listing=check.data_listing()), match=check.narrowed_run(narrowed)
        ),
    )
    assert script_refusal(bench, command) == expected


def test_control_a_script_narrowed_to_its_declared_delta_owes_neither_the_checked_in_gate_nor_a_step() -> None:
    bench = Bench()
    repo = generated.repo_name()
    checked_in_gate(bench, repo)
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(ruff_step())))
    assert script_refusal(bench, python_gate(bench, repo, delta(), narrowed_to(word()))) is None


def test_control_a_gate_script_running_every_step_of_a_repo_with_no_checked_in_gate_is_let_through() -> None:
    bench = Bench()
    step, repo = ruff_step(), generated.repo_name()
    workflow_file(bench, repo, workflow(check.PULL_REQUEST, run_step(step)))
    assert script_refusal(bench, python_gate(bench, repo, step)) is None


def test_must_find_every_repo_the_code_reaches_through_the_workspace_folder() -> None:
    workspace = folder(word())
    first, second = generated.repo_name(), generated.repo_name()
    code = source(os.path.join(workspace, first), os.path.join(workspace, second))
    assert check.workspace_repo_names(code, workspace) == [first, second]


def test_must_find_a_repo_through_the_workspace_folder_in_any_case() -> None:
    workspace = folder(word())
    repo = generated.repo_name()
    assert check.workspace_repo_names(os.path.join(workspace.upper(), repo), workspace) == [repo]


def test_control_a_drive_root_workspace_names_no_folder_to_search_by() -> None:
    assert check.workspace_repo_names(word(), folder()) == []
