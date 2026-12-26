import json
import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass, field

import pytest

from harness.hooks import session_start
from harness.hooks.session_start import GitRun, RendererFacts, Report, SkillEntry, SkillSource, SyncResult
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, exit_codes, git_args, messages, plain_words, stop_tokens, text_lines
from harness.testing import generated
from tests import picks
from tests.words import folder, line, word


@dataclass
class FakeGit:
    answers: dict[tuple[str, ...], GitRun]
    blobs: dict[str, str] = field(default_factory=dict)
    empty: list[str] = field(default_factory=list)
    calls: list[tuple[str, ...]] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    def run(self, *arguments: str) -> GitRun:
        self.calls.append(arguments)
        return self.answers.get(arguments, GitRun(exit_codes.SUCCEEDED, generated.blank()))

    def remote(self, *arguments: str) -> GitRun:
        return self.run(*arguments)

    def listed(self, *arguments: str) -> GitRun:
        return self.run(*arguments)

    def ask_origin(self) -> None:
        return None

    def origin_answer(self) -> GitRun:
        return self.run(*session_start.LS_REMOTE_HEAD)

    def file_blob(self, path: str) -> str:
        return self.blobs[path]

    def file_exists(self, path: str) -> bool:
        return path in self.blobs

    def empty_skill_folders(self) -> list[str]:
        return self.empty

    def remove_folder(self, path: str) -> None:
        self.removed.append(path)


def origin(branch: str) -> str:
    return session_start.ORIGIN_BRANCH.format(branch=branch)


def count(listed: Sequence[str]) -> str:
    return str(len(listed))


def commits() -> list[str]:
    return [word() for _ in range(generated.count())]


def symref(branch: str) -> str:
    return line(session_start.SYMREF_PREFIX + branch, session_start.HEAD)


def modified(path: str) -> str:
    return generated.uppercase_token(git_args.STATUS_PATH_START - len(plain_words.SPACE)) + plain_words.SPACE + path


def revisions(template: str, default: str) -> tuple[str, ...]:
    return (*session_start.REVISION_COUNT, template.format(target=origin(default)))


def reset_keep(default: str) -> tuple[str, ...]:
    return (*session_start.RESET_KEEP, origin(default))


def blob_query(default: str, path: str) -> tuple[str, ...]:
    return (*session_start.VERIFY_QUIETLY, session_start.BLOB_SPEC.format(target=origin(default), path=path))


def skill_sources(root: str, names: tuple[str, ...]) -> list[SkillSource]:
    return [SkillSource(name, os.path.join(root, name), True) for name in names]


def copies(root: str, names: tuple[str, ...]) -> list[SkillEntry]:
    return [SkillEntry(name, os.path.join(root, name)) for name in names]


def words(number: int) -> list[str]:
    return [word() for _ in range(number)]


def status_of(paths: list[str]) -> str:
    return text_lines.LINE_END.join(modified(path) for path in paths)


def texts(values: tuple[str, ...]) -> tuple[messages.Text, ...]:
    return tuple(messages.Text(value) for value in values)


def checked_out(branch: str, commit: str) -> str:
    return line(commit, git_args.HEADS_PREFIX + branch, session_start.CHECKED_OUT)


def tracking(default: str, commit: str) -> str:
    return line(commit, session_start.ORIGIN_REFS + default, generated.blank())


def refs(*rows: str) -> GitRun:
    return GitRun(exit_codes.SUCCEEDED, text_lines.LINE_END.join(rows))


def behind_git(
    default: str, behind: Sequence[str], ahead: Sequence[str], status: str | None = None, branch: str | None = None
) -> FakeGit:
    return FakeGit(
        {
            session_start.LOCAL_REFS: refs(checked_out(branch or default, generated.commit_sha())),
            session_start.LS_REMOTE_HEAD: GitRun(exit_codes.SUCCEEDED, symref(default)),
            revisions(session_start.BEHIND_RANGE, default): GitRun(exit_codes.SUCCEEDED, count(behind)),
            revisions(session_start.AHEAD_RANGE, default): GitRun(exit_codes.SUCCEEDED, count(ahead)),
            session_start.STATUS: GitRun(exit_codes.SUCCEEDED, status or generated.blank()),
        }
    )


STOP_TOKENS = (
    stop_tokens.NEEDED,
    stop_tokens.REFUSING,
    stop_tokens.QUEUED,
    stop_tokens.WAITING,
    stop_tokens.DONE,
    stop_tokens.VERIFIED,
    stop_tokens.BUGGED,
    stop_tokens.IDLE,
)


@pytest.mark.parametrize("token", STOP_TOKENS)
def test_must_name_every_stop_token_on_the_rules_card(token: str) -> None:
    assert token + stop_tokens.TOKEN_COLON in session_start.RULES_CARD_LINE


def test_must_name_where_the_whole_rules_and_the_artifact_skill_are() -> None:
    rules, skill = folder(word()), folder(word())
    card = picks.first(session_start.rules_card_report(rules, skill).context)
    assert (rules in card, skill in card) == (True, True)


