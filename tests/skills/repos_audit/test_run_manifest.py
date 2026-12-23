import argparse
import hashlib
import os
import time
from collections.abc import Sequence
from typing import Any

import pytest

from harness.shared import (
    allowed_paths,
    exit_codes,
    plain_words,
    run_manifest,
    session_home,
    text_lines,
    verdict_ledger,
    workspace_names,
)
from harness.skills.repos_audit import common, findings_ledger, inventory, repos_manifest, sync_repos
from harness.testing import generated
from tests import picks
from tests.fakes import Answer, FakeFiles, FakeGit, FakeProcesses
from tests.words import drive

TAB = "\t"
GIT_FAILURE = generated.number()
PARENT = ".."
LINE_MARK = ":"


def counted(ahead: Sequence[str], behind: Sequence[str]) -> Answer:
    return exit_codes.SUCCEEDED, TAB.join([str(len(ahead)), str(len(behind))]) + text_lines.LINE_END, generated.blank()


def markdown_files() -> list[str]:
    return [generated.file_name(workspace_names.MARKDOWN_SUFFIX) for _ in range(generated.count())]


def proof() -> str:
    return generated.file_name(workspace_names.MARKDOWN_SUFFIX) + LINE_MARK + str(generated.number())


class Workspace:
    def __init__(self) -> None:
        root = drive()
        self.workspace = os.path.join(root, generated.lowercase_token())
        self.run = os.path.join(root, generated.lowercase_token())
        self.files = FakeFiles()
        self.files.make_dirs(self.workspace)
        self.tracked: dict[str, list[str]] = {}
        self.origins: dict[str, str] = {}
        self.shown: dict[str, Answer] = {}
        self.unlistable: dict[str, str] = {}
        self.default, self.head = generated.lowercase_token(), generated.hex_token()
        self.counts: Answer = counted([], [])
        self.git = FakeGit(self.answer_git)
        self.runs = FakeProcesses(self.answer_gh)
        self.moment = time.gmtime(generated.number())
        self.audit = common.Audit(self.files, self.git, self.runs, lambda: self.moment, root)

    def repo(self, docs: list[str] | None = None, seen: str = repos_manifest.SHOWN_PUBLIC) -> str:
        name = generated.repo_name()
        path = os.path.join(self.workspace, name)
        self.files.make_dirs(os.path.join(path, session_home.DOT_GIT))
        self.tracked[path] = docs or [generated.file_name(workspace_names.MARKDOWN_SUFFIX)]
        for rel in self.tracked[path]:
            self.files.write_text(os.path.join(path, rel), generated.text())
        url = generated.lowercase_token()
        self.origins[path] = url
        self.shown[url] = (exit_codes.SUCCEEDED, seen.lower() + text_lines.LINE_END, generated.blank())
        return name

    def path(self, name: str) -> str:
        return os.path.join(self.workspace, name)

    def answer_git(self, checkout: str | None, arguments: tuple[str, ...]) -> Answer:
        command = arguments[len(common.QUOTE_PATH) :]
        path = checkout or self.workspace
        if command == repos_manifest.REMOTE_URL:
            url = self.origins.get(path)
            return (
                (exit_codes.SUCCEEDED, url + text_lines.LINE_END, generated.blank())
                if url
                else (GIT_FAILURE, generated.blank(), generated.text())
            )
        if command == common.LS_FILES:
            if path in self.unlistable:
                return GIT_FAILURE, generated.blank(), self.unlistable[path]
            return exit_codes.SUCCEEDED, common.NUL.join(self.tracked[path]) + common.NUL, generated.blank()
        if command[: len(sync_repos.REV_LIST)] == sync_repos.REV_LIST:
            return self.counts
        symref = sync_repos.SYMREF_PREFIX + self.default + sync_repos.SYMREF_SUFFIX
        answers: dict[tuple[str, ...], Answer] = {
            sync_repos.FETCH: (exit_codes.SUCCEEDED, generated.blank(), generated.blank()),
            sync_repos.LS_REMOTE: (exit_codes.SUCCEEDED, symref + text_lines.LINE_END, generated.blank()),
            sync_repos.BRANCH_NAME: (exit_codes.SUCCEEDED, self.default + text_lines.LINE_END, generated.blank()),
            sync_repos.HEAD_COMMIT: (exit_codes.SUCCEEDED, self.head + text_lines.LINE_END, generated.blank()),
            sync_repos.STATUS: (exit_codes.SUCCEEDED, generated.blank(), generated.blank()),
        }
        return answers[command]

    def answer_gh(self, arguments: list[str]) -> Answer:
        return self.shown[arguments[len(repos_manifest.GH_VIEW)]]

    def init(self, wanted: list[str] | None = None) -> list[str]:
        return repos_manifest.init(self.workspace, self.run, wanted or [], self.audit)

    def rows(self) -> dict[str, dict[str, object]]:
        data = repos_manifest.load(self.run, self.audit)
        return {row[common.NAME_KEY]: row for row in data[common.ROWS_KEY]}

    def names(self) -> list[str]:
        return list(self.rows())

    def transition(self, name: str, target: str) -> list[str]:
        return repos_manifest.transition(self.run, name, target, self.audit)

    def folder(self, name: str) -> str:
        return os.path.join(self.run, common.REPOS, name)


