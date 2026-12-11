import json
import os
import time
from typing import Any

import pytest

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.repos_audit import common, findings_ledger, inventory, repos_manifest, sync_repos
from harness.testing import generated
from tests import picks
from tests.fakes import Answer, FakeFiles, FakeGit, FakeProcesses, narrowed
from tests.words import drive

TAB = "\t"
SLASH = "/"
ASSIGN = " = "
TERMS_FILE = generated.extension()


def assigned(name: str, value: str) -> str:
    return name + ASSIGN + plain_words.APOSTROPHE + value + plain_words.APOSTROPHE


def lan_address() -> str:
    return inventory.HOME_NETWORK_PREFIX + generated.OCTET_JOIN.join((generated.octet(), generated.octet()))


def password_line(password_word: str = picks.first(inventory.PASSWORD_WORDS)) -> str:
    name = password_word
    return assigned(name, generated.hex_token(inventory.PASSWORD_LENGTH))


class Checkout:
    def __init__(self, mode: str = common.PUBLIC) -> None:
        root = drive()
        self.files = FakeFiles()
        self.run = os.path.join(root, generated.lowercase_token())
        self.workspace = os.path.join(root, generated.lowercase_token())
        self.name = generated.repo_name()
        self.path = os.path.join(self.workspace, self.name)
        self.mode = mode
        self.texts: dict[str, str] = {}
        self.siblings: list[str] = []
        self.head = generated.hex_token()
        self.synced_head: str | None = self.head
        self.sync_state = sync_repos.SYNCED
        self.sync_reason: str | None = None
        self.origin: str | None = generated.lowercase_token()
        self.alerts: Answer = (exit_codes.SUCCEEDED, generated.blank(), generated.blank())
        self.locations: dict[str, Answer] = {}
        self.scanner: str | None = None
        self.leaks = "[]"
        self.scanned: Answer = (exit_codes.SUCCEEDED, generated.blank(), generated.blank())
        self.runs = FakeProcesses(self.answer_runs)
        self.moment = time.gmtime(generated.number())
        self.audit = common.Audit(self.files, FakeGit(self.answer_git), self.runs, lambda: self.moment, root)
        self.private: inventory.PrivateDocs | None = inventory.PrivateDocs(
            generated.uppercase_token(), generated.uppercase_token()
        )

    def github(self) -> tuple[str, str]:
        owner, name = generated.lowercase_token(), generated.lowercase_token()
        self.origin = generated.url(inventory.GITHUB_HOST, owner, name)
        return owner, name

    def answer_git(self, checkout: str | None, arguments: tuple[str, ...]) -> Answer:
        command = arguments[len(common.QUOTE_PATH) :]
        if command == common.LS_FILES:
            return exit_codes.SUCCEEDED, common.NUL.join(sorted(self.texts)) + common.NUL, generated.blank()
        if command == repos_manifest.REMOTE_URL:
            return (
                (exit_codes.SUCCEEDED, self.origin + text_lines.LINE_END, generated.blank())
                if self.origin
                else (exit_codes.FAILED, generated.blank(), generated.text())
            )
        if command == sync_repos.HEAD_COMMIT:
            return exit_codes.SUCCEEDED, self.head + text_lines.LINE_END, generated.blank()
        raise AssertionError(command)

    def answer_runs(self, arguments: list[str]) -> Answer:
        if picks.first(arguments) == self.scanner:
            report = picks.second(arguments[arguments.index(picks.last(inventory.GITLEAKS_OPTIONS)) :])
            self.files.write_text(report, self.leaks)
            return self.scanned
        place = arguments[len(inventory.GH_API) :]
        target = picks.second(place) if picks.first(place) == inventory.PAGINATE else picks.first(place)
        return self.locations.get(target, self.alerts)

    def save(self) -> None:
        rows = [{common.NAME_KEY: self.name, common.PATH_KEY: self.path, common.MODE_KEY: self.mode}]
        rows += [
            {
                common.NAME_KEY: sibling,
                common.PATH_KEY: os.path.join(self.workspace, sibling),
                common.MODE_KEY: self.mode,
            }
            for sibling in self.siblings
        ]
        data = {common.WORKSPACE_KEY: self.workspace, common.ROWS_KEY: rows}
        common.save_json(os.path.join(self.run, common.MANIFEST_JSON), data, self.files)
        for rel, text in self.texts.items():
            self.files.write_text(os.path.join(self.path, rel), text)
        if self.synced_head is not None:
            sync = {
                sync_repos.STATE: self.sync_state,
                sync_repos.REASON: self.sync_reason,
                sync_repos.HEAD: self.synced_head,
            }
            folder = common.repo_dir(self.run, self.name, self.files)
            common.save_json(os.path.join(folder, common.SYNC_JSON), sync, self.files)

    def inventory(self, *extra: str, names: list[str] | None = None) -> tuple[int, list[str]]:
        self.save()
        arguments = [inventory.RUN_OPTION, self.run, inventory.NO_TERMS_OPTION, *extra, *(names or [self.name])]
        options = inventory.parser().parse_args(arguments)
        options.gitleaks = options.gitleaks or self.scanner
        options.private_docs = self.private
        return inventory.run(options, self.audit)

    def folder(self) -> str:
        return os.path.join(self.run, common.REPOS, self.name)

    def receipt(self) -> dict[str, Any]:
        return narrowed(common.load_json(os.path.join(self.folder(), findings_ledger.INVENTORY_JSON), self.files), dict)

    def kinds(self) -> set[str]:
        return set(self.receipt()[inventory.COUNTS_KEY])

    def rows(self) -> list[dict[str, str]]:
        text = self.files.read_text(os.path.join(self.folder(), findings_ledger.FINDINGS_TSV))
        _, *lines = text.splitlines()
        return [
            dict(zip(findings_ledger.FINDINGS_COLUMNS, line.split(findings_ledger.COLUMN_SEPARATOR), strict=True))
            for line in lines
        ]

    def of_kind(self, kind: str) -> list[dict[str, str]]:
        return [row for row in self.rows() if row[findings_ledger.KIND_COLUMN] == kind]