def test_must_carry_the_machine_type() -> None:
    machine = word()
    expected = session_start.SETTING_LINE.format(variable=env_names.AGENT_MACHINE_TYPE, value=machine)
    assert session_start.machine_report(machine).context == (expected,)


def test_control_an_unset_machine_type_is_reported_unknown_never_set_here() -> None:
    expected = session_start.MACHINE_TYPE_UNSET.format(variable=env_names.AGENT_MACHINE_TYPE)
    assert session_start.machine_report(None).context == (expected,)


def test_must_carry_the_board_url_from_the_settings() -> None:
    url = generated.host()
    expected = session_start.BOARD_LINE.format(url=url, variable=env_names.HARNESS_BOARD_URL)
    assert session_start.board_report(url).context == (expected,)


def test_must_warn_an_unset_board_url_is_unknown_not_absent() -> None:
    expected = session_start.BOARD_UNSET.format(variable=env_names.HARNESS_BOARD_URL)
    assert session_start.board_report(None).context == (expected,)


def test_must_open_an_action_line_with_the_operator_action_marker() -> None:
    body = messages.Text(generated.text())
    assert session_start.action_line(body) == line(session_start.OPERATOR_ACTION, body)


def test_must_keep_the_operator_action_marker_under_an_override_of_it() -> None:
    action = session_start.action_line(messages.Text(generated.text()))
    rendered = messages.render(action, {session_start.OPERATOR_ACTION.key: generated.text()})
    assert rendered.startswith(session_start.OPERATOR_ACTION)


def test_must_link_a_skill_with_no_entry() -> None:
    source_root, destination, name = folder(word()), folder(word()), word()
    source = SkillSource(name, os.path.join(source_root, name), True)
    actions, _ = session_start.plan_skill_links([source], [], source_root, destination)
    link = os.path.join(destination, name)
    note = session_start.SKILL_LINKED.format(name=name, link=link, target=source.path)
    assert [(action.kind, action.path, action.target, action.note) for action in actions] == [
        (session_start.LINK, link, source.path, note)
    ]


def test_must_not_link_a_source_folder_holding_no_skill() -> None:
    source_root, name = folder(word()), word()
    source = SkillSource(name, os.path.join(source_root, name), False)
    assert picks.first(session_start.plan_skill_links([source], [], source_root, folder(word()))) == []


def test_must_not_touch_a_copy_and_must_report_it() -> None:
    source_root, destination, name = folder(word()), folder(word()), word()
    source = SkillSource(name, os.path.join(source_root, name), True)
    entry = SkillEntry(name, os.path.join(destination, name))
    actions, report = session_start.plan_skill_links([source], [entry], source_root, destination)
    expected = session_start.SKILL_COPIES.format(names=name, destination=destination)
    assert (actions, report.context) == ([], (expected,))


def test_must_name_every_copy_in_one_line() -> None:
    source_root, destination, first, second = folder(word()), folder(word()), word(), word()
    sources = skill_sources(source_root, (first, second))
    entries = copies(destination, (first, second))
    _, report = session_start.plan_skill_links(sources, entries, source_root, destination)
    names = session_start.NAME_JOIN.join((first, second))
    assert report.context == (session_start.SKILL_COPIES.format(names=names, destination=destination),)


def test_must_repoint_a_junction_into_another_skill_source_to_this_one() -> None:
    source_root, destination, name, old_root = folder(word()), folder(word()), word(), folder(word())
    source = SkillSource(name, os.path.join(source_root, name), True)
    old_target = os.path.join(old_root, name)
    entry = SkillEntry(name, os.path.join(destination, name), old_target, True)
    actions, report = session_start.plan_skill_links([source], [entry], source_root, destination)
    note = session_start.SKILL_REPOINTED.format(name=name, path=entry.path, target=old_target, wanted=source.path)
    planned = [(action.kind, action.path, action.target, action.note) for action in actions]
    assert (planned, report.context) == ([(session_start.REPOINT, entry.path, source.path, note)], ())


def test_control_a_junction_to_its_own_source_plans_nothing() -> None:
    source_root, destination, name = folder(word()), folder(word()), word()
    source = SkillSource(name, os.path.join(source_root, name), True)
    target = os.path.normcase(source.path) + os.sep
    entry = SkillEntry(name, os.path.join(destination, name), target, True)
    assert session_start.plan_skill_links([source], [entry], source_root, destination) == ([], Report())


def test_must_remove_a_junction_into_the_source_that_holds_no_skill() -> None:
    source_root, destination, name = folder(word()), folder(word()), word()
    target = os.path.join(source_root, name)
    entry = SkillEntry(name, os.path.join(destination, name), target, False)
    actions, _ = session_start.plan_skill_links([], [entry], source_root, destination)
    note = session_start.SKILL_RETIRED.format(name=name, path=entry.path, target=target)
    assert [(action.kind, action.path, action.target, action.note) for action in actions] == [
        (session_start.REMOVE, entry.path, target, note)
    ]