def test_must_discover_every_checkout_under_the_workspace_and_no_loose_folder() -> None:
    workspace = Workspace()
    first, second = workspace.repo(), workspace.repo()
    workspace.files.make_dirs(os.path.join(workspace.workspace, generated.lowercase_token()))
    workspace.init()
    assert sorted(workspace.names()) == sorted([first, second])


def test_must_hold_a_public_repo_to_every_criterion() -> None:
    workspace = Workspace()
    name = workspace.repo()
    workspace.init()
    row = workspace.rows()[name]
    assert (row[common.MODE_KEY], row[repos_manifest.WHY_KEY]) == (common.PUBLIC, None)


def test_must_audit_a_private_repo_for_isolation() -> None:
    workspace = Workspace()
    seen = generated.uppercase_token()
    name = workspace.repo(seen=seen)
    workspace.init()
    row = workspace.rows()[name]
    assert (row[common.MODE_KEY], row[repos_manifest.WHY_KEY]) == (
        common.ISOLATION,
        repos_manifest.ISOLATION_WHY.format(seen=seen),
    )


def test_must_hold_a_repo_github_will_not_name_to_every_criterion() -> None:
    workspace = Workspace()
    name = workspace.repo()
    error = generated.text()
    workspace.shown[workspace.origins[workspace.path(name)]] = (GIT_FAILURE, generated.blank(), error)
    workspace.init()
    row = workspace.rows()[name]
    reason = repos_manifest.GH_FAILED.format(error=error)
    assert (row[common.MODE_KEY], row[repos_manifest.WHY_KEY]) == (
        common.PUBLIC,
        repos_manifest.UNKNOWN_WHY.format(reason=reason),
    )


def test_must_order_the_smallest_repo_first() -> None:
    workspace = Workspace()
    big = workspace.repo(docs=markdown_files())
    small = workspace.repo()
    workspace.init()
    assert workspace.names() == [small, big]


def test_must_list_only_the_wanted_repos() -> None:
    workspace = Workspace()
    wanted = workspace.repo()
    workspace.repo()
    workspace.init([wanted])
    assert workspace.names() == [wanted]


def test_must_exclude_a_repo_whose_files_git_cannot_list() -> None:
    workspace = Workspace()
    name = workspace.repo()
    error = generated.text()
    workspace.unlistable[workspace.path(name)] = error
    workspace.init()
    row = workspace.rows()[name]
    why = common.GIT_FAILED.format(
        command=plain_words.SPACE.join(common.LS_FILES), path=workspace.path(name), error=error
    )
    assert (row[common.MODE_KEY], row[run_manifest.STATE], row[repos_manifest.WHY_KEY]) == (
        common.EXCLUDED,
        common.EXCLUDED,
        why[: repos_manifest.ERROR_LIMIT],
    )


