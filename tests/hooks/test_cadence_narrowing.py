from datetime import UTC, datetime

import pytest

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as gate
from harness.shared import messages, plain_words, python_args, text_lines, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests import picks, words
from tests.fakes import narrowed
from tests.hooks.cadence_bench import (
    ASSIGN,
    DOT,
    SINGLE_QUOTE,
    Bench,
    listed,
    powershell_command,
    powershell_script,
    python_command,
    python_harness,
    python_script,
    single_quoted,
    source,
)
from tests.words import folder, line, quoted, word

SLASH = "/"
BACKSLASH = "\\"
COLON = ":"
EQUALS = "="
COMMENT = "#"
TILDE = "~"
ARRAY_OPEN = "@("
ARRAY_CLOSE = ")"


def path_of(*parts: str) -> str:
    return SLASH.join(parts)


def named(*edits: gate.Edit) -> gate.NamedEdits:
    def found(path: str) -> list[gate.Edit]:
        return list(edits)

    return found


def spec(
    spec_kind: str = picks.first(gate.SPEC_KINDS), script_extension: str = picks.first(gate.SCRIPT_EXTENSIONS)
) -> str:
    name = word() + DOT + spec_kind + DOT + script_extension
    return path_of(word(), name)


def full_run() -> str:
    return line(command_history.DOTNET, gate.TEST_WORD, gate.LONG_LEAD + word(), word())


def filtered(kind: str, value: str) -> str:
    return line(command_history.DOTNET, gate.TEST_WORD, gate.LONG_LEAD, gate.FILTER_OPTION + kind, value)


def branch(condition: str, *body: str) -> str:
    opening = line(gate.IF_WORD, gate.CONDITION_OPEN + condition + gate.CONDITION_CLOSE, gate.BLOCK_OPEN)
    return source(opening, *body, gate.BLOCK_CLOSE) + text_lines.LINE_END


def only_probe(filter_kind: str = picks.first(gate.FILTER_KINDS)) -> str:
    return branch(gate.ONLY_PARAMETER, filtered(filter_kind, gate.ONLY_PARAMETER))


@pytest.mark.parametrize("member", [gate.GREP_OPTION, gate.NAME_PATTERN_OPTION])
def test_must_find_each_narrowing_option(member: str) -> None:
    option = member
    command = line(
        command_history.NPM, command_history.RUN_WORD, gate.E2E_SCRIPT + COLON + word(), gate.LONG_LEAD, option, word()
    )
    assert gate.narrowed_run(command) == option


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_must_find_each_filter_kind(filter_kind: str) -> None:
    kind = filter_kind
    assert gate.narrowed_run(filtered(kind, word())) == gate.FILTER_OPTION + kind


def test_must_find_a_fully_qualified_name_filter() -> None:
    command = line(command_history.DOTNET, gate.TEST_WORD, word(), gate.FULLY_QUALIFIED_NAME + TILDE + word())
    assert gate.narrowed_run(command) == gate.FULLY_QUALIFIED_NAME


@pytest.mark.parametrize("spec_kind", gate.SPEC_KINDS)
@pytest.mark.parametrize("script_extension", gate.SCRIPT_EXTENSIONS)
def test_must_find_a_vitest_run_narrowed_to_a_spec_file(spec_kind: str, script_extension: str) -> None:
    named = spec(spec_kind=spec_kind, script_extension=script_extension)
    assert gate.narrowed_run(line(gate.NPX, gate.VITEST, command_history.RUN_WORD, named)) == line(
        gate.VITEST, command_history.RUN_WORD, named
    )


def test_must_find_a_vitest_run_narrowed_to_a_test_name() -> None:
    command = line(gate.VITEST, command_history.RUN_WORD, gate.TEST_NAME_OPTION, word())
    assert gate.narrowed_run(command) == line(gate.VITEST, command_history.RUN_WORD, gate.TEST_NAME_OPTION)


def test_must_find_a_playwright_run_narrowed_to_a_spec_file() -> None:
    named = spec()
    command = line(gate.NPX, gate.PLAYWRIGHT, gate.TEST_WORD, named)
    assert gate.narrowed_run(command) == line(gate.PLAYWRIGHT, gate.TEST_WORD, named)


