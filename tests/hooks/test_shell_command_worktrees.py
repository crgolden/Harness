import json
import os

from harness.hooks import shell_command_rules as rules
from harness.shared import claude_code_protocol, git_args, plain_words, safe_names, text_lines
from harness.testing import generated
from tests import picks
from tests.hooks.shell_bench import Bench, ascending_moments, option, prefix_of, shown_ids
from tests.words import drive, folder, line, quoted, word


class Place:
    def __init__(self) -> None:
        root = drive()
        self.session = generated.session_id()
        self.profile = os.path.join(root, word())
        self.repo = generated.repo_name()
        self.checkout = os.path.join(root, word(), self.repo)
        self.worktree = rules.session_worktree_path(self.profile, self.session, self.repo)

    def add(self, *arguments: str) -> str:
        return line(git_args.GIT, rules.DIRECTORY_OPTION, quoted(self.checkout), rules.WORKTREE, rules.ADD, *arguments)

    def decide(self, command: str, bench: Bench | None = None) -> tuple[str, str | None, int]:
        return (bench or Bench()).decide(command, self.session, self.profile)


def handed_back() -> tuple[str, str | None, int]:
    return rules.DEFER, None, rules.PASSED


def test_control_a_worktree_add_on_the_session_branch_and_path_is_handed_back() -> None:
    place = Place()
    command = place.add(picks.first(rules.BRANCH_FLAGS), place.session, quoted(place.worktree), word())
    assert place.decide(command) == handed_back()


def test_control_a_worktree_add_of_the_existing_session_branch_is_handed_back() -> None:
    place = Place()
    assert place.decide(place.add(quoted(place.worktree), place.session)) == handed_back()


def test_control_a_worktree_of_another_repository_in_its_own_subfolder_is_handed_back() -> None:
    place = Place()
    other = generated.repo_name()
    command = line(
        git_args.GIT,
        rules.DIRECTORY_OPTION,
        quoted(folder(word(), other)),
        rules.WORKTREE,
        rules.ADD,
        picks.first(rules.BRANCH_FLAGS),
        place.session,
        quoted(rules.session_worktree_path(place.profile, place.session, other)),
    )
    assert place.decide(command) == handed_back()


def test_must_refuse_a_worktree_named_for_another_repository_than_its_checkout() -> None:
    place = Place()
    path = rules.session_worktree_path(place.profile, place.session, generated.repo_name())
    found = rules.WRONG_PATH.format(path=path)
    reason = rules.SESSION_BRANCH_REASON.format(branch=place.session, path=place.worktree, found=found)
    command = place.add(picks.first(rules.BRANCH_FLAGS), place.session, quoted(path))
    assert place.decide(command) == (rules.DENY, reason, rules.DENIED)


def test_control_a_reason_options_value_is_no_worktree_path() -> None:
    place = Place()
    command = place.add(
        picks.first(rules.WORKTREE_ADD_OPTIONS_WITH_VALUE),
        word(),
        picks.first(rules.BRANCH_FLAGS),
        place.session,
        quoted(place.worktree),
    )
    assert place.decide(command) == handed_back()


def test_control_a_relative_path_resolves_against_the_checkout() -> None:
    place = Place()
    relative = os.path.relpath(place.worktree, place.checkout)
    assert place.decide(place.add(picks.first(rules.BRANCH_FLAGS), place.session, relative)) == handed_back()


def test_control_a_worktree_add_naming_no_checkout_may_use_any_subfolder_of_the_session_folder() -> None:
    place = Place()
    command = line(
        git_args.GIT, rules.WORKTREE, rules.ADD, picks.first(rules.BRANCH_FLAGS), place.session, quoted(place.worktree)
    )
    assert place.decide(command) == handed_back()


def test_control_creating_the_session_branch_on_checkout_is_handed_back() -> None:
    place = Place()
    assert (
        place.decide(line(git_args.GIT, rules.CHECKOUT, picks.first(rules.BRANCH_FLAGS), place.session))
        == handed_back()
    )


def test_control_creating_the_session_branch_on_switch_is_handed_back() -> None:
    place = Place()
    assert (
        place.decide(line(git_args.GIT, rules.SWITCH, picks.first(rules.SWITCH_CREATE_FLAGS), place.session))
        == handed_back()
    )


