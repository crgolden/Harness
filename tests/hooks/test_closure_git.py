import os

from harness.hooks import work_product_closure as closure
from harness.shared import (
    checkout_status,
    env_names,
    exit_codes,
    git_args,
    git_files,
    session_home,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.closure_bench import (
    CLEAN,
    Answer,
    Bench,
    Route,
    RoutedGit,
    absolute,
    folder,
    level_with_origin,
    relative,
    status_output,
)
from tests.hooks.closure_bench import status_routes as status_route


def test_must_read_one_status_for_a_checkout_read_twice_with_one_cache() -> None:
    bench, checkout = Bench(), folder()
    cache: closure.StatusCache = {}
    closure.dirty_paths(checkout, cache, closure=bench.closure())
    closure.dirty_paths(checkout, cache, closure=bench.closure())
    assert bench.git.calls == [(checkout, checkout_status.ARGUMENTS)]


def test_control_two_caches_read_two_statuses() -> None:
    bench, checkout = Bench(), folder()
    closure.dirty_paths(checkout, {}, closure=bench.closure())
    closure.dirty_paths(checkout, {}, closure=bench.closure())
    assert bench.git.calls == [(checkout, checkout_status.ARGUMENTS), (checkout, checkout_status.ARGUMENTS)]


def test_must_read_every_path_a_nul_separated_status_names() -> None:
    checkout, first, second = folder(), relative(), relative()
    bench = Bench(git=RoutedGit(status_route(checkout, (exit_codes.SUCCEEDED, status_output(first, second)))))
    assert closure.dirty_paths(checkout, {}, closure=bench.closure()) == {first, second}


def test_must_spell_a_status_path_with_forward_slashes() -> None:
    checkout, top, name = folder(), generated.lowercase_token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    bench = Bench(
        git=RoutedGit(status_route(checkout, (exit_codes.SUCCEEDED, status_output(top + closure.BACKSLASH + name))))
    )
    assert closure.dirty_paths(checkout, {}, closure=bench.closure()) == {top + closure.SLASH + name}


def test_must_read_a_status_git_cannot_answer_as_none() -> None:
    checkout = folder()
    bench = Bench(git=RoutedGit(status_route(checkout, (generated.number(), status_output(relative())))))
    assert closure.dirty_paths(checkout, {}, closure=bench.closure()) is None


def test_must_read_each_of_several_checkouts_own_status() -> None:
    first, second, path, other = folder(), folder(), relative(), relative()
    routes = {
        **status_route(first, (exit_codes.SUCCEEDED, status_output(path))),
        **status_route(second, (exit_codes.SUCCEEDED, status_output(other))),
    }
    cache: closure.StatusCache = {}
    closure.read_statuses([first, second], cache, closure=Bench(git=RoutedGit(routes)).closure())
    assert cache == {closure.checkout_key(first): {path}, closure.checkout_key(second): {other}}


def test_must_ask_only_for_the_checkouts_no_cache_holds() -> None:
    bench, held, unread = Bench(), folder(), folder()
    cache: closure.StatusCache = {closure.checkout_key(held): {relative()}}
    closure.read_statuses([held, unread], cache, closure=bench.closure())
    assert bench.git.calls == [(unread, checkout_status.ARGUMENTS)]


def landed(edited: dict[str, float], stdout: str, code: int = exit_codes.SUCCEEDED) -> tuple[set[str], RoutedGit]:
    checkout = folder()
    route = (checkout, closure.log_since_arguments(min(edited.values()), git_args.HEAD))
    git = RoutedGit({route: (code, stdout)})
    return landed_in(checkout, edited, Bench(git=git)), git


def landed_in(checkout: str, edited: dict[str, float], bench: Bench) -> set[str]:
    repo = generated.repo_name()
    dirty = [(repo, checkout, path, since) for path, since in edited.items()]
    return closure.landed_by_checkout(dirty, closure=bench.closure())[checkout]


def moved_at(checkout: str, moved: float) -> FakeFiles:
    log = os.path.join(checkout, session_home.DOT_GIT, closure.HEAD_LOG)
    files = FakeFiles({log: generated.text()})
    files.stamps[os.path.normpath(log)] = moved
    return files


def commit(stamp: float, *paths: str) -> str:
    return (
        closure.COMMIT_MARK
        + str(int(stamp))
        + text_lines.LINE_END
        + "".join(path + text_lines.LINE_END for path in paths)
    )


def test_must_count_a_file_a_commit_changed_after_the_edit_as_landed() -> None:
    path, since = relative(), float(generated.number())
    assert picks.first(landed({path: since}, commit(since + generated.number(), path))) == {path}


def test_control_a_commit_before_the_edit_lands_nothing() -> None:
    path, since = relative(), float(generated.number())
    assert picks.first(landed({path: since}, commit(generated.natural_below(int(since)), path))) == set()


def test_control_a_log_git_cannot_answer_lands_nothing() -> None:
    path, since = relative(), float(generated.number())
    assert picks.first(landed({path: since}, commit(since + generated.number(), path), generated.number())) == set()


def test_must_answer_the_landed_files_from_the_log_kept_at_this_head_with_no_git() -> None:
    checkout, path, since = folder(), relative(), float(generated.number())
    kept = {(checkout, closure.KEPT_LANDED, str(int(since))): {os.path.normcase(path): int(since) + 1}}
    bench = Bench(kept={**kept})
    assert (landed_in(checkout, {path: since}, bench), bench.git.calls) == ({path}, [])


def test_must_hand_over_nothing_to_keep_when_git_cannot_answer_the_log() -> None:
    checkout, since = folder(), float(generated.number())
    bench = Bench(
        git=RoutedGit({(checkout, closure.log_since_arguments(since, git_args.HEAD)): (generated.number(), None)})
    )
    landed_in(checkout, {relative(): since}, bench)
    assert bench.kept == {(checkout, closure.KEPT_LANDED, str(int(since))): None}


def test_must_answer_every_edited_file_of_a_checkout_with_one_git_log() -> None:
    first, second, since = relative(), relative(), float(generated.number())
    later = since + generated.number()
    found, git = landed({first: since, second: later}, commit(later + generated.number(), first, second))
    assert (found, [arguments for _, arguments in git.calls]) == (
        {first, second},
        [closure.log_since_arguments(since, git_args.HEAD)],
    )


def test_must_match_a_committed_path_in_another_case() -> None:
    path, since = relative(), float(generated.number())
    assert picks.first(landed({path: since}, commit(since + generated.number(), path.upper()))) == {path}


def test_must_take_the_newest_commit_naming_a_file() -> None:
    path, since = relative(), float(generated.number())
    stdout = commit(since + generated.number(), path) + commit(generated.natural_below(int(since)), path)
    assert picks.first(landed({path: since}, stdout)) == {path}


def test_must_pass_git_no_argument_holding_a_nul() -> None:
    assert closure.COMMIT_MARK not in "".join(closure.log_since_arguments(float(generated.number()), git_args.HEAD))


def test_must_read_the_log_of_the_commit_its_answer_is_kept_under() -> None:
    checkout, since, sha = folder(), float(generated.number()), generated.commit_sha()
    bench = Bench(revision=sha)
    landed_in(checkout, {relative(): since}, bench)
    assert bench.git.calls == [(checkout, closure.log_since_arguments(since, sha))]


def test_must_ask_git_nothing_for_no_edited_file() -> None:
    bench = Bench()
    assert (closure.landed_by_checkout([], closure=bench.closure()), bench.git.calls) == ({}, [])


def test_must_ask_git_nothing_while_head_has_not_moved_since_the_edit() -> None:
    checkout, since = folder(), float(generated.number())
    bench = Bench(files=moved_at(checkout, generated.natural_below(int(since))))
    assert (landed_in(checkout, {relative(): since}, bench), bench.git.calls) == (set(), [])


def test_must_ask_git_once_head_moved_after_the_edit() -> None:
    checkout, path, since = folder(), relative(), float(generated.number())
    moved = since + generated.number()
    route = (checkout, closure.log_since_arguments(since, git_args.HEAD))
    git = RoutedGit({route: (exit_codes.SUCCEEDED, commit(moved, path))})
    assert landed_in(checkout, {path: since}, Bench(files=moved_at(checkout, moved), git=git)) == {path}


def test_must_ask_git_when_the_checkout_keeps_no_log_of_head() -> None:
    checkout, since = folder(), float(generated.number())
    files = FakeFiles({os.path.join(checkout, session_home.DOT_GIT, generated.lowercase_token()): generated.text()})
    bench = Bench(files=files)
    landed_in(checkout, {relative(): since}, bench)
    assert bench.git.calls == [(checkout, closure.log_since_arguments(since, git_args.HEAD))]


def test_must_read_each_checkouts_own_landed_files() -> None:
    first, second, path, other = folder(), folder(), relative(), relative()
    since = float(generated.number())
    later, arguments = since + generated.number(), closure.log_since_arguments(since, git_args.HEAD)
    routes: dict[Route, Answer] = {
        (first, arguments): (exit_codes.SUCCEEDED, commit(later, path)),
        (second, arguments): (exit_codes.SUCCEEDED, commit(later, other)),
    }
    dirty = [(generated.repo_name(), first, path, since), (generated.repo_name(), second, other, since)]
    found = closure.landed_by_checkout(dirty, closure=Bench(git=RoutedGit(routes)).closure())
    assert found == {first: {path}, second: {other}}


def test_must_ask_git_nothing_for_an_edit_with_no_recorded_time() -> None:
    bench = Bench()
    found = closure.landed_by_checkout([(generated.repo_name(), folder(), relative(), None)], closure=bench.closure())
    assert (found, bench.git.calls) == ({}, [])


def test_must_read_each_checkouts_landed_files_from_its_earliest_edit() -> None:
    checkout, first, second, since = folder(), relative(), relative(), float(generated.number())
    route = (checkout, closure.log_since_arguments(since, git_args.HEAD))
    later = since + generated.number()
    bench = Bench(git=RoutedGit({route: (exit_codes.SUCCEEDED, commit(later + generated.number(), first, second))}))
    dirty = [(generated.repo_name(), checkout, first, later), (generated.repo_name(), checkout, second, since)]
    assert closure.landed_by_checkout(dirty, closure=bench.closure()) == {checkout: {first, second}}


def merge_files(git_folder: str) -> FakeFiles:
    return FakeFiles({os.path.join(git_folder, closure.MERGE_HEAD): generated.hex_token()})


def test_must_read_a_merge_head_in_the_git_folder_as_a_merge_with_no_git() -> None:
    checkout = folder()
    bench = Bench(files=merge_files(os.path.join(checkout, session_home.DOT_GIT)))
    assert (closure.merge_in_progress(checkout, closure=bench.closure()), bench.git.calls) == (True, [])


def test_control_a_git_folder_without_merge_head_is_no_merge() -> None:
    checkout = folder()
    bench = Bench(
        files=FakeFiles({os.path.join(checkout, session_home.DOT_GIT, generated.lowercase_token()): generated.text()})
    )
    assert closure.merge_in_progress(checkout, closure=bench.closure()) is False


def test_must_read_a_worktrees_merge_head_through_its_gitdir_line() -> None:
    checkout, git_folder = folder(), folder()
    files = merge_files(git_folder)
    files.write_text(
        os.path.join(checkout, session_home.DOT_GIT),
        git_args.GITDIR_PREFIX + generated.blank() + git_folder + text_lines.LINE_END,
    )
    assert closure.merge_in_progress(checkout, closure=Bench(files=files).closure()) is True


def test_must_resolve_a_relative_gitdir_against_the_checkout() -> None:
    checkout, name = folder(), generated.lowercase_token()
    files = merge_files(os.path.join(checkout, name))
    files.write_text(os.path.join(checkout, session_home.DOT_GIT), git_args.GITDIR_PREFIX + name + text_lines.LINE_END)
    assert git_files.own_dir(checkout, files) == os.path.join(checkout, name)


def test_control_a_dot_git_file_naming_no_gitdir_has_no_git_directory() -> None:
    checkout = folder()
    files = FakeFiles({os.path.join(checkout, session_home.DOT_GIT): generated.text()})
    assert git_files.own_dir(checkout, files) is None


def test_control_a_folder_with_no_git_is_no_merge() -> None:
    assert closure.merge_in_progress(folder(), closure=Bench().closure()) is False


def merged(code: int) -> tuple[bool, RoutedGit]:
    checkout, path = folder(), relative()
    arguments = (closure.DIFF, closure.QUIET, closure.MERGE_HEAD, closure.PATHS_FOLLOW, path)
    git = RoutedGit({(checkout, arguments): (code, None)})
    return closure.merged_in(checkout, path, closure=Bench(git=git).closure()), git


def test_must_read_bytes_equal_to_merge_head_as_the_merges() -> None:
    assert picks.first(merged(exit_codes.SUCCEEDED)) is True


def test_control_bytes_differing_from_merge_head_are_the_sessions() -> None:
    assert picks.first(merged(exit_codes.FAILED)) is False


def unlanded(status: Answer, ahead: Answer) -> tuple[bool, RoutedGit]:
    checkout = folder()
    git = RoutedGit({**status_route(checkout, status), (checkout, closure.AHEAD_ARGUMENTS): ahead})
    return closure.checkout_unlanded(checkout, {}, closure=Bench(git=git).closure()), git


def test_must_count_a_checkout_holding_uncommitted_files_unlanded_with_one_git() -> None:
    found, git = unlanded(
        (exit_codes.SUCCEEDED, status_output(relative())), (exit_codes.SUCCEEDED, str(generated.number()))
    )
    assert (found, [arguments for _, arguments in git.calls]) == (True, [checkout_status.ARGUMENTS])


def test_must_count_a_clean_checkout_holding_commits_origin_lacks_unlanded() -> None:
    assert picks.first(unlanded(CLEAN, (exit_codes.SUCCEEDED, str(generated.number()) + text_lines.LINE_END))) is True


def test_control_a_clean_checkout_level_with_origin_is_landed() -> None:
    assert picks.first(unlanded(CLEAN, (exit_codes.SUCCEEDED, closure.NOTHING_AHEAD + text_lines.LINE_END))) is False


def test_must_read_a_clean_checkout_at_origin_s_commit_as_landed_with_only_its_status() -> None:
    checkout, bench = folder(), Bench()
    level_with_origin(bench.files, checkout)
    found = closure.checkout_unlanded(checkout, {}, closure=bench.closure())
    assert (found, bench.git.calls) == (False, [(checkout, checkout_status.ARGUMENTS)])


def test_control_a_checkout_git_cannot_read_is_never_unlanded() -> None:
    assert picks.first(unlanded((generated.number(), None), (exit_codes.SUCCEEDED, str(generated.number())))) is False


def test_control_a_count_git_cannot_read_is_never_unlanded() -> None:
    assert picks.first(unlanded(CLEAN, (generated.number(), str(generated.number())))) is False


def test_must_answer_a_cached_dirty_checkout_with_no_git() -> None:
    bench, checkout = Bench(), folder()
    cache: closure.StatusCache = {closure.checkout_key(checkout): {relative()}}
    assert (closure.checkout_unlanded(checkout, cache, closure=bench.closure()), bench.git.calls) == (True, [])


def test_must_locate_an_edit_in_the_innermost_checkout_holding_it() -> None:
    repo, outer, inner_name, path = generated.repo_name(), folder(), generated.lowercase_token(), relative()
    inner = os.path.join(outer, inner_name)
    located = closure.edit_place([(outer, generated.repo_name()), (inner, repo)], absolute(inner, path))
    assert located == (repo, inner, path)


def test_control_an_edit_beside_every_checkout_is_located_nowhere() -> None:
    assert closure.edit_place([(folder(), generated.repo_name())], absolute(folder(), relative())) is None


def now_dirty(checkout: str, paths: list[str], status: Answer) -> tuple[list[str], RoutedGit]:
    git = RoutedGit(status_route(checkout, status))
    checkouts = [(checkout, generated.repo_name())]
    return closure.paths_now_dirty(paths, checkouts, {}, closure=Bench(git=git).closure()), git


def test_must_find_a_dirty_path_spelled_in_another_case() -> None:
    checkout, path = folder(), relative()
    edited = absolute(checkout, path)
    assert picks.first(now_dirty(checkout, [edited], (exit_codes.SUCCEEDED, status_output(path.upper())))) == [edited]


def test_control_an_unreadable_status_holds_nothing_dirty() -> None:
    checkout, path = folder(), relative()
    unreadable = (generated.number(), status_output(path))
    assert picks.first(now_dirty(checkout, [absolute(checkout, path)], unreadable)) == []


def test_must_read_one_status_for_every_edited_path_of_a_checkout() -> None:
    checkout, first, second = folder(), relative(), relative()
    paths = [absolute(checkout, first), absolute(checkout, second)]
    found, git = now_dirty(checkout, paths, (exit_codes.SUCCEEDED, status_output(first, second)))
    assert (found, git.calls) == (paths, [(checkout, checkout_status.ARGUMENTS)])


def test_must_read_a_positive_peer_wait_budget_from_the_environment() -> None:
    seconds = generated.number()
    assert closure.peer_wait_max_in({env_names.HARNESS_PEER_WAIT_MAX_SECONDS: str(seconds)}) == float(seconds)


def test_control_no_peer_wait_budget_reads_none() -> None:
    assert closure.peer_wait_max_in({}) is None


def test_control_a_budget_that_is_no_number_reads_none() -> None:
    assert closure.peer_wait_max_in({env_names.HARNESS_PEER_WAIT_MAX_SECONDS: generated.lowercase_token()}) is None


def test_control_a_budget_of_no_seconds_reads_none() -> None:
    assert closure.peer_wait_max_in({env_names.HARNESS_PEER_WAIT_MAX_SECONDS: str(closure.NO_SECONDS)}) is None


def test_must_read_the_declaration_through_the_closures_view() -> None:
    path, view = folder(), {generated.lowercase_token(): generated.text()}
    bench = Bench(views={path: view})
    assert closure.read_declaration(path, closure=bench.closure()) == view