def test_must_find_a_pytest_run_narrowed_to_one_file() -> None:
    named = path_of(word(), python_harness())
    command = line(gate.PYTHON, python_args.MODULE_OPTION, gate.PYTEST, named, gate.SHORT_LEAD + word())
    assert gate.narrowed_run(command) == line(gate.PYTEST, named)


def test_must_find_a_pytest_run_narrowed_by_keyword() -> None:
    command = line(gate.PYTEST, gate.KEYWORD_OPTION, word())
    assert gate.narrowed_run(command) == line(gate.PYTEST, gate.KEYWORD_OPTION)


@pytest.mark.parametrize("test_exe_selector", gate.TEST_EXE_SELECTORS)
def test_must_find_a_test_executable_narrowed_by_method_or_class(test_exe_selector: str) -> None:
    suffix = gate.TESTS_SUFFIX + DOT + word() + gate.EXE_SUFFIX
    selector = gate.SHORT_LEAD + test_exe_selector
    assert gate.narrowed_run(line(word() + suffix, selector, word())) == line(suffix, selector)


@pytest.mark.parametrize("inspect_narrowing", gate.INSPECT_NARROWINGS)
def test_must_find_an_inspection_narrowed_by_include_or_project(inspect_narrowing: str) -> None:
    solution = quoted(folder(word(), word()))
    narrowing = gate.LONG_LEAD + inspect_narrowing
    command = line(command_history.JB, gate.INSPECTCODE, solution, narrowing + EQUALS + word())
    assert gate.narrowed_run(command) == line(gate.INSPECTCODE, solution, narrowing)


def test_control_a_full_inspection_is_no_narrowing() -> None:
    command = line(command_history.JB, gate.INSPECTCODE, quoted(folder(word(), word())), gate.LONG_LEAD + word())
    assert gate.narrowed_run(command) is None


def test_control_a_trait_filter_is_ci_s_tier_filter_and_no_narrowing() -> None:
    assert gate.narrowed_run(filtered(gate.TRAIT_KIND, word())) is None


def test_control_a_script_with_no_narrowing_is_a_full_gate() -> None:
    assert gate.narrowed_run(full_run()) is None


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_control_a_dotnet_probe_branch_is_no_narrowing(filter_kind: str) -> None:
    assert gate.narrowed_run(only_probe(filter_kind=filter_kind) + full_run()) is None


def test_control_a_vitest_probe_branch_is_no_narrowing() -> None:
    probe = branch(
        gate.ONLY_PARAMETER, line(gate.NPX, gate.VITEST, command_history.RUN_WORD, gate.TEST_NAME_OPTION, word())
    )
    assert gate.narrowed_run(probe + full_run()) is None


def test_control_a_playwright_probe_branch_is_no_narrowing() -> None:
    probe = branch(gate.ONLY_PARAMETER, line(gate.NPX, gate.PLAYWRIGHT, gate.TEST_WORD, gate.GREP_OPTION, word()))
    assert gate.narrowed_run(probe + full_run()) is None


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_control_a_probe_branch_with_a_compound_condition_is_no_narrowing(filter_kind: str) -> None:
    inner = gate.CONDITION_OPEN + gate.ONLY_PARAMETER + DOT + word() + gate.CONDITION_CLOSE
    condition = line(gate.ONLY_PARAMETER, gate.SHORT_LEAD + word(), inner)
    probe = branch(condition, filtered(filter_kind, word()))
    assert gate.narrowed_run(probe + full_run()) is None


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_control_a_block_nested_in_the_probe_branch_stays_inside_it(filter_kind: str) -> None:
    nested = line(gate.BLOCK_OPEN, word(), gate.BLOCK_CLOSE)
    probe = branch(gate.ONLY_PARAMETER, nested, filtered(filter_kind, word()))
    assert gate.narrowed_run(probe + full_run()) is None


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_control_a_probe_branch_that_never_closes_holds_the_rest_of_the_script(filter_kind: str) -> None:
    opening = line(gate.IF_WORD, gate.CONDITION_OPEN + gate.ONLY_PARAMETER + gate.CONDITION_CLOSE, gate.BLOCK_OPEN)
    assert gate.narrowed_run(source(opening, filtered(filter_kind, word()))) is None


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_must_find_a_narrowing_after_the_probe_branch_closes(filter_kind: str) -> None:
    kind = filter_kind
    assert gate.narrowed_run(only_probe() + filtered(kind, word())) == gate.FILTER_OPTION + kind


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_must_find_a_filter_in_a_block_another_parameter_guards(filter_kind: str) -> None:
    kind = filter_kind
    guarded = branch(gate.VARIABLE_MARK + word(), filtered(kind, word()))
    assert gate.narrowed_run(guarded + full_run()) == gate.FILTER_OPTION + kind


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_must_find_a_filter_after_a_branch_whose_quotes_and_comments_hold_braces(filter_kind: str) -> None:
    kind = filter_kind
    quoted_brace = words.QUOTE + word() + SINGLE_QUOTE + word() + plain_words.SPACE + gate.BLOCK_OPEN + words.QUOTE
    commented_brace = line(COMMENT, word() + SINGLE_QUOTE + gate.BLOCK_OPEN)
    probe = branch(gate.ONLY_PARAMETER, line(word(), quoted_brace, commented_brace))
    assert gate.narrowed_run(probe + filtered(kind, word())) == gate.FILTER_OPTION + kind


