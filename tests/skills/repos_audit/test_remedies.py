import json
import re

import pytest

from harness.shared import plain_words, verdict_ledger, workspace_names
from harness.skills.repos_audit import common, findings_ledger, inventory, remedies
from harness.testing import generated
from tests import picks
from tests.fakes import exactly
from tests.skills.repos_audit import run_folder

SLASH = "/"
QUOTE = '"'
ANCHOR = "#"


def row(kind: str, rel: str, **cells: str) -> dict[str, str]:
    return {findings_ledger.KIND_COLUMN: kind, findings_ledger.FILE_COLUMN: rel, **cells}


def listed(name: str) -> str:
    return remedies.LISTED.format(name=name)


PRIVATE = inventory.PrivateDocs(generated.uppercase_token(), generated.uppercase_token())
PRIVATE_RECEIPT = {inventory.PRIVATE_DOCS_KEY: inventory.private_docs_record(PRIVATE)}


def private_doc_detail(doc: str, folder: str = PRIVATE.folder) -> str:
    return (
        generated.text()
        + plain_words.SPACE
        + inventory.PARENT
        + SLASH
        + folder
        + SLASH
        + doc
        + ANCHOR
        + generated.lowercase_token()
    )


def work_row(
    repo: str, where: str, verdict: str, basis: str | None = None, evidence: str | None = None
) -> remedies.WorkRow:
    return remedies.WorkRow(repo, where, basis, verdict, evidence, common.DEFINITIVE)


def place(rel: str, *numbers: int) -> str:
    return remedies.PLACE.format(file=rel, numbers=inventory.NUMBER_SEPARATOR.join(str(number) for number in numbers))


def share_sections(folder: run_folder.RunFolder, repos: list[str], names: list[str]) -> None:
    for repo in repos:
        folder.receipt(repo, {inventory.SECTIONS_KEY: {inventory.TESTING_DOC: names}})


def items_by_key(folder: run_folder.RunFolder, config: dict[str, object]) -> dict[str, remedies.WorkItem]:
    folder.save()
    return {item.key: item for item in remedies.work_items(folder.run, config, folder.files, folder.ledger)}


def test_must_refuse_config_text_that_is_no_json() -> None:
    source = run_folder.doc_name()
    with pytest.raises(ValueError, match=re.escape(source)) as refused:
        remedies.load_config(generated.text(), source)
    assert str(refused.value) == remedies.NOT_JSON.format(source=source, error=refused.value.__cause__)


def test_must_refuse_config_that_is_no_json_object() -> None:
    source = run_folder.doc_name()
    given = json.dumps([generated.text()])
    with pytest.raises(ValueError, match=exactly(remedies.NOT_AN_OBJECT.format(source=source))):
        remedies.load_config(given, source)


def test_must_refuse_config_lacking_a_section() -> None:
    source = run_folder.doc_name()
    with pytest.raises(
        ValueError, match=exactly(remedies.NO_SECTION.format(source=source, section=picks.first(remedies.SECTIONS)))
    ):
        remedies.load_config(json.dumps({}), source)


def test_must_refuse_an_entry_whose_class_is_not_a_priority() -> None:
    source, name = run_folder.doc_name(), generated.lowercase_token()
    config = run_folder.work_list_config()
    config[remedies.ENTRIES] = {name: run_folder.entry(generated.lowercase_token())}
    with pytest.raises(ValueError, match=exactly(remedies.BAD_ENTRY.format(source=source, name=name))):
        remedies.load_config(json.dumps(config), source)


def test_must_refuse_an_entry_with_no_action() -> None:
    source, name = run_folder.doc_name(), generated.lowercase_token()
    config = run_folder.work_list_config()
    config[remedies.ENTRIES] = {
        name: {remedies.CLASS: picks.first(remedies.PRIORITY), remedies.OWNER: generated.text()}
    }
    with pytest.raises(ValueError, match=exactly(remedies.BAD_ENTRY.format(source=source, name=name))):
        remedies.load_config(json.dumps(config), source)


