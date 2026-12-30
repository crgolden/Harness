import json
import os
from datetime import UTC, datetime
from typing import Any

from harness.hooks import parking_lot_commits, parking_lot_fields
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    exit_codes,
    session_home,
    text_lines,
    utc_marks,
    workspace_names,
)
from harness.skills.parking_lot import parking_lot as lot_cli
from harness.skills.parking_lot import parking_lot_page_lint as page_lint
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles

COLON = ":"
CRLF = "\r\n"


class FakeRule:
    def __init__(self, folder: str, workspace: str) -> None:
        self.REPO_NAME = parking_lot_commits.REPO_NAME
        self.folder = folder
        self.workspace = workspace
        self.behind = lot_cli.NOT_BEHIND
        self.branch = generated.lowercase_token()
        self.dirty: list[str] = []
        self.answered: list[str] = []
        self.machine = generated.host()
        self.key: str | None = None
        self.refusal: str | None = None
        self.explicit: list[str | None] = []
        self.found: list[str] = []

    def resolve_checkout(self, repo: str, workspace: str, session_id: str, explicit: str | None = None) -> str:
        self.explicit.append(explicit)
        if self.refusal is not None:
            raise ValueError(self.refusal)
        return explicit or os.path.join(workspace, repo)

    def commits_behind_origin(self, path: str) -> tuple[str, int]:
        return self.branch, self.behind

    def dirty_files(self, path: str) -> list[str]:
        return self.dirty

    def answered_files(self, checkout: str, repo: str, workspace: str, session_id: str) -> list[str]:
        return self.answered

    def this_machine(self) -> str:
        return self.machine

    def commit_key(self, repo: str, checkout: str | None, workspace: str) -> str:
        return self.key or repo

    def commit_path(self, session_id: str, repo: str, key: str | None = None) -> str:
        return os.path.join(self.folder, key or repo) + workspace_names.MARKDOWN_SUFFIX

    def problems(self, workspace: str, session_id: str) -> list[str]:
        return self.found


class Store:
    def __init__(self) -> None:
        self.root = os.path.join(generated.upper_letter() + COLON + os.sep, generated.lowercase_token())
        self.workspace = os.path.join(self.root, generated.lowercase_token())
        self.repo = generated.lowercase_token()
        self.folder = os.path.join(self.root, generated.lowercase_token())
        self.template = os.path.join(self.root, generated.file_name(generated.extension()))
        self.session = generated.session_id()
        self.files = FakeFiles()
        self.files.make_dirs(os.path.join(self.workspace, self.repo, session_home.DOT_GIT))
        self.text = (
            lot_cli.SESSION_SLOT
            + CRLF
            + generated.text()
            + text_lines.LINE_END
            + lot_cli.SESSION_ID_SLOT
            + text_lines.LINE_END
        )
        self.files.write_bytes(self.template, self.text.encode())
        self.rule = FakeRule(os.path.join(self.folder, generated.lowercase_token()), self.workspace)
        self.rule.answered = [generated.file_name(workspace_names.PYTHON_SUFFIX)]
        self.rule.dirty = list(self.rule.answered)
        self.moment = datetime.fromtimestamp(generated.number(), UTC)

    def lot(self) -> lot_cli.Lot:
        return lot_cli.Lot(
            session=self.session,
            workspace=self.workspace,
            folder=self.folder,
            template=self.template,
            files=self.files,
            rule=self.rule,
            allowed=[self.root],
            now=lambda: self.moment,
        )

    def message(self, text: str | None = None) -> str:
        path = os.path.join(self.root, generated.file_name(generated.extension()))
        self.files.write_text(
            path, text or generated.text() + text_lines.LINE_END + text_lines.LINE_END + generated.text()
        )
        return path

    def run(self, *arguments: str) -> lot_cli.Outcome:
        return lot_cli.run(lot_cli.parser().parse_args(list(arguments)), self.lot())

    def commit(self, message: str | None = None, *options: str) -> lot_cli.Outcome:
        return self.run(lot_cli.COMMIT, self.repo, message or self.message(), *options)

    def card(self, key: str | None = None) -> Any:
        path = self.rule.commit_path(self.session, self.repo, key)
        return json.loads(self.files.read_text(path)) if self.files.is_file(path) else None

    def stamp(self) -> str:
        return self.moment.isoformat().replace(lot_cli.UTC_SUFFIX, utc_marks.ZULU)


def test_must_block_a_message_file_outside_every_allowed_folder() -> None:
    store = Store()
    outside = os.path.join(generated.upper_letter() + COLON + os.sep, generated.file_name(generated.extension()))
    store.files.write_text(outside, generated.text())
    assert store.commit(outside).refusal == allowed_paths.OUTSIDE.format(path=outside)