def test_must_order_an_excluded_repo_last_whatever_its_size() -> None:
    workspace = Workspace()
    excluded = workspace.repo()
    kept = workspace.repo(docs=markdown_files())
    workspace.unlistable[workspace.path(excluded)] = generated.text()
    workspace.init()
    assert workspace.names() == [kept, excluded]


def test_must_refuse_to_write_an_empty_manifest() -> None:
    workspace = Workspace()
    with pytest.raises(run_manifest.Refused) as refused:
        workspace.init()
    assert str(refused.value) == repos_manifest.EMPTY.format(workspace=workspace.workspace)


def test_must_stamp_the_manifest_with_the_clock() -> None:
    workspace = Workspace()
    workspace.repo()
    workspace.init()
    data = repos_manifest.load(workspace.run, workspace.audit)
    assert data[repos_manifest.CREATED_KEY] == time.strftime(common.STAMP, workspace.moment)


def visibility_of(workspace: Workspace, answer: Answer) -> tuple[str, str | None]:
    name = workspace.repo()
    workspace.shown[workspace.origins[workspace.path(name)]] = answer
    return repos_manifest.visibility(workspace.audit, workspace.path(name))


def test_must_read_the_visibility_gh_names_for_the_origin() -> None:
    workspace = Workspace()
    seen = generated.lowercase_token()
    assert visibility_of(workspace, (exit_codes.SUCCEEDED, seen + text_lines.LINE_END, generated.blank())) == (
        seen.upper(),
        None,
    )


def test_must_ask_gh_about_the_repos_own_origin() -> None:
    workspace = Workspace()
    name = workspace.repo()
    repos_manifest.visibility(workspace.audit, workspace.path(name))
    origin = workspace.origins[workspace.path(name)]
    assert picks.first(picks.first(workspace.runs.calls)) == [
        *repos_manifest.GH_VIEW,
        origin,
        *repos_manifest.GH_VISIBILITY,
    ]


def test_must_read_visibility_unknown_when_gh_prints_nothing() -> None:
    assert visibility_of(Workspace(), (exit_codes.SUCCEEDED, text_lines.LINE_END, generated.blank())) == (
        repos_manifest.UNKNOWN,
        None,
    )


def test_must_read_visibility_unknown_when_gh_never_finished() -> None:
    error = generated.text()
    expected = (repos_manifest.UNKNOWN, repos_manifest.GH_FAILED.format(error=error))
    assert visibility_of(Workspace(), (None, generated.blank(), error)) == expected


def test_must_name_gh_output_when_it_failed_with_no_error() -> None:
    said = generated.text()
    expected = (repos_manifest.UNKNOWN, repos_manifest.GH_FAILED.format(error=said))
    assert visibility_of(Workspace(), (GIT_FAILURE, said, generated.blank())) == expected


def test_must_cut_a_long_gh_error_to_its_limit() -> None:
    error = generated.lowercase_token(repos_manifest.ERROR_LIMIT + generated.number())
    expected = (repos_manifest.UNKNOWN, repos_manifest.GH_FAILED.format(error=error[: repos_manifest.ERROR_LIMIT]))
    assert visibility_of(Workspace(), (GIT_FAILURE, generated.blank(), error)) == expected


def test_control_must_read_visibility_unknown_without_an_origin() -> None:
    workspace = Workspace()
    name = workspace.repo()
    del workspace.origins[workspace.path(name)]
    assert repos_manifest.visibility(workspace.audit, workspace.path(name)) == (
        repos_manifest.UNKNOWN,
        repos_manifest.NO_ORIGIN,
    )


def test_must_digest_only_the_markdown_files_by_their_bytes() -> None:
    workspace = Workspace()
    name = workspace.repo()
    path = workspace.path(name)
    other = generated.file_name(os.extsep + generated.lowercase_token())
    workspace.files.write_text(os.path.join(path, other), generated.text())
    workspace.tracked[path].append(other)
    doc = picks.first(workspace.tracked[path])
    digest = hashlib.sha256(workspace.files.read_bytes(os.path.join(path, doc))).hexdigest()
    assert repos_manifest.doc_digests(workspace.audit, path) == {doc: digest}


