import dataclasses
import json
import os
from collections.abc import Callable
from typing import Any

from harness.hooks import merged_branches as merged
from harness.hooks import transcript_index
from harness.shared import claude_code_protocol, exit_codes, git_args, text_lines
from harness.testing import generated
from tests import picks, transcript_records
from tests.fakes import FakeFiles, FakeGit, RefusingFolders, RefusingOpens, dropped

CHERRY_LANDED = "-"
CHERRY_MISSING = "+"
QUOTED = '"{}"'


def printed(*lines: str) -> str:
    return "".join(line + text_lines.LINE_END for line in lines)


def commit() -> str:
    return generated.commit_sha()


def folder() -> str:
    return os.path.join(generated.lowercase_token(), generated.lowercase_token())


def git_in(repo: str, *words: str) -> str:
    return " ".join([git_args.GIT, merged.IN_REPO, repo, *words])


def worktree_add(repo: str, branch: str, worktree: str, flag: str = git_args.NEW_BRANCH) -> str:
    return git_in(
        QUOTED.format(repo), *merged.WORKTREE_ADD, flag, branch, QUOTED.format(worktree), git_args.ORIGIN_MAIN
    )


def test_worktree_add_with_a_quoted_path_holding_a_space_makes_a_branch() -> None:
    repo = os.path.join(generated.text(), generated.repo_name())
    branch, worktree = generated.lowercase_token(), os.path.join(generated.text(), generated.lowercase_token())
    assert merged.branch_made(worktree_add(repo, branch, worktree)) == (repo, branch, worktree)


def test_worktree_add_with_the_uppercase_flag_makes_a_branch() -> None:
    repo, branch, worktree = folder(), generated.lowercase_token(), folder()
    assert merged.branch_made(worktree_add(repo, branch, worktree, git_args.RESET_BRANCH)) == (repo, branch, worktree)


def test_worktree_add_skips_a_flag_with_a_value() -> None:
    repo, branch, worktree = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    command = git_in(
        repo,
        *merged.WORKTREE_ADD,
        picks.first(merged.VALUE_FLAGS),
        generated.lowercase_token(),
        git_args.NEW_BRANCH,
        branch,
        worktree,
    )
    assert merged.branch_made(command) == (repo, branch, worktree)


def test_checkout_makes_a_branch_with_no_worktree() -> None:
    repo, branch = generated.lowercase_token(), generated.lowercase_token()
    assert merged.branch_made(git_in(repo, merged.CHECKOUT, git_args.NEW_BRANCH, branch)) == (repo, branch, None)


def test_switch_makes_a_branch_with_no_worktree() -> None:
    repo, branch = generated.lowercase_token(), generated.lowercase_token()
    assert merged.branch_made(git_in(repo, merged.SWITCH, git_args.SWITCH_CREATE, branch)) == (repo, branch, None)


def test_control_worktree_add_naming_no_new_branch_makes_none() -> None:
    command = git_in(generated.lowercase_token(), *merged.WORKTREE_ADD, folder(), generated.lowercase_token())
    assert merged.branch_made(command) is None


def test_control_a_plain_checkout_makes_none() -> None:
    assert merged.branch_made(git_in(generated.lowercase_token(), merged.CHECKOUT, generated.lowercase_token())) is None


def test_control_git_naming_no_repo_makes_none() -> None:
    command = " ".join([git_args.GIT, *merged.WORKTREE_ADD, git_args.NEW_BRANCH, generated.lowercase_token(), folder()])
    assert merged.branch_made(command) is None


def shell(command: str, name: str = claude_code_protocol.POWERSHELL) -> dict[str, Any]:
    block = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.TOOL_NAME_FIELD: name,
        claude_code_protocol.TOOL_INPUT_FIELD: {claude_code_protocol.COMMAND: command},
    }
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [block]},
    }


def append(files: FakeFiles, path: str, *records: dict[str, Any]) -> None:
    held = [files.texts[path]] if path in files.texts else []
    files.write_text(path, "".join([*held, printed(*(json.dumps(record) for record in records))]))


def checkout_call(repo: str, branch: str) -> dict[str, Any]:
    return shell(git_in(repo, merged.CHECKOUT, git_args.NEW_BRANCH, branch))