def test_control_a_dangling_junction_outside_the_source_is_left_in_place() -> None:
    source_root, destination, name = folder(word()), folder(word()), word()
    entry = SkillEntry(name, os.path.join(destination, name), os.path.join(folder(word()), name), False)
    assert picks.first(session_start.plan_skill_links([], [entry], source_root, destination)) == []


def test_control_a_real_folder_holding_no_skill_is_left_in_place() -> None:
    source_root, destination, name = folder(word()), folder(word()), word()
    entry = SkillEntry(name, os.path.join(destination, name))
    assert session_start.plan_skill_links([], [entry], source_root, destination) == ([], Report())


def test_must_report_a_link_that_could_not_be_made() -> None:
    error, path = word(), folder(word())
    action = session_start.SkillAction(session_start.LINK, path, folder(word()), messages.Text(generated.text()))
    report = session_start.skill_link_report(Report(), [(action, error)])
    assert report.context == (session_start.SKILL_LINK_FAILED.format(path=path, error=error),)


def test_must_report_a_link_that_was_made_by_its_note_after_the_plan() -> None:
    planned, note = messages.Text(generated.text()), messages.Text(generated.text())
    action = session_start.SkillAction(session_start.LINK, folder(word()), folder(word()), note)
    assert session_start.skill_link_report(Report((planned,)), [(action, None)]).context == (planned, note)


def test_must_report_skill_links_left_unchecked() -> None:
    error = word()
    expected = session_start.SKILLS_UNCHECKED.format(error=error)
    assert session_start.skills_unchecked_report(error).context == (expected,)


def test_must_report_legacy_skills_left_for_the_operator() -> None:
    first, second = word(), word()
    report = session_start.legacy_skill_report([first, session_start.LEGACY_KEPT, second])
    names = session_start.NAME_JOIN.join((first, second))
    assert report.context == (session_start.LEGACY_SKILLS.format(names=names),)


def test_control_a_legacy_folder_holding_only_synced_reports_nothing() -> None:
    assert session_start.legacy_skill_report([session_start.LEGACY_KEPT]) == Report()


def test_control_no_legacy_folder_reports_nothing() -> None:
    assert session_start.legacy_skill_report(None) == Report()


SID = word()
OWN = session_start.ACE_TEMPLATE.format(sid=SID)
ADMINISTRATORS = session_start.ACE_TEMPLATE.format(sid=session_start.ADMINISTRATORS)
SYSTEM = session_start.ACE_TEMPLATE.format(sid=session_start.LOCAL_SYSTEM)
WANTED = session_start.wanted_dacl(SID)


def test_must_build_the_wanted_dacl_protected_for_the_account_administrators_and_system() -> None:
    assert WANTED == session_start.DACL_MARK + session_start.SDDL_PROTECTED + OWN + ADMINISTRATORS + SYSTEM


def test_must_judge_a_protected_dacl_holding_exactly_the_wanted_entries_in_any_order_secured() -> None:
    flags = session_start.SDDL_PROTECTED + generated.uppercase_token()
    current = session_start.DACL_MARK + flags + SYSTEM + OWN + ADMINISTRATORS
    assert session_start.dacl_secured(current, WANTED)


def test_must_refuse_a_dacl_that_is_not_protected() -> None:
    current = session_start.DACL_MARK + OWN + ADMINISTRATORS + SYSTEM
    assert not session_start.dacl_secured(current, WANTED)


def test_must_refuse_a_protected_dacl_missing_a_wanted_entry() -> None:
    current = (
        session_start.DACL_MARK
        + session_start.SDDL_PROTECTED
        + OWN
        + ADMINISTRATORS
        + session_start.ACE_TEMPLATE.format(sid=word())
    )
    assert not session_start.dacl_secured(current, WANTED)


def test_must_refuse_a_protected_dacl_granting_another_account() -> None:
    current = (
        session_start.DACL_MARK
        + session_start.SDDL_PROTECTED
        + OWN
        + ADMINISTRATORS
        + SYSTEM
        + session_start.ACE_TEMPLATE.format(sid=word())
    )
    assert not session_start.dacl_secured(current, WANTED)


def test_must_refuse_a_descriptor_holding_no_dacl() -> None:
    assert not session_start.dacl_secured(OWN + ADMINISTRATORS + SYSTEM, WANTED)


def test_must_take_a_folder_only_its_owner_reaches_as_secured() -> None:
    assert session_start.private_mode_secured(stat.S_IFDIR | stat.S_IRWXU)


def test_control_a_folder_its_group_or_anyone_reaches_is_not_secured() -> None:
    modes = (stat.S_IFDIR | stat.S_IRWXU | stat.S_IRGRP, stat.S_IFDIR | stat.S_IRWXU | stat.S_IXOTH)
    assert [session_start.private_mode_secured(mode) for mode in modes] == [False, False]


