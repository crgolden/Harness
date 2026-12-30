import copy
import dataclasses
import json
import os
from collections.abc import Callable
from typing import Any

from harness.hooks import merged_branches as merged
from harness.shared import claude_code_protocol, exit_codes, git_args, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, FakeGit, RefusingFolders, RefusingOpens, dropped, fake_adapters
from tests.transcripts import transcript_fixtures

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
        claude_code_protocol.BLOCK_ID: generated.lowercase_token(),
        claude_code_protocol.TOOL_NAME_FIELD: name,
        claude_code_protocol.TOOL_INPUT_FIELD: {claude_code_protocol.COMMAND: command},
    }
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [block]},
    }


def append(files: FakeFiles, transcript: handle.Session, *records: dict[str, Any]) -> None:
    transcript_fixtures.append_text(files, transcript, printed(*(json.dumps(record) for record in records)))


def checkout_call(repo: str, branch: str) -> dict[str, Any]:
    return shell(git_in(repo, merged.CHECKOUT, git_args.NEW_BRANCH, branch))


def made_in(
    files: FakeFiles,
    transcript: handle.Session,
    state: str,
    session: str,
    record: Callable[[BaseException], None] = dropped,
) -> list[merged.Branch]:
    made = merged.process_branches(fake_adapters(files=files))
    return merged.branches_made(transcript, state, session, files, record=record, made=made)


def test_must_add_the_branch_a_shell_command_makes() -> None:
    files, transcript = FakeFiles(), handle.named(folder())
    repo, branch = generated.lowercase_token(), generated.lowercase_token()
    append(files, transcript, checkout_call(repo, branch))
    assert made_in(files, transcript, folder(), generated.session_id()) == [(repo, branch, None)]


def test_control_a_branch_already_made_is_not_added_again() -> None:
    files, transcript = FakeFiles(), handle.named(folder())
    repo, branch = generated.lowercase_token(), generated.lowercase_token()
    append(files, transcript, checkout_call(repo, branch), checkout_call(repo, branch))
    assert made_in(files, transcript, folder(), generated.session_id()) == [(repo, branch, None)]


def test_control_a_branch_command_whose_result_failed_makes_no_branch() -> None:
    files, transcript = FakeFiles(), handle.named(folder())
    made = checkout_call(generated.lowercase_token(), generated.lowercase_token())
    used = made[claude_code_protocol.MESSAGE][claude_code_protocol.CONTENT][0][claude_code_protocol.BLOCK_ID]
    failed = {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.MESSAGE: {
            claude_code_protocol.CONTENT: [
                {
                    claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
                    claude_code_protocol.TOOL_USE_ID: used,
                    claude_code_protocol.CONTENT: generated.text(),
                    claude_code_protocol.IS_ERROR: True,
                }
            ]
        },
    }
    append(files, transcript, made, failed)
    assert made_in(files, transcript, folder(), generated.session_id()) == []


def test_branches_made_reads_the_sessions_shell_calls_and_latches_them() -> None:
    files, transcript, state, session = FakeFiles(), handle.named(folder()), folder(), generated.session_id()
    repo, one, two = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    append(
        files,
        transcript,
        shell(git_in(repo, merged.CHECKOUT, git_args.NEW_BRANCH, one)),
        shell(git_in(repo, merged.CHECKOUT, generated.lowercase_token())),
    )
    assert made_in(files, transcript, state, session) == [(repo, one, None)]
    append(files, transcript, shell(git_in(repo, merged.SWITCH, git_args.SWITCH_CREATE, two)))
    assert made_in(files, transcript, state, session) == [(repo, one, None), (repo, two, None)]
    latched = json.loads(files.read_text(merged.latch_path(state, session)))
    assert latched == {merged.MADE: [[repo, one, None], [repo, two, None]]}


def test_must_name_no_branches_when_the_transcript_cannot_be_read() -> None:
    files, transcript = RefusingOpens(), handle.named(folder())
    append(files, transcript, checkout_call(generated.lowercase_token(), generated.lowercase_token()))
    assert made_in(files, transcript, folder(), generated.session_id()) == []


def test_must_keep_the_latched_branches_when_the_transcript_cannot_be_read() -> None:
    files, transcript, state, session = RefusingOpens(), handle.named(folder()), folder(), generated.session_id()
    repo, branch = generated.lowercase_token(), generated.lowercase_token()
    append(files, transcript, checkout_call(generated.lowercase_token(), generated.lowercase_token()))
    latch(files, state, session, [repo, branch, None])
    assert made_in(files, transcript, state, session) == [(repo, branch, None)]