def test_must_load_config_text_opening_with_a_byte_order_mark() -> None:
    config = run_folder.work_list_config()
    loaded = remedies.load_config(plain_words.BYTE_ORDER_MARK + json.dumps(config), run_folder.doc_name())
    assert loaded == config


def test_must_title_a_configured_key_by_its_configured_title() -> None:
    config = run_folder.work_list_config()
    expected = config[remedies.TITLES][inventory.HISTORY_NOT_SCANNED]
    assert remedies.title(inventory.HISTORY_NOT_SCANNED, config) == expected


def test_must_title_a_private_doc_key_by_the_doc() -> None:
    doc = run_folder.doc_name()
    title = remedies.title(remedies.PRIVATE_DOC_KEY + doc, run_folder.work_list_config())
    assert title == remedies.PRIVATE_DOC_TITLE.format(doc=doc)


def test_must_title_a_missing_doc_by_its_name() -> None:
    doc = run_folder.doc_name()
    assert remedies.title(remedies.MISSING_KEY + doc, run_folder.work_list_config()) == remedies.MISSING_TITLE.format(
        doc=doc
    )


def test_must_title_a_secret_key_by_its_kind_in_words() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    key = inventory.SECRET_PREFIX + first + remedies.WORD_JOINER + second
    title = remedies.title(key, run_folder.work_list_config())
    assert title == remedies.SECRET_TITLE.format(kind=first + plain_words.SPACE + second)


def test_must_title_a_private_key_by_its_kind_in_words() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    key = inventory.PRIVATE_PREFIX + first + remedies.WORD_JOINER + second
    title = remedies.title(key, run_folder.work_list_config())
    assert title == remedies.PRIVATE_TITLE.format(kind=first + plain_words.SPACE + second)


def test_control_an_unknown_key_is_its_own_title() -> None:
    key = generated.lowercase_token()
    assert remedies.title(key, run_folder.work_list_config()) == key


def test_must_group_a_password_literal_in_test_code_as_the_test_literal_fix() -> None:
    rel = picks.first(inventory.TEST_FOLDERS) + SLASH + run_folder.doc_name()
    found = remedies.entry_name(remedies.PASSWORD_LITERAL, rel, None, run_folder.work_list_config())
    assert found == (remedies.TEST_LITERAL_ENTRY, remedies.TEST_LITERAL_ENTRY)


def test_control_a_password_literal_in_source_is_a_secret_keyed_by_its_kind() -> None:
    rel = generated.lowercase_token() + SLASH + run_folder.doc_name()
    found = remedies.entry_name(remedies.PASSWORD_LITERAL, rel, None, run_folder.work_list_config())
    assert found == (remedies.SECRET_ENTRY, remedies.PASSWORD_LITERAL)


def test_must_group_a_github_alert_under_its_own_entry() -> None:
    found = remedies.entry_name(inventory.GITHUB_ALERT, run_folder.doc_name(), None, run_folder.work_list_config())
    assert found == (inventory.GITHUB_ALERT, inventory.GITHUB_ALERT)


def test_must_group_a_sensitive_file_as_a_generated_or_key_file() -> None:
    found = remedies.entry_name(inventory.SENSITIVE_FILE, run_folder.doc_name(), None, run_folder.work_list_config())
    assert found == (remedies.GENERATED_ENTRY, remedies.GENERATED_ENTRY)


def test_must_group_a_private_value_in_a_generated_report_as_a_generated_file() -> None:
    rel = generated.lowercase_token() + picks.first(remedies.GENERATED_SUFFIXES)
    kind = inventory.PRIVATE_PREFIX + inventory.USER_PROFILE_PATH
    found = remedies.entry_name(kind, rel, None, run_folder.work_list_config())
    assert found == (remedies.GENERATED_ENTRY, remedies.GENERATED_ENTRY)


