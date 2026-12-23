import json
import os
from collections.abc import Sequence

from harness.shared import exit_codes, plain_words, session_home
from harness.skills.config_audit import check_deletions as guard
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, FakeGit
from tests.words import drive

TSV_FILE = generated.extension()


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def git_answering(ignored: tuple[str, ...] = (), tracked: tuple[str, ...] = ()) -> FakeGit:
    def answer(checkout: str | None, arguments: tuple[str, ...]) -> tuple[int | None, str | None]:
        known = ignored if arguments[: len(guard.CHECK_IGNORE)] == guard.CHECK_IGNORE else tracked
        return (exit_codes.SUCCEEDED if picks.last(arguments) in known else exit_codes.FAILED), None

    return FakeGit(answer)


class Repo:
    def __init__(self, document: str | None = None) -> None:
        self.files = FakeFiles()
        self.root = drive_folder()
        self.files.make_dirs(os.path.join(self.root, session_home.DOT_GIT))
        self.folder = generated.lowercase_token()
        self.target = self.folder + guard.SLASH + generated.file_name(session_home.JSON_SUFFIX)
        if document is not None:
            self.files.write_text(self.path(), document)

    def path(self) -> str:
        return os.path.join(self.root, self.target)

    def classify(self, key: str, git: FakeGit, scope: str = guard.REPO_FILE) -> guard.Verdict:
        return guard.classify((scope, self.target, key), self.root, self.files, git)

    def tracked(self) -> FakeGit:
        return git_answering(tracked=(self.target,))


def settings(**values: object) -> str:
    return json.dumps(values)


def test_must_block_a_null_placeholder_in_a_tracked_repo_file() -> None:
    key = generated.uppercase_token()
    repo = Repo(settings(**{key: None}))
    verdict = repo.classify(key, repo.tracked())
    assert (verdict.status, verdict.rule) == (guard.BLOCK, guard.RULE_NULL_PLACEHOLDER)


def test_control_a_concrete_value_in_a_tracked_repo_file_is_allowed() -> None:
    key = generated.uppercase_token()
    repo = Repo(settings(**{key: generated.text()}))
    assert repo.classify(key, repo.tracked()) == guard.Verdict(
        (guard.REPO_FILE, repo.target, key), guard.ALLOW, guard.NO_RULE, guard.CONCRETE
    )


def test_must_block_a_nested_null_placeholder_by_its_colon_separated_key() -> None:
    outer, inner = generated.uppercase_token(), generated.uppercase_token()
    repo = Repo(settings(**{outer: {inner: None}}))
    assert repo.classify(outer + guard.KEY_SEPARATOR + inner, repo.tracked()).status == guard.BLOCK


def test_control_a_nested_concrete_value_is_allowed() -> None:
    outer, inner = generated.uppercase_token(), generated.uppercase_token()
    repo = Repo(settings(**{outer: {inner: True}}))
    assert repo.classify(outer + guard.KEY_SEPARATOR + inner, repo.tracked()).status == guard.ALLOW


def test_must_read_a_settings_file_that_opens_with_a_byte_order_mark() -> None:
    key = generated.uppercase_token()
    repo = Repo(plain_words.BYTE_ORDER_MARK + settings(**{key: None}))
    assert repo.classify(key, repo.tracked()).status == guard.BLOCK


def test_must_leave_a_key_the_file_lacks_unresolved() -> None:
    key = generated.uppercase_token()
    repo = Repo(settings(**{generated.uppercase_token(): None}))
    verdict = repo.classify(key, repo.tracked())
    assert (verdict.status, verdict.reason) == (guard.UNRESOLVED, guard.KEY_ABSENT.format(key=key))


def test_must_leave_a_file_that_is_not_json_unresolved() -> None:
    repo = Repo(generated.text())
    verdict = repo.classify(generated.uppercase_token(), repo.tracked())
    assert (verdict.status, verdict.reason.startswith(guard.UNPARSABLE_LEAD)) == (guard.UNRESOLVED, True)