def test_control_no_temp_root_names_the_account_folders() -> None:
    scratch, account = folder(word()), folder(word())
    report = session_start.temp_root_report(None, None, None, scratch, account)
    assert report.context == (session_start.TEMP_UNSET.format(scratch_root=scratch, account_root=account),)


def test_must_warn_a_temp_root_that_could_not_be_secured() -> None:
    root, error = folder(word()), word()
    report = session_start.temp_root_report(root, None, error, folder(word()), folder(word()))
    expected = (
        (session_start.TEMP_NOT_SECURED.format(tmpdir=root, error=error),),
        (session_start.TEMP_NOT_SECURED_MESSAGE.format(tmpdir=root, error=error),),
    )
    actual = (report.context, report.told)
    assert actual == expected


def test_must_say_a_secured_temp_root_is_secured() -> None:
    root = folder(word())
    report = session_start.temp_root_report(root, session_start.SECURED, None, folder(word()), folder(word()))
    assert report.context == (session_start.TEMP_SECURED.format(tmpdir=root),)


def test_must_say_a_created_temp_root_was_cut_from_its_inheritance() -> None:
    root = folder(word())
    report = session_start.temp_root_report(root, session_start.CREATED, None, folder(word()), folder(word()))
    assert report.context == (session_start.TEMP_CREATED.format(tmpdir=root),)


def test_must_say_a_resecured_temp_root_was_cut_from_its_inheritance() -> None:
    root = folder(word())
    report = session_start.temp_root_report(root, session_start.RESECURED, None, folder(word()), folder(word()))
    assert report.context == (session_start.TEMP_RESECURED.format(tmpdir=root),)


SERVER_2019 = (session_start.SERVER_INSTALLATION, session_start.SERVER_2019_BUILD)
RESTORE = session_start.quick_edit_line(generated.text(), [word()])


def test_must_set_the_renderer_and_tell_the_operator_on_server_2019_without_it() -> None:
    plan = session_start.renderer_plan(RendererFacts(*SERVER_2019, None, None), RESTORE)
    told = session_start.RENDERER_UNSET_MESSAGE.format(
        variable=env_names.CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN, value=session_start.RENDERER_ON
    )
    expected = (True, session_start.RENDERER_ON, True, (told,))
    actual = (plan.writes_user, plan.user_value, plan.restore_quick_edit, plan.report.told)
    assert actual == expected


def test_must_open_the_unset_renderer_line_with_the_operator_action_marker() -> None:
    plan = session_start.renderer_plan(RendererFacts(*SERVER_2019, None, None), RESTORE)
    unset = line(
        session_start.OPERATOR_ACTION,
        session_start.RENDERER_UNSET.format(variable=env_names.CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN),
    )
    restore = RESTORE
    assert plan.report.context == (unset, restore)


def test_control_server_2019_started_with_the_renderer_tells_the_operator_nothing() -> None:
    on = session_start.RENDERER_ON
    plan = session_start.renderer_plan(RendererFacts(*SERVER_2019, on, on), RESTORE)
    renderer = session_start.RENDERER_SET.format(variable=env_names.CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN, value=on)
    restore = RESTORE
    expected = (False, True, (renderer, restore), ())
    actual = (plan.writes_user, plan.restore_quick_edit, plan.report.context, plan.report.told)
    assert actual == expected


def test_must_set_the_renderer_for_the_user_when_only_the_session_holds_it() -> None:
    on = session_start.RENDERER_ON
    plan = session_start.renderer_plan(RendererFacts(*SERVER_2019, None, on), RESTORE)
    assert (plan.writes_user, plan.user_value) == (True, on)


def test_must_remove_the_renderer_on_any_other_build() -> None:
    facts = RendererFacts(word(), word(), session_start.RENDERER_ON, None)
    plan = session_start.renderer_plan(facts, RESTORE)
    removed = session_start.RENDERER_REMOVED.format(variable=env_names.CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN)
    expected = (True, None, False, (removed,))
    actual = (plan.writes_user, plan.user_value, plan.restore_quick_edit, plan.report.context)
    assert actual == expected


def test_control_any_other_build_without_the_renderer_changes_nothing() -> None:
    plan = session_start.renderer_plan(RendererFacts(session_start.SERVER_INSTALLATION, word(), None, None), RESTORE)
    assert (plan.writes_user, plan.restore_quick_edit, plan.report) == (False, False, Report())


def test_must_advance_a_clean_checkout_behind_origin() -> None:
    default = word()
    git = behind_git(default, commits(), [])
    assert session_start.sync(git, None).state == session_start.ADVANCED
    assert reset_keep(default) in git.calls


def test_must_remove_skill_folders_the_advance_left_empty() -> None:
    git = behind_git(word(), commits(), [])
    git.empty = [folder(word())]
    session_start.sync(git, None)
    assert git.removed == git.empty