def test_control_a_private_value_elsewhere_is_keyed_by_its_kind() -> None:
    kind = inventory.PRIVATE_PREFIX + inventory.LAN_ADDRESS
    found = remedies.entry_name(kind, run_folder.doc_name(), None, run_folder.work_list_config())
    assert found == (remedies.PRIVATE_ENTRY, kind)


def private_key(doc: str, folder: str = PRIVATE.folder) -> str:
    return remedies.PRIVATE_DOC_KEY + folder + SLASH + doc


def test_must_key_a_private_doc_reference_by_the_doc_without_parents_or_anchor() -> None:
    doc = run_folder.doc_name()
    detail = private_doc_detail(doc)
    found = remedies.entry_name(inventory.PRIVATE_DOC_REF, doc, detail, run_folder.work_list_config(), PRIVATE)
    assert found == (remedies.PRIVATE_DOC_ENTRY, private_key(doc))


def test_must_key_a_reference_to_a_guide_folder_doc_by_that_doc() -> None:
    doc = run_folder.doc_name()
    detail = private_doc_detail(doc, str(PRIVATE.guides))
    found = remedies.entry_name(inventory.PRIVATE_DOC_REF, doc, detail, run_folder.work_list_config(), PRIVATE)
    assert found == (remedies.PRIVATE_DOC_ENTRY, private_key(doc, str(PRIVATE.guides)))


def test_control_with_no_private_docs_named_the_folder_path_is_no_target() -> None:
    doc = run_folder.doc_name()
    detail = private_doc_detail(doc)
    found = remedies.entry_name(inventory.PRIVATE_DOC_REF, doc, detail, run_folder.work_list_config())
    assert picks.second(found) != private_key(doc)


def test_must_key_an_outside_link_to_a_private_doc_as_that_doc() -> None:
    doc = run_folder.doc_name()
    detail = private_doc_detail(doc)
    found = remedies.entry_name(inventory.OUTSIDE_LINK, doc, detail, run_folder.work_list_config(), PRIVATE)
    assert found == (remedies.PRIVATE_DOC_ENTRY, private_key(doc))


def test_must_key_a_private_doc_reference_naming_no_private_doc_by_its_detail() -> None:
    detail, config = generated.lowercase_token(remedies.TARGET_LIMIT + generated.count()), run_folder.work_list_config()
    found = remedies.entry_name(inventory.PRIVATE_DOC_REF, run_folder.doc_name(), detail, config)
    assert found == (remedies.PRIVATE_DOC_ENTRY, remedies.PRIVATE_DOC_KEY + detail[: remedies.TARGET_LIMIT])


def test_must_key_a_private_doc_reference_with_no_detail_by_its_entry() -> None:
    found = remedies.entry_name(inventory.PRIVATE_DOC_REF, run_folder.doc_name(), None, run_folder.work_list_config())
    assert found == (remedies.PRIVATE_DOC_ENTRY, remedies.PRIVATE_DOC_ENTRY)


def test_must_group_a_cross_app_host_as_the_cross_app_fix() -> None:
    found = remedies.entry_name(inventory.CROSS_APP_HOST, run_folder.doc_name(), None, run_folder.work_list_config())
    assert found == (remedies.CROSS_APP_ENTRY, remedies.CROSS_APP_ENTRY)


def test_must_group_a_path_into_a_sibling_repo_as_workspace_coupling() -> None:
    found = remedies.entry_name(inventory.CONSUMER_PATH, run_folder.doc_name(), None, run_folder.work_list_config())
    assert found == (remedies.COUPLING_ENTRY, remedies.COUPLING_ENTRY)


def test_must_group_the_workspace_named_in_a_file_as_workspace_coupling() -> None:
    found = remedies.entry_name(inventory.CONSUMER_NAME, run_folder.doc_name(), None, run_folder.work_list_config())
    assert found == (remedies.COUPLING_ENTRY, remedies.COUPLING_ENTRY)