@pytest.mark.parametrize("harness_selector", gate.HARNESS_SELECTORS)
def test_must_read_the_terms_a_harness_run_selects(harness_selector: str) -> None:
    first, second = word(), word()
    command = python_command(folder(word(), python_harness()), harness_selector, first, second)
    assert gate.harness_selection(command) == [first, second]


@pytest.mark.parametrize("harness_selector", gate.HARNESS_SELECTORS)
def test_must_stop_the_selection_at_the_next_option(harness_selector: str) -> None:
    term = word()
    selector = harness_selector
    command = python_command(folder(word(), python_harness()), selector, term, gate.SHORT_LEAD + word(), word())
    assert gate.harness_selection(command) == [term]


@pytest.mark.parametrize("harness_selector", gate.HARNESS_SELECTORS)
def test_control_a_selection_on_a_script_that_is_no_harness_is_none(harness_selector: str) -> None:
    command = python_command(folder(word(), python_script()), harness_selector, word())
    assert gate.harness_selection(command) is None


def test_control_a_harness_run_selecting_nothing_is_none() -> None:
    assert gate.harness_selection(python_command(folder(word(), python_harness()), word())) is None


@pytest.mark.parametrize("harness_selector", gate.HARNESS_SELECTORS)
def test_must_read_an_unbalanced_selection_as_selecting_nothing(harness_selector: str) -> None:
    selector = harness_selector
    command = python_command(folder(word(), python_harness()), selector, words.QUOTE + word())
    assert gate.harness_selection(command) == []


def test_must_refuse_a_selection_that_runs_no_harness() -> None:
    refused = gate.unverified_harness_selection(word(), [word()], named(), cadence=Bench().cadence)
    assert messages.holds(narrowed(refused, messages.Text), gate.RUNS_NO_HARNESS)


def test_must_refuse_a_selection_of_no_terms() -> None:
    command = python_command(folder(word(), python_harness()))
    assert gate.unverified_harness_selection(command, [], named(), cadence=Bench().cadence) == messages.text(
        gate.SELECTS_NOTHING
    )


def test_must_refuse_a_selection_of_a_harness_the_session_never_edited() -> None:
    bench = Bench()
    term = word()
    path = bench.script(python_harness(), term)
    reason = gate.unverified_harness_selection(python_command(path), [term], named(), cadence=bench.cadence)
    assert reason == messages.text(gate.HARNESS_NOT_EDITED)


def test_control_an_edit_naming_no_path_is_no_edit_to_the_harness() -> None:
    bench = Bench()
    term = word()
    path = bench.script(python_harness(), term)
    edits = named((generated.number(), None))
    reason = gate.unverified_harness_selection(python_command(path), [term], edits, cadence=bench.cadence)
    assert reason == messages.text(gate.HARNESS_NOT_EDITED)


def test_must_refuse_a_term_the_harness_names_no_case_for() -> None:
    bench = Bench()
    term = word()
    path = bench.script(python_harness(), word())
    edits = named((generated.number(), path))
    reason = gate.unverified_harness_selection(python_command(path), [term], edits, cadence=bench.cadence)
    assert reason == messages.text(gate.NO_CASE_NAMED, term=term)