def unavailable_details(checkout: Checkout) -> list[str]:
    rows = checkout.of_kind(inventory.SECRET_SCAN_UNAVAILABLE)
    return [detail for row in rows for detail in row[findings_ledger.DETAIL_COLUMN].split(inventory.DETAIL_JOIN)]


def placed(row: dict[str, str]) -> tuple[str, str, str]:
    return row[findings_ledger.FILE_COLUMN], row[findings_ledger.LINE_COLUMN], row[findings_ledger.DETAIL_COLUMN]


def test_must_summarize_the_findings_it_wrote_with_a_count_line_per_kind() -> None:
    checkout = Checkout()
    code, lines = checkout.inventory()
    count = len(checkout.rows())
    definitive = len([row for row in checkout.rows() if row[findings_ledger.SEVERITY_COLUMN] == common.DEFINITIVE])
    path = os.path.join(checkout.folder(), findings_ledger.FINDINGS_TSV)
    summary = inventory.SUMMARY.format(name=checkout.name, count=count, definitive=definitive, path=path)
    assert (code, picks.first(lines)) == (exit_codes.SUCCEEDED, summary)


def test_must_say_on_a_line_that_no_docs_folder_reference_was_judged_when_none_is_configured() -> None:
    checkout = Checkout()
    checkout.private = None
    _, lines = checkout.inventory()
    assert picks.last(lines) == inventory.PRIVATE_DOCS_UNJUDGED.format(name=checkout.name)


def test_control_a_configured_docs_folder_prints_no_unjudged_line() -> None:
    checkout = Checkout()
    _, lines = checkout.inventory()
    assert inventory.PRIVATE_DOCS_UNJUDGED.format(name=checkout.name) not in lines