def test_must_key_a_missing_doc_by_its_name() -> None:
    doc = run_folder.doc_name()
    found = remedies.entry_name(common.MISSING_DOC, doc, None, run_folder.work_list_config())
    assert found == (common.MISSING_DOC, remedies.MISSING_KEY + doc)


def test_must_group_a_kind_the_data_lists_under_its_own_entry() -> None:
    found = remedies.entry_name(inventory.DEAD_LINK, run_folder.doc_name(), None, run_folder.work_list_config())
    assert found == (inventory.DEAD_LINK, inventory.DEAD_LINK)


def test_must_group_an_unlisted_kind_under_the_unknown_entry() -> None:
    kind = generated.lowercase_token()
    found = remedies.entry_name(kind, run_folder.doc_name(), generated.text(), run_folder.work_list_config())
    assert found == (remedies.UNKNOWN_ENTRY, kind)


def test_must_give_a_kind_its_entrys_class_key_owner_and_action() -> None:
    config = run_folder.work_list_config()
    found = remedies.key_and_action(row(inventory.DEAD_LINK, run_folder.doc_name()), {}, config)
    action = config[remedies.ENTRIES][inventory.DEAD_LINK][remedies.ACTION]
    assert found == (remedies.LINK_CLASS, inventory.DEAD_LINK, remedies.AGENT, action)


def test_must_give_an_operator_entry_its_owner_as_written() -> None:
    config = run_folder.work_list_config()
    kind = inventory.SECRET_PREFIX + inventory.TOKEN
    _, _, owner, _ = remedies.key_and_action(row(kind, run_folder.doc_name()), {}, config)
    assert owner == config[remedies.ENTRIES][remedies.SECRET_ENTRY][remedies.OWNER]


def test_must_name_a_private_doc_in_its_action_without_its_anchor() -> None:
    doc = run_folder.doc_name()
    found = row(inventory.PRIVATE_DOC_REF, doc, **{findings_ledger.DETAIL_COLUMN: private_doc_detail(doc)})
    *_, action = remedies.key_and_action(found, PRIVATE_RECEIPT, run_folder.work_list_config())
    assert action == inventory.PARENT + SLASH + PRIVATE.folder + SLASH + doc


def test_must_place_a_finding_with_no_line_at_its_file() -> None:
    rel = run_folder.doc_name()
    assert remedies.lines_of(row(inventory.DEAD_LINK, rel, **{findings_ledger.LINE_COLUMN: inventory.NO_LINE})) == rel


def test_must_place_a_finding_at_its_file_and_line() -> None:
    rel, line = run_folder.doc_name(), generated.number()
    found = row(inventory.DEAD_LINK, rel, **{findings_ledger.LINE_COLUMN: str(line)})
    assert remedies.lines_of(found) == place(rel, line)


def test_must_place_a_finding_at_every_line_its_detail_names() -> None:
    rel, first, extras = run_folder.doc_name(), generated.number(), [generated.number()]
    more = inventory.MORE_LINES.format(count=len(extras), numbers=inventory.NUMBER_SEPARATOR.join(map(str, extras)))
    found = row(
        inventory.DEAD_LINK, rel, **{findings_ledger.LINE_COLUMN: str(first), findings_ledger.DETAIL_COLUMN: more}
    )
    assert remedies.lines_of(found) == place(rel, first, *extras)


def test_must_base_a_missing_architecture_md_on_the_parts_to_map() -> None:
    part = generated.lowercase_token()
    found = remedies.basis_for(row(common.MISSING_DOC, inventory.ARCHITECTURE_DOC), {inventory.PARTS_KEY: [part]})
    assert found == remedies.PARTS_BASIS.format(parts=listed(part))