def test_must_record_a_latch_that_cannot_be_written_and_still_name_the_branches() -> None:
    files, transcript, errors = RefusingFolders(), handle.named(folder()), list[BaseException]()
    repo, branch = generated.lowercase_token(), generated.lowercase_token()
    append(files, transcript, shell(git_in(repo, merged.CHECKOUT, git_args.NEW_BRANCH, branch)))
    found = made_in(files, transcript, folder(), generated.session_id(), errors.append)
    assert (found, [isinstance(error, OSError) for error in errors]) == ([(repo, branch, None)], [True])


def test_control_a_command_the_operator_typed_or_a_read_makes_no_branch() -> None:
    files, transcript = FakeFiles(), handle.named(folder())
    command = git_in(generated.lowercase_token(), merged.CHECKOUT, git_args.NEW_BRANCH, generated.lowercase_token())
    typed = {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: command},
    }
    append(files, transcript, typed, shell(command, name=claude_code_protocol.READ))
    assert made_in(files, transcript, folder(), generated.session_id()) == []


def latch(files: FakeFiles, state: str, session: str, made: list[str | None]) -> None:
    files.write_text(merged.latch_path(state, session), json.dumps({merged.MADE: [made]}))


def test_with_no_transcript_the_latched_branches_stand() -> None:
    files, state, session = FakeFiles(), folder(), generated.session_id()
    made: list[str | None] = [generated.lowercase_token(), generated.lowercase_token(), None]
    latch(files, state, session, made)
    read = merged.process_branches(fake_adapters(files=files))
    assert merged.branches_made(handle.EMPTY, state, session, files, record=dropped, made=read) == [tuple(made)]


def test_a_missing_transcript_leaves_the_latched_branches_standing() -> None:
    files, state, session = FakeFiles(), folder(), generated.session_id()
    made: list[str | None] = [generated.lowercase_token(), generated.lowercase_token(), folder()]
    latch(files, state, session, made)
    assert made_in(files, handle.named(folder()), state, session) == [tuple(made)]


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
        return copy.replace(Answers(self.tip, self.made_at), **changed)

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
    files, transcript, session = FakeFiles(), handle.named(folder()), generated.session_id()
    repo, landing = folder(), generated.text()
    branch = session if branch_is_session else generated.lowercase_token()
    worktree = own_worktree(session)
    files.make_dirs(worktree)
    append(files, transcript, shell(worktree_add(repo, branch, worktree)))
    runner = FakeGit(git_answers(Answers(commit(), commit())))
    made = merged.process_branches(fake_adapters(files=files))
    found = merged.problems(
        transcript, folder(), session, files, runner, lambda _: landing, finishing=finishing, record=dropped, made=made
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


class ResetWorktree:
    def __init__(self) -> None:
        self.files, self.session, self.landing = FakeFiles(), generated.session_id(), generated.text()
        self.repo, self.worktree = folder(), own_worktree(self.session)
        self.files.make_dirs(self.worktree)

    def problems(self, reset_in: str, reset_branch: str, finishing: bool) -> list[str]:
        transcript = handle.named(folder())
        append(
            self.files,
            transcript,
            shell(worktree_add(self.repo, self.session, self.worktree)),
            shell(git_in(reset_in, merged.CHECKOUT, git_args.RESET_BRANCH, reset_branch, git_args.ORIGIN_MAIN)),
        )
        return merged.problems(
            transcript,
            folder(),
            self.session,
            self.files,
            FakeGit(git_answers(Answers(commit(), commit()))),
            lambda _: self.landing,
            finishing=finishing,
            record=dropped,
            made=merged.process_branches(fake_adapters(files=self.files)),
        )

    def owed(self, repo: str, branch: str, *commands: str) -> str:
        delete = merged.BRANCH_DELETE.format(repo=repo, branch=branch)
        return merged.OWED.format(
            branch=branch, repo=repo, commands=merged.THEN.join([self.landing, *commands, delete])
        )


def test_a_branch_reset_inside_its_own_worktree_owes_nothing_mid_session() -> None:
    made = ResetWorktree()
    assert made.problems(made.worktree, made.session, finishing=False) == []


def test_a_branch_reset_inside_its_own_worktree_is_owed_once_when_finishing() -> None:
    made = ResetWorktree()
    remove = merged.WORKTREE_REMOVE.format(repo=made.repo, worktree=made.worktree)
    assert made.problems(made.worktree, made.session, finishing=True) == [made.owed(made.repo, made.session, remove)]


def test_control_a_branch_reset_outside_its_worktree_is_still_owed() -> None:
    made, elsewhere = ResetWorktree(), folder()
    assert made.problems(elsewhere, made.session, finishing=False) == [made.owed(elsewhere, made.session)]


def test_control_another_branch_made_inside_the_worktree_is_still_owed() -> None:
    made, other = ResetWorktree(), generated.lowercase_token()
    assert made.problems(made.worktree, other, finishing=False) == [made.owed(made.worktree, other)]
