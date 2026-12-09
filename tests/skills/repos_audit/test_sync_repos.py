import argparse
import os
import time

import pytest

from harness.shared import allowed_paths, cli_paths, text_lines, workspace_names
from harness.skills.repos_audit import common, sync_repos
from harness.testing import generated
from tests.fakes import Answer, FakeFiles, FakeGit, FakeProcesses
from tests.words import drive

TAB = "\t"
GIT_FAILURE = generated.number()
PARENT = ".."


def counted(ahead: int, behind: int) -> Answer:
    return 0, f"{ahead}{TAB}{behind}{text_lines.LINE_END}", generated.blank()


class Checkout:
    def __init__(self) -> None:
        self.default, self.head, self.moved = generated.lowercase_token(), generated.hex_token(), generated.hex_token()
        self.root = os.path.join(drive(), generated.lowercase_token())
        self.path = os.path.join(self.root, generated.lowercase_token())
        symref = sync_repos.SYMREF_PREFIX + self.default + sync_repos.SYMREF_SUFFIX
        self.answers: dict[tuple[str, ...], Answer] = {
            sync_repos.FETCH: (0, generated.blank(), generated.blank()),
            sync_repos.LS_REMOTE: (
                0,
                symref + text_lines.LINE_END + self.head + sync_repos.SYMREF_SUFFIX + text_lines.LINE_END,
                generated.blank(),
            ),
            sync_repos.BRANCH_NAME: (0, self.default + text_lines.LINE_END, generated.blank()),
            sync_repos.HEAD_COMMIT: (0, self.head + text_lines.LINE_END, generated.blank()),
            sync_repos.STATUS: (0, generated.blank(), generated.blank()),
        }
        self.counts: Answer = counted(0, 0)
        self.merged: Answer = (0, generated.blank(), generated.blank())
        self.git = FakeGit(self.answer)
        self.files = FakeFiles()
        self.moment = time.gmtime(generated.number())
        processes = FakeProcesses(lambda arguments: (0, generated.blank()))
        self.audit = common.Audit(self.files, self.git, processes, lambda: self.moment, self.root)

    def answer(self, checkout: str | None, arguments: tuple[str, ...]) -> Answer:
        command = arguments[len(common.QUOTE_PATH) :]
        if command[: len(sync_repos.REV_LIST)] == sync_repos.REV_LIST:
            return self.counts
        if command[: len(sync_repos.MERGE)] == sync_repos.MERGE:
            if self.merged[0] == 0:
                self.answers[sync_repos.HEAD_COMMIT] = (0, self.moved + text_lines.LINE_END, generated.blank())
            return self.merged
        return self.answers[command]

    def sync(self) -> dict[str, object]:
        return sync_repos.sync(self.audit, self.path)

    def merges(self) -> list[tuple[str, ...]]:
        return [
            arguments[len(common.QUOTE_PATH) :]
            for _, arguments in self.git.calls
            if arguments[len(common.QUOTE_PATH) :][: len(sync_repos.MERGE)] == sync_repos.MERGE
        ]


def test_must_read_a_clean_checkout_at_origins_head_as_up_to_date() -> None:
    checkout = Checkout()
    result = checkout.sync()
    assert (result[sync_repos.STATE], result[sync_repos.DEFAULT], result[sync_repos.DIRTY]) == (
        sync_repos.UP_TO_DATE,
        checkout.default,
        [],
    )


def test_must_stamp_the_outcome_with_the_clock() -> None:
    checkout = Checkout()
    assert checkout.sync()[sync_repos.AT] == time.strftime(common.STAMP, checkout.moment)


def test_must_fast_forward_a_clean_checkout_behind_origin() -> None:
    checkout = Checkout()
    behind = generated.number()
    checkout.counts = counted(0, behind)
    result = checkout.sync()
    assert (result[sync_repos.STATE], result[sync_repos.BEHIND], result[sync_repos.HEAD], checkout.merges()) == (
        sync_repos.SYNCED,
        behind,
        checkout.moved,
        [(*sync_repos.MERGE, sync_repos.ORIGIN_PREFIX + checkout.default)],
    )


def status_line(name: str) -> str:
    return generated.uppercase_token(sync_repos.STATUS_PATH_COLUMN) + name + text_lines.LINE_END