def test_control_an_isolation_repo_with_no_docs_folder_prints_no_unjudged_line() -> None:
    checkout = Checkout(common.ISOLATION)
    checkout.private = None
    _, lines = checkout.inventory()
    assert inventory.PRIVATE_DOCS_UNJUDGED.format(name=checkout.name) not in lines


def test_must_record_the_private_docs_it_judged_in_the_receipt() -> None:
    checkout = Checkout()
    private = inventory.PrivateDocs(generated.uppercase_token(), generated.uppercase_token())
    checkout.private = private
    checkout.inventory()
    assert checkout.receipt()[inventory.PRIVATE_DOCS_KEY] == inventory.private_docs_record(private)


def test_must_hold_a_public_repo_to_the_doc_criteria() -> None:
    checkout = Checkout()
    checkout.inventory()
    assert common.MISSING_DOC in checkout.kinds()


def test_control_an_isolation_repo_is_never_held_to_the_doc_criteria() -> None:
    checkout = Checkout(common.ISOLATION)
    checkout.inventory()
    assert common.MISSING_DOC not in checkout.kinds()


def test_must_report_a_secret_in_an_isolation_repo() -> None:
    checkout = Checkout(common.ISOLATION)
    checkout.texts[generated.file_name(workspace_names.MARKDOWN_SUFFIX)] = password_line() + text_lines.LINE_END
    checkout.inventory()
    assert inventory.SECRET_PREFIX + inventory.PASSWORD_LITERAL in checkout.kinds()


def test_control_an_isolation_repo_may_hold_a_private_marker() -> None:
    checkout = Checkout(common.ISOLATION)
    checkout.texts[generated.file_name(workspace_names.MARKDOWN_SUFFIX)] = lan_address() + text_lines.LINE_END
    checkout.inventory()
    assert inventory.PRIVATE_PREFIX + inventory.LAN_ADDRESS not in checkout.kinds()


def test_must_report_a_private_marker_in_a_public_repo() -> None:
    checkout = Checkout()
    checkout.texts[generated.file_name(workspace_names.MARKDOWN_SUFFIX)] = lan_address() + text_lines.LINE_END
    checkout.inventory()
    assert inventory.PRIVATE_PREFIX + inventory.LAN_ADDRESS in checkout.kinds()


def test_must_judge_every_repo_for_isolation_against_its_siblings() -> None:
    checkout = Checkout(common.ISOLATION)
    sibling = generated.repo_name()
    checkout.siblings.append(sibling)
    line = inventory.PARENT + inventory.BACKSLASH + sibling + inventory.BACKSLASH
    checkout.texts[generated.file_name(workspace_names.MARKDOWN_SUFFIX)] = line + text_lines.LINE_END
    checkout.inventory()
    assert inventory.CONSUMER_PATH in checkout.kinds()


def test_must_record_the_siblings_left_unchecked_in_the_receipt() -> None:
    checkout = Checkout(common.ISOLATION)
    sibling = generated.repo_name()
    checkout.siblings.append(sibling)
    checkout.texts[sibling + SLASH + generated.file_name(workspace_names.MARKDOWN_SUFFIX)] = generated.text()
    checkout.inventory()
    assert checkout.receipt()[inventory.UNCHECKED_KEY] == [sibling]


def test_must_stamp_the_receipt_with_the_head_mode_time_and_doc_digests() -> None:
    checkout = Checkout(common.ISOLATION)
    rel = generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    checkout.texts[rel] = generated.text()
    checkout.inventory()
    receipt = checkout.receipt()
    expected = (
        checkout.name,
        common.ISOLATION,
        time.strftime(common.STAMP, checkout.moment),
        checkout.head,
        len(checkout.texts),
    )
    keys = (inventory.REPO_KEY, common.MODE_KEY, inventory.AT_KEY, inventory.HEAD_KEY, inventory.FILES_KEY)
    assert (tuple(receipt[key] for key in keys), list(receipt[common.DOCS_KEY])) == (expected, [rel])