def test_must_base_a_missing_testing_md_on_the_tests_and_the_ci() -> None:
    tests, ci = generated.lowercase_token(), generated.lowercase_token()
    receipt = {inventory.SOURCES_KEY: {inventory.TESTS_ROLE: [tests], inventory.CI_ROLE: [ci]}}
    found = remedies.basis_for(row(common.MISSING_DOC, inventory.TESTING_DOC), receipt)
    assert found == remedies.TESTS_BASIS.format(tests=listed(tests), ci=listed(ci))


def test_control_a_missing_testing_md_with_no_sources_says_none_were_found() -> None:
    found = remedies.basis_for(row(common.MISSING_DOC, inventory.TESTING_DOC), {})
    assert found == remedies.TESTS_BASIS.format(tests=remedies.NONE_FOUND, ci=remedies.NONE_FOUND)


def test_must_base_a_missing_design_md_on_the_ui_files() -> None:
    ui = generated.lowercase_token()
    found = remedies.basis_for(row(common.MISSING_DOC, inventory.UI_DOC), {inventory.UI_KEY: [ui]})
    assert found == remedies.UI_BASIS.format(ui=listed(ui))


def test_must_base_a_readme_topic_on_its_detail() -> None:
    detail = generated.text()
    found = row(inventory.README_TOPIC, workspace_names.README_MD, **{findings_ledger.DETAIL_COLUMN: detail})
    assert remedies.basis_for(found, {}) == detail


def test_must_base_a_test_password_literal_on_the_first_generators() -> None:
    made = [generated.lowercase_token() for _ in range(remedies.GENERATORS_SHOWN + generated.count())]
    receipt = {inventory.GENERATORS_KEY: made}
    found = remedies.basis_for(row(remedies.PASSWORD_LITERAL, run_folder.doc_name()), receipt)
    shown = remedies.LIST_SEPARATOR.join(listed(name) for name in made[: remedies.GENERATORS_SHOWN])
    assert found == remedies.GENERATORS_BASIS.format(generators=shown)


def test_control_a_password_literal_in_a_repo_with_no_generator_asks_for_one() -> None:
    assert remedies.basis_for(row(remedies.PASSWORD_LITERAL, run_folder.doc_name()), {}) == remedies.NO_GENERATOR


def test_must_base_a_cross_app_row_on_the_service_settings() -> None:
    setting, detail = generated.lowercase_token(), generated.text()
    receipt = {inventory.SOURCES_KEY: {inventory.CONFIGURATION_ROLE: [setting]}}
    found = row(inventory.CROSS_APP_LINK, workspace_names.README_MD, **{findings_ledger.DETAIL_COLUMN: detail})
    assert remedies.basis_for(found, receipt) == remedies.SETTINGS_BASIS.format(settings=listed(setting), cited=detail)


def test_control_a_cross_app_row_in_a_repo_with_no_settings_says_what_to_do() -> None:
    detail = generated.text()
    found = row(inventory.CROSS_APP_NAME, workspace_names.README_MD, **{findings_ledger.DETAIL_COLUMN: detail})
    assert remedies.basis_for(found, {}) == remedies.NO_SETTINGS_BASIS.format(cited=detail)


def test_must_show_no_basis_for_a_secret() -> None:
    kind = inventory.SECRET_PREFIX + inventory.TOKEN
    found = row(kind, run_folder.doc_name(), **{findings_ledger.DETAIL_COLUMN: generated.text()})
    assert not remedies.basis_for(found, {})


def test_must_show_no_basis_for_a_private_value() -> None:
    kind = inventory.PRIVATE_PREFIX + inventory.LAN_ADDRESS
    found = row(kind, run_folder.doc_name(), **{findings_ledger.DETAIL_COLUMN: generated.text()})
    assert not remedies.basis_for(found, {})


def test_must_base_any_other_row_on_its_detail_cut_to_the_limit() -> None:
    detail = generated.lowercase_token(remedies.BASIS_LIMIT + generated.count())
    found = row(inventory.DEAD_LINK, workspace_names.README_MD, **{findings_ledger.DETAIL_COLUMN: detail})
    assert remedies.basis_for(found, {}) == detail[: remedies.BASIS_LIMIT]