def test_control_a_selection_of_an_edited_harness_naming_each_term_passes() -> None:
    bench = Bench()
    term = word()
    path = bench.script(python_harness(), line(word(), term.upper()))
    edits = named((generated.number(), path))
    assert gate.unverified_harness_selection(python_command(path), [term], edits, cadence=bench.cadence) is None


@pytest.mark.parametrize("harness_selector", gate.HARNESS_SELECTORS)
def test_must_read_a_harness_narrowing_from_its_command_line(harness_selector: str) -> None:
    selector = harness_selector
    command = python_command(folder(word(), python_harness()), selector, word())
    assert gate.narrowing(command, cadence=Bench().cadence) == selector


def test_control_a_harness_body_quoting_a_narrowing_flag_is_fixture_data() -> None:
    bench = Bench()
    path = bench.script(python_harness(), line(gate.GREP_OPTION, word()))
    assert gate.narrowing(python_command(path), cadence=bench.cadence) is None


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_must_read_a_script_s_narrowing_from_its_code(filter_kind: str) -> None:
    bench = Bench()
    kind = filter_kind
    path = bench.script(powershell_script(), full_run(), filtered(kind, word()))
    assert gate.narrowing(powershell_command(path), cadence=bench.cadence) == gate.FILTER_OPTION + kind


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_control_a_narrowing_in_a_comment_narrows_nothing(filter_kind: str) -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(COMMENT, filtered(filter_kind, word())))
    assert gate.narrowing(powershell_command(path), cadence=bench.cadence) is None


def test_control_a_missing_script_narrows_nothing() -> None:
    command = powershell_command(folder(word(), powershell_script()))
    assert gate.narrowing(command, cadence=Bench().cadence) is None


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_control_a_command_running_no_script_narrows_nothing(filter_kind: str) -> None:
    assert gate.narrowing(filtered(filter_kind, word()), cadence=Bench().cadence) is None


def test_must_read_a_python_delta_declaration() -> None:
    bench = Bench()
    first, second = word(), word()
    declared = gate.GATE_DELTA_NAME + ASSIGN + listed(quoted(first), single_quoted(second))
    path = bench.script(python_script(), declared, full_run())
    assert gate.declared_delta(python_command(path), cadence=bench.cadence) == [first, second]


def test_must_read_a_powershell_delta_declaration() -> None:
    bench = Bench()
    entry = word()
    declared = gate.GATE_DELTA_VARIABLE + ASSIGN + ARRAY_OPEN + single_quoted(entry) + ARRAY_CLOSE
    path = bench.script(powershell_script(), declared, full_run())
    assert gate.declared_delta(powershell_command(path), cadence=bench.cadence) == [entry]


def test_must_read_an_empty_delta_declaration_as_no_entries() -> None:
    bench = Bench()
    path = bench.script(python_script(), gate.GATE_DELTA_NAME + ASSIGN + listed())
    assert gate.declared_delta(python_command(path), cadence=bench.cadence) == []


def test_control_a_delta_in_a_comment_declares_nothing() -> None:
    bench = Bench()
    declared = line(COMMENT, gate.GATE_DELTA_NAME + ASSIGN + listed(quoted(word())))
    path = bench.script(python_script(), declared, full_run())
    assert gate.declared_delta(python_command(path), cadence=bench.cadence) is None


def test_control_a_script_with_no_delta_declares_nothing() -> None:
    bench = Bench()
    path = bench.script(python_script(), full_run())
    assert gate.declared_delta(python_command(path), cadence=bench.cadence) is None


def test_control_a_harness_quoting_a_delta_declares_nothing() -> None:
    bench = Bench()
    path = bench.script(python_harness(), gate.GATE_DELTA_NAME + ASSIGN + listed(quoted(word())))
    assert gate.declared_delta(python_command(path), cadence=bench.cadence) is None


def test_control_a_missing_script_declares_nothing() -> None:
    assert gate.declared_delta(python_command(folder(word(), python_script())), cadence=Bench().cadence) is None


def test_must_match_an_edit_to_the_same_path_in_any_spelling() -> None:
    edited = folder(word(), word())
    assert gate.edited_path_matches(edited.upper(), edited.replace(BACKSLASH, SLASH))