def test_control_creating_the_session_branch_with_a_long_switch_flag_is_handed_back() -> None:
    place = Place()
    command = line(git_args.GIT, rules.SWITCH, git_args.CREATE + rules.OPTION_VALUE_MARK + place.session)
    assert place.decide(command) == handed_back()


def test_control_a_checkout_creating_no_branch_is_handed_back() -> None:
    place = Place()
    assert place.decide(line(git_args.GIT, rules.CHECKOUT, rules.END_OF_OPTIONS, word())) == handed_back()


def test_control_a_worktree_list_creates_nothing() -> None:
    place = Place()
    command = line(git_args.GIT, rules.DIRECTORY_OPTION, quoted(place.checkout), rules.WORKTREE, word(), option())
    assert place.decide(command) == handed_back()


def test_must_refuse_a_worktree_add_on_another_branch() -> None:
    place = Place()
    branch = word()
    found = rules.WRONG_BRANCH.format(branch=branch)
    reason = rules.SESSION_BRANCH_REASON.format(branch=place.session, path=place.worktree, found=found)
    command = place.add(picks.first(rules.BRANCH_FLAGS), branch, quoted(place.worktree), word())
    assert place.decide(command) == (rules.DENY, reason, rules.DENIED)


def test_must_refuse_a_worktree_add_outside_the_session_folder() -> None:
    place = Place()
    command = place.add(picks.first(rules.BRANCH_FLAGS), place.session, quoted(folder(word(), place.repo)))
    assert picks.first(place.decide(command)) == rules.DENY


def test_must_refuse_a_worktree_add_in_another_sessions_folder() -> None:
    place = Place()
    path = rules.session_worktree_path(place.profile, generated.session_id(), place.repo)
    assert (
        picks.first(place.decide(place.add(picks.first(rules.BRANCH_FLAGS), place.session, quoted(path)))) == rules.DENY
    )


def test_must_refuse_a_relative_worktree_path_with_no_checkout() -> None:
    place = Place()
    relative = os.path.join(os.pardir, word())
    command = line(git_args.GIT, rules.WORKTREE, rules.ADD, picks.first(rules.BRANCH_FLAGS), place.session, relative)
    found = rules.WRONG_PATH.format(path=relative)
    assert rules.session_branch_violation(command, place.session, place.profile) == found


def test_must_refuse_a_worktree_add_naming_no_branch() -> None:
    place = Place()
    found = rules.WRONG_BRANCH.format(branch=rules.FOLDER_NAMED_BRANCH)
    command = place.add(quoted(place.worktree))
    assert rules.session_branch_violation(command, place.session, place.profile) == found


def test_must_refuse_a_detached_worktree() -> None:
    place = Place()
    start = word()
    command = place.add(picks.first(rules.DETACH_FLAGS), quoted(place.worktree), start)
    found = rules.PROBLEM_JOIN.join([rules.DETACHED, rules.WRONG_BRANCH.format(branch=start)])
    assert rules.session_branch_violation(command, place.session, place.profile) == found


def test_must_refuse_a_worktree_add_naming_no_path() -> None:
    place = Place()
    command = place.add(picks.first(rules.BRANCH_FLAGS), place.session)
    found = rules.WRONG_PATH.format(path=rules.NO_PATH)
    assert rules.session_branch_violation(command, place.session, place.profile) == found


def test_must_refuse_a_forced_worktree_branch_of_another_name() -> None:
    place = Place()
    branch = word()
    command = place.add(picks.second(rules.BRANCH_FLAGS), branch, quoted(place.worktree))
    assert rules.session_branch_violation(command, place.session, place.profile) == rules.WRONG_BRANCH.format(
        branch=branch
    )


def test_must_refuse_a_checkout_creating_another_branch() -> None:
    place = Place()
    branch = word()
    found = rules.CREATING_BRANCH.format(subcommand=rules.CHECKOUT, branch=branch)
    command = line(git_args.GIT, rules.CHECKOUT, picks.first(rules.BRANCH_FLAGS), branch)
    assert rules.session_branch_violation(command, place.session, place.profile) == found