def test_must_not_advance_while_a_gate_holds_the_slot() -> None:
    default, behind, holder = word(), commits(), word()
    result = session_start.sync(behind_git(default, behind, []), holder)
    target = origin(default)
    detail = session_start.BEHIND_GATE_HELD.format(behind=len(behind), target=target, holder=holder)
    assert (result.state, result.detail) == (session_start.BEHIND, detail)


def test_must_not_advance_a_checkout_holding_commits_origin_lacks() -> None:
    default, behind, ahead = word(), commits(), commits()
    result = session_start.sync(behind_git(default, behind, ahead), None)
    target = origin(default)
    detail = session_start.DIVERGED_DETAIL.format(behind=len(behind), target=target, ahead=len(ahead))
    assert (result.state, result.detail) == (session_start.BEHIND, detail)


def test_must_not_advance_over_an_uncommitted_file_that_differs_from_origin() -> None:
    default, path, behind = word(), word(), commits()
    uncommitted = [path]
    git = behind_git(default, behind, [], status=status_of(uncommitted))
    git.blobs = {path: word()}
    result = session_start.sync(git, None)
    target = origin(default)
    differs = session_start.BEHIND_DIFFERS.format(behind=len(behind), target=target, refused=path)
    note = session_start.UNCOMMITTED_NOTE.format(
        count=len(uncommitted), files=session_start.NAME_JOIN.join(uncommitted)
    )
    assert (result.state, result.detail) == (session_start.BEHIND, differs + note)


def test_control_an_uncommitted_file_equal_to_origin_is_advanced_over() -> None:
    default, path, blob = word(), word(), word()
    git = behind_git(default, commits(), [], status=modified(path))
    git.blobs = {path: blob}
    git.answers[blob_query(default, path)] = GitRun(exit_codes.SUCCEEDED, blob)
    assert session_start.sync(git, None).state == session_start.ADVANCED


def test_must_report_a_checkout_ahead_of_origin_without_moving_it() -> None:
    default, ahead = word(), commits()
    result = session_start.sync(behind_git(default, [], ahead), None)
    detail = session_start.AHEAD_DETAIL.format(ahead=len(ahead), target=origin(default))
    assert (result.state, result.detail) == (session_start.AHEAD, detail)


def test_must_report_a_checkout_on_another_branch_with_work_blocked() -> None:
    default, branch, uncommitted = word(), word(), [word()]
    result = session_start.sync(behind_git(default, commits(), [], status=status_of(uncommitted), branch=branch), None)
    other = session_start.OTHER_BRANCH_DETAIL.format(branch=branch, default=default)
    note = session_start.UNCOMMITTED_NOTE.format(
        count=len(uncommitted), files=session_start.NAME_JOIN.join(uncommitted)
    )
    assert (result.state, result.detail) == (session_start.BLOCKED, other + note)


def test_must_report_a_clean_checkout_on_another_branch_unmoved() -> None:
    default, branch = word(), word()
    result = session_start.sync(behind_git(default, commits(), [], branch=branch), None)
    other = session_start.OTHER_BRANCH_DETAIL.format(branch=branch, default=default)
    assert (result.state, result.detail) == (session_start.OTHER_BRANCH, other)


def test_control_a_status_line_naming_no_path_is_no_uncommitted_file() -> None:
    status = plain_words.SPACE * git_args.STATUS_PATH_START + generated.blank()
    result = session_start.sync(behind_git(word(), commits(), [], status=status, branch=word()), None)
    assert result.state == session_start.OTHER_BRANCH


def test_must_name_a_detached_head_as_the_branch_it_is_on() -> None:
    default = word()
    git = behind_git(default, commits(), [])
    git.answers[session_start.LOCAL_REFS] = refs(tracking(default, generated.commit_sha()))
    result = session_start.sync(git, None)
    detail = session_start.OTHER_BRANCH_DETAIL.format(branch=session_start.DETACHED_HEAD, default=default)
    assert (result.state, result.detail) == (session_start.OTHER_BRANCH, detail)


def test_must_show_only_the_first_uncommitted_files() -> None:
    default = word()
    first = words(session_start.SHOWN_UNCOMMITTED)
    paths = [*first, *words(generated.count())]
    result = session_start.sync(behind_git(default, commits(), [], status=status_of(paths), branch=word()), None)
    shown = session_start.NAME_JOIN.join(first)
    assert result.detail is not None
    assert result.detail.endswith(session_start.UNCOMMITTED_NOTE.format(count=len(paths), files=shown))


def advertised(default: str, commit: str) -> GitRun:
    listed = text_lines.LINE_END.join((symref(default), line(commit, session_start.HEAD)))
    return GitRun(exit_codes.SUCCEEDED, listed)


def standing_git(default: str, head: str, tracked: str, at_origin: str, behind: Sequence[str]) -> FakeGit:
    git = behind_git(default, behind, [])
    git.answers[session_start.LS_REMOTE_HEAD] = advertised(default, at_origin)
    git.answers[session_start.LOCAL_REFS] = refs(checked_out(default, head), tracking(default, tracked))
    return git