def test_must_record_each_findings_content_hash_by_its_id() -> None:
    checkout = Checkout()
    checkout.inventory()
    ids = [row[findings_ledger.ID_COLUMN] for row in checkout.rows()]
    assert sorted(checkout.receipt()[findings_ledger.CONTENT_KEY]) == sorted(ids)


def test_must_write_the_public_receipts_doc_facts() -> None:
    checkout = Checkout()
    checkout.inventory()
    keys = {inventory.UI_KEY, inventory.REQUIRED_KEY, inventory.PRESENT_KEY, inventory.SOURCES_KEY}
    keys |= {inventory.PARTS_KEY, inventory.SECTIONS_KEY, inventory.GENERATORS_KEY}
    assert keys <= set(checkout.receipt())


def test_must_refuse_a_repo_the_manifest_excludes() -> None:
    checkout = Checkout(common.EXCLUDED)
    assert checkout.inventory() == (
        inventory.REFUSED_EXIT,
        [inventory.NOT_AUDITED.format(name=checkout.name)],
    )


def test_must_refuse_a_repo_the_manifest_does_not_name() -> None:
    checkout = Checkout()
    unknown = generated.repo_name()
    assert checkout.inventory(names=[unknown]) == (inventory.REFUSED_EXIT, [inventory.NOT_AUDITED.format(name=unknown)])


def test_must_refuse_a_repo_with_no_sync() -> None:
    checkout = Checkout()
    checkout.synced_head = None
    stale = inventory.NOT_LATEST.format(name=checkout.name, stale=inventory.NO_SYNC)
    assert checkout.inventory() == (inventory.REFUSED_EXIT, [stale])


def test_must_refuse_a_repo_whose_sync_was_not_current() -> None:
    checkout = Checkout()
    checkout.sync_state, checkout.sync_reason = generated.lowercase_token(), generated.text()
    reason = inventory.SYNC_NOT_CURRENT.format(state=checkout.sync_state, reason=checkout.sync_reason)
    stale = inventory.NOT_LATEST.format(name=checkout.name, stale=reason)
    assert checkout.inventory() == (inventory.REFUSED_EXIT, [stale])


def test_must_refuse_a_repo_whose_head_moved_after_its_sync() -> None:
    checkout = Checkout()
    checkout.synced_head = generated.hex_token()
    stale = inventory.NOT_LATEST.format(name=checkout.name, stale=inventory.HEAD_MOVED)
    assert checkout.inventory() == (inventory.REFUSED_EXIT, [stale])


def test_must_inventory_a_stale_checkout_when_asked_and_stamp_why() -> None:
    checkout = Checkout()
    checkout.synced_head = None
    code, _ = checkout.inventory(inventory.UNSYNCED_OPTION)
    assert (code, checkout.receipt()[common.UNSYNCED_KEY]) == (exit_codes.SUCCEEDED, inventory.NO_SYNC)


def test_must_keep_the_lines_of_repos_inventoried_before_a_refusal() -> None:
    checkout = Checkout()
    unknown = generated.repo_name()
    code, lines = checkout.inventory(names=[checkout.name, unknown])
    refusal = inventory.NOT_AUDITED.format(name=unknown)
    assert (code, picks.first(lines).startswith(checkout.name), picks.last(lines)) == (
        inventory.REFUSED_EXIT,
        True,
        refusal,
    )


def test_must_redact_the_private_terms_a_file_names() -> None:
    checkout = Checkout()
    term = generated.lowercase_token()
    terms = os.path.join(checkout.run, generated.file_name(TERMS_FILE))
    checkout.files.write_text(terms, term + text_lines.LINE_END)
    checkout.texts[generated.file_name(workspace_names.MARKDOWN_SUFFIX)] = (
        generated.text() + " " + term + text_lines.LINE_END
    )
    checkout.save()
    arguments = [inventory.RUN_OPTION, checkout.run, inventory.TERMS_OPTION, terms, checkout.name]
    inventory.run(inventory.parser().parse_args(arguments), checkout.audit)
    assert inventory.PRIVATE_TERM in checkout.kinds()


