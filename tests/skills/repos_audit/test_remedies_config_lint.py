import json

from harness.shared import exit_codes
from harness.skills.repos_audit import remedies, remedies_config_lint
from harness.testing import generated
from tests import picks
from tests.skills.repos_audit import run_folder


def problems(config: dict[str, object]) -> list[str]:
    return remedies_config_lint.config_problems(config, generated.lowercase_token())


def test_control_a_config_whose_templates_name_only_supplied_fields_passes() -> None:
    assert problems(run_folder.work_list_config()) == []


def test_must_fail_an_action_naming_a_field_the_code_never_supplies() -> None:
    config, field = run_folder.work_list_config(), generated.lowercase_token()
    name = picks.first(sorted(config[remedies.ENTRIES]))
    config[remedies.ENTRIES][name][remedies.ACTION] = run_folder.OPEN_FIELD + field + run_folder.CLOSE_FIELD
    assert problems(config) == [remedies_config_lint.UNSUPPLIED.format(name=name, part=remedies.ACTION, field=field)]


def test_must_fail_an_owner_naming_a_field_the_code_never_supplies() -> None:
    config, field = run_folder.work_list_config(), generated.lowercase_token()
    name = picks.first(sorted(config[remedies.ENTRIES]))
    config[remedies.ENTRIES][name][remedies.OWNER] = run_folder.OPEN_FIELD + field + run_folder.CLOSE_FIELD
    assert problems(config) == [remedies_config_lint.UNSUPPLIED.format(name=name, part=remedies.OWNER, field=field)]


def test_must_fail_an_action_that_formats_to_nothing() -> None:
    config = run_folder.work_list_config()
    name = picks.first(sorted(config[remedies.ENTRIES]))
    config[remedies.ENTRIES][name][remedies.ACTION] = remedies.SLOT.format(field=remedies.SOURCES_NOTE_FIELD)
    assert problems(config) == [remedies_config_lint.EMPTY.format(name=name, part=remedies.ACTION)]


def test_control_an_action_whose_sources_note_is_supplied_formats_to_the_note() -> None:
    entry = {remedies.ACTION: remedies.SLOT.format(field=remedies.SOURCES_NOTE_FIELD)}
    assert remedies.action_text(entry, {remedies.SOURCES_NOTE_FIELD: remedies.SOURCES_NOTE}) == remedies.SOURCES_NOTE


def test_must_fail_an_entry_no_finding_kind_reaches() -> None:
    config, name = run_folder.work_list_config(), generated.lowercase_token()
    config[remedies.ENTRIES][name] = run_folder.entry(picks.first(remedies.PRIORITY))
    assert problems(config) == [remedies_config_lint.UNREACHED_ENTRY.format(name=name)]


def test_must_fail_a_title_no_finding_kind_reaches() -> None:
    config, key = run_folder.work_list_config(), generated.lowercase_token()
    config[remedies.TITLES][key] = generated.text()
    assert problems(config) == [remedies_config_lint.UNREACHED_TITLE.format(key=key)]


def test_control_the_unknown_entry_needs_no_kind_to_reach_it() -> None:
    config = run_folder.work_list_config()
    unlisted = {key for name, key in remedies_config_lint.reached(config) if name == remedies.UNKNOWN_ENTRY}
    config[remedies.ENTRIES].update({key: run_folder.entry(remedies.README_CLASS) for key in unlisted})
    reached = {name for name, _ in remedies_config_lint.reached(config)}
    assert (remedies.UNKNOWN_ENTRY in reached, problems(config)) == (False, [])


def test_must_print_only_the_passed_verdict_for_a_clean_config() -> None:
    text = json.dumps(run_folder.work_list_config())
    assert remedies_config_lint.run(text, run_folder.doc_name()) == (
        exit_codes.SUCCEEDED,
        [remedies_config_lint.VERDICT.format(verdict=remedies_config_lint.PASSED)],
    )


def test_must_print_each_problem_then_the_failed_verdict() -> None:
    config, name = run_folder.work_list_config(), generated.lowercase_token()
    config[remedies.ENTRIES][name] = run_folder.entry(picks.first(remedies.PRIORITY))
    assert remedies_config_lint.run(json.dumps(config), run_folder.doc_name()) == (
        remedies_config_lint.FAILURE,
        [
            remedies_config_lint.UNREACHED_ENTRY.format(name=name),
            remedies_config_lint.VERDICT.format(verdict=remedies_config_lint.FAILED),
        ],
    )


def test_must_fail_config_text_the_work_list_refuses() -> None:
    source = run_folder.doc_name()
    code, lines = remedies_config_lint.run(json.dumps([generated.text()]), source)
    assert (code, lines) == (
        remedies_config_lint.FAILURE,
        [
            remedies.NOT_AN_OBJECT.format(source=source),
            remedies_config_lint.VERDICT.format(verdict=remedies_config_lint.FAILED),
        ],
    )