def test_must_refuse_a_forced_checkout_of_another_branch_in_a_checkout() -> None:
    place = Place()
    command = line(
        git_args.GIT,
        rules.DIRECTORY_OPTION,
        quoted(place.checkout),
        rules.CHECKOUT,
        picks.second(rules.BRANCH_FLAGS),
        word(),
    )
    assert picks.first(place.decide(command)) == rules.DENY


def test_must_refuse_a_switch_creating_another_branch() -> None:
    place = Place()
    branch = word()
    found = rules.CREATING_BRANCH.format(subcommand=rules.SWITCH, branch=branch)
    command = line(git_args.GIT, rules.SWITCH, picks.first(rules.SWITCH_CREATE_FLAGS), branch)
    assert rules.session_branch_violation(command, place.session, place.profile) == found


def test_must_refuse_a_checkout_create_flag_naming_no_branch() -> None:
    place = Place()
    found = rules.CREATING_BRANCH.format(subcommand=rules.CHECKOUT, branch=rules.NO_BRANCH)
    command = line(git_args.GIT, rules.CHECKOUT, picks.first(rules.BRANCH_FLAGS))
    assert rules.session_branch_violation(command, place.session, place.profile) == found


def test_control_a_checkout_naming_no_create_flag_creates_no_branch() -> None:
    place = Place()
    command = line(git_args.GIT, rules.CHECKOUT, word())
    assert rules.session_branch_violation(command, place.session, place.profile) is None


def test_must_refuse_a_worktree_add_whose_branch_flag_names_nothing() -> None:
    place = Place()
    command = place.add(quoted(place.worktree), place.session, picks.first(rules.BRANCH_FLAGS))
    found = rules.WRONG_BRANCH.format(branch=rules.NO_BRANCH)
    assert rules.session_branch_violation(command, place.session, place.profile) == found


def test_must_refuse_a_long_switch_flag_creating_another_branch() -> None:
    place = Place()
    command = line(git_args.GIT, rules.SWITCH, git_args.CREATE + rules.OPTION_VALUE_MARK + word())
    assert picks.first(place.decide(command)) == rules.DENY


def test_must_refuse_git_with_its_extension_adding_a_worktree_on_another_branch() -> None:
    place = Place()
    command = line(
        git_args.GIT + rules.EXE,
        rules.WORKTREE,
        rules.ADD,
        picks.first(rules.BRANCH_FLAGS),
        word(),
        quoted(place.worktree),
    )
    assert picks.first(place.decide(command)) == rules.DENY


def test_control_a_branch_rule_judges_nothing_with_no_session() -> None:
    place = Place()
    command = line(git_args.GIT, rules.CHECKOUT, picks.first(rules.BRANCH_FLAGS), word())
    assert rules.session_branch_violation(command, None, place.profile) is None


def test_control_a_branch_rule_judges_nothing_with_no_profile() -> None:
    place = Place()
    command = line(git_args.GIT, rules.CHECKOUT, picks.first(rules.BRANCH_FLAGS), word())
    assert rules.session_branch_violation(command, place.session, None) is None


def test_control_a_git_line_with_no_subcommand_creates_no_branch() -> None:
    place = Place()
    command = line(git_args.GIT, rules.END_OF_OPTIONS + rules.CHECKOUT)
    assert rules.session_branch_violation(command, place.session, place.profile) is None


def test_must_skip_gits_global_options_to_find_the_subcommand() -> None:
    directory, subcommand = folder(word()), word()
    tokens = [git_args.GIT, git_args.CONFIG_OPTION, word(), rules.DIRECTORY_OPTION, directory, option(), subcommand]
    assert rules.git_subcommand(tokens) == (directory, tokens.index(subcommand))


def test_control_git_with_only_options_has_no_subcommand() -> None:
    assert rules.git_subcommand([git_args.GIT, option()]) == (None, rules.NO_SUBCOMMAND)


def test_control_a_command_that_is_no_git_has_no_subcommand() -> None:
    assert rules.git_subcommand([word(), word()]) == (None, rules.NO_SUBCOMMAND)


def test_must_split_an_untokenizable_command_on_whitespace() -> None:
    first, second = word(), word()
    assert plain_words.command_words(line(first, '"' + second)) == [first, second]