def test_must_say_secret_scanning_is_unavailable_for_an_origin_that_is_not_github() -> None:
    checkout = Checkout()
    checkout.inventory()
    assert [row[findings_ledger.DETAIL_COLUMN] for row in checkout.of_kind(inventory.SECRET_SCAN_UNAVAILABLE)] == [
        inventory.NOT_GITHUB
    ]


def test_must_report_each_open_alert_at_every_place_github_located_it() -> None:
    checkout = Checkout()
    owner, name = checkout.github()
    number, kind = str(generated.number()), generated.lowercase_token()
    checkout.alerts = (exit_codes.SUCCEEDED, number + TAB + kind + text_lines.LINE_END, generated.blank())
    rel, line = generated.file_name(workspace_names.MARKDOWN_SUFFIX), generated.number()
    located = inventory.LOCATIONS_PATH.format(repo=inventory.GITHUB_REPO.format(owner=owner, name=name), number=number)
    checkout.locations[located] = (exit_codes.SUCCEEDED, rel + TAB + str(line) + text_lines.LINE_END, generated.blank())
    checkout.inventory()
    alert = inventory.ALERT.format(number=number, kind=kind)
    assert [placed(row) for row in checkout.of_kind(inventory.GITHUB_ALERT)] == [(rel, str(line), alert)]


def test_must_place_an_alert_github_located_nowhere_in_the_history() -> None:
    checkout = Checkout()
    owner, name = checkout.github()
    number = str(generated.number())
    checkout.alerts = (
        exit_codes.SUCCEEDED,
        number + TAB + generated.lowercase_token() + text_lines.LINE_END,
        generated.blank(),
    )
    located = inventory.LOCATIONS_PATH.format(repo=inventory.GITHUB_REPO.format(owner=owner, name=name), number=number)
    checkout.locations[located] = (exit_codes.SUCCEEDED, generated.blank(), generated.blank())
    checkout.inventory()
    assert [row[findings_ledger.FILE_COLUMN] for row in checkout.of_kind(inventory.GITHUB_ALERT)] == [
        inventory.HISTORY_PLACE
    ]


def test_must_report_an_alert_whose_locations_failed_and_the_failure() -> None:
    checkout = Checkout()
    owner, name = checkout.github()
    number, kind = str(generated.number()), generated.lowercase_token()
    checkout.alerts = (exit_codes.SUCCEEDED, number + TAB + kind + text_lines.LINE_END, generated.blank())
    located = inventory.LOCATIONS_PATH.format(repo=inventory.GITHUB_REPO.format(owner=owner, name=name), number=number)
    error = generated.text()
    checkout.locations[located] = (exit_codes.FAILED, generated.blank(), error)
    checkout.inventory()
    failed = inventory.LOCATIONS_FAILED.format(number=number, kind=kind, said=error)
    alerts = [row[findings_ledger.FILE_COLUMN] for row in checkout.of_kind(inventory.GITHUB_ALERT)]
    unavailable = [row[findings_ledger.DETAIL_COLUMN] for row in checkout.of_kind(inventory.SECRET_SCAN_UNAVAILABLE)]
    assert (alerts, unavailable) == ([inventory.UNREAD_LOCATION], [failed])


def test_must_report_secret_scanning_turned_off_as_definitive() -> None:
    checkout = Checkout()
    checkout.github()
    error = generated.text() + " " + inventory.DISABLED_SIGN
    checkout.alerts = (exit_codes.FAILED, generated.blank(), error)
    checkout.inventory()
    assert [row[findings_ledger.SEVERITY_COLUMN] for row in checkout.of_kind(inventory.SECRET_SCANNING_DISABLED)] == [
        common.DEFINITIVE
    ]