def test_must_block_a_message_carrying_an_attribution_trailer() -> None:
    store = Store()
    text = (
        generated.text()
        + text_lines.LINE_END
        + text_lines.LINE_END
        + picks.first(lot_cli.TRAILER_KEYS).lower()
        + COLON
        + generated.text()
    )
    outcome = store.commit(store.message(text))
    assert (outcome.code, outcome.refusal, store.card()) == (lot_cli.REFUSED_EXIT, lot_cli.HAS_TRAILER, None)


def test_must_block_a_repo_with_nothing_of_this_sessions_naming_what_is_left_out() -> None:
    store = Store()
    store.rule.answered = []
    refusal = lot_cli.NOTHING_OWED.format(repo=store.repo)
    refusal += lot_cli.NOT_THIS_SESSIONS.format(files=lot_cli.LIST_SEPARATOR.join(store.rule.dirty))
    assert store.commit().refusal == refusal


def test_control_nothing_owed_names_no_file_when_the_checkout_holds_none() -> None:
    store = Store()
    store.rule.answered, store.rule.dirty = [], []
    assert store.commit().refusal == lot_cli.NOTHING_OWED.format(repo=store.repo)


def test_must_block_a_message_for_a_checkout_behind_origin_and_store_nothing() -> None:
    store = Store()
    store.rule.behind = generated.number()
    path = os.path.join(store.workspace, store.repo)
    refusal = lot_cli.BEHIND.format(path=path, behind=store.rule.behind, branch=store.rule.branch)
    assert (store.commit().refusal, store.card()) == (refusal, None)


def test_must_save_the_message_stripped_with_where_it_applies_and_when_it_was_written() -> None:
    store = Store()
    text = generated.text() + text_lines.LINE_END + text_lines.LINE_END + generated.text()
    outcome = store.commit(store.message(text_lines.LINE_END + text + text_lines.LINE_END))
    checkout = os.path.join(store.workspace, store.repo)
    assert store.card() == {
        lot_cli.REPO: store.repo,
        lot_cli.CHECKOUT: checkout,
        lot_cli.MACHINE: store.rule.machine,
        lot_cli.MESSAGE: text,
        lot_cli.WRITTEN_AT: store.stamp(),
    }
    saved = store.rule.commit_path(store.session, store.repo)
    assert outcome.lines == [lot_cli.CHECKOUT_LINE.format(path=checkout), lot_cli.COMMIT_LINE.format(path=saved)]


def test_must_report_a_peers_file_in_a_shared_checkout_as_left_out() -> None:
    store = Store()
    peer = generated.file_name(workspace_names.PYTHON_SUFFIX)
    store.rule.dirty = [*store.rule.answered, peer]
    assert lot_cli.LEFT_OUT.format(files=peer) in store.commit().lines


def test_must_resolve_a_named_checkout_through_the_rule_and_park_it_under_its_key() -> None:
    store = Store()
    worktree = os.path.join(store.root, generated.lowercase_token())
    store.rule.key = store.repo + "@" + generated.lowercase_token()
    outcome = store.commit(None, lot_cli.CHECKOUT_OPTION, worktree)
    assert (store.rule.explicit, store.card(store.rule.key)[lot_cli.CHECKOUT]) == ([worktree], worktree)
    assert picks.first(outcome.lines) == lot_cli.CHECKOUT_LINE.format(path=worktree)


def test_must_block_a_checkout_the_rule_refuses_and_store_nothing() -> None:
    store = Store()
    store.rule.refusal = generated.text()
    outcome = store.commit()
    assert (outcome.refusal, store.card()) == (store.rule.refusal, None)


def test_must_block_a_repo_outside_the_workspace() -> None:
    store = Store()
    other = generated.lowercase_token()
    outcome = store.run(lot_cli.COMMIT, other, store.message())
    assert outcome.refusal == lot_cli.NOT_A_REPO.format(repo=other)


def test_control_check_passes_when_nothing_is_owed() -> None:
    store = Store()
    assert (store.run(lot_cli.CHECK).code, store.run(lot_cli.CHECK).lines) == (exit_codes.SUCCEEDED, [lot_cli.CHECK_OK])


def test_must_fail_check_naming_each_owed_message() -> None:
    store = Store()
    problem = generated.text()
    store.rule.found = [problem]
    outcome = store.run(lot_cli.CHECK)
    assert (outcome.code, outcome.lines) == (lot_cli.REFUSED_EXIT, [lot_cli.MISSING_LINE.format(problem=problem)])


def test_must_render_the_page_with_the_session_name_and_id_and_its_line_endings() -> None:
    store = Store()
    name = generated.lowercase_token()
    store.run(lot_cli.RENDER, name)
    page = store.files.read_bytes(os.path.join(store.folder, lot_cli.PAGE_FILE)).decode()
    assert page == store.text.replace(lot_cli.SESSION_SLOT, name).replace(lot_cli.SESSION_ID_SLOT, store.session)


def test_must_record_the_rendered_page_and_name_in_the_state() -> None:
    store = Store()
    name = generated.lowercase_token()
    outcome = store.run(lot_cli.RENDER, name)
    page = os.path.join(store.folder, lot_cli.PAGE_FILE)
    lines = [lot_cli.PAGE_LINE.format(page=page), lot_cli.URL_LINE.format(url=lot_cli.UNPUBLISHED)]
    assert (outcome.lines, lot_cli.read_state(store.lot())[lot_cli.STATE_NAME]) == (lines, name)