def test_must_unite_the_lines_of_two_rows_on_one_file_and_keep_the_most_open_verdict() -> None:
    repo, rel, evidence = generated.repo_name(), run_folder.doc_name(), run_folder.proof()
    first, second = generated.number(), generated.number()
    rows = [
        work_row(repo, place(rel, first), verdict_ledger.OPEN),
        work_row(repo, place(rel, first + second), findings_ledger.CONFIRMED, evidence=evidence),
    ]
    merged = remedies.merged_rows(rows)
    assert [(found.where, found.verdict, found.evidence) for found in merged] == [
        (place(rel, first, first + second), findings_ledger.CONFIRMED, evidence)
    ]


def test_control_a_later_open_row_never_reopens_a_confirmed_one() -> None:
    repo, where, evidence = generated.repo_name(), place(run_folder.doc_name(), generated.number()), run_folder.proof()
    rows = [
        work_row(repo, where, findings_ledger.CONFIRMED, evidence=evidence),
        work_row(repo, where, verdict_ledger.OPEN),
    ]
    assert [(found.verdict, found.evidence) for found in remedies.merged_rows(rows)] == [
        (findings_ledger.CONFIRMED, evidence)
    ]


def test_must_fill_an_empty_basis_from_a_later_row_on_the_same_file() -> None:
    repo, where, later = generated.repo_name(), place(run_folder.doc_name(), generated.number()), generated.text()
    rows = [work_row(repo, where, verdict_ledger.OPEN), work_row(repo, where, verdict_ledger.OPEN, later)]
    assert [found.basis for found in remedies.merged_rows(rows)] == [later]


def test_must_order_united_lines_by_number() -> None:
    repo, rel = generated.repo_name(), run_folder.doc_name()
    first, second = generated.number(), generated.number()
    rows = [
        work_row(repo, place(rel, first + second), verdict_ledger.OPEN),
        work_row(repo, place(rel, first), verdict_ledger.OPEN),
    ]
    assert [found.where for found in remedies.merged_rows(rows)] == [place(rel, first, first + second)]


def test_must_collapse_one_placeless_fix_repeated_per_repo_into_one_row_naming_every_repo() -> None:
    first, second, basis = generated.repo_name(), generated.repo_name(), generated.text()
    rows = [
        work_row(first, inventory.REPO_ROOT, verdict_ledger.OPEN, basis),
        work_row(second, inventory.HISTORY_PLACE, verdict_ledger.OPEN, basis),
    ]
    merged = remedies.merged_rows(rows)
    assert [(found.repo, found.where) for found in merged] == [
        (remedies.REPO_SEPARATOR.join(sorted([first, second])), remedies.EVERY_REPO)
    ]


def test_control_placeless_rows_whose_bases_differ_stay_apart() -> None:
    first, second = generated.repo_name(), generated.repo_name()
    rows = [
        work_row(first, inventory.REPO_ROOT, verdict_ledger.OPEN, generated.text()),
        work_row(second, inventory.REPO_ROOT, verdict_ledger.OPEN, generated.text()),
    ]
    assert [found.repo for found in remedies.merged_rows(rows)] == [first, second]


def test_must_read_a_detail_opening_with_a_quote_as_one_field() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    detail = QUOTE + QUOTE + QUOTE + generated.text()
    folder.finding(repo, inventory.DEAD_LINK, run_folder.doc_name(), detail=detail)
    rows = remedies.read_rows(folder.folder(repo), folder.files)
    assert [found[findings_ledger.DETAIL_COLUMN] for found in rows] == [detail]


def test_control_a_folder_with_no_findings_reads_none() -> None:
    folder = run_folder.RunFolder()
    assert remedies.read_rows(folder.folder(folder.repo()), folder.files) == []