def test_control_any_other_failed_alert_listing_is_an_advisory_unavailable_scan() -> None:
    checkout = Checkout()
    checkout.github()
    error = generated.text()
    checkout.alerts = (exit_codes.FAILED, generated.blank(), error)
    checkout.inventory()
    details = [row[findings_ledger.DETAIL_COLUMN] for row in checkout.of_kind(inventory.SECRET_SCAN_UNAVAILABLE)]
    assert details == [inventory.ALERTS_FAILED.format(said=error)]


def test_must_say_the_history_was_not_scanned_with_no_gitleaks() -> None:
    checkout = Checkout()
    checkout.inventory()
    assert inventory.HISTORY_NOT_SCANNED in checkout.kinds()


def test_must_report_each_leak_gitleaks_found_in_the_history() -> None:
    checkout = Checkout()
    checkout.scanner = generated.lowercase_token()
    rel, line = generated.file_name(workspace_names.MARKDOWN_SUFFIX), generated.number()
    rule, commit, fingerprint = generated.lowercase_token(), generated.hex_token(), generated.lowercase_token()
    leak = {
        inventory.LEAK_FILE: rel,
        inventory.LEAK_LINE: line,
        inventory.LEAK_RULE: rule,
        inventory.LEAK_COMMIT: commit,
        inventory.LEAK_FINGERPRINT: fingerprint,
    }
    checkout.leaks = json.dumps([leak])
    checkout.inventory()
    detail = inventory.LEAK.format(rule=rule, commit=commit[: inventory.COMMIT_LIMIT], fingerprint=fingerprint)
    assert [placed(row) for row in checkout.of_kind(inventory.HISTORY_SECRET)] == [(rel, str(line), detail)]


def test_must_delete_the_gitleaks_report_once_it_is_read() -> None:
    checkout = Checkout()
    checkout.scanner = generated.lowercase_token()
    checkout.inventory()
    scanned = [arguments for arguments, _ in checkout.runs.calls if picks.first(arguments) == checkout.scanner]
    report = picks.second(picks.first(scanned)[picks.first(scanned).index(picks.last(inventory.GITLEAKS_OPTIONS)) :])
    assert not checkout.files.exists(report)


def test_must_report_a_gitleaks_run_that_failed() -> None:
    checkout = Checkout()
    checkout.scanner = generated.lowercase_token()
    error = generated.text()
    checkout.scanned = (exit_codes.FAILED, generated.blank(), error)
    checkout.inventory()
    assert unavailable_details(checkout) == [inventory.NOT_GITHUB, inventory.GITLEAKS_FAILED.format(said=error)]


def test_must_report_a_gitleaks_report_that_is_no_list() -> None:
    checkout = Checkout()
    checkout.scanner = generated.lowercase_token()
    checkout.leaks = json.dumps({generated.lowercase_token(): generated.lowercase_token()})
    checkout.inventory()
    assert unavailable_details(checkout) == [
        inventory.NOT_GITHUB,
        inventory.NO_REPORT.format(error=inventory.NOT_A_LIST),
    ]


def test_must_refuse_a_command_line_with_no_private_terms_choice() -> None:
    parser = inventory.parser()
    arguments = [inventory.RUN_OPTION, generated.lowercase_token(), generated.repo_name()]
    with pytest.raises(SystemExit):
        parser.parse_args(arguments)


def test_must_refuse_a_command_line_with_both_private_terms_choices() -> None:
    arguments = [inventory.RUN_OPTION, generated.lowercase_token(), inventory.NO_TERMS_OPTION]
    arguments += [inventory.TERMS_OPTION, generated.file_name(TERMS_FILE), generated.repo_name()]
    parser = inventory.parser()
    with pytest.raises(SystemExit):
        parser.parse_args(arguments)