def test_must_refuse_starting_an_excluded_repo() -> None:
    workspace = Workspace()
    name = workspace.repo()
    error = generated.text()
    workspace.unlistable[workspace.path(name)] = error
    workspace.init()
    why = workspace.rows()[name][repos_manifest.WHY_KEY]
    with pytest.raises(run_manifest.Refused) as refused:
        workspace.transition(name, repos_manifest.START)
    assert str(refused.value) == repos_manifest.EXCLUDED_REFUSAL.format(name=name, why=why)


def test_must_refuse_starting_a_repo_its_sync_skipped() -> None:
    workspace = Workspace()
    name = workspace.repo()
    workspace.init()
    ahead = [generated.hex_token() for _ in range(generated.count())]
    workspace.counts = counted(ahead, [])
    reason = sync_repos.LOCAL_COMMITS.format(ahead=len(ahead), default=workspace.default)
    with pytest.raises(run_manifest.Refused) as refused:
        workspace.transition(name, repos_manifest.START)
    assert str(refused.value) == repos_manifest.NOT_CURRENT.format(name=name, reason=reason)


def test_must_start_a_synced_repo_and_keep_its_sync_beside_it() -> None:
    workspace = Workspace()
    name = workspace.repo()
    workspace.init()
    lines = workspace.transition(name, repos_manifest.START)
    sync = common.load_json(os.path.join(workspace.folder(name), common.SYNC_JSON), workspace.files)
    assert (lines, workspace.rows()[name][run_manifest.STATE], sync[sync_repos.STATE]) == (
        [run_manifest.MOVED.format(name=name, target=repos_manifest.START)],
        repos_manifest.START,
        sync_repos.UP_TO_DATE,
    )


def test_must_stamp_a_transition_with_the_clock() -> None:
    workspace = Workspace()
    name = workspace.repo()
    workspace.init()
    workspace.transition(name, repos_manifest.START)
    stamped = workspace.rows()[name][repos_manifest.START + run_manifest.AT_SUFFIX]
    assert stamped == time.strftime(common.STAMP, workspace.moment)


class Started:
    def __init__(self) -> None:
        self.workspace = Workspace()
        self.name = self.workspace.repo()
        self.workspace.init()
        self.workspace.transition(self.name, repos_manifest.START)
        self.folder = self.workspace.folder(self.name)
        self.finding = inventory.FINDING_PREFIX + generated.hex_token()
        row = TAB.join([self.finding, generated.lowercase_token(), common.DEFINITIVE, generated.lowercase_token()])
        self.workspace.files.write_text(
            os.path.join(self.folder, findings_ledger.FINDINGS_TSV),
            findings_ledger.FINDINGS_HEADER + text_lines.LINE_END + row + text_lines.LINE_END,
        )

    def ledger(self) -> verdict_ledger.Ledger:
        return findings_ledger.ledger(self.workspace.files, self.workspace.audit.clock)

    def judge(self) -> None:
        self.ledger().add(self.folder, self.finding, findings_ledger.CONFIRMED, proof())

    def receipt(self, **extra: str) -> None:
        docs = repos_manifest.doc_digests(self.workspace.audit, self.workspace.path(self.name))
        common.save_json(
            os.path.join(self.folder, findings_ledger.INVENTORY_JSON),
            {common.DOCS_KEY: docs, **extra},
            self.workspace.files,
        )

    def verify(self) -> list[str]:
        return self.workspace.transition(self.name, repos_manifest.VERIFIED)


def test_must_refuse_verified_while_a_finding_has_no_verdict() -> None:
    started = Started()
    with pytest.raises(run_manifest.Refused) as refused:
        started.verify()
    assert str(refused.value) == repos_manifest.INCOMPLETE.format(name=started.name)