def test_must_skip_a_dirty_checkout_behind_origin_and_never_merge_it() -> None:
    checkout = Checkout()
    behind = generated.number()
    checkout.counts = counted(0, behind)
    checkout.answers[sync_repos.STATUS] = (
        0,
        status_line(generated.file_name(workspace_names.MARKDOWN_SUFFIX)),
        generated.blank(),
    )
    result = checkout.sync()
    reason = sync_repos.DIRTY_BEHIND.format(dirty=1, behind=behind, default=checkout.default)
    assert (result[sync_repos.STATE], result[sync_repos.REASON], checkout.merges()) == (
        sync_repos.SKIPPED,
        reason,
        [],
    )


def test_control_must_read_a_dirty_checkout_at_origins_head_as_up_to_date_listing_the_change() -> None:
    checkout = Checkout()
    name = generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    checkout.answers[sync_repos.STATUS] = (0, status_line(name), generated.blank())
    result = checkout.sync()
    assert (result[sync_repos.STATE], result[sync_repos.DIRTY]) == (sync_repos.UP_TO_DATE, [name])


def skipped_for(checkout: Checkout) -> tuple[object, object]:
    result = checkout.sync()
    return result[sync_repos.STATE], result[sync_repos.REASON]


def test_must_skip_a_checkout_whose_fetch_failed() -> None:
    checkout = Checkout()
    error = generated.text()
    checkout.answers[sync_repos.FETCH] = (GIT_FAILURE, generated.blank(), error)
    assert skipped_for(checkout) == (sync_repos.SKIPPED, sync_repos.FETCH_FAILED.format(error=error))


def test_must_skip_a_checkout_whose_git_never_started() -> None:
    checkout = Checkout()
    error = generated.text()
    checkout.answers[sync_repos.FETCH] = (None, generated.blank(), error)
    assert skipped_for(checkout) == (sync_repos.SKIPPED, sync_repos.FETCH_FAILED.format(error=error))


def test_must_cut_a_long_git_error_to_its_limit() -> None:
    checkout = Checkout()
    error = generated.lowercase_token(sync_repos.ERROR_LIMIT + generated.number())
    checkout.answers[sync_repos.FETCH] = (GIT_FAILURE, generated.blank(), error)
    reason = sync_repos.FETCH_FAILED.format(error=error[: sync_repos.ERROR_LIMIT])
    assert skipped_for(checkout) == (sync_repos.SKIPPED, reason)


def test_must_skip_a_checkout_whose_origin_names_no_default_branch() -> None:
    checkout = Checkout()
    checkout.answers[sync_repos.LS_REMOTE] = (
        0,
        checkout.head + sync_repos.SYMREF_SUFFIX + text_lines.LINE_END,
        generated.blank(),
    )
    assert skipped_for(checkout) == (sync_repos.SKIPPED, sync_repos.NO_DEFAULT)


def test_must_skip_a_checkout_whose_origin_cannot_be_read() -> None:
    checkout = Checkout()
    checkout.answers[sync_repos.LS_REMOTE] = (GIT_FAILURE, generated.blank(), generated.text())
    assert skipped_for(checkout) == (sync_repos.SKIPPED, sync_repos.NO_DEFAULT)


def test_must_skip_a_checkout_on_another_branch() -> None:
    checkout = Checkout()
    branch = generated.lowercase_token()
    checkout.answers[sync_repos.BRANCH_NAME] = (0, branch + text_lines.LINE_END, generated.blank())
    reason = sync_repos.OTHER_BRANCH.format(branch=branch, default=checkout.default)
    assert skipped_for(checkout) == (sync_repos.SKIPPED, reason)


def test_must_skip_a_checkout_it_cannot_compare_with_origin() -> None:
    checkout = Checkout()
    error = generated.text()
    checkout.counts = (GIT_FAILURE, generated.blank(), error)
    reason = sync_repos.NO_COMPARE.format(default=checkout.default, error=error)
    assert skipped_for(checkout) == (sync_repos.SKIPPED, reason)


def test_must_skip_a_checkout_holding_local_commits() -> None:
    checkout = Checkout()
    ahead = generated.number()
    checkout.counts = counted(ahead, 0)
    reason = sync_repos.LOCAL_COMMITS.format(ahead=ahead, default=checkout.default)
    assert skipped_for(checkout) == (sync_repos.SKIPPED, reason)


def test_must_skip_a_checkout_whose_fast_forward_failed() -> None:
    checkout = Checkout()
    error = generated.text()
    checkout.counts = counted(0, generated.number())
    checkout.merged = (GIT_FAILURE, generated.blank(), error)
    assert skipped_for(checkout) == (sync_repos.SKIPPED, sync_repos.FF_FAILED.format(error=error))