def test_must_block_a_gitignored_file_not_named_like_a_secret() -> None:
    key = generated.uppercase_token()
    repo = Repo(settings(**{key: generated.text()}))
    verdict = repo.classify(key, git_answering(ignored=(repo.target,), tracked=(repo.target,)))
    assert (verdict.status, verdict.reason) == (guard.BLOCK, guard.GITIGNORED)


def test_must_leave_a_file_git_does_not_track_unresolved() -> None:
    key = generated.uppercase_token()
    repo = Repo(settings(**{key: generated.text()}))
    verdict = repo.classify(key, git_answering())
    assert (verdict.status, verdict.reason) == (guard.UNRESOLVED, guard.UNTRACKED)


def test_must_leave_a_check_ignore_that_could_not_run_unresolved_never_allowed() -> None:
    key = generated.uppercase_token()
    repo = Repo(settings(**{key: generated.text()}))
    verdict = repo.classify(key, FakeGit(lambda checkout, arguments: (None, None)))
    assert (verdict.status, verdict.reason) == (guard.UNRESOLVED, guard.CHECK_IGNORE_FAILED)


def ignore_found_list_failed(checkout: str | None, arguments: tuple[str, ...]) -> tuple[int | None, str | None]:
    return (exit_codes.FAILED, None) if arguments[: len(guard.CHECK_IGNORE)] == guard.CHECK_IGNORE else (None, None)


def test_must_leave_an_ls_files_that_could_not_run_unresolved() -> None:
    key = generated.uppercase_token()
    repo = Repo(settings(**{key: generated.text()}))
    verdict = repo.classify(key, FakeGit(ignore_found_list_failed))
    assert (verdict.status, verdict.reason) == (guard.UNRESOLVED, guard.LS_FILES_FAILED)


def test_must_ask_git_about_the_target_relative_to_its_repo_with_forward_slashes() -> None:
    key = generated.uppercase_token()
    repo = Repo(settings(**{key: generated.text()}))
    git = repo.tracked()
    repo.classify(key, git)
    assert git.calls == [
        (repo.root, (*guard.CHECK_IGNORE, repo.target)),
        (repo.root, (*guard.LS_FILES, repo.target)),
    ]


def test_must_block_an_env_file_by_its_name() -> None:
    repo = Repo()
    target = repo.folder + guard.SLASH + guard.ENV_FILE + "." + generated.lowercase_token()
    verdict = guard.classify(
        (guard.REPO_FILE, target, generated.uppercase_token()), repo.root, repo.files, repo.tracked()
    )
    assert (verdict.status, verdict.rule) == (guard.BLOCK, guard.RULE_LOCAL_SECRET)


def test_must_block_a_declared_local_secret_store_whatever_its_name() -> None:
    repo = Repo(settings())
    verdict = repo.classify(generated.uppercase_token(), repo.tracked(), scope=guard.LOCAL_SECRET_FILE)
    assert (verdict.status, verdict.reason) == (guard.BLOCK, guard.LOCAL_SECRET)


def test_must_block_anything_under_a_user_secrets_folder() -> None:
    repo = Repo()
    target = guard.SLASH.join(
        [generated.lowercase_token(), guard.USER_SECRETS_FOLDER, generated.file_name(session_home.JSON_SUFFIX)]
    )
    verdict = guard.classify(
        (guard.REPO_FILE, target, generated.uppercase_token()), repo.root, repo.files, repo.tracked()
    )
    assert (verdict.status, verdict.rule) == (guard.BLOCK, guard.RULE_USER_SECRETS)


def test_must_leave_a_missing_file_unresolved() -> None:
    repo = Repo()
    verdict = repo.classify(generated.uppercase_token(), repo.tracked())
    assert (verdict.status, verdict.reason) == (guard.UNRESOLVED, guard.FILE_NOT_FOUND.format(path=repo.path()))