def test_must_match_a_repo_relative_entry_at_a_folder_boundary() -> None:
    entry = path_of(word(), word())
    assert gate.edited_path_matches(folder(word(), entry), entry)


def test_control_an_entry_ending_inside_a_name_is_no_match() -> None:
    name = word()
    assert not gate.edited_path_matches(folder(word(), word() + name), name)


def test_must_find_a_plant_the_script_names_and_writes() -> None:
    bench = Bench()
    planted = path_of(word(), word() + DOT + word())
    path = bench.script(python_script(), line(picks.first(gate.PATH_WRITES), quoted(path_of(word(), planted))))
    assert gate.planted_by_script(python_command(path), planted, cadence=bench.cadence)


def test_control_a_script_naming_the_plant_without_writing_it_plants_nothing() -> None:
    bench = Bench()
    planted = path_of(word(), word() + DOT + word())
    path = bench.script(python_script(), line(word(), quoted(planted)))
    assert not gate.planted_by_script(python_command(path), planted, cadence=bench.cadence)


def test_control_a_script_writing_another_file_plants_nothing() -> None:
    bench = Bench()
    planted = path_of(word(), word() + DOT + word())
    path = bench.script(python_script(), line(picks.first(gate.PATH_WRITES), quoted(word())))
    assert not gate.planted_by_script(python_command(path), planted, cadence=bench.cadence)


def test_must_refuse_an_empty_delta() -> None:
    refused = gate.unverified_delta(word(), [], named(), None, cadence=Bench().cadence)
    assert messages.holds(narrowed(refused, messages.Text), gate.EMPTY_DELTA)


def test_must_refuse_a_plant_the_script_never_writes() -> None:
    bench = Bench()
    planted = path_of(word(), word())
    path = bench.script(python_script(), full_run())
    reason = gate.unverified_delta(
        python_command(path), [gate.PLANT_PREFIX + planted], named(), None, cadence=bench.cadence
    )
    assert reason == messages.text(gate.PLANT_NOT_WRITTEN, planted=planted)


def test_control_a_plant_the_script_writes_and_restores_is_verified() -> None:
    bench = Bench()
    planted = path_of(word(), word() + DOT + word())
    path = bench.script(python_script(), line(picks.first(gate.PATH_WRITES), quoted(planted)))
    assert (
        gate.unverified_delta(python_command(path), [gate.PLANT_PREFIX + planted], named(), None, cadence=bench.cadence)
        is None
    )


def test_control_an_entry_edited_after_the_previous_gate_is_verified() -> None:
    entry = path_of(word(), word())
    since = generated.number()
    edits = named((since + generated.number(), folder(word(), entry)))
    assert gate.unverified_delta(word(), [entry], edits, since, cadence=Bench().cadence) is None


def test_must_refuse_an_entry_edited_only_before_the_previous_gate() -> None:
    entry = path_of(word(), word())
    since = generated.number()
    edits = named((generated.natural_below(since), folder(word(), entry)))
    reason = gate.unverified_delta(word(), [entry], edits, since, cadence=Bench().cadence)
    assert reason == gate.DELTA_NOT_EDITED.format(entry=entry)


def test_must_refuse_an_entry_edited_at_the_previous_gate_s_own_moment() -> None:
    entry = path_of(word(), word())
    since = generated.number()
    reason = gate.unverified_delta(
        word(), [entry], named((since, folder(word(), entry))), since, cadence=Bench().cadence
    )
    assert reason == gate.DELTA_NOT_EDITED.format(entry=entry)


def test_control_with_no_previous_gate_any_edit_verifies_an_entry() -> None:
    entry = path_of(word(), word())
    edits = named((generated.number(), folder(word(), entry)))
    assert gate.unverified_delta(word(), [entry], edits, None, cadence=Bench().cadence) is None


def test_must_refuse_an_entry_the_session_never_edited() -> None:
    entry = path_of(word(), word())
    edits = named((generated.number(), folder(word(), word())))
    assert gate.unverified_delta(word(), [entry], edits, None, cadence=Bench().cadence) == gate.DELTA_NOT_EDITED.format(
        entry=entry
    )