def test_must_read_a_flag_ending_the_command_as_naming_nothing() -> None:
    assert rules.flag_value([word(), picks.first(rules.BRANCH_FLAGS)], rules.BRANCH_FLAGS) is None


class Audit:
    def __init__(self) -> None:
        self.place = Place()
        self.bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
        self.first = generated.session_id()
        self.newest = generated.session_id()
        self.moment = word()
        self.messages = [(self.newest, self.moment + word()), (self.first, self.moment)]
        self.remove = line(
            git_args.GIT,
            rules.DIRECTORY_OPTION,
            quoted(self.place.checkout),
            rules.WORKTREE,
            rules.REMOVE,
            quoted(self.place.worktree),
        )

    def cited(self, path: str) -> str:
        return line(os.path.join(path, generated.file_name(rules.EXE)) + ":" + str(generated.number()), word())

    def refusal(self, problem: str) -> tuple[str, str, int]:
        reason = rules.WORKTREE_REMOVAL_REASON.format(path=self.place.worktree, problem=problem)
        return rules.DENY, reason, rules.DENIED

    def decide(self, command: str) -> tuple[str, str | None, int]:
        return self.place.decide(command, self.bench)


def test_must_refuse_removing_a_worktree_before_any_audit() -> None:
    audit = Audit()
    assert audit.decide(audit.remove) == audit.refusal(rules.NO_AUDIT)


def test_must_refuse_removing_a_worktree_while_a_message_but_the_newest_has_no_verdict() -> None:
    audit = Audit()
    audit.bench.audit(audit.place.session, audit.messages, [])
    problem = rules.UNRECORDED.format(count=len([audit.first]), ids=audit.first[: safe_names.SHORT_ID_LENGTH])
    assert audit.decide(audit.remove) == audit.refusal(problem)


def test_must_refuse_removing_a_worktree_a_verdict_cites() -> None:
    audit = Audit()
    audit.bench.audit(audit.place.session, audit.messages, [(audit.first, audit.cited(audit.place.worktree))])
    problem = rules.CITING.format(count=len([audit.first]), ids=audit.first[: safe_names.SHORT_ID_LENGTH])
    assert audit.decide(audit.remove) == audit.refusal(problem)


def test_control_verdicts_citing_where_the_work_landed_let_the_removal_through() -> None:
    audit = Audit()
    audit.bench.audit(audit.place.session, audit.messages, [(audit.first, audit.cited(audit.place.checkout))])
    assert audit.decide(audit.remove) == handed_back()


def test_control_a_sibling_path_sharing_the_worktrees_name_is_not_under_it() -> None:
    audit = Audit()
    sibling = audit.place.worktree + word()
    audit.bench.audit(audit.place.session, audit.messages, [(audit.first, audit.cited(sibling))])
    assert audit.decide(audit.remove) == handed_back()


def test_must_refuse_deleting_the_worktree_folder() -> None:
    audit = Audit()
    audit.bench.audit(audit.place.session, audit.messages, [(audit.first, audit.cited(audit.place.worktree))])
    command = line(picks.first(rules.REMOVE_COMMANDS), option(), quoted(audit.place.worktree))
    assert picks.first(audit.decide(command)) == rules.DENY


def test_control_deleting_one_file_inside_the_worktree_is_handed_back() -> None:
    audit = Audit()
    path = os.path.join(audit.place.worktree, word(), generated.file_name(rules.EXE))
    assert audit.decide(line(picks.first(rules.REMOVE_COMMANDS), option(), quoted(path))) == handed_back()


def test_must_refuse_a_script_removing_the_worktree() -> None:
    audit = Audit()
    audit.bench.audit(audit.place.session, audit.messages, [(audit.first, audit.cited(audit.place.worktree))])
    path = audit.bench.script(generated.file_name(rules.EXE), [audit.remove])
    problem = rules.CITING.format(count=len([audit.first]), ids=audit.first[: safe_names.SHORT_ID_LENGTH])
    _, refused, _ = audit.refusal(problem)
    reason = refused + rules.SCRIPT_FOUND.format(script=path)
    assert audit.decide(line(rules.PWSH_FILE, quoted(path))) == (rules.DENY, reason, rules.DENIED)