def test_must_leave_an_unknown_scope_unresolved() -> None:
    repo, scope = Repo(settings()), generated.lowercase_token()
    verdict = repo.classify(generated.uppercase_token(), repo.tracked(), scope=scope)
    assert (verdict.status, verdict.rule, verdict.reason) == (
        guard.UNRESOLVED,
        guard.RULE_SCOPE,
        guard.UNKNOWN_SCOPE.format(scope=scope),
    )


def test_must_allow_every_cullable_source_without_asking_git() -> None:
    git = git_answering()
    found = [
        guard.classify(
            (scope, generated.lowercase_token(), generated.uppercase_token()), drive_folder(), FakeFiles(), git
        )
        for scope in guard.CULLABLE_SCOPES
    ]
    assert ([verdict.status for verdict in found], git.calls) == (
        [guard.ALLOW, guard.ALLOW, guard.ALLOW, guard.ALLOW],
        [],
    )


def test_must_leave_an_absolute_path_with_no_git_repository_above_it_unresolved() -> None:
    files, target = FakeFiles(), os.path.join(drive_folder(), generated.file_name(session_home.JSON_SUFFIX))
    files.write_text(target, settings())
    verdict = guard.classify(
        (guard.REPO_FILE, target, generated.uppercase_token()), drive_folder(), files, git_answering()
    )
    assert (verdict.status, verdict.reason) == (guard.UNRESOLVED, guard.NO_GIT_ROOT.format(path=target))


def test_must_find_the_git_root_above_the_path() -> None:
    repo = Repo(settings())
    assert guard.find_git_root(repo.path(), repo.root, repo.files) == repo.root


def test_must_find_no_git_root_once_the_walk_reaches_the_ceiling() -> None:
    files, ceiling = FakeFiles(), drive_folder()
    files.make_dirs(os.path.join(os.path.dirname(ceiling), session_home.DOT_GIT))
    folder = os.path.join(ceiling, generated.lowercase_token())
    files.make_dirs(folder)
    assert guard.find_git_root(folder, ceiling, files) is None


def test_must_walk_a_colon_separated_key() -> None:
    outer, inner, value = generated.uppercase_token(), generated.uppercase_token(), generated.number()
    found = guard.lookup({outer: {inner: value}}, outer + guard.KEY_SEPARATOR + inner)
    assert found == (True, value)


def test_control_a_key_through_a_value_that_is_no_section_is_not_found() -> None:
    outer = generated.uppercase_token()
    found = guard.lookup({outer: generated.number()}, outer + guard.KEY_SEPARATOR + generated.uppercase_token())
    assert found == (False, None)


def test_must_read_plan_rows_and_number_the_malformed_lines() -> None:
    row = (generated.lowercase_token(), generated.lowercase_token(), generated.uppercase_token())
    malformed = generated.lowercase_token() + guard.TAB + generated.lowercase_token()
    comment = guard.COMMENT + generated.text()
    lines = [comment, generated.blank(), guard.TAB.join(row), malformed]
    assert guard.read_plan("\n".join(lines)) == ([row], [(len(lines), malformed)])


def test_must_print_each_verdict_with_its_rule_and_reason() -> None:
    scope, target, key = guard.REPO_FILE, generated.lowercase_token(), generated.uppercase_token()
    verdict = guard.Verdict((scope, target, key), guard.BLOCK, guard.RULE_NULL_PLACEHOLDER, guard.NULL_PLACEHOLDER)
    rule = guard.RULE_LABEL.format(rule=guard.RULE_NULL_PLACEHOLDER)
    width = len(guard.REPO_FILE)
    assert guard.report_lines([verdict], []) == [
        guard.VERDICT_LINE.format(status=guard.BLOCK, rule=rule, scope=scope, width=width, target=target, key=key),
        guard.REASON_LINE.format(gap=plain_words.SPACE, reason=guard.NULL_PLACEHOLDER),
    ]


def test_must_print_a_malformed_line_with_no_verdicts() -> None:
    number, line = generated.number(), generated.lowercase_token()
    found = guard.report_lines([], [(number, line)])
    assert found == [guard.MALFORMED.format(status=guard.UNRESOLVED, rule=guard.NO_RULE, number=number, line=line)]