def test_control_an_edit_naming_no_path_verifies_no_entry() -> None:
    entry = path_of(word(), word())
    edits = named((generated.number(), None))
    assert gate.unverified_delta(word(), [entry], edits, None, cadence=Bench().cadence) == gate.DELTA_NOT_EDITED.format(
        entry=entry
    )


def test_must_read_a_delta_of_test_files_of_every_language_as_test_files_only() -> None:
    python_test = path_of(word(), python_harness())
    csharp_test = path_of(word(), word() + gate.TEST_CLASS_WORD + gate.CSHARP_SUFFIX)
    assert gate.test_files_only([python_test, csharp_test, spec()])


def test_control_a_delta_holding_a_production_file_is_not_test_files_only() -> None:
    assert not gate.test_files_only([spec(), path_of(word(), word() + workspace_names.PYTHON_SUFFIX)])


def test_control_a_delta_holding_a_plant_is_not_test_files_only() -> None:
    assert not gate.test_files_only([spec(), gate.PLANT_PREFIX + spec()])


def test_control_an_empty_delta_is_not_test_files_only() -> None:
    assert not gate.test_files_only([])


def test_must_find_a_whole_tier_dotnet_run_in_a_script() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), full_run())
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) == line(
        command_history.DOTNET, gate.TEST_WORD
    )


def test_must_find_a_trait_filtered_run_as_a_whole_tier() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(gate.LONG_LEAD + word(), gate.FILTER_OPTION + gate.TRAIT_KIND))
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) == gate.FILTER_OPTION + gate.TRAIT_KIND


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_control_a_method_filtered_dotnet_run_is_no_whole_tier(filter_kind: str) -> None:
    bench = Bench()
    path = bench.script(powershell_script(), filtered(filter_kind, word()))
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) is None


def test_must_find_a_whole_tier_npm_test_script() -> None:
    bench = Bench()
    script = gate.TEST_WORD + COLON + word()
    path = bench.script(powershell_script(), line(command_history.NPM, command_history.RUN_WORD, script))
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) == line(
        command_history.NPM, command_history.RUN_WORD, script
    )


def test_control_an_npm_test_script_naming_a_spec_is_no_whole_tier() -> None:
    bench = Bench()
    path = bench.script(
        powershell_script(), line(command_history.NPM, command_history.RUN_WORD, gate.TEST_WORD, spec())
    )
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) is None


def test_control_an_e2e_script_narrowed_by_grep_is_no_whole_tier() -> None:
    bench = Bench()
    path = bench.script(
        powershell_script(),
        line(command_history.NPM, command_history.RUN_WORD, gate.E2E_SCRIPT, gate.GREP_OPTION, word()),
    )
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) is None


def test_must_find_a_whole_tier_vitest_run() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(gate.NPX, gate.VITEST, command_history.RUN_WORD))
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) == line(
        gate.VITEST, command_history.RUN_WORD
    )


def test_control_a_vitest_run_naming_a_test_is_no_whole_tier() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(gate.VITEST, command_history.RUN_WORD, gate.TEST_NAME_OPTION, word()))
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) is None


def test_must_find_a_whole_tier_playwright_run() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(gate.NPX, gate.PLAYWRIGHT, gate.TEST_WORD))
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) == line(gate.PLAYWRIGHT, gate.TEST_WORD)


def test_control_a_playwright_run_naming_a_spec_is_no_whole_tier() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(gate.PLAYWRIGHT, gate.TEST_WORD, spec()))
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) is None


def held_with(bench: Bench, edits: list[gate.Edit]) -> list[handle.Session]:
    transcript = bench.transcript()
    for at, target in edits:
        bench.edit(transcript, datetime.fromtimestamp(at, UTC).isoformat(), target)
    return [transcript]


def refusal(
    bench: Bench, command: str, edits: list[gate.Edit], launched: list[float]
) -> tuple[str, messages.Text | None] | None:
    return gate.narrowing_refusal(
        command, gate.GateShape(command, bench.cadence), held_with(bench, edits), launched, cadence=bench.cadence
    )