def test_must_carry_the_ledgers_lines_on_an_incomplete_refusal() -> None:
    started = Started()
    ledger = started.ledger()
    with pytest.raises(verdict_ledger.Refused) as checked:
        ledger.check(started.folder)
    expected = [*checked.value.lines, str(checked.value)]
    with pytest.raises(run_manifest.Refused) as refused:
        started.verify()
    assert refused.value.lines == expected


def test_must_refuse_verified_with_no_inventory_receipt() -> None:
    started = Started()
    started.judge()
    with pytest.raises(run_manifest.Refused) as refused:
        started.verify()
    assert str(refused.value) == repos_manifest.NO_INVENTORY.format(name=started.name)


def test_must_refuse_verified_on_an_inventory_run_on_an_unsynced_checkout() -> None:
    started = Started()
    started.judge()
    unsynced = generated.text()
    started.receipt(**{common.UNSYNCED_KEY: unsynced})
    with pytest.raises(run_manifest.Refused) as refused:
        started.verify()
    assert str(refused.value) == repos_manifest.UNSYNCED_INVENTORY.format(name=started.name, unsynced=unsynced)


def test_must_refuse_verified_when_a_doc_changed_after_its_inventory() -> None:
    started = Started()
    started.judge()
    started.receipt()
    path = started.workspace.path(started.name)
    doc = os.path.join(path, picks.first(started.workspace.tracked[path]))
    started.workspace.files.write_text(doc, generated.text())
    with pytest.raises(run_manifest.Refused) as refused:
        started.verify()
    assert str(refused.value) == repos_manifest.DOCS_CHANGED.format(name=started.name)


def test_control_must_verify_a_repo_with_a_complete_ledger_and_a_current_receipt() -> None:
    started = Started()
    started.judge()
    started.receipt()
    lines = started.verify()
    assert (picks.last(lines), started.workspace.rows()[started.name][run_manifest.STATE]) == (
        run_manifest.MOVED.format(name=started.name, target=repos_manifest.VERIFIED),
        repos_manifest.VERIFIED,
    )


def test_must_report_the_ledgers_lines_before_the_move() -> None:
    started = Started()
    started.judge()
    started.receipt()
    expected = started.ledger().check(started.folder)
    *reported, _ = started.verify()
    assert reported == expected


def row_line(workspace: Workspace, name: str) -> str:
    return next(line for line in repos_manifest.status(workspace.run, workspace.audit) if name in line.split())


def test_must_show_a_repos_sync_state_when_its_sync_gave_no_reason() -> None:
    workspace = Workspace()
    name = workspace.repo()
    workspace.init()
    workspace.transition(name, repos_manifest.START)
    assert row_line(workspace, name).endswith(sync_repos.UP_TO_DATE)


def test_control_must_show_the_sync_reason_when_the_sync_gave_one() -> None:
    workspace = Workspace()
    name = workspace.repo()
    workspace.init()
    reason = generated.text()
    sync = {sync_repos.STATE: sync_repos.SYNCED, sync_repos.REASON: reason}
    common.save_json(os.path.join(workspace.folder(name), common.SYNC_JSON), sync, workspace.files)
    assert row_line(workspace, name).endswith(reason)


def test_must_show_why_a_row_has_its_mode_before_its_sync() -> None:
    workspace = Workspace()
    seen = generated.uppercase_token()
    name = workspace.repo(seen=seen)
    workspace.init()
    assert row_line(workspace, name).endswith(repos_manifest.ISOLATION_WHY.format(seen=seen))


def test_must_print_the_workspace_and_counts_first() -> None:
    workspace = Workspace()
    workspace.repo()
    first, second, *_ = workspace.init()
    data = repos_manifest.load(workspace.run, workspace.audit)
    assert (first, second) == (
        repos_manifest.WORKSPACE_LINE.format(workspace=workspace.workspace),
        repos_manifest.manifest(workspace.audit, []).counts(data),
    )


def test_must_name_the_first_unverified_repo_next() -> None:
    workspace = Workspace()
    first = workspace.repo()
    workspace.repo(docs=markdown_files())
    assert picks.last(workspace.init()) == repos_manifest.NEXT_ROW.format(name=first)