def test_must_pass_over_a_line_opening_as_bookkeeping_that_makes_a_branch() -> None:
    planted = transcript_records.bookkeeping_opened_where_json_loads_keeps_the_last_type(
        checkout_call(generated.lowercase_token(), generated.lowercase_token())
    )
    assert merged.folded_branches(planted, []) == []


def test_control_the_same_call_opening_as_itself_makes_its_branch() -> None:
    repo, branch = generated.lowercase_token(), generated.lowercase_token()
    line = transcript_records.compact_line(checkout_call(repo, branch))
    assert merged.folded_branches(line, []) == [[repo, branch, None]]


def test_branches_made_reads_the_sessions_shell_calls_and_latches_the_offset() -> None:
    files, transcript, state, session = FakeFiles(), folder(), folder(), generated.session_id()
    repo, one, two = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    append(
        files,
        transcript,
        shell(git_in(repo, merged.CHECKOUT, git_args.NEW_BRANCH, one)),
        shell(git_in(repo, merged.CHECKOUT, generated.lowercase_token())),
    )
    assert merged.branches_made(transcript, state, session, files, record=dropped) == [(repo, one, None)]
    append(files, transcript, shell(git_in(repo, merged.SWITCH, git_args.SWITCH_CREATE, two)))
    assert merged.branches_made(transcript, state, session, files, record=dropped) == [
        (repo, one, None),
        (repo, two, None),
    ]
    latched = json.loads(files.read_text(merged.latch_path(state, session)))
    assert latched[merged.OFFSET] == files.size(transcript)


@dataclasses.dataclass(frozen=True)
class BudgetedBranches:
    found: list[Any]
    first: tuple[str, str, None]
    second: tuple[str, str, None]
    behind: list[str]


def budgeted_branches(budget_of: Callable[[int, int], int]) -> BudgetedBranches:
    files, transcript, state, session = FakeFiles(), folder(), folder(), generated.session_id()
    repo, one, two = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    append(files, transcript, checkout_call(repo, one))
    first_size = files.size(transcript)
    append(files, transcript, checkout_call(repo, two))
    with transcript_index.watched(budget_of(first_size, files.size(transcript))) as watch:
        found = merged.branches_made(transcript, state, session, files, record=dropped)
    return BudgetedBranches(found, (repo, one, None), (repo, two, None), watch.behind)


def test_must_read_branches_no_further_than_the_watch_budget_and_mark_them_behind() -> None:
    read = budgeted_branches(lambda first, _size: first)
    assert (read.found, read.behind) == ([read.first], [merged.BRANCHES_KIND])


def test_control_branches_whose_budget_covers_the_transcript_mark_nothing() -> None:
    read = budgeted_branches(lambda _first, size: size)
    assert (read.found, read.behind) == ([read.first, read.second], [])


def charged_branches(files: FakeFiles) -> tuple[int, int]:
    transcript, state, repo = folder(), folder(), generated.lowercase_token()
    append(files, transcript, checkout_call(repo, generated.lowercase_token()))
    first_size = files.size(transcript)
    append(files, transcript, checkout_call(repo, generated.lowercase_token()))
    with transcript_index.watched(first_size) as watch:
        merged.branches_made(transcript, state, generated.session_id(), files, record=dropped)
    return watch.pool.spent, first_size


def test_must_refund_the_claim_of_a_branch_read_that_fails() -> None:
    spent, _ = charged_branches(RefusingOpens())
    assert spent == transcript_index.NO_BYTES


def test_control_a_branch_read_that_succeeds_keeps_its_claim() -> None:
    spent, first_size = charged_branches(FakeFiles())
    assert spent == first_size


def test_must_record_a_latch_that_cannot_be_written_and_still_name_the_branches() -> None:
    files, transcript, errors = RefusingFolders(), folder(), list[BaseException]()
    repo, branch = generated.lowercase_token(), generated.lowercase_token()
    append(files, transcript, shell(git_in(repo, merged.CHECKOUT, git_args.NEW_BRANCH, branch)))
    found = merged.branches_made(transcript, folder(), generated.session_id(), files, record=errors.append)
    assert (found, [isinstance(error, OSError) for error in errors]) == ([(repo, branch, None)], [True])