def outcome(state: str, reason: str | None = None, behind: int = 0) -> dict[str, object]:
    return {sync_repos.STATE: state, sync_repos.REASON: reason, sync_repos.BEHIND: behind}


def test_must_note_why_a_checkout_was_skipped() -> None:
    reason = generated.text()
    assert sync_repos.sync_note(outcome(sync_repos.SKIPPED, reason)) == sync_repos.REASON_NOTE.format(reason=reason)


def test_must_note_how_many_commits_a_synced_checkout_took() -> None:
    behind = generated.number()
    assert sync_repos.sync_note(outcome(sync_repos.SYNCED, behind=behind)) == sync_repos.SYNCED_NOTE.format(
        behind=behind
    )


def test_control_must_note_nothing_for_an_up_to_date_checkout() -> None:
    assert sync_repos.sync_note(outcome(sync_repos.UP_TO_DATE)) is None


def test_must_save_the_outcome_beside_the_repo_and_name_it() -> None:
    checkout = Checkout()
    run, name = os.path.join(checkout.root, generated.lowercase_token()), generated.repo_name()
    saved, line = sync_repos.record(checkout.audit, run, name, checkout.path)
    record = os.path.join(run, common.REPOS, name, common.SYNC_JSON)
    assert (common.load_json(record, checkout.files), line) == (
        saved,
        sync_repos.RECORDED.format(name=name, state=sync_repos.UP_TO_DATE),
    )


def manifest_run(checkout: Checkout, rows: list[dict[str, str]]) -> str:
    run = os.path.join(checkout.root, generated.lowercase_token())
    common.save_json(os.path.join(run, common.MANIFEST_JSON), {common.ROWS_KEY: rows}, checkout.files)
    return run


def row(name: str, path: str, mode: str = common.PUBLIC) -> dict[str, str]:
    return {common.NAME_KEY: name, common.PATH_KEY: path, common.MODE_KEY: mode}


def options(run: str, wanted: list[str] | None = None) -> argparse.Namespace:
    return argparse.Namespace(run=run, repo=wanted or [])


def synced_paths(checkout: Checkout) -> list[str | None]:
    return [path for path, arguments in checkout.git.calls if arguments[len(common.QUOTE_PATH) :] == sync_repos.FETCH]


def test_must_sync_only_the_wanted_repos_that_are_not_excluded() -> None:
    checkout = Checkout()
    wanted, other, excluded = generated.repo_name(), generated.repo_name(), generated.repo_name()
    paths = {name: os.path.join(checkout.root, name) for name in (wanted, other, excluded)}
    rows = [row(wanted, paths[wanted]), row(other, paths[other]), row(excluded, paths[excluded], common.EXCLUDED)]
    run = manifest_run(checkout, rows)
    code, _ = sync_repos.run(options(run, [wanted, excluded]), checkout.audit)
    assert (code, synced_paths(checkout)) == (0, [paths[wanted]])


def test_must_fail_a_run_with_a_checkout_that_did_not_sync() -> None:
    checkout = Checkout()
    checkout.answers[sync_repos.FETCH] = (GIT_FAILURE, generated.blank(), generated.text())
    name = generated.repo_name()
    run = manifest_run(checkout, [row(name, checkout.path)])
    assert sync_repos.run(options(run), checkout.audit)[0] == sync_repos.FAILED_EXIT


def test_must_refuse_a_run_folder_with_no_manifest() -> None:
    checkout = Checkout()
    run = os.path.join(checkout.root, generated.lowercase_token())
    assert sync_repos.run(options(run), checkout.audit) == (
        sync_repos.FAILED_EXIT,
        [sync_repos.NO_MANIFEST.format(run=run)],
    )


def test_must_refuse_a_repo_name_that_leads_outside_the_run() -> None:
    checkout = Checkout()
    name = os.path.join(PARENT, PARENT, generated.lowercase_token())
    run = manifest_run(checkout, [row(name, checkout.path)])
    target = os.path.join(run, common.REPOS, name)
    assert sync_repos.run(options(run), checkout.audit) == (
        sync_repos.REFUSED_EXIT,
        [allowed_paths.OUTSIDE.format(path=target)],
    )


def test_must_require_the_run_folder_on_the_command_line() -> None:
    parser = sync_repos.parser()
    with pytest.raises(SystemExit) as ended:
        parser.parse_args([])
    assert ended.value.code == cli_paths.USAGE_EXIT