def test_control_a_run_with_no_manifest_has_no_work() -> None:
    folder = run_folder.RunFolder()
    assert remedies.work_items(folder.run, run_folder.work_list_config(), folder.files, folder.ledger) == []


def test_must_lead_the_work_list_with_secrets() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    kind = inventory.SECRET_PREFIX + inventory.TOKEN
    folder.finding(repo, common.MISSING_DOC, inventory.TESTING_DOC)
    folder.finding(repo, kind, run_folder.doc_name(), generated.number())
    found = remedies.work_items(folder.run, run_folder.work_list_config(), folder.files, folder.ledger)
    assert [item.key for item in found] == [kind, remedies.MISSING_KEY + inventory.TESTING_DOC]


def test_must_rank_a_fix_covering_more_repos_first_within_its_class() -> None:
    folder = run_folder.RunFolder()
    first, second = folder.repo(), folder.repo()
    folder.finding(first, inventory.CONSUMER_NAME, run_folder.doc_name(), generated.number())
    folder.finding(first, common.MISSING_DOC, inventory.TESTING_DOC)
    folder.finding(first, common.MISSING_DOC, inventory.ARCHITECTURE_DOC)
    folder.finding(second, common.MISSING_DOC, inventory.ARCHITECTURE_DOC)
    found = remedies.work_items(folder.run, run_folder.work_list_config(), folder.files, folder.ledger)
    assert [item.key for item in found] == [
        remedies.COUPLING_ENTRY,
        remedies.MISSING_KEY + inventory.ARCHITECTURE_DOC,
        remedies.MISSING_KEY + inventory.TESTING_DOC,
    ]


def test_must_make_one_item_per_fix_covering_every_repo_it_touches() -> None:
    folder = run_folder.RunFolder()
    first, second, doc = folder.repo(), folder.repo(), run_folder.doc_name()
    folder.finding(first, inventory.PRIVATE_DOC_REF, doc, generated.number(), private_doc_detail(doc))
    folder.finding(second, inventory.PRIVATE_DOC_REF, doc, generated.number(), private_doc_detail(doc))
    folder.receipt(first, PRIVATE_RECEIPT)
    folder.receipt(second, PRIVATE_RECEIPT)
    item = items_by_key(folder, run_folder.work_list_config())[private_key(doc)]
    assert item.repos == sorted([first, second])


def test_must_show_two_detectors_on_the_same_lines_as_one_row_listing_every_line() -> None:
    folder = run_folder.RunFolder()
    repo, doc, line, more = folder.repo(), run_folder.doc_name(), generated.number(), generated.number()
    extras = [line + more]
    extra = inventory.MORE_LINES.format(count=len(extras), numbers=inventory.NUMBER_SEPARATOR.join(map(str, extras)))
    folder.finding(repo, inventory.OUTSIDE_LINK, doc, line, private_doc_detail(doc) + extra)
    folder.finding(repo, inventory.PRIVATE_DOC_REF, doc, line, private_doc_detail(doc))
    folder.receipt(repo, PRIVATE_RECEIPT)
    item = items_by_key(folder, run_folder.work_list_config())[private_key(doc)]
    assert [found.where for found in item.rows] == [place(doc, line, line + more)]


def test_must_carry_each_findings_latest_verdict_and_evidence() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    finding = folder.finding(repo, inventory.DEAD_LINK, run_folder.doc_name(), generated.number())
    evidence = folder.verdict(repo, finding, findings_ledger.CONFIRMED)
    item = items_by_key(folder, run_folder.work_list_config())[inventory.DEAD_LINK]
    assert [(found.verdict, found.evidence) for found in item.rows] == [(findings_ledger.CONFIRMED, evidence)]


def test_control_a_finding_with_no_verdict_is_open() -> None:
    folder = run_folder.RunFolder()
    folder.finding(folder.repo(), inventory.DEAD_LINK, run_folder.doc_name(), generated.number())
    item = items_by_key(folder, run_folder.work_list_config())[inventory.DEAD_LINK]
    assert ([found.verdict for found in item.rows], item.open) == ([verdict_ledger.OPEN], True)