def test_must_fetch_nothing_while_the_checkout_already_holds_origin_s_commit() -> None:
    default, commit = word(), generated.commit_sha()
    git = standing_git(default, commit, commit, commit, [])
    result = session_start.sync(git, None)
    asked = [session_start.LOCAL_REFS, session_start.LS_REMOTE_HEAD]
    assert (result.state, result.head, git.calls) == (
        session_start.CURRENT,
        session_start.short_name(commit),
        asked,
    )


def test_control_an_origin_that_moved_past_the_commit_held_is_fetched() -> None:
    default, commit = word(), generated.commit_sha()
    git = standing_git(default, commit, commit, generated.commit_sha(), [])
    session_start.sync(git, None)
    assert (*session_start.FETCH, default) in git.calls


def test_control_a_checkout_behind_a_commit_already_fetched_is_advanced_without_a_fetch() -> None:
    default, commit = word(), generated.commit_sha()
    git = standing_git(default, generated.commit_sha(), commit, commit, commits())
    result = session_start.sync(git, None)
    fetched = (*session_start.FETCH, default) in git.calls
    assert (result.state, fetched) == (session_start.ADVANCED, False)


def test_control_a_current_checkout_is_left_current() -> None:
    default = word()
    git = behind_git(default, [], [])
    result = session_start.sync(git, None)
    assert (result.state, result.detail) == (session_start.CURRENT, None)
    assert reset_keep(default) not in git.calls


def test_must_report_a_checkout_git_cannot_read() -> None:
    code, output = generated.number(), word()
    git = FakeGit({session_start.LOCAL_REFS: GitRun(code, output)})
    result = session_start.sync(git, None)
    detail = session_start.LOCAL_REFS_FAILED.format(code=code, output=output)
    assert (result.state, result.detail) == (session_start.UNREADABLE, detail)


def test_must_read_the_branch_checked_out_among_the_others() -> None:
    branch, commit, other, held = word(), generated.commit_sha(), word(), generated.commit_sha()
    beside = line(held, git_args.HEADS_PREFIX + other, generated.blank())
    found = session_start.local_refs(refs(beside, checked_out(branch, commit)).output)
    assert (found.branch, found.head) == (branch, commit)


def test_control_a_listing_with_no_branch_checked_out_names_none() -> None:
    default, commit = word(), generated.commit_sha()
    found = session_start.local_refs(refs(tracking(default, commit)).output)
    assert (found.branch, found.head, found.tracked(default)) == (None, None, commit)


def test_must_report_an_origin_with_no_default_branch() -> None:
    git = FakeGit({session_start.LS_REMOTE_HEAD: GitRun(exit_codes.SUCCEEDED, word())})
    result = session_start.sync(git, None)
    assert (result.state, result.detail) == (session_start.EMPTY_ORIGIN, messages.text(session_start.NO_ORIGIN_DEFAULT))


def test_must_report_an_origin_that_could_not_be_listed() -> None:
    code, output = generated.number(), word()
    git = FakeGit({session_start.LS_REMOTE_HEAD: GitRun(code, output)})
    result = session_start.sync(git, None)
    detail = session_start.LS_REMOTE_FAILED.format(code=code, output=output)
    assert (result.state, result.detail) == (session_start.FETCH_FAILED, detail)


def test_must_report_a_failed_fetch() -> None:
    default, code, output = word(), generated.number(), word()
    git = behind_git(default, [], [])
    git.answers[(*session_start.FETCH, default)] = GitRun(code, output)
    result = session_start.sync(git, None)
    detail = session_start.FETCH_FAILED_DETAIL.format(branch=default, code=code, output=output)
    assert (result.state, result.detail) == (session_start.FETCH_FAILED, detail)


def test_must_report_a_current_checkout_by_its_head() -> None:
    checkout, default, head = folder(word()), word(), word()
    report = session_start.sync_report(SyncResult(default=default, head=head), checkout)
    assert report.context == (session_start.SYNC_CURRENT.format(checkout=checkout, branch=default, head=head),)


def test_control_an_advanced_checkout_tells_the_operator_nothing() -> None:
    checkout, default, head, target = folder(word()), word(), word(), word()
    result = SyncResult(state=session_start.ADVANCED, default=default, head=head, target=target)
    report = session_start.sync_report(result, checkout)
    advanced = session_start.SYNC_ADVANCED.format(checkout=checkout, head=head, target=target, branch=default)
    assert (report.context, report.told) == ((advanced,), ())


def test_must_tell_the_operator_a_checkout_not_brought_to_origin() -> None:
    checkout, detail = folder(word()), messages.Text(word())
    report = session_start.sync_report(SyncResult(state=session_start.BLOCKED, detail=detail), checkout)
    note = session_start.SYNC_STATE_DETAIL.format(checkout=checkout, state=session_start.BLOCKED, detail=detail)
    blocked = session_start.SYNC_BLOCKED.format(note=note, stale=session_start.STALE_TAIL)
    expected = (
        (line(session_start.OPERATOR_ACTION, blocked),),
        (session_start.SYNC_BLOCKED_MESSAGE.format(note=note),),
    )
    actual = (report.context, report.told)
    assert actual == expected