def every_row_verified(data: dict[str, Any]) -> dict[str, Any]:
    for row in data[common.ROWS_KEY]:
        row[run_manifest.STATE] = repos_manifest.VERIFIED
    return data


def test_must_name_nothing_next_once_every_repo_is_verified() -> None:
    workspace = Workspace()
    workspace.repo()
    workspace.init()
    held = repos_manifest.manifest(workspace.audit, [])
    data = every_row_verified(repos_manifest.load(workspace.run, workspace.audit))
    held.save(workspace.run, data, workspace.files)
    assert picks.last(repos_manifest.status(workspace.run, workspace.audit)) == repos_manifest.NEXT_NOTHING


def options(command: str, **values: object) -> argparse.Namespace:
    found = vars(repos_manifest.parser().parse_args([command]))
    found.update(values)
    return argparse.Namespace(**found)


def test_must_refuse_a_command_with_no_run_folder() -> None:
    assert repos_manifest.run(options(repos_manifest.STATUS), Workspace().audit) == (
        repos_manifest.REFUSED_EXIT,
        [repos_manifest.RUN_REQUIRED],
    )


def test_must_refuse_init_with_no_workspace() -> None:
    workspace = Workspace()
    assert repos_manifest.run(options(repos_manifest.INIT, run=workspace.run), workspace.audit) == (
        repos_manifest.REFUSED_EXIT,
        [repos_manifest.WORKSPACE_REQUIRED],
    )


def test_must_refuse_a_transition_that_names_no_repo() -> None:
    workspace = Workspace()
    assert repos_manifest.run(options(repos_manifest.START, run=workspace.run), workspace.audit) == (
        repos_manifest.REFUSED_EXIT,
        [repos_manifest.REPO_REQUIRED],
    )


def test_must_init_the_wanted_repos_from_the_command_line() -> None:
    workspace = Workspace()
    wanted = workspace.repo()
    workspace.repo()
    chosen = options(repos_manifest.INIT, run=workspace.run, workspace=workspace.workspace, repo=[wanted])
    code, _ = repos_manifest.run(chosen, workspace.audit)
    assert (code, workspace.names()) == (exit_codes.SUCCEEDED, [wanted])


def test_must_route_a_transition_to_the_named_repo() -> None:
    workspace = Workspace()
    name = workspace.repo()
    workspace.init()
    chosen = options(repos_manifest.START, run=workspace.run, name=name)
    assert repos_manifest.run(chosen, workspace.audit) == (
        exit_codes.SUCCEEDED,
        [run_manifest.MOVED.format(name=name, target=repos_manifest.START)],
    )


def test_must_refuse_a_run_folder_with_no_manifest() -> None:
    workspace = Workspace()
    assert repos_manifest.run(options(repos_manifest.STATUS, run=workspace.run), workspace.audit) == (
        repos_manifest.REFUSED_EXIT,
        [run_manifest.NO_MANIFEST.format(run=workspace.run)],
    )


def test_must_refuse_a_repo_name_that_leads_outside_the_run() -> None:
    workspace = Workspace()
    workspace.repo()
    workspace.init()
    data = repos_manifest.load(workspace.run, workspace.audit)
    outside = os.path.join(PARENT, PARENT, generated.lowercase_token())
    picks.first(data[common.ROWS_KEY])[common.NAME_KEY] = outside
    repos_manifest.manifest(workspace.audit, []).save(workspace.run, data, workspace.files)
    target = os.path.join(workspace.run, common.REPOS, outside)
    chosen = options(repos_manifest.STATUS, run=workspace.run)
    assert repos_manifest.run(chosen, workspace.audit) == (
        repos_manifest.REFUSED_EXIT,
        [allowed_paths.OUTSIDE.format(path=target)],
    )


def test_must_refuse_an_unknown_command() -> None:
    parser = repos_manifest.parser()
    arguments = [generated.lowercase_token()]
    with pytest.raises(SystemExit):
        parser.parse_args(arguments)
