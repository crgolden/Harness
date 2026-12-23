import itertools
import os
from collections.abc import Callable

import pytest

from harness.shared import exit_codes, plain_words, session_home, text_lines
from harness.skills.backlog_audit import reconcile, repo_truth
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, FakeGit

type Reply = Callable[[str | None, tuple[str, ...]], tuple[int | None, str]]


def printed(*lines: str) -> str:
    return "".join(line + text_lines.LINE_END for line in lines)


def silent(checkout: str | None, arguments: tuple[str, ...]) -> tuple[int | None, str]:
    return exit_codes.SUCCEEDED, printed()


class Bench:
    def __init__(self, reply: Reply = silent) -> None:
        self.files = FakeFiles()
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.out = os.path.join(self.files.temp, generated.lowercase_token())
        self.files.make_dirs(self.root)
        self.git = FakeGit(reply)

    def repo(self, *folders: str) -> str:
        path = os.path.join(self.root, *folders)
        self.files.make_dirs(os.path.join(path, session_home.DOT_GIT))
        return path

    def folder(self, *folders: str) -> str:
        path = os.path.join(self.root, *folders)
        self.files.make_dirs(path)
        return path

    def options(self, *branches: str, depth: int = repo_truth.DEFAULT_DEPTH) -> repo_truth.Options:
        return repo_truth.Options(self.root, generated.lowercase_token(), self.out, branches, depth)

    def written(self, name: str) -> str:
        return self.files.read_text(os.path.join(self.out, name))


def answering(command: tuple[str, ...], text: str) -> Reply:
    def reply(checkout: str | None, arguments: tuple[str, ...]) -> tuple[int | None, str]:
        return (exit_codes.SUCCEEDED, text) if arguments[: len(command)] == command else silent(checkout, arguments)

    return reply


def test_must_find_the_root_when_it_is_a_repo() -> None:
    bench = Bench()
    bench.files.make_dirs(os.path.join(bench.root, session_home.DOT_GIT))
    assert repo_truth.discover(bench.root, repo_truth.DEFAULT_DEPTH, bench.files) == [bench.root]


def test_must_find_a_repo_a_level_down_and_never_one_inside_it() -> None:
    bench = Bench()
    outer = bench.repo(generated.lowercase_token())
    bench.repo(os.path.basename(outer), generated.lowercase_token())
    assert repo_truth.discover(bench.root, repo_truth.DEFAULT_DEPTH, bench.files) == [outer]


def test_must_find_a_repo_at_the_depth_named() -> None:
    bench = Bench()
    nested = bench.repo(generated.lowercase_token(), generated.lowercase_token())
    assert repo_truth.discover(bench.root, repo_truth.DEFAULT_DEPTH, bench.files) == [nested]


def test_control_a_repo_below_the_depth_named_is_not_found() -> None:
    bench = Bench()
    folders = (generated.lowercase_token(), generated.lowercase_token())
    bench.repo(*folders)
    assert repo_truth.discover(bench.root, generated.positive_below(len(folders)), bench.files) == []


@pytest.mark.parametrize("skipped_folder", repo_truth.SKIPPED_FOLDERS)
def test_control_a_skipped_folder_is_never_searched(skipped_folder: str) -> None:
    bench = Bench()
    bench.repo(skipped_folder)
    assert repo_truth.discover(bench.root, repo_truth.DEFAULT_DEPTH, bench.files) == []


def test_control_a_file_beside_the_repos_is_never_searched() -> None:
    bench = Bench()
    bench.files.write_text(os.path.join(bench.root, generated.lowercase_token()), generated.text())
    assert repo_truth.discover(bench.root, repo_truth.DEFAULT_DEPTH, bench.files) == []


def test_must_split_comma_joined_branch_names_and_drop_blanks() -> None:
    first, second, third = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    joined = repo_truth.BRANCH_JOIN.join((first, plain_words.SPACE + second, generated.blank()))
    assert repo_truth.branch_names([joined, third]) == (first, second, third)


def test_must_keep_a_status_code_opening_with_a_space_as_its_two_characters() -> None:
    path = generated.lowercase_token()
    code = plain_words.SPACE + generated.upper_letter()
    bench = Bench(answering(repo_truth.STATUS, printed(code + plain_words.SPACE + path)))
    repo = bench.repo(generated.lowercase_token())
    dump = repo_truth.repo_dump(repo, bench.options(), bench.git)
    assert dump.dirty == [(os.path.basename(repo), code, path)]


def test_must_strip_the_quotes_git_puts_around_a_path() -> None:
    path = generated.lowercase_token()
    code = generated.uppercase_token(repo_truth.STATUS_CODE_WIDTH)
    quoted = repo_truth.PATH_QUOTE + path + repo_truth.PATH_QUOTE
    bench = Bench(answering(repo_truth.STATUS, code + plain_words.SPACE + quoted))
    repo = bench.repo(generated.lowercase_token())
    *_, found = picks.first(repo_truth.repo_dump(repo, bench.options(), bench.git).dirty)
    assert found == path


def test_must_flag_a_dirty_repo_with_its_path_count() -> None:
    status = generated.uppercase_token(repo_truth.STATUS_CODE_WIDTH) + plain_words.SPACE + generated.lowercase_token()
    lines = [status, status]
    bench = Bench(answering(repo_truth.STATUS, text_lines.LINE_END.join(lines)))
    repo = bench.repo(generated.lowercase_token())
    flags = repo_truth.repo_dump(repo, bench.options(), bench.git).flags
    assert flags == [repo_truth.DIRTY_FLAG.format(name=os.path.basename(repo), count=len(lines))]