@pytest.mark.parametrize("harness_selector", gate.HARNESS_SELECTORS)
def test_must_refuse_a_harness_selection_the_session_s_edits_do_not_support(harness_selector: str) -> None:
    bench = Bench()
    selector = harness_selector
    command = python_command(bench.script(python_harness(), word()), selector, word())
    reason = gate.GATE_PROTOCOL_HEAD + gate.HARNESS_SELECTION_REASON.format(
        match=selector, problem=gate.HARNESS_NOT_EDITED
    )
    assert refusal(bench, command, [], []) == (gate.DENY, reason)


@pytest.mark.parametrize("harness_selector", gate.HARNESS_SELECTORS)
def test_control_a_harness_selection_of_an_edited_harness_naming_the_case_passes(harness_selector: str) -> None:
    bench = Bench()
    term = word()
    path = bench.script(python_harness(), term)
    command = python_command(path, harness_selector, term)
    assert refusal(bench, command, [(generated.number(), path)], []) is None


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_must_refuse_a_narrowed_script_whose_delta_is_unverified(filter_kind: str) -> None:
    bench = Bench()
    kind = filter_kind
    path = bench.script(python_script(), gate.GATE_DELTA_NAME + ASSIGN + listed(), filtered(kind, word()))
    reason = gate.GATE_PROTOCOL_HEAD + gate.DELTA_REASON.format(
        match=gate.FILTER_OPTION + kind, problem=gate.EMPTY_DELTA
    )
    assert refusal(bench, python_command(path), [], []) == (gate.DENY, reason)


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_must_judge_a_delta_against_the_newest_earlier_launch(filter_kind: str) -> None:
    bench = Bench()
    entry = path_of(word(), word())
    kind = filter_kind
    declared = gate.GATE_DELTA_NAME + ASSIGN + listed(quoted(entry))
    path = bench.script(python_script(), declared, filtered(kind, word()))
    since = generated.number()
    edits: list[gate.Edit] = [(since, folder(word(), entry))]
    problem = gate.DELTA_NOT_EDITED.format(entry=entry)
    reason = gate.GATE_PROTOCOL_HEAD + gate.DELTA_REASON.format(match=gate.FILTER_OPTION + kind, problem=problem)
    assert refusal(bench, python_command(path), edits, [generated.natural_below(since), since]) == (gate.DENY, reason)


def test_must_refuse_a_rerun_of_a_test_only_delta_that_still_runs_a_whole_tier() -> None:
    bench = Bench()
    declared = gate.GATE_DELTA_NAME + ASSIGN + listed(quoted(spec()))
    path = bench.script(python_script(), declared, full_run())
    reason = gate.GATE_PROTOCOL_HEAD + gate.BLAST_RADIUS_REASON.format(
        opt_out=gate.OPT_OUT.format(listing=gate.data_listing()), match=line(command_history.DOTNET, gate.TEST_WORD)
    )
    assert refusal(bench, python_command(path), [], [generated.number()]) == (gate.DENY, reason)


def test_control_the_first_run_of_a_test_only_delta_is_the_baseline() -> None:
    bench = Bench()
    declared = gate.GATE_DELTA_NAME + ASSIGN + listed(quoted(spec()))
    path = bench.script(python_script(), declared, full_run())
    assert refusal(bench, python_command(path), [], []) is None


def test_control_a_rerun_whose_delta_holds_production_code_may_run_a_whole_tier() -> None:
    bench = Bench()
    declared = gate.GATE_DELTA_NAME + ASSIGN + listed(quoted(path_of(word(), word() + workspace_names.PYTHON_SUFFIX)))
    path = bench.script(python_script(), declared, full_run())
    assert refusal(bench, python_command(path), [], [generated.number()]) is None


def test_control_a_missing_script_runs_no_whole_tier() -> None:
    assert gate.full_test_run(powershell_command(folder(word(), powershell_script())), cadence=Bench().cadence) is None


@pytest.mark.parametrize("filter_kind", gate.FILTER_KINDS)
def test_control_a_line_break_ends_a_test_run_s_arguments(filter_kind: str) -> None:
    bench = Bench()
    filter_line = line(gate.LONG_LEAD, gate.FILTER_OPTION + filter_kind, word())
    path = bench.script(powershell_script(), line(command_history.DOTNET, gate.TEST_WORD), filter_line)
    assert gate.full_test_run(powershell_command(path), cadence=bench.cadence) == line(
        command_history.DOTNET, gate.TEST_WORD
    )
