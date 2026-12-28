import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pytest

from harness.hooks import commit_blocks
from harness.shared import checkout_status, exit_codes, git_args, plain_words, session_home, text_lines, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, FakeGit, exactly
from tests.words import drive, status_code, status_printed

LF = b"\n"


def porcelain(*paths: str) -> str:
    return "".join(status_code() + path + text_lines.LINE_END for path in paths)


@pytest.fixture
def recorded() -> list[BaseException]:
    return []


def token() -> str:
    return generated.lowercase_token()


def drive_folder() -> str:
    return os.path.join(drive(), token())


def content() -> bytes:
    return token().encode() + LF


@dataclass(frozen=True)
class ByteAnswer:
    returncode: int | None
    stdout: bytes
    stderr: str


class Git(FakeGit):
    def __init__(
        self,
        answer: tuple[int | None, str | None] = (exit_codes.SUCCEEDED, porcelain()),
        batch: tuple[int | None, bytes] = (exit_codes.SUCCEEDED, b""),
    ) -> None:
        super().__init__(lambda checkout, arguments: answer)
        self.batch = batch
        self.stderr = generated.text()
        self.batches: list[tuple[str, list[str], bytes]] = []

    def git_bytes(self, checkout: str, arguments: Sequence[str], input_bytes: bytes) -> ByteAnswer:
        self.batches.append((checkout, list(arguments), input_bytes))
        code, output = self.batch
        return ByteAnswer(code, output, self.stderr)


def read_afresh(
    checkout: str, name: str, asked: Sequence[str], read: commit_blocks.LandingsRead
) -> commit_blocks.Landings:
    return read(git_args.HEAD, list(asked))


def superseded(checkout: str, digests: dict[str, str], since: float | None, **ports: Any) -> set[str]:
    return commit_blocks.superseded_after_landing(checkout, digests, since, kept=read_afresh, **ports)


def landed_times(checkout: str, digests: dict[str, str], since: float | None, **ports: Any) -> dict[str, str]:
    return commit_blocks.landed_times(checkout, digests, since, kept=read_afresh, **ports)


def batch_line(name: str, held: bytes | None) -> bytes:
    if held is None:
        return plain_words.SPACE.join((name, token())).encode() + LF
    return plain_words.SPACE.join((token(), commit_blocks.BLOB.decode(), str(len(held)))).encode() + LF + held + LF


def batch_output(objects: Mapping[str, bytes | None]) -> bytes:
    return b"".join(batch_line(name, held) for name, held in objects.items())


def raw_record(blob: str, path: str) -> str:
    fields = commit_blocks.RAW_LINE + plain_words.SPACE.join([token(), token(), token(), blob, token()])
    return fields + commit_blocks.PATH_SEPARATOR + path + commit_blocks.PATH_SEPARATOR


def commit_output(committed: str, *records: tuple[str, str]) -> str:
    head = commit_blocks.COMMIT_TIME_MARK + committed + commit_blocks.PATH_SEPARATOR + text_lines.LINE_END
    return head + "".join(raw_record(blob, path) for blob, path in records)


def history_output(*records: tuple[str, str]) -> str:
    return "".join(commit_output(token(), record) for record in records)


class RefusingChecks(FakeFiles):
    def is_dir(self, path: str) -> bool:
        raise OSError(path)


class RefusingWrites(FakeFiles):
    def write_text(self, path: str, text: str) -> None:
        raise FileNotFoundError(path)