def test_control_the_same_script_once_the_verdict_is_recorded_again_is_approved() -> None:
    audit = Audit()
    audit.bench.audit(audit.place.session, audit.messages, [(audit.first, audit.cited(audit.place.checkout))])
    path = audit.bench.script(generated.file_name(rules.EXE), [audit.remove])
    command = line(rules.PWSH_FILE, quoted(path))
    assert audit.decide(command) == (
        rules.ALLOW,
        rules.PREFIX_REASON.format(prefix=rules.PWSH_FILE),
        rules.PASSED,
    )


def test_control_a_removal_is_judged_only_for_a_known_session() -> None:
    audit = Audit()
    assert audit.bench.decide(audit.remove, None, audit.place.profile) == handed_back()


def test_must_skip_an_audit_row_that_does_not_parse_or_carries_no_id() -> None:
    audit = Audit()
    path = folder(generated.file_name(rules.EXE))
    kept = {claude_code_protocol.BLOCK_ID: word()}
    rows = [
        "{" + word(),
        json.dumps([]),
        json.dumps({claude_code_protocol.BLOCK_ID: generated.number()}),
        json.dumps(kept),
    ]
    audit.bench.files.write_text(path, text_lines.LINE_END.join(rows))
    assert rules.audit_rows(path, audit.bench.files) == [kept]


def test_must_name_the_path_a_worktree_remove_names_under_its_directory() -> None:
    directory, leaf = folder(word()), word()
    command = line(git_args.GIT, rules.DIRECTORY_OPTION, quoted(directory), rules.WORKTREE, rules.REMOVE, leaf)
    assert rules.removal_target(command, None) == os.path.join(directory, leaf)


def test_control_a_worktree_remove_naming_no_path_names_no_target() -> None:
    assert rules.git_worktree_removal([rules.WORKTREE, rules.REMOVE, option()], None) is None


def test_control_a_subcommand_that_is_no_worktree_remove_names_no_target() -> None:
    assert rules.git_worktree_removal([word(), rules.REMOVE], None) is None


def test_must_name_the_placeholder_repo_in_the_reason_for_a_worktree_add_naming_no_checkout() -> None:
    place = Place()
    branch = word()
    path = os.path.join(rules.session_folder(place.profile, place.session), rules.REPO_PLACEHOLDER)
    found = rules.WRONG_BRANCH.format(branch=branch)
    reason = rules.SESSION_BRANCH_REASON.format(branch=place.session, path=path, found=found)
    command = line(
        git_args.GIT, rules.WORKTREE, rules.ADD, picks.first(rules.BRANCH_FLAGS), branch, quoted(place.worktree)
    )
    assert place.decide(command) == (rules.DENY, reason, rules.DENIED)


def test_must_show_only_the_first_unrecorded_messages_by_their_moment() -> None:
    audit = Audit()
    ids = [generated.session_id() for _ in range(rules.SHOWN_UNRECORDED + generated.count())]
    audit.bench.audit(audit.place.session, list(zip(ids, ascending_moments(len(ids)), strict=True)), [])
    *unrecorded, _ = ids
    problem = rules.UNRECORDED.format(count=len(unrecorded), ids=shown_ids(ids, rules.SHOWN_UNRECORDED))
    assert audit.decide(audit.remove) == audit.refusal(problem)


def test_must_show_only_the_first_citing_verdicts_by_their_id() -> None:
    audit = Audit()
    ids = sorted(generated.session_id() for _ in range(rules.SHOWN_CITING + generated.count()))
    audit.bench.audit(
        audit.place.session,
        list(zip(ids, ascending_moments(len(ids)), strict=True)),
        [(message, audit.cited(audit.place.worktree)) for message in ids],
    )
    problem = rules.CITING.format(count=len(ids), ids=shown_ids(ids, rules.SHOWN_CITING))
    assert audit.decide(audit.remove) == audit.refusal(problem)


def test_must_read_the_audit_folder_once_for_a_worktree_removal() -> None:
    audit = Audit()
    audit.decide(audit.remove)
    assert audit.bench.audit_reads == [audit.bench.audits]


def test_control_a_delete_with_no_profile_names_no_worktree() -> None:
    place = Place()
    assert rules.removal_target(line(picks.first(rules.REMOVE_COMMANDS), place.worktree), None) is None
