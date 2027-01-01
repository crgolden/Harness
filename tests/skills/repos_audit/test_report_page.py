import argparse
import html
import json
import os

import pytest

from harness.shared import exit_codes, plain_words, report_page, run_manifest, verdict_ledger
from harness.skills.repos_audit import common, findings_ledger, inventory, remedies, report, repos_manifest, sync_repos
from harness.testing import generated
from tests import picks
from tests.skills.repos_audit import run_folder
from tests.words import drive

OPEN_TAG = "<"
CLOSE_TAG = ">"
HEAD = generated.text()


def page(folder: run_folder.RunFolder, config: dict[str, object] | None = None) -> str:
    folder.save()
    return report.render(folder.run, config or run_folder.work_list_config(), folder.files, folder.ledger, HEAD)


def work_list(text: str) -> str:
    return picks.second(picks.first(text.split(report.EVIDENCE)).split(report.WORK_LIST))


def tag() -> str:
    return OPEN_TAG + generated.lowercase_token() + CLOSE_TAG


def evidence_row(folder: run_folder.RunFolder, repo: str) -> str:
    place = folder.folder(repo)
    return report.evidence_row(picks.first(remedies.read_rows(place, folder.files)), folder.ledger.latest(place))


def options(folder: run_folder.RunFolder) -> tuple[argparse.Namespace, str]:
    out = os.path.join(folder.run, run_folder.doc_name())
    return report.parser().parse_args([folder.run, report.OUT_OPTION, out]), out


def test_must_lead_with_the_work_list_and_follow_with_the_evidence() -> None:
    text = page(run_folder.RunFolder())
    assert text.index(report.WORK_LIST) < text.index(report.EVIDENCE)


def test_must_open_the_page_with_the_shared_head() -> None:
    assert page(run_folder.RunFolder()).startswith(report_page.opening(report.TITLE, HEAD))


def test_must_put_a_secret_item_before_a_missing_doc() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    folder.finding(repo, common.MISSING_DOC, inventory.TESTING_DOC)
    folder.finding(repo, inventory.SECRET_PREFIX + inventory.TOKEN, run_folder.doc_name(), generated.number())
    work = work_list(page(folder))
    secret = remedies.SECRET_TITLE.format(kind=inventory.TOKEN)
    assert work.index(secret) < work.index(remedies.MISSING_TITLE.format(doc=inventory.TESTING_DOC))


def test_must_name_the_repos_test_projects_for_a_missing_testing_md() -> None:
    folder = run_folder.RunFolder()
    repo, tests = folder.repo(), generated.lowercase_token()
    folder.finding(repo, common.MISSING_DOC, inventory.TESTING_DOC)
    folder.receipt(repo, {inventory.SOURCES_KEY: {inventory.TESTS_ROLE: [tests]}})
    assert tests in work_list(page(folder))


def test_must_leave_a_fixed_item_off_the_work_list() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    finding = folder.finding(repo, inventory.DEAD_LINK, run_folder.doc_name(), generated.number())
    folder.verdict(repo, finding, findings_ledger.FIXED)
    assert report.NOTHING_OPEN in work_list(page(folder))


def test_must_escape_finding_text_the_work_list_renders() -> None:
    folder = run_folder.RunFolder()
    detail = tag()
    folder.finding(folder.repo(), inventory.DEAD_LINK, run_folder.doc_name(), generated.number(), detail)
    text = page(folder)
    assert (html.escape(detail) in work_list(text), detail in text) == (True, False)


def test_must_count_open_items_by_owner() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    operator_owned, agent_owned = [inventory.SECRET_PREFIX + inventory.TOKEN], [inventory.DEAD_LINK]
    folder.finding(repo, picks.first(operator_owned), run_folder.doc_name(), generated.number())
    folder.finding(repo, picks.first(agent_owned), run_folder.doc_name(), generated.number())
    text = page(folder)
    assert (
        html.escape(report.AGENT_PILL.format(count=len(agent_owned))) in text,
        html.escape(report.OPERATOR_PILL.format(count=len(operator_owned))) in text,
    ) == (True, True)


def test_must_show_each_findings_verdict_and_evidence_in_the_evidence_table() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    finding = folder.finding(repo, inventory.DEAD_LINK, run_folder.doc_name(), generated.number())
    evidence = folder.verdict(repo, finding, findings_ledger.CONFIRMED)
    found = evidence_row(folder, repo)
    assert (html.escape(evidence) in found, findings_ledger.CONFIRMED in found) == (True, True)