class CountingWrites(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.written: list[str] = []

    def write_text(self, path: str, text: str) -> None:
        self.written.append(path)
        super().write_text(path, text)


class Workspace:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.root, self.repo = drive_folder(), generated.repo_name()
        self.files.make_dirs(os.path.join(self.root, self.repo, session_home.DOT_GIT))


def test_must_place_a_file_inside_a_workspace_repo_by_its_forward_slash_path() -> None:
    workspace = Workspace()
    folder, leaf = token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    path = os.path.join(workspace.root, workspace.repo, folder, leaf)
    assert commit_blocks.repo_relative(
        path, workspace.root, files=workspace.files, record=list[BaseException]().append
    ) == (
        workspace.repo,
        folder + "/" + leaf,
    )


def test_control_a_file_directly_in_the_workspace_is_in_no_repo() -> None:
    workspace = Workspace()
    assert (
        commit_blocks.repo_relative(
            os.path.join(workspace.root, token()),
            workspace.root,
            files=workspace.files,
            record=list[BaseException]().append,
        )
        is None
    )


def test_control_a_folder_without_git_is_no_repo() -> None:
    workspace = Workspace()
    path = os.path.join(workspace.root, token(), token())
    assert (
        commit_blocks.repo_relative(path, workspace.root, files=workspace.files, record=list[BaseException]().append)
        is None
    )


def test_control_a_file_outside_the_workspace_is_in_no_repo() -> None:
    workspace = Workspace()
    path = os.path.join(drive_folder(), workspace.repo, token())
    assert (
        commit_blocks.repo_relative(path, workspace.root, files=workspace.files, record=list[BaseException]().append)
        is None
    )


def test_must_record_and_place_nothing_when_the_repo_check_fails(recorded: list[BaseException]) -> None:
    workspace = Workspace(RefusingChecks())
    path = os.path.join(workspace.root, workspace.repo, token())
    assert commit_blocks.repo_relative(path, workspace.root, files=workspace.files, record=recorded.append) is None
    assert [type(error) for error in recorded] == [OSError]


def test_must_read_a_renamed_and_a_quoted_porcelain_path() -> None:
    old, new, odd = token(), token(), token()
    spaced = odd + plain_words.SPACE + odd
    renamed = status_code() + old + commit_blocks.RENAME_ARROW + new
    quoted = status_code() + commit_blocks.PATH_QUOTE + spaced + commit_blocks.PATH_QUOTE
    output = text_lines.LINE_END.join((renamed, quoted)) + text_lines.LINE_END
    assert commit_blocks.porcelain_paths(output) == [new, spaced]


def test_control_a_short_or_empty_porcelain_line_names_nothing() -> None:
    short = generated.uppercase_token(generated.positive_below(git_args.STATUS_PATH_START))
    edges_only = status_code() + commit_blocks.SLASH
    assert commit_blocks.porcelain_paths(text_lines.LINE_END.join((short, edges_only)) + text_lines.LINE_END) == []


def test_control_blank_repo_names_ask_git_nothing() -> None:
    git = Git()
    names = [generated.blank(), generated.blank()]
    assert (
        commit_blocks.dirty_paths(names, drive_folder(), git=git, record=list[BaseException]().append),
        git.calls,
    ) == ({}, [])


def test_must_read_a_repos_dirty_paths_from_its_status_in_its_checkout() -> None:
    workspace, leaf = drive_folder(), token()
    repo = generated.repo_name()
    git = Git((exit_codes.SUCCEEDED, status_printed(leaf)))
    assert commit_blocks.dirty_paths([repo], workspace, git=git, record=list[BaseException]().append) == {repo: [leaf]}
    assert git.calls == [(os.path.join(workspace, repo), checkout_status.ARGUMENTS)]


def test_must_leave_out_a_repo_whose_git_status_fails() -> None:
    assert (
        commit_blocks.dirty_paths(
            [generated.repo_name()],
            drive_folder(),
            git=Git((exit_codes.FAILED, token())),
            record=list[BaseException]().append,
        )
        == {}
    )


def test_must_leave_out_and_record_a_repo_whose_git_cannot_start(recorded: list[BaseException]) -> None:
    assert (
        commit_blocks.dirty_paths(
            [generated.repo_name()], drive_folder(), git=Git((None, None)), record=recorded.append
        )
        == {}
    )
    assert [type(error) for error in recorded] == [OSError]


def test_must_union_this_turns_edited_paths_into_the_session_record() -> None:
    files, root, safe_id = FakeFiles(), drive_folder(), generated.session_id()
    repo, first, second = generated.repo_name(), token(), token()
    commit_blocks.remember_edited_paths(
        root, safe_id, {repo: {first}}, files=files, record=list[BaseException]().append
    )
    assert commit_blocks.remember_edited_paths(
        root, safe_id, {repo: {second}}, files=files, record=list[BaseException]().append
    ) == {repo: {first, second}}


def test_must_keep_the_edited_paths_in_the_session_record_for_a_later_turn() -> None:
    files, root, safe_id = FakeFiles(), drive_folder(), generated.session_id()
    repo, leaf = generated.repo_name(), token()
    commit_blocks.remember_edited_paths(root, safe_id, {repo: {leaf}}, files=files, record=list[BaseException]().append)
    assert commit_blocks.remember_edited_paths(root, safe_id, {}, files=files, record=list[BaseException]().append) == {
        repo: {leaf}
    }


def test_control_an_unchanged_edited_paths_record_is_not_written_again() -> None:
    files, root, safe_id = CountingWrites(), drive_folder(), generated.session_id()
    touched = {generated.repo_name(): {token()}}
    commit_blocks.remember_edited_paths(root, safe_id, touched, files=files, record=list[BaseException]().append)
    commit_blocks.remember_edited_paths(root, safe_id, touched, files=files, record=list[BaseException]().append)
    assert files.written == [picks.first(files.written)]


def test_must_read_an_edited_paths_record_that_does_not_parse_as_empty(recorded: list[BaseException]) -> None:
    files, root, safe_id = FakeFiles(), drive_folder(), generated.session_id()
    files.write_text(os.path.join(root, safe_id + commit_blocks.REPOS_SUFFIX), "{" + token())
    repo, leaf = generated.repo_name(), token()
    assert commit_blocks.remember_edited_paths(root, safe_id, {repo: {leaf}}, files=files, record=recorded.append) == {
        repo: {leaf}
    }
    assert [type(error) for error in recorded] == [json.JSONDecodeError]


def test_must_read_an_edited_paths_record_that_opens_with_a_byte_order_mark() -> None:
    files, root, safe_id = FakeFiles(), drive_folder(), generated.session_id()
    repo, kept = generated.repo_name(), token()
    record = json.dumps({commit_blocks.REPOS: [repo], commit_blocks.PATHS: {repo: [kept]}})
    files.write_text(os.path.join(root, safe_id + commit_blocks.REPOS_SUFFIX), plain_words.BYTE_ORDER_MARK + record)
    assert commit_blocks.remember_edited_paths(root, safe_id, {}, files=files, record=list[BaseException]().append) == {
        repo: {kept}
    }


def test_must_return_the_edited_paths_when_their_record_cannot_be_written(recorded: list[BaseException]) -> None:
    repo, leaf = generated.repo_name(), token()
    found = commit_blocks.remember_edited_paths(
        drive_folder(), token(), {repo: {leaf}}, files=RefusingWrites(), record=recorded.append
    )
    assert (found, [type(error) for error in recorded]) == ({repo: {leaf}}, [FileNotFoundError])


def test_must_keep_the_written_digests_in_the_session_record_for_a_later_turn() -> None:
    files, root, safe_id = FakeFiles(), drive_folder(), generated.session_id()
    repo, leaf, digest = generated.repo_name(), token(), token()
    commit_blocks.remember_written_digests(
        root, safe_id, {repo: {leaf: digest}}, files=files, record=list[BaseException]().append
    )
    assert commit_blocks.remember_written_digests(
        root, safe_id, {}, files=files, record=list[BaseException]().append
    ) == {repo: {leaf: digest}}


def test_must_forget_a_written_path_whose_file_is_gone() -> None:
    files, root, safe_id = FakeFiles(), drive_folder(), generated.session_id()
    repo, leaf = generated.repo_name(), token()
    commit_blocks.remember_written_digests(
        root, safe_id, {repo: {leaf: token()}}, files=files, record=list[BaseException]().append
    )
    assert commit_blocks.remember_written_digests(
        root, safe_id, {repo: {leaf: None}}, files=files, record=list[BaseException]().append
    ) == {repo: {}}


def test_must_read_a_written_digests_record_that_does_not_parse_as_empty(recorded: list[BaseException]) -> None:
    files, root, safe_id = FakeFiles(), drive_folder(), generated.session_id()
    files.write_text(os.path.join(root, safe_id + commit_blocks.WRITTEN_SUFFIX), "{" + token())
    assert commit_blocks.remember_written_digests(root, safe_id, {}, files=files, record=recorded.append) == {}
    assert [type(error) for error in recorded] == [json.JSONDecodeError]


def test_control_no_written_digests_write_no_record() -> None:
    files = CountingWrites()
    commit_blocks.remember_written_digests(
        drive_folder(), generated.session_id(), {}, files=files, record=list[BaseException]().append
    )
    assert files.written == []


def test_must_return_the_written_digests_when_their_record_cannot_be_written(recorded: list[BaseException]) -> None:
    repo, leaf, digest = generated.repo_name(), token(), token()
    found = commit_blocks.remember_written_digests(
        drive_folder(), token(), {repo: {leaf: digest}}, files=RefusingWrites(), record=recorded.append
    )
    assert (found, [type(error) for error in recorded]) == ({repo: {leaf: digest}}, [FileNotFoundError])


def test_must_supersede_nothing_and_record_for_a_file_that_cannot_be_read(recorded: list[BaseException]) -> None:
    git = Git()
    assert (
        superseded(drive_folder(), {token(): token()}, None, files=FakeFiles(), git=git, record=recorded.append)
        == set()
    )
    assert [type(error) for error in recorded] == [FileNotFoundError]


def test_control_a_working_copy_still_holding_the_write_asks_git_nothing() -> None:
    files, checkout, leaf, mine = FakeFiles(), drive_folder(), token(), content()
    files.write_bytes(os.path.join(checkout, leaf), mine)
    git = Git()
    digests = {leaf: commit_blocks.content_digest(mine)}
    assert superseded(checkout, digests, None, files=files, git=git, record=list[BaseException]().append) == set()
    assert (git.calls, git.batches) == ([], [])


def test_must_supersede_a_write_a_later_writer_changed_after_it_landed() -> None:
    files, checkout, leaf, mine, blob = FakeFiles(), drive_folder(), token(), content(), token()
    files.write_bytes(os.path.join(checkout, leaf), content())
    git = Git(
        (exit_codes.SUCCEEDED, history_output((blob, leaf))),
        (exit_codes.SUCCEEDED, batch_output({blob: mine})),
    )
    digests = {leaf: commit_blocks.content_digest(mine)}
    assert superseded(checkout, digests, None, files=files, git=git, record=list[BaseException]().append) == {leaf}


def changed_checkout(*leaves: str) -> tuple[FakeFiles, str]:
    files, checkout = FakeFiles(), drive_folder()
    for leaf in leaves:
        files.write_bytes(os.path.join(checkout, leaf), content())
    return files, checkout


def test_must_ask_git_once_for_the_history_and_once_for_the_contents_of_every_changed_file() -> None:
    leaves = sorted(token() for _ in range(generated.count()))
    files, checkout = changed_checkout(*leaves)
    blobs = {leaf: token() for leaf in leaves}
    git = Git(
        (exit_codes.SUCCEEDED, history_output(*((blobs[leaf], leaf) for leaf in leaves))),
        (exit_codes.SUCCEEDED, batch_output({blob: content() for blob in sorted(blobs.values())})),
    )
    digests = {leaf: commit_blocks.content_digest(content()) for leaf in leaves}
    superseded(checkout, digests, None, files=files, git=git, record=list[BaseException]().append)
    assert (git.calls, [called for called, _, _ in git.batches]) == (
        [(checkout, commit_blocks.history_command(leaves, None))],
        [checkout],
    )


def test_must_keep_only_each_paths_own_history_when_one_call_reads_several() -> None:
    mine_leaf, other_leaf, mine, blob = token(), token(), content(), token()
    files, checkout = changed_checkout(mine_leaf, other_leaf)
    git = Git(
        (exit_codes.SUCCEEDED, history_output((blob, other_leaf))),
        (exit_codes.SUCCEEDED, batch_output({blob: mine})),
    )
    digests = {mine_leaf: commit_blocks.content_digest(mine), other_leaf: commit_blocks.content_digest(content())}
    assert superseded(checkout, digests, None, files=files, git=git, record=list[BaseException]().append) == set()


class Keeping:
    def __init__(self, held: commit_blocks.Landings) -> None:
        self.held = held
        self.asked: list[tuple[str, str, list[str]]] = []

    def __call__(
        self, checkout: str, name: str, asked: Sequence[str], read: commit_blocks.LandingsRead
    ) -> commit_blocks.Landings:
        self.asked.append((checkout, name, list(asked)))
        return self.held


def test_must_judge_a_changed_file_by_its_kept_history_without_asking_git() -> None:
    leaf, mine, committed, since = token(), content(), token(), float(generated.number())
    files, checkout = changed_checkout(leaf)
    digests = {leaf: commit_blocks.content_digest(mine)}
    kept, git = Keeping({leaf: [(digests[leaf], committed)]}), Git()
    found = commit_blocks.landed_times(
        checkout, digests, since, files=files, git=git, record=list[BaseException]().append, kept=kept
    )
    assert (found, git.calls, git.batches) == ({leaf: committed}, [], [])
    assert kept.asked == [(checkout, commit_blocks.kept_name(since), [leaf])]


def test_control_two_record_times_keep_their_histories_apart() -> None:
    since = float(generated.number())
    moments = (None, since, since + since)
    assert len({commit_blocks.kept_name(moment) for moment in moments}) == len(moments)


def test_must_read_the_history_and_no_contents_of_a_file_no_commit_holds() -> None:
    files, checkout, leaf = FakeFiles(), drive_folder(), token()
    files.write_bytes(os.path.join(checkout, leaf), content())
    git = Git()
    digests = {leaf: commit_blocks.content_digest(content())}
    found = superseded(checkout, digests, None, files=files, git=git, record=list[BaseException]().append)
    asked = [(checkout, commit_blocks.history_command([leaf], None))]
    assert (found, git.calls, git.batches) == (set(), asked, [])


def test_must_give_a_blob_the_batch_could_not_read_no_digest() -> None:
    rel, blob, committed = token(), token(), token()
    git = Git(
        (exit_codes.SUCCEEDED, commit_output(committed, (blob, rel))),
        (exit_codes.SUCCEEDED, batch_output({blob: None})),
    )
    found = commit_blocks.landings(drive_folder(), [rel], None, git_args.HEAD, git)
    assert found == {rel: [(None, committed)]}


def test_control_a_write_no_recent_commit_holds_is_not_superseded() -> None:
    files, checkout, leaf, blob = FakeFiles(), drive_folder(), token(), token()
    files.write_bytes(os.path.join(checkout, leaf), content())
    git = Git(
        (exit_codes.SUCCEEDED, history_output((blob, leaf))),
        (exit_codes.SUCCEEDED, batch_output({blob: content()})),
    )
    digests = {leaf: commit_blocks.content_digest(content())}
    assert superseded(checkout, digests, None, files=files, git=git, record=list[BaseException]().append) == set()


def test_must_read_each_paths_blob_ids_with_their_commit_times() -> None:
    blob, checkout, rel, committed = token(), drive_folder(), token(), token()
    git = Git((exit_codes.SUCCEEDED, commit_output(committed, (blob, rel))))
    assert commit_blocks.history_records(checkout, [rel], None, git) == {rel: [(blob, committed)]}
    assert git.calls == [(checkout, commit_blocks.history_command([rel], None))]


def test_must_give_every_path_of_one_commit_that_commits_time() -> None:
    first, second, committed = token(), token(), token()
    first_blob, second_blob = token(), token()
    git = Git((exit_codes.SUCCEEDED, commit_output(committed, (first_blob, first), (second_blob, second))))
    assert commit_blocks.history_records(drive_folder(), [first, second], None, git) == {
        first: [(first_blob, committed)],
        second: [(second_blob, committed)],
    }


def test_must_read_a_path_opening_with_the_time_mark_as_a_path() -> None:
    rel, blob, committed = commit_blocks.COMMIT_TIME_MARK + token(), token(), token()
    later_blob, later = token(), token()
    output = commit_output(committed, (blob, rel)) + commit_output(later, (later_blob, rel))
    found = commit_blocks.history_records(drive_folder(), [rel], None, Git((exit_codes.SUCCEEDED, output)))
    assert found == {rel: [(blob, committed), (later_blob, later)]}


def test_control_a_raw_record_before_any_commit_time_is_kept_by_no_path() -> None:
    rel = token()
    output = raw_record(token(), rel)
    assert commit_blocks.history_records(drive_folder(), [rel], None, Git((exit_codes.SUCCEEDED, output))) == {rel: []}


def test_must_bound_the_history_to_a_margin_before_the_record_was_written() -> None:
    since = float(generated.number())
    bound = git_args.SINCE_EPOCH.format(int(since) - commit_blocks.LANDED_SINCE_MARGIN_SECONDS)
    rel = token()
    assert commit_blocks.history_command([rel], since) == (
        *commit_blocks.HISTORY,
        bound,
        git_args.HEAD,
        commit_blocks.PATHSPEC_END,
        rel,
    )


def test_control_no_record_time_reads_the_whole_history() -> None:
    rel = token()
    expected = (*commit_blocks.HISTORY, git_args.HEAD, commit_blocks.PATHSPEC_END, rel)
    assert commit_blocks.history_command([rel], None) == expected


def test_must_keep_at_most_the_history_depth_of_blobs_for_one_path() -> None:
    rel = token()
    blobs = [token() for _ in range(commit_blocks.LANDED_HISTORY_DEPTH)]
    dropped = [token() for _ in range(generated.count())]
    git = Git((exit_codes.SUCCEEDED, history_output(*((blob, rel) for blob in (*blobs, *dropped)))))
    found = commit_blocks.history_records(drive_folder(), [rel], None, git)
    assert [blob for blob, _ in found[rel]] == blobs


def test_must_read_no_history_when_git_log_fails() -> None:
    rel = token()
    failed = Git((exit_codes.FAILED, history_output((token(), rel))))
    assert commit_blocks.history_records(drive_folder(), [rel], None, failed) == {}


def test_must_give_each_superseded_write_its_newest_commit_time() -> None:
    files, checkout, leaf, mine, blob, newest = FakeFiles(), drive_folder(), token(), content(), token(), token()
    files.write_bytes(os.path.join(checkout, leaf), content())
    newest_blob = token()
    output = commit_output(newest, (newest_blob, leaf)) + commit_output(token(), (blob, leaf))
    held = {newest_blob: content(), blob: mine}
    git = Git(
        (exit_codes.SUCCEEDED, output),
        (exit_codes.SUCCEEDED, batch_output({name: held[name] for name in sorted(held)})),
    )
    digests = {leaf: commit_blocks.content_digest(mine)}
    found = landed_times(checkout, digests, None, files=files, git=git, record=list[BaseException]().append)
    assert found == {leaf: newest}


def test_must_hand_the_record_time_to_the_history_read() -> None:
    files, checkout, leaf = FakeFiles(), drive_folder(), token()
    files.write_bytes(os.path.join(checkout, leaf), content())
    since = float(generated.number())
    git = Git()
    digests = {leaf: commit_blocks.content_digest(content())}
    landed_times(checkout, digests, since, files=files, git=git, record=list[BaseException]().append)
    assert picks.last(git.calls) == (checkout, commit_blocks.history_command([leaf], since))


def test_must_read_a_records_birth_as_the_time_writes_began() -> None:
    files, record = FakeFiles(), os.path.join(drive_folder(), token())
    files.write_text(record, token())
    born = files.born_at(record)
    files.write_text(record, token())
    assert commit_blocks.written_since(record, files=files) == born


def test_control_a_missing_record_bounds_nothing() -> None:
    assert commit_blocks.written_since(os.path.join(drive_folder(), token()), files=FakeFiles()) is None


def test_must_raise_naming_the_exit_when_the_batch_read_fails() -> None:
    git = Git(batch=(exit_codes.FAILED, b""))
    expected = commit_blocks.BATCH_FAILED.format(code=exit_codes.FAILED, stderr=git.stderr)
    given = drive_folder()
    given_2 = [token()]
    with pytest.raises(commit_blocks.BatchFailed) as raised:
        commit_blocks.batch_contents(given, given_2, git)
    assert str(raised.value) == expected


def test_must_raise_when_the_batch_read_cannot_start() -> None:
    checkout = drive_folder()
    given = [token()]
    given_2 = Git(batch=(None, b""))
    with pytest.raises(OSError, match=exactly(commit_blocks.BATCH_DID_NOT_START.format(checkout=checkout))):
        commit_blocks.batch_contents(checkout, given, given_2)


def test_must_read_an_object_that_is_no_blob_as_none() -> None:
    name = token()
    git = Git(batch=(exit_codes.SUCCEEDED, batch_output({name: None})))
    assert commit_blocks.batch_contents(drive_folder(), [name], git) == [None]


def test_control_no_paths_land_nothing_without_asking_git() -> None:
    git = Git()
    assert (
        commit_blocks.landed_in_head(drive_folder(), {}, git=git, record=list[BaseException]().append),
        git.batches,
    ) == (set(), [])


def test_must_land_each_path_whose_head_blob_holds_what_was_written() -> None:
    first, second, mine = token(), token(), content()
    objects = {commit_blocks.HEAD_OBJECT.format(path=path): content() for path in (first, second)}
    objects[commit_blocks.HEAD_OBJECT.format(path=first)] = mine
    ordered = dict(sorted(objects.items()))
    git = Git(batch=(exit_codes.SUCCEEDED, batch_output(ordered)))
    digests: dict[str, str] = {
        first: commit_blocks.content_digest(mine),
        second: commit_blocks.content_digest(content()),
    }
    assert commit_blocks.landed_in_head(drive_folder(), digests, git=git, record=list[BaseException]().append) == {
        first
    }


def test_control_a_path_head_does_not_hold_has_not_landed() -> None:
    leaf, mine = token(), content()
    git = Git(batch=(exit_codes.SUCCEEDED, batch_output({commit_blocks.HEAD_OBJECT.format(path=leaf): None})))
    assert (
        commit_blocks.landed_in_head(
            drive_folder(), {leaf: commit_blocks.content_digest(mine)}, git=git, record=list[BaseException]().append
        )
        == set()
    )


def test_must_land_nothing_when_the_batch_read_fails(recorded: list[BaseException]) -> None:
    leaf, mine = token(), content()
    git = Git(batch=(exit_codes.FAILED, batch_output({commit_blocks.HEAD_OBJECT.format(path=leaf): mine})))
    digests = {leaf: commit_blocks.content_digest(mine)}
    assert (commit_blocks.landed_in_head(drive_folder(), digests, git=git, record=recorded.append), recorded) == (
        set(),
        [],
    )


def test_must_land_nothing_and_record_when_git_cannot_start(recorded: list[BaseException]) -> None:
    git = Git(batch=(None, b""))
    assert commit_blocks.landed_in_head(drive_folder(), {token(): token()}, git=git, record=recorded.append) == set()
    assert [type(error) for error in recorded] == [OSError]


def test_control_an_empty_path_names_no_file() -> None:
    assert not commit_blocks.same_file("./", token())


def test_must_take_the_subject_after_an_ungated_line() -> None:
    subject = token()
    ungated = commit_blocks.UNGATED_MARK + plain_words.SPACE + token()
    text = text_lines.LINE_END.join((plain_words.FENCE, ungated, subject, plain_words.FENCE)) + text_lines.LINE_END
    assert commit_blocks.block_subjects(text) == [subject]


def test_control_a_block_holding_only_an_ungated_line_has_no_subject() -> None:
    ungated = commit_blocks.UNGATED_MARK + plain_words.SPACE + token()
    text = text_lines.LINE_END.join((plain_words.FENCE, ungated, plain_words.FENCE)) + text_lines.LINE_END
    assert commit_blocks.block_subjects(text) == []


def test_must_report_a_bare_path_two_session_repos_hold_as_ambiguous() -> None:
    first, second, leaf = (
        generated.repo_name(),
        generated.repo_name(),
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
    )
    claimed, ambiguous = commit_blocks.resolve_named([leaf], {first: {leaf}, second: {leaf}})
    assert (claimed, ambiguous) == ({first: [], second: []}, {leaf: sorted([first, second])})


def test_control_a_path_written_with_its_repo_first_belongs_to_that_repo() -> None:
    first, second, leaf = (
        generated.repo_name(),
        generated.repo_name(),
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
    )
    claimed, _ = commit_blocks.resolve_named([f"{first}/{leaf}"], {first: {leaf}, second: {leaf}})
    assert claimed[first] == [f"{first}/{leaf}"]