def test_must_block_render_of_a_name_outside_the_allowed_set() -> None:
    assert Store().run(lot_cli.RENDER, generated.blank() + generated.lowercase_token()).refusal == lot_cli.BAD_NAME


def artifact_url() -> str:
    return lot_cli.ARTIFACT_HOST + lot_cli.ARTIFACT_PATH + generated.lowercase_token()


def test_must_show_the_recorded_url() -> None:
    store = Store()
    url = artifact_url()
    store.run(lot_cli.RECORD_URL, url)
    assert picks.last(store.run(lot_cli.SHOW).lines) == lot_cli.URL_LINE.format(url=url)


def test_must_block_record_url_of_a_url_that_is_not_an_artifact() -> None:
    url = (
        lot_cli.ARTIFACT_HOST + generated.lowercase_token() + "/" + lot_cli.ARTIFACT_PATH + generated.lowercase_token()
    )
    assert Store().run(lot_cli.RECORD_URL, url).refusal == lot_cli.NOT_AN_ARTIFACT.format(url=url)


def test_control_recording_the_same_url_again_succeeds() -> None:
    store = Store()
    url = artifact_url()
    store.run(lot_cli.RECORD_URL, url)
    assert (store.run(lot_cli.RECORD_URL, url).code, lot_cli.read_state(store.lot())[parking_lot_fields.STATE_URL]) == (
        exit_codes.SUCCEEDED,
        url,
    )


def test_must_block_record_url_from_replacing_a_recorded_url() -> None:
    store = Store()
    first = artifact_url()
    store.run(lot_cli.RECORD_URL, first)
    outcome = store.run(lot_cli.RECORD_URL, artifact_url())
    assert (outcome.refusal, lot_cli.read_state(store.lot())[parking_lot_fields.STATE_URL]) == (
        lot_cli.URL_KEPT.format(url=first),
        first,
    )


def test_must_show_nothing_rendered_with_no_state() -> None:
    lines = [lot_cli.PAGE_LINE.format(page=lot_cli.NOT_RENDERED), lot_cli.URL_LINE.format(url=lot_cli.NOT_PUBLISHED)]
    assert Store().run(lot_cli.SHOW).lines == lines


def test_must_read_the_session_id_the_environment_holds() -> None:
    session = generated.session_id()
    assert lot_cli.session_id_in({claude_code_protocol.SESSION_ENV: session}) == session


def test_must_read_no_session_id_from_a_value_that_is_not_one() -> None:
    assert lot_cli.session_id_in({claude_code_protocol.SESSION_ENV: generated.lowercase_token()}) is None


def test_control_no_session_id_when_the_environment_holds_none() -> None:
    assert lot_cli.session_id_in({}) is None


def test_must_refuse_a_run_with_no_session_id_before_building_a_lot() -> None:
    asked: list[str] = []

    def lot_for(session: str) -> lot_cli.Lot:
        asked.append(session)
        return Store().lot()

    outcome = lot_cli.run_in(lot_cli.parser().parse_args([lot_cli.SHOW]), {}, lot_for)
    assert (outcome, asked) == (lot_cli.refused(lot_cli.NO_SESSION), [])


def test_control_a_run_with_a_session_id_builds_its_lot() -> None:
    store = Store()
    asked: list[str] = []

    def lot_for(session: str) -> lot_cli.Lot:
        asked.append(session)
        return store.lot()

    environ = {claude_code_protocol.SESSION_ENV: store.session}
    outcome = lot_cli.run_in(lot_cli.parser().parse_args([lot_cli.SHOW]), environ, lot_for)
    assert (outcome.code, asked) == (lot_cli.SUCCEEDED_EXIT, [store.session])


def test_must_take_the_first_session_folder_that_exists() -> None:
    files, first, second = FakeFiles(), generated.lowercase_token(), generated.lowercase_token()
    files.make_dirs(second)
    assert lot_cli.session_folder([first, second], files) == second


def test_control_take_the_first_session_folder_when_none_exists() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    assert lot_cli.session_folder([first, second], FakeFiles()) == first


def test_must_fail_a_page_lacking_a_marker() -> None:
    marker = generated.lowercase_token()
    assert page_lint.page_problems(generated.text(), [marker]) == [page_lint.MISSING_MARKER_PROBLEM.format(marker)]


def test_must_fail_a_page_whose_folded_section_starts_open() -> None:
    assert page_lint.page_problems(page_lint.OPEN_FOLD + ">", []) == [page_lint.OPEN_FOLD_PROBLEM]


def test_control_a_page_carrying_every_marker_and_no_open_fold_passes() -> None:
    markers = [generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()]
    assert page_lint.page_problems(text_lines.LINE_END.join(markers), markers) == []
