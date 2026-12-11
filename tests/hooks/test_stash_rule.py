from harness.hooks import shell_command_rules as rules
from harness.shared import exit_codes, git_args, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeGit
from tests.hooks.shell_bench import Bench, option
from tests.words import folder, line, word

POSITION = "@{{{}}}"


class Stash:
    def __init__(self) -> None:
        self.session = generated.session_id()
        self.peer = generated.session_id()
        self.own = generated.hex_token(rules.HASH_LONGEST)
        self.theirs = generated.hex_token(rules.HASH_LONGEST)
        self.worktree = folder(word(), self.session)
        self.own_ref = rules.SESSION_STASH_REF.format(session=self.session)
        self.peer_ref = rules.SESSION_STASH_REF.format(session=self.peer)

    def owned(self, directory: str | None, session_id: str) -> set[str] | None:
        return {self.own} if session_id == self.session else {self.theirs}

    def judge(self, *words: str) -> str | None:
        return rules.stash_violation(line(git_args.GIT, *words), self.session, self.owned)

    def stash(self, *words: str) -> str | None:
        return self.judge(rules.STASH, *words)

    def in_worktree(self, *words: str) -> str | None:
        return self.judge(rules.DIRECTORY_OPTION, self.worktree, *words)


def unread(directory: str | None, session_id: str) -> None:
    return None


def position() -> str:
    return rules.STASH + POSITION.format(generated.number())


def test_must_refuse_a_bare_stash() -> None:
    assert Stash().stash() == rules.STACK_WRITE.format(words=rules.BARE_STASH)


def test_must_refuse_a_stash_push_in_a_worktree() -> None:
    found = rules.STACK_WRITE.format(words=rules.STASH_DEFAULT_ACTION)
    assert Stash().in_worktree(rules.STASH, rules.STASH_DEFAULT_ACTION) == found


def test_must_refuse_a_push_carrying_the_session_id_as_its_message() -> None:
    stash = Stash()
    found = rules.STACK_WRITE.format(words=line(rules.STASH_DEFAULT_ACTION, rules.MESSAGE, stash.session))
    assert stash.stash(rules.STASH_DEFAULT_ACTION, rules.MESSAGE, stash.session) == found


def test_must_refuse_any_other_write_of_the_stack() -> None:
    action, value = word(), word()
    assert Stash().stash(action, value) == rules.STACK_WRITE.format(words=line(action, value))


def test_must_refuse_a_pop_by_its_position() -> None:
    found = rules.POSITION_ONLY.format(action=picks.first(rules.STASH_POSITION_ACTIONS))
    assert Stash().stash(picks.first(rules.STASH_POSITION_ACTIONS), position()) == found


def test_must_refuse_a_drop() -> None:
    found = rules.POSITION_ONLY.format(action=picks.second(rules.STASH_POSITION_ACTIONS))
    assert Stash().stash(picks.second(rules.STASH_POSITION_ACTIONS)) == found


def test_must_refuse_a_pop_behind_the_call_operator() -> None:
    stash = Stash()
    command = line(
        rules.CALL_OPERATOR,
        git_args.GIT,
        rules.DIRECTORY_OPTION,
        stash.worktree,
        rules.STASH,
        picks.first(rules.STASH_POSITION_ACTIONS),
    )
    found = rules.POSITION_ONLY.format(action=picks.first(rules.STASH_POSITION_ACTIONS))
    assert rules.stash_violation(command, stash.session, stash.owned) == found


def test_must_refuse_an_autostash_on_any_subcommand() -> None:
    assert Stash().in_worktree(word(), rules.AUTOSTASH, word()) == rules.AUTOSTASH_FOUND


def test_must_refuse_an_apply_by_position() -> None:
    target = position()
    found = rules.AT_POSITION.format(action=picks.first(rules.STASH_BY_COMMIT), target=target)
    assert Stash().stash(picks.first(rules.STASH_BY_COMMIT), target) == found


def test_must_refuse_an_apply_by_a_bare_position() -> None:
    target = str(generated.number())
    found = rules.AT_POSITION.format(action=picks.first(rules.STASH_BY_COMMIT), target=target)
    assert Stash().stash(picks.first(rules.STASH_BY_COMMIT), option(), target) == found


def test_must_refuse_a_branch_from_a_position() -> None:
    target = position()
    found = rules.AT_POSITION.format(action=rules.BRANCH, target=target)
    assert Stash().stash(rules.BRANCH, word(), target) == found