def test_control_a_command_the_operator_typed_or_a_read_makes_no_branch() -> None:
    files, transcript = FakeFiles(), folder()
    command = git_in(generated.lowercase_token(), merged.CHECKOUT, git_args.NEW_BRANCH, generated.lowercase_token())
    typed = {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: command},
    }
    append(files, transcript, typed, shell(command, name=claude_code_protocol.READ))
    assert merged.branches_made(transcript, folder(), generated.session_id(), files, record=dropped) == []


def latch(files: FakeFiles, state: str, session: str, offset: int, made: list[list[str | None]]) -> None:
    files.write_text(merged.latch_path(state, session), json.dumps({merged.OFFSET: offset, merged.MADE: made}))


def test_a_transcript_shorter_than_the_latch_is_folded_again() -> None:
    files, transcript, state, session = FakeFiles(), folder(), folder(), generated.session_id()
    repo, branch = generated.lowercase_token(), generated.lowercase_token()
    append(files, transcript, shell(git_in(repo, merged.CHECKOUT, git_args.NEW_BRANCH, branch)))
    latch(
        files, state, session, files.size(transcript) + generated.number(), [[repo, generated.lowercase_token(), None]]
    )
    assert merged.branches_made(transcript, state, session, files, record=dropped) == [(repo, branch, None)]


def test_with_no_transcript_the_latched_branches_stand() -> None:
    files, state, session = FakeFiles(), folder(), generated.session_id()
    made = [generated.lowercase_token(), generated.lowercase_token(), None]
    latch(files, state, session, generated.number(), [made])
    assert merged.branches_made(None, state, session, files, record=dropped) == [tuple(made)]


def test_an_unreadable_transcript_leaves_the_latched_branches_standing() -> None:
    files, state, session = FakeFiles(), folder(), generated.session_id()
    made: list[str | None] = [generated.lowercase_token(), generated.lowercase_token(), folder()]
    latch(files, state, session, generated.number(), [made])
    assert merged.branches_made(folder(), state, session, files, record=dropped) == [tuple(made)]


@dataclasses.dataclass(frozen=True)
class Answers:
    tip: str | None
    made_at: str
    dirty: str = dataclasses.field(default_factory=printed)
    ancestor: int = exit_codes.SUCCEEDED
    cherry: str | None = None


def git_answers(given: Answers) -> Callable[[str | None, tuple[str, ...]], tuple[int | None, str]]:
    def answer(checkout: str | None, arguments: tuple[str, ...]) -> tuple[int | None, str]:
        return {
            git_args.REV_PARSE: (exit_codes.FAILED, generated.lowercase_token())
            if given.tip is None
            else (exit_codes.SUCCEEDED, given.tip),
            merged.REFLOG: (
                exit_codes.SUCCEEDED,
                printed(*(line for line in (given.tip, given.made_at) if line is not None)),
            ),
            git_args.STATUS: (exit_codes.SUCCEEDED, given.dirty),
            git_args.MERGE_BASE: (given.ancestor, generated.lowercase_token()),
            merged.CHERRY: (exit_codes.FAILED, generated.lowercase_token())
            if given.cherry is None
            else (exit_codes.SUCCEEDED, given.cherry),
        }[picks.first(arguments)]

    return answer


class Branch:
    def __init__(self, worktree_present: bool = True) -> None:
        self.repo, self.branch, self.worktree = folder(), generated.lowercase_token(), folder()
        self.tip, self.made_at, self.landing = commit(), commit(), generated.text()
        self.files = FakeFiles()
        if worktree_present:
            self.files.make_dirs(self.worktree)

    def answers(self, **changed: Any) -> Answers:
        return dataclasses.replace(Answers(self.tip, self.made_at), **changed)

    def owed(self, worktree: str | None, answers: Answers | None = None) -> str | None:
        runner = FakeGit(git_answers(answers or self.answers()))
        return merged.merged_and_present(self.repo, self.branch, worktree, self.files, runner, lambda _: self.landing)

    def line(self, *commands: str) -> str:
        delete = merged.BRANCH_DELETE.format(repo=self.repo, branch=self.branch)
        return merged.OWED.format(
            branch=self.branch, repo=self.repo, commands=merged.THEN.join([self.landing, *commands, delete])
        )