def test_control_a_clean_repo_says_so_and_asks_for_no_diff_stat() -> None:
    bench = Bench()
    repo = bench.repo(generated.lowercase_token())
    dump = repo_truth.repo_dump(repo, bench.options(), bench.git)
    asked = [arguments for _, arguments in bench.git.calls]
    assert (repo_truth.CLEAN_LINE in dump.lines, repo_truth.DIFF_STAT in asked) == (True, False)


def test_must_read_each_commit_of_the_window_as_a_row() -> None:
    sha, date, said = generated.hex_token(), generated.lowercase_token(), generated.text()
    bench = Bench(
        answering(repo_truth.WINDOW_LOG, reconcile.TAB.join((sha, date, said)) + text_lines.LINE_END + generated.text())
    )
    repo = bench.repo(generated.lowercase_token())
    assert repo_truth.repo_dump(repo, bench.options(), bench.git).commits == [(os.path.basename(repo), sha, date, said)]


def test_must_ask_for_the_log_since_the_window_opened() -> None:
    bench = Bench()
    repo = bench.repo(generated.lowercase_token())
    options = bench.options()
    repo_truth.repo_dump(repo, options, bench.git)
    window = (*repo_truth.WINDOW_LOG, repo_truth.SINCE_ARGUMENT.format(since=options.since))
    assert (repo, window) in bench.git.calls


def test_must_read_a_branch_only_a_remote_holds_as_present() -> None:
    branch = generated.lowercase_token()
    remote = (*repo_truth.REMOTE_BRANCH_LIST, repo_truth.REMOTE_PATTERN.format(branch=branch))
    bench = Bench(answering(remote, generated.lowercase_token()))
    repo = bench.repo(generated.lowercase_token())
    branches = repo_truth.repo_dump(repo, bench.options(branch), bench.git).branches
    assert branches == [(os.path.basename(repo), branch, reconcile.PRESENT_STATE)]


def test_control_a_branch_no_list_names_is_absent() -> None:
    branch = generated.lowercase_token()
    bench = Bench()
    repo = bench.repo(generated.lowercase_token())
    branches = repo_truth.repo_dump(repo, bench.options(branch), bench.git).branches
    assert branches == [(os.path.basename(repo), branch, repo_truth.ABSENT_STATE)]


def test_must_list_the_worktrees_in_the_repos_dump() -> None:
    listing = generated.text()
    bench = Bench(answering(repo_truth.WORKTREE_LIST, listing))
    repo = bench.repo(generated.lowercase_token())
    lines = repo_truth.repo_dump(repo, bench.options(), bench.git).lines
    assert (repo_truth.WORKTREES_LINE, repo_truth.INDENT + listing) in itertools.pairwise(lines)


def test_must_write_tables_the_reconciler_reads_back() -> None:
    sha, date, said = generated.hex_token(), generated.lowercase_token(), generated.text()
    bench = Bench(answering(repo_truth.WINDOW_LOG, reconcile.TAB.join((sha, date, said))))
    repo = bench.repo(generated.lowercase_token())
    repo_truth.run(bench.options(), bench.files, bench.git)
    read = reconcile.load_tsv(bench.out, reconcile.COMMITS_FILE, bench.files)
    expected = dict(zip(repo_truth.COMMIT_COLUMNS, (os.path.basename(repo), sha, date, said), strict=True))
    assert read == [expected]


def test_must_write_each_repos_dump_where_the_reconciler_finds_it() -> None:
    bench = Bench()
    repo = bench.repo(generated.lowercase_token())
    repo_truth.run(bench.options(), bench.files, bench.git)
    assert list(reconcile.load_dumps(bench.out, bench.files)) == [os.path.basename(repo)]


def test_must_report_the_repos_found_and_the_rows_written() -> None:
    bench = Bench()
    repos = [bench.repo(generated.lowercase_token())]
    commits: list[str] = []
    dirty: list[str] = []
    options = bench.options()
    assert repo_truth.run(options, bench.files, bench.git) == [
        repo_truth.FOUND.format(count=len(repos), root=options.root),
        repo_truth.WROTE.format(commits=len(commits), dirty=len(dirty), out=options.out),
    ]


def test_must_report_every_flag_after_the_counts() -> None:
    branch = generated.lowercase_token()
    bench = Bench()
    repo = bench.repo(generated.lowercase_token())
    lines = repo_truth.run(bench.options(branch), bench.files, bench.git)
    flag = repo_truth.BRANCH_FLAG.format(branch=branch, name=os.path.basename(repo), state=repo_truth.ABSENT_STATE)
    flagged = lines[lines.index(repo_truth.FLAGS) :]
    assert (flagged, bench.written(reconcile.SUMMARY_FILE)) == ([repo_truth.FLAGS, flag], flag + text_lines.LINE_END)


def test_must_parse_repeated_branch_options_into_one_list() -> None:
    root, since, out = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    parsed = repo_truth.parser().parse_args(
        [
            repo_truth.ROOT_OPTION,
            root,
            repo_truth.SINCE_OPTION,
            since,
            repo_truth.OUT_OPTION,
            out,
            repo_truth.BRANCHES_OPTION,
            first,
            repo_truth.BRANCHES_OPTION,
            second,
        ]
    )
    assert repo_truth.options_of(parsed) == repo_truth.Options(root, since, out, (first, second))