def test_must_refuse_an_apply_naming_no_commit() -> None:
    found = rules.NO_COMMIT_NAMED.format(action=picks.first(rules.STASH_BY_COMMIT))
    assert Stash().stash(picks.first(rules.STASH_BY_COMMIT), option()) == found


def test_must_refuse_an_apply_naming_neither_a_ref_nor_a_hash() -> None:
    target = word() + "-" + word()
    found = rules.NOT_A_COMMIT.format(action=picks.first(rules.STASH_BY_COMMIT), target=target)
    assert Stash().stash(picks.first(rules.STASH_BY_COMMIT), target) == found


def test_must_refuse_an_apply_of_a_commit_another_session_set_aside() -> None:
    stash = Stash()
    found = rules.NOT_SET_ASIDE.format(action=picks.first(rules.STASH_BY_COMMIT), target=stash.theirs)
    assert stash.stash(picks.first(rules.STASH_BY_COMMIT), option(), stash.theirs) == found


def test_must_refuse_an_apply_of_their_short_hash() -> None:
    stash = Stash()
    short = stash.theirs[: rules.HASH_SHORTEST]
    found = rules.NOT_SET_ASIDE.format(action=picks.first(rules.STASH_BY_COMMIT), target=short)
    assert stash.stash(picks.first(rules.STASH_BY_COMMIT), short) == found


def test_must_refuse_a_branch_from_their_hash() -> None:
    stash = Stash()
    found = rules.NOT_SET_ASIDE.format(action=rules.BRANCH, target=stash.theirs)
    assert stash.stash(rules.BRANCH, word(), stash.theirs) == found


def test_control_an_apply_of_its_own_hash_passes() -> None:
    stash = Stash()
    assert stash.stash(picks.first(rules.STASH_BY_COMMIT), option(), stash.own) is None


def test_control_an_apply_of_its_own_short_hash_in_capitals_passes() -> None:
    stash = Stash()
    assert stash.stash(picks.first(rules.STASH_BY_COMMIT), stash.own[: rules.HASH_SHORTEST].upper()) is None


def test_control_an_apply_of_its_own_ref_in_a_worktree_passes() -> None:
    stash = Stash()
    assert stash.in_worktree(rules.STASH, picks.first(rules.STASH_BY_COMMIT), option(), stash.own_ref) is None


def test_control_a_branch_from_its_own_hash_passes() -> None:
    stash = Stash()
    assert stash.stash(rules.BRANCH, word(), stash.own) is None


def test_must_refuse_an_apply_by_hash_when_the_stash_list_cannot_be_read() -> None:
    stash = Stash()
    found = rules.LIST_UNREAD.format(action=picks.first(rules.STASH_BY_COMMIT), target=stash.own)
    command = line(git_args.GIT, rules.STASH, picks.first(rules.STASH_BY_COMMIT), stash.own)
    assert rules.stash_violation(command, stash.session, unread) == found


def test_control_an_apply_of_its_own_ref_needs_no_stash_list() -> None:
    stash = Stash()
    command = line(git_args.GIT, rules.STASH, picks.first(rules.STASH_BY_COMMIT), option(), stash.own_ref)
    assert rules.stash_violation(command, stash.session, unread) is None


def test_must_refuse_writing_another_sessions_ref() -> None:
    stash = Stash()
    assert stash.judge(word(), stash.peer_ref, stash.own) == rules.FOREIGN_REF.format(owner=stash.peer)


def test_must_refuse_another_sessions_ref_behind_an_option() -> None:
    stash = Stash()
    assert stash.judge(word(), option(), stash.peer_ref) == rules.FOREIGN_REF.format(owner=stash.peer)


def test_must_refuse_restoring_another_sessions_ref() -> None:
    stash = Stash()
    found = rules.FOREIGN_REF.format(owner=stash.peer)
    assert stash.stash(picks.first(rules.STASH_BY_COMMIT), option(), stash.peer_ref) == found


def test_control_a_stash_create_passes() -> None:
    assert Stash().in_worktree(rules.STASH, rules.STASH_CREATE) is None


def test_control_writing_its_own_ref_passes() -> None:
    stash = Stash()
    assert stash.in_worktree(word(), stash.own_ref, stash.own) is None


def test_control_its_own_ref_behind_an_option_passes() -> None:
    stash = Stash()
    assert stash.in_worktree(word(), option(), stash.own_ref) is None