def test_must_close_an_item_whose_every_row_is_fixed() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    finding = folder.finding(repo, inventory.DEAD_LINK, run_folder.doc_name(), generated.number())
    folder.verdict(repo, finding, findings_ledger.FIXED)
    assert not items_by_key(folder, run_folder.work_list_config())[inventory.DEAD_LINK].open


def test_control_an_item_with_one_confirmed_row_stays_open() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    fixed = folder.finding(repo, inventory.DEAD_LINK, run_folder.doc_name(), generated.number())
    confirmed = folder.finding(repo, inventory.DEAD_LINK, run_folder.doc_name(), generated.number())
    folder.verdict(repo, fixed, findings_ledger.FIXED)
    folder.verdict(repo, confirmed, findings_ledger.CONFIRMED)
    assert items_by_key(folder, run_folder.work_list_config())[inventory.DEAD_LINK].open


def test_must_give_each_item_its_entrys_title_owner_and_action() -> None:
    folder = run_folder.RunFolder()
    config = run_folder.work_list_config()
    folder.finding(folder.repo(), inventory.HISTORY_NOT_SCANNED, inventory.REPO_ROOT, detail=generated.text())
    item = items_by_key(folder, config)[inventory.HISTORY_NOT_SCANNED]
    entry = config[remedies.ENTRIES][inventory.HISTORY_NOT_SCANNED]
    assert (item.title, item.owner, item.action) == (
        config[remedies.TITLES][inventory.HISTORY_NOT_SCANNED],
        remedies.AGENT,
        entry[remedies.ACTION],
    )


def test_must_name_the_parts_to_map_for_a_missing_architecture_md() -> None:
    folder = run_folder.RunFolder()
    repo, part = folder.repo(), generated.lowercase_token()
    folder.finding(repo, common.MISSING_DOC, inventory.ARCHITECTURE_DOC)
    folder.receipt(repo, {inventory.PARTS_KEY: [part]})
    item = items_by_key(folder, run_folder.work_list_config())[remedies.MISSING_KEY + inventory.ARCHITECTURE_DOC]
    assert [found.basis for found in item.rows] == [remedies.PARTS_BASIS.format(parts=listed(part))]


def test_must_list_a_doc_missing_the_sections_most_repos_share_with_what_it_lacks() -> None:
    folder = run_folder.RunFolder()
    sharing = [folder.repo() for _ in range(remedies.MIN_SHARING)]
    lacking = folder.repo()
    kept, shared = generated.lowercase_token(), generated.lowercase_token()
    share_sections(folder, sharing, [kept, shared])
    share_sections(folder, [lacking], [kept])
    item = items_by_key(folder, run_folder.work_list_config())[remedies.CONSISTENCY_KEY + inventory.TESTING_DOC]
    assert [(found.repo, found.basis) for found in item.rows] == [(lacking, remedies.LACKS.format(names=shared))]


def test_control_a_section_fewer_repos_than_the_minimum_share_is_no_shape() -> None:
    folder = run_folder.RunFolder()
    sharing = [folder.repo() for _ in range(generated.positive_below(remedies.MIN_SHARING))]
    kept, shared = generated.lowercase_token(), generated.lowercase_token()
    share_sections(folder, sharing, [kept, shared])
    share_sections(folder, [folder.repo()], [kept])
    assert remedies.CONSISTENCY_KEY + inventory.TESTING_DOC not in items_by_key(folder, run_folder.work_list_config())


def test_control_a_doc_outside_the_consistency_set_has_no_shape() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    folder.receipt(repo, {inventory.SECTIONS_KEY: {run_folder.doc_name(): [generated.lowercase_token()]}})
    assert remedies.doc_sections(folder.run, folder.manifest, folder.files) == {}