class Plan:
    def __init__(self, *rows: tuple[str, ...]) -> None:
        self.repo = Repo(settings())
        self.path = os.path.join(drive_folder(), generated.file_name(TSV_FILE))
        self.repo.files.write_text(self.path, "".join(guard.TAB.join(row) + "\n" for row in rows))

    def run(self, *options: str) -> tuple[int, list[str]]:
        parsed = guard.parser().parse_args([self.path, guard.REPO_ROOT, self.repo.root, *options])
        return guard.run(parsed, self.repo.files, self.repo.tracked())


def cullable_row() -> tuple[str, str, str]:
    return guard.GITHUB_VAR, generated.lowercase_token(), generated.uppercase_token()


def summary(blocked: Sequence[object], unresolved: Sequence[object], allowed: Sequence[object]) -> str:
    rows = [*blocked, *unresolved, *allowed]
    return guard.SUMMARY.format(blocked=len(blocked), unresolved=len(unresolved), allowed=len(allowed), rows=len(rows))


def test_must_exit_0_when_every_row_is_allowed() -> None:
    allowed = [cullable_row()]
    code, lines = Plan(*allowed).run()
    assert (code, picks.last(lines)) == (exit_codes.SUCCEEDED, summary([], [], allowed))


def test_must_exit_1_on_a_blocked_row() -> None:
    plan = Plan(cullable_row())
    row = [guard.LOCAL_SECRET_FILE, plan.repo.target, generated.uppercase_token()]
    plan.repo.files.write_text(plan.path, guard.TAB.join(row))
    assert picks.first(plan.run()) == guard.BLOCKED_EXIT


def test_must_exit_2_on_an_unresolved_row() -> None:
    row = (generated.lowercase_token(), generated.lowercase_token(), generated.uppercase_token())
    assert picks.first(Plan(row).run()) == guard.UNRESOLVED_EXIT


def test_must_exit_2_on_a_malformed_line() -> None:
    plan, malformed = Plan(), [generated.lowercase_token()]
    plan.repo.files.write_text(plan.path, picks.first(malformed))
    code, lines = plan.run()
    assert (code, picks.last(lines)) == (guard.UNRESOLVED_EXIT, summary([], malformed, []))


def test_must_exit_3_when_the_blocked_count_disagrees_with_expect_blocked() -> None:
    expected, allowed, blocked = generated.number(), [cullable_row()], list[object]()
    code, lines = Plan(*allowed).run(guard.EXPECT_BLOCKED, str(expected))
    shown = summary(blocked, [], allowed)
    guarded = "\n".join([shown, guard.GUARD_BROKEN.format(expected=expected, blocked=len(blocked))])
    assert (code, picks.last(lines)) == (guard.BROKEN_EXIT, guarded)


def test_control_a_blocked_count_matching_expect_blocked_exits_by_the_verdicts() -> None:
    blocked: list[object] = []
    assert picks.first(Plan(cullable_row()).run(guard.EXPECT_BLOCKED, str(len(blocked)))) == exit_codes.SUCCEEDED


def test_must_exit_3_for_a_missing_plan() -> None:
    plan = Plan()
    plan.repo.files.remove(plan.path)
    assert plan.run() == (guard.BROKEN_EXIT, [guard.NO_PLAN.format(path=plan.path)])


def test_must_recognize_a_local_secret_file_by_name() -> None:
    assert [
        guard.is_local_secret_path(guard.ENV_FILE),
        guard.is_local_secret_path(guard.ENV_FILE + "." + generated.lowercase_token()),
        guard.is_local_secret_path(picks.first(guard.LOCAL_SECRET_NAMES)),
        guard.is_local_secret_path(picks.second(guard.LOCAL_SECRET_NAMES).upper()),
        guard.is_local_secret_path(generated.file_name(session_home.JSON_SUFFIX)),
    ] == [True, True, True, True, False]