def test_must_name_the_state_alone_for_a_checkout_with_no_detail() -> None:
    checkout = folder(word())
    report = session_start.sync_report(SyncResult(state=session_start.FETCH_FAILED), checkout)
    note = session_start.SYNC_STATE.format(checkout=checkout, state=session_start.FETCH_FAILED)
    assert report.told == (session_start.SYNC_BLOCKED_MESSAGE.format(note=note),)


def test_must_warn_a_checkout_not_checked_against_origin() -> None:
    checkout, error = folder(word()), word()
    report = session_start.sync_failure_report(checkout, error)
    unchecked = session_start.SYNC_UNCHECKED.format(checkout=checkout, error=error, stale=session_start.STALE_TAIL)
    told = session_start.SYNC_UNCHECKED_MESSAGE.format(checkout=checkout, error=error)
    assert (report.context, report.told) == ((unchecked,), (told,))


def test_must_place_the_checkout_itself_in_the_checkout() -> None:
    workspace = folder(word())
    checkout = os.path.join(workspace, word())
    assert session_start.directory_verdict(checkout, checkout, workspace) == session_start.IN_CHECKOUT


def test_must_place_the_workspace_in_the_workspace() -> None:
    workspace = folder(word())
    checkout = os.path.join(workspace, word())
    assert session_start.directory_verdict(workspace, checkout, workspace) == session_start.IN_WORKSPACE


def test_must_place_a_repo_under_the_workspace_in_the_workspace() -> None:
    workspace = folder(word())
    checkout = os.path.join(workspace, word())
    cwd = os.path.join(workspace, word())
    assert session_start.directory_verdict(cwd, checkout, workspace) == session_start.IN_WORKSPACE


def test_control_no_working_folder_is_read_as_the_workspace() -> None:
    workspace = folder(word())
    assert session_start.directory_verdict(None, folder(word()), workspace) == session_start.IN_WORKSPACE


def test_must_place_a_sibling_folder_sharing_the_prefix_outside() -> None:
    workspace = folder(word())
    checkout = os.path.join(workspace, word())
    assert session_start.directory_verdict(workspace + word(), checkout, workspace) == session_start.OUTSIDE


def text_of(value: str) -> messages.Text:
    return messages.Text(value)