def test_control_a_stash_list_passes() -> None:
    assert Stash().stash(picks.first(rules.STASH_READS), option()) is None


def test_control_a_stash_show_passes() -> None:
    stash = Stash()
    assert stash.stash(picks.second(rules.STASH_READS), stash.own) is None


def test_control_a_git_command_with_no_stash_passes() -> None:
    assert Stash().judge(picks.first(rules.READONLY_SUBCOMMANDS)) is None


def test_control_a_git_log_searching_for_the_word_stash_names_no_stash_invocation() -> None:
    assert (
        rules.stash_invocation(
            line(git_args.GIT, picks.second(rules.READONLY_SUBCOMMANDS), option(), rules.STASH, word())
        )
        is None
    )


def test_control_without_a_session_id_nothing_is_judged() -> None:
    stash = Stash()
    assert rules.stash_violation(line(git_args.GIT, rules.STASH), None, stash.owned) is None


def test_must_deny_a_push_naming_the_session_ref_recipe() -> None:
    session = generated.session_id()
    found = rules.STACK_WRITE.format(words=line(rules.STASH_DEFAULT_ACTION, rules.MESSAGE, session))
    reason = rules.STASH_REASON.format(found=found, session=session)
    command = line(git_args.GIT, rules.STASH, rules.STASH_DEFAULT_ACTION, rules.MESSAGE, session)
    assert Bench().decide(command, session) == (rules.DENY, reason, rules.DENIED)


def stack(*entries: tuple[str, str]) -> str:
    return text_lines.LINE_END.join(
        commit + rules.NUL + word() + rules.STASH_SUBJECT_SEPARATOR + message for commit, message in entries
    )


class StashAnswers:
    def __init__(self, listing: str, otherwise: tuple[int | None, str]) -> None:
        self.listing, self.otherwise = listing, otherwise

    def __call__(self, checkout: str | None, arguments: object) -> tuple[int | None, str]:
        return (exit_codes.SUCCEEDED, self.listing) if arguments == rules.STASH_LIST else self.otherwise


def test_must_own_the_stack_entries_carrying_the_session_id_and_the_session_ref() -> None:
    stash = Stash()
    ref = generated.hex_token(rules.HASH_LONGEST)
    listing = stack((stash.own.upper(), stash.session), (stash.theirs, stash.peer))
    git = FakeGit(StashAnswers(listing, (exit_codes.SUCCEEDED, ref + text_lines.LINE_END)))
    assert rules.owned_stash_commits(stash.worktree, stash.session, git) == {stash.own, ref}
    assert git.calls == [
        (stash.worktree, rules.STASH_LIST),
        (stash.worktree, (*rules.VERIFY_REF, stash.own_ref)),
    ]


def test_control_a_session_with_no_ref_owns_only_its_stack_entries() -> None:
    stash = Stash()
    git = FakeGit(StashAnswers(stack((stash.own, stash.session)), (exit_codes.FAILED, word())))
    assert rules.owned_stash_commits(None, stash.session, git) == {stash.own}


def test_control_an_entry_whose_message_only_contains_the_session_id_is_not_owned() -> None:
    stash = Stash()
    git = FakeGit(StashAnswers(stack((stash.own, stash.session + word())), (exit_codes.FAILED, word())))
    assert rules.owned_stash_commits(None, stash.session, git) == set()


def test_must_read_no_stash_list_when_git_fails() -> None:
    git = FakeGit(lambda checkout, arguments: (exit_codes.FAILED, word()))
    assert rules.owned_stash_commits(None, generated.session_id(), git) is None


def test_must_read_no_stash_list_when_git_cannot_start() -> None:
    git = FakeGit(lambda checkout, arguments: (None, word()))
    assert rules.owned_stash_commits(None, generated.session_id(), git) is None


def test_must_read_the_session_stash_through_the_shells_git() -> None:
    stash = Stash()
    git = FakeGit(StashAnswers(stack((stash.own, stash.session)), (exit_codes.FAILED, word())))
    command = line(
        git_args.GIT, rules.DIRECTORY_OPTION, stash.worktree, rules.STASH, picks.first(rules.STASH_BY_COMMIT), stash.own
    )
    assert Bench(git=git).decide(command, stash.session) == (rules.DEFER, None, rules.PASSED)
    assert picks.first(git.calls) == (stash.worktree, rules.STASH_LIST)