def test_control_a_finding_with_no_verdict_shows_open_in_the_evidence_table() -> None:
    folder = run_folder.RunFolder()
    repo = folder.repo()
    finding = folder.finding(repo, inventory.DEAD_LINK, run_folder.doc_name(), generated.number())
    found = evidence_row(folder, repo)
    assert (html.escape(finding) in found, verdict_ledger.OPEN in found) == (True, True)


def test_control_a_run_with_no_findings_says_so() -> None:
    folder = run_folder.RunFolder()
    folder.repo()
    assert report.NO_FINDINGS in page(folder)


def test_must_name_the_workspace_by_its_folder_never_the_path_above_it() -> None:
    folder = run_folder.RunFolder()
    above, name = generated.lowercase_token(), generated.lowercase_token()
    folder.manifest[common.WORKSPACE_KEY] = os.path.join(drive(), above, name)
    text = page(folder)
    assert (report.CODE.format(text=name) in text, above in text) == (True, False)


def test_control_a_run_with_no_workspace_says_none() -> None:
    assert report.CODE.format(text=html.escape(report.NO_WORKSPACE)) in page(run_folder.RunFolder())


def test_must_show_a_repos_sync_reason() -> None:
    folder = run_folder.RunFolder()
    repo, reason = folder.repo(), generated.text()
    folder.sync(repo, {sync_repos.STATE: generated.lowercase_token(), sync_repos.REASON: reason})
    assert report.sync_note(folder.run, picks.first(folder.rows), folder.files) == reason


def test_must_show_a_repos_sync_state_when_it_gives_no_reason() -> None:
    folder = run_folder.RunFolder()
    repo, state = folder.repo(), generated.lowercase_token()
    folder.sync(repo, {sync_repos.STATE: state, sync_repos.REASON: None})
    assert report.sync_note(folder.run, picks.first(folder.rows), folder.files) == state


def test_must_show_why_the_manifest_left_out_a_repo_with_no_sync() -> None:
    folder = run_folder.RunFolder()
    why = generated.text()
    folder.repo(**{repos_manifest.WHY_KEY: why})
    assert report.sync_note(folder.run, picks.first(folder.rows), folder.files) == why


def test_must_show_each_repos_mode_and_state_in_the_run_table() -> None:
    folder = run_folder.RunFolder()
    mode, state = generated.lowercase_token(), generated.lowercase_token()
    name = folder.repo(**{common.MODE_KEY: mode, run_manifest.STATE: state})
    expected = report.FLEET_ROW.format(name=name, mode=mode, state=state, sync=report.NOT_SYNCED)
    assert expected in page(folder)


def test_must_show_when_the_run_was_created() -> None:
    folder = run_folder.RunFolder()
    created = folder.created()
    assert created in page(folder)


def test_must_render_backticked_spans_as_code_and_escape_the_rest() -> None:
    first, code, last = generated.lowercase_token(), tag(), generated.lowercase_token()
    text = first + plain_words.SPACE + report.CODE_MARK + code + report.CODE_MARK + plain_words.SPACE + last
    expected = first + plain_words.SPACE + report.CODE.format(text=html.escape(code)) + plain_words.SPACE + last
    assert report.inline_code(text) == expected


def test_must_write_the_page_to_the_out_file_and_name_it() -> None:
    folder = run_folder.RunFolder()
    config = run_folder.work_list_config()
    folder.save()
    parsed, out = options(folder)
    found = report.run(parsed, json.dumps(config), run_folder.doc_name(), folder.files, folder.ledger, HEAD)
    assert (found, folder.files.read_text(out)) == (
        (exit_codes.SUCCEEDED, [report.REPORTED.format(path=out)]),
        report.render(folder.run, config, folder.files, folder.ledger, HEAD),
    )


def test_must_refuse_work_list_data_it_cannot_load_and_write_no_page() -> None:
    folder = run_folder.RunFolder()
    source = run_folder.doc_name()
    parsed, out = options(folder)
    found = report.run(parsed, json.dumps([generated.text()]), source, folder.files, folder.ledger, HEAD)
    assert (found, folder.files.exists(out)) == (
        (report.FAILURE, [remedies.NOT_AN_OBJECT.format(source=source)]),
        False,
    )


def test_must_refuse_a_command_line_with_no_page_to_write() -> None:
    parser = report.parser()
    arguments = [run_folder.RunFolder().run]
    with pytest.raises(SystemExit):
        parser.parse_args(arguments)