def test_must_shrink_the_context_outside_the_workspace_keeping_the_messages() -> None:
    card, message, cwd = word(), word(), folder(word())
    facts = session_start.StartFacts([Report((text_of(card),), (text_of(message),))], cwd, session_start.OUTSIDE)
    result = session_start.output(facts, {})
    context = result[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    expected = (session_start.OUTSIDE_WORKSPACE.format(cwd=cwd), message)
    actual = (context, result[protocol.SYSTEM_MESSAGE])
    assert actual == expected


def test_must_warn_a_session_started_in_the_checkout() -> None:
    cwd, card = folder(word()), word()
    result = session_start.output(
        session_start.StartFacts([Report((text_of(card),))], cwd, session_start.IN_CHECKOUT), {}
    )
    context = text_lines.LINE_END.join((card, session_start.IN_CHECKOUT_WARNING))
    told = session_start.IN_CHECKOUT_MESSAGE.format(cwd=cwd)
    assert (result[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT], result[protocol.SYSTEM_MESSAGE]) == (
        context,
        told,
    )


def test_control_a_session_in_the_workspace_carries_every_line_and_no_message() -> None:
    lines = (word(), word())
    facts = session_start.StartFacts([Report(texts(lines))], folder(word()), session_start.IN_WORKSPACE)
    result = session_start.output(facts, {})
    expected = {
        protocol.HOOK_SPECIFIC_OUTPUT: {
            protocol.HOOK_EVENT_NAME_OUTPUT: protocol.SESSION_START,
            protocol.ADDITIONAL_CONTEXT: text_lines.LINE_END.join(lines),
        }
    }
    assert result == expected


def test_must_carry_the_restored_answers_after_the_other_lines() -> None:
    card, digest = word(), word()
    answered = Report((text_of(digest),))
    facts = session_start.StartFacts([Report((text_of(card),))], folder(word()), session_start.IN_WORKSPACE, answered)
    context = session_start.output(facts, {})[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    assert context == text_lines.LINE_END.join((card, digest))


def shown_context(facts: session_start.StartFacts) -> str:
    return str(session_start.output(facts, {})[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT])


def too_long() -> str:
    return generated.lowercase_token(protocol.ADDITIONAL_CONTEXT_LIMIT)


def test_must_cut_answers_too_long_to_show_and_say_so() -> None:
    card, digest = word(), too_long()
    answered = Report((text_of(digest),))
    facts = session_start.StartFacts([Report((text_of(card),))], folder(word()), session_start.IN_WORKSPACE, answered)
    context = shown_context(facts)
    kept = context.removeprefix(card + text_lines.LINE_END).removesuffix(
        text_lines.LINE_END + session_start.ANSWERS_CUT
    )
    assert (len(context), digest.startswith(kept)) == (session_start.CONTEXT_ROOM, True)


def test_must_cut_lines_too_long_to_show_and_keep_the_answers_after_them() -> None:
    lines, digest = too_long(), word()
    answered = Report((text_of(digest),))
    facts = session_start.StartFacts([Report((text_of(lines),))], folder(word()), session_start.IN_WORKSPACE, answered)
    shown, rest = shown_context(facts)[: session_start.LINES_ROOM], shown_context(facts)[session_start.LINES_ROOM :]
    assert (shown.endswith(session_start.CONTEXT_CUT), rest) == (True, text_lines.LINE_END + digest)


def test_must_show_a_session_outside_the_workspace_no_answers() -> None:
    cwd, digest = folder(word()), word()
    facts = session_start.StartFacts([], cwd, session_start.OUTSIDE, Report((text_of(digest),)))
    assert shown_context(facts) == session_start.OUTSIDE_WORKSPACE.format(cwd=cwd)


def test_must_render_every_line_under_the_catalog() -> None:
    url, override = generated.host(), line(word(), session_start.BOARD_LINE, word())
    facts = session_start.StartFacts([session_start.board_report(url)], folder(word()), session_start.IN_WORKSPACE)
    catalog = {session_start.BOARD_LINE.key: override}
    context = session_start.output(facts, catalog)[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    assert context == override.format(url=url, variable=env_names.HARNESS_BOARD_URL)


def test_must_restore_the_answers_after_a_compaction() -> None:
    digest = word()
    assert session_start.answered_report(session_start.COMPACT, digest, None).context == (digest,)


def test_control_a_startup_restores_nothing() -> None:
    assert session_start.answered_report(word(), word(), None) == Report()


def test_control_a_compaction_with_no_answers_restores_nothing() -> None:
    assert session_start.answered_report(session_start.COMPACT, None, None) == Report()


def test_must_warn_answers_that_could_not_be_read() -> None:
    error = word()
    report = session_start.answered_report(session_start.COMPACT, None, error)
    assert report.context == (session_start.ANSWERS_UNRESTORED.format(error=error),)


def test_must_report_an_override_that_could_not_be_checked_to_both() -> None:
    path, error = folder(word()), word()
    report = session_start.messages_report(path, None, error)
    unread = line(session_start.OPERATOR_ACTION, session_start.MESSAGES_UNREAD.format(path=path, error=error))
    assert (report.context, report.told) == ((unread,), (unread,))


def test_must_report_every_problem_an_override_holds_in_one_line() -> None:
    path, found = folder(word()), [generated.text(), generated.text()]
    report = session_start.messages_report(path, found, None)
    problems = session_start.MESSAGE_PROBLEM_JOIN.join(found)
    body = session_start.MESSAGES_BROKEN.format(path=path, count=len(found), problems=problems)
    assert report.told == (line(session_start.OPERATOR_ACTION, body),)


def test_control_an_override_with_no_problem_reports_nothing() -> None:
    assert session_start.messages_report(folder(word()), [], None) == Report()


def test_must_read_a_quick_edit_command_as_its_json_words() -> None:
    words = [word(), word()]
    assert session_start.quick_edit_command(json.dumps(words)) == words


def test_control_a_quick_edit_setting_that_is_no_json_is_no_command() -> None:
    assert session_start.quick_edit_command(word()) is None


def test_control_a_quick_edit_setting_holding_a_blank_word_is_no_command() -> None:
    assert session_start.quick_edit_command(json.dumps([word(), generated.blank()])) is None


def test_control_a_quick_edit_setting_holding_a_number_is_no_command() -> None:
    assert session_start.quick_edit_command(json.dumps([word(), generated.number()])) is None


def test_control_a_quick_edit_setting_holding_no_word_is_no_command() -> None:
    assert session_start.quick_edit_command(json.dumps([])) is None


def test_control_a_quick_edit_setting_holding_an_object_is_no_command() -> None:
    assert session_start.quick_edit_command(json.dumps({word(): word()})) is None


def test_control_no_quick_edit_setting_is_no_command_and_no_line() -> None:
    assert (session_start.quick_edit_command(None), session_start.quick_edit_line(None, None)) == (None, None)


def test_must_say_an_unreadable_quick_edit_setting_ran_nothing() -> None:
    expected = session_start.QUICK_EDIT_UNREADABLE.format(variable=env_names.HARNESS_QUICK_EDIT_COMMAND)
    assert session_start.quick_edit_line(word(), None) == expected


def test_control_server_2019_with_an_unreadable_command_restores_nothing_and_says_so() -> None:
    unreadable = session_start.quick_edit_line(word(), None)
    plan = session_start.renderer_plan(RendererFacts(*SERVER_2019, None, None), unreadable)
    assert (plan.restore_quick_edit, unreadable in plan.report.context) == (False, True)