def test_a_merged_branch_with_its_worktree_owes_the_landing_then_remove_then_delete() -> None:
    made = Branch()
    remove = merged.WORKTREE_REMOVE.format(repo=made.repo, worktree=made.worktree)
    assert made.owed(made.worktree) == made.line(remove)


def test_a_merged_branch_made_by_checkout_owes_the_landing_then_delete() -> None:
    made = Branch()
    assert made.owed(None) == made.line()


def test_a_merged_branch_whose_worktree_is_gone_owes_no_remove() -> None:
    made = Branch(worktree_present=False)
    assert made.owed(made.worktree) == made.line()


def test_a_squash_merged_branch_counts_when_cherry_marks_every_commit_landed() -> None:
    made = Branch()
    assert (
        made.owed(None, made.answers(ancestor=exit_codes.FAILED, cherry=f"{CHERRY_LANDED} {made.tip}")) == made.line()
    )


def test_control_a_deleted_branch_owes_nothing() -> None:
    made = Branch()
    assert made.owed(None, made.answers(tip=None)) is None


def test_control_a_branch_with_no_commit_since_it_was_made_owes_nothing() -> None:
    made = Branch()
    assert made.owed(None, made.answers(made_at=made.tip)) is None


def test_control_an_unmerged_branch_owes_nothing() -> None:
    made = Branch()
    assert made.owed(None, made.answers(ancestor=exit_codes.FAILED)) is None


def test_control_a_branch_with_a_commit_origin_lacks_owes_nothing() -> None:
    made = Branch()
    assert made.owed(None, made.answers(ancestor=exit_codes.FAILED, cherry=f"{CHERRY_MISSING} {made.tip}")) is None


def test_control_a_merged_branch_whose_worktree_holds_uncommitted_work_owes_nothing() -> None:
    made = Branch()
    assert made.owed(made.worktree, made.answers(dirty=generated.text())) is None


def own_worktree(folder_name: str) -> str:
    return os.path.join(folder(), folder_name, generated.repo_name())


def test_the_sessions_own_worktree_is_its_own() -> None:
    session = generated.session_id()
    assert merged.own_session_worktree(session, own_worktree(session), session) is True


def test_control_its_id_as_a_branch_outside_its_folder_is_not_its_own() -> None:
    session = generated.session_id()
    assert merged.own_session_worktree(session, own_worktree(generated.lowercase_token()), session) is False


def test_control_another_sessions_worktree_is_not_its_own() -> None:
    session, other = generated.session_id(), generated.session_id()
    assert merged.own_session_worktree(other, own_worktree(other), session) is False


def merged_problems(branch_is_session: bool, finishing: bool) -> tuple[list[str], str]:
    files, transcript, session = FakeFiles(), folder(), generated.session_id()
    repo, landing = folder(), generated.text()
    branch = session if branch_is_session else generated.lowercase_token()
    worktree = own_worktree(session)
    files.make_dirs(worktree)
    append(files, transcript, shell(worktree_add(repo, branch, worktree)))
    runner = FakeGit(git_answers(Answers(commit(), commit())))
    found = merged.problems(
        transcript, folder(), session, files, runner, lambda _: landing, finishing=finishing, record=dropped
    )
    remove = merged.WORKTREE_REMOVE.format(repo=repo, worktree=worktree)
    delete = merged.BRANCH_DELETE.format(repo=repo, branch=branch)
    return found, merged.OWED.format(branch=branch, repo=repo, commands=merged.THEN.join([landing, remove, delete]))


def test_problems_keeps_the_own_worktree_mid_session() -> None:
    assert picks.first(merged_problems(branch_is_session=True, finishing=False)) == []


def test_problems_counts_the_own_worktree_when_finishing() -> None:
    found, line = merged_problems(branch_is_session=True, finishing=True)
    assert found == [line]


def test_control_problems_counts_a_feature_branch_mid_session() -> None:
    found, line = merged_problems(branch_is_session=False, finishing=False)
    assert found == [line]
