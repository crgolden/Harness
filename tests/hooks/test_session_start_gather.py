import contextlib
import json
import os
from contextlib import AbstractContextManager
from typing import Any

import pytest

from harness.hooks import hook_timings, session_start, span_report, start_lines
from harness.hooks.session_start import GitRun, SkillAction, SkillEntry, SkillSource, SyncResult
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, env_names, exit_codes, gates_checkout, messages, plain_words
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, fake_adapters, narrowed
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


class Spans:
    def __init__(self) -> None:
        self.names: list[str] = []

    def span(self, name: str) -> AbstractContextManager[object]:
        self.names.append(name)
        return contextlib.nullcontext()


class Repo:
    def __init__(self) -> None:
        self.ask_raises: Exception | None = None
        self.spans: Spans | None = None
        self.asked_during: list[str] = []

    def run(self, *arguments: str) -> GitRun:
        return GitRun(exit_codes.SUCCEEDED, generated.blank())

    def remote(self, *arguments: str) -> GitRun:
        return GitRun(exit_codes.SUCCEEDED, generated.blank())

    def listed(self, *arguments: str) -> GitRun:
        return GitRun(exit_codes.SUCCEEDED, generated.blank())

    def ask_origin(self) -> None:
        if self.ask_raises is not None:
            raise self.ask_raises
        if self.spans is not None:
            self.asked_during.extend(self.spans.names)

    def origin_answer(self) -> GitRun:
        return GitRun(exit_codes.SUCCEEDED, generated.blank())

    def file_blob(self, path: str) -> str:
        return path

    def file_exists(self, path: str) -> bool:
        return False

    def empty_skill_folders(self) -> list[str]:
        return []

    def remove_folder(self, path: str) -> None:
        return None


class Desk:
    def __init__(self) -> None:
        self.machine = word()
        self.environ = {env_names.AGENT_MACHINE_TYPE: self.machine}
        self.checkout = folder(word())
        self.workspace = folder(word())
        self.source = folder(word())
        self.legacy = folder(word())
        self.scratch = folder(word())
        self.account = folder(word())
        self.holder: str | None = word()
        self.catalog: dict[str, object] = {}
        self.repo = Repo()
        self.result = SyncResult(default=word(), head=word())
        self.sync_raises: Exception | None = None
        self.sources: list[SkillSource] = []
        self.sources_raise: OSError | None = None
        self.link_error: str | None = None
        self.legacy_names: list[str] | None = None
        self.protected = session_start.SECURED
        self.protect_raises: OSError | None = None
        self.version: tuple[str, str] | None = (word(), word())
        self.user_value: str | None = None
        self.digest: str | None = generated.text()
        self.digest_raises: Exception | None = None
        self.open_work: str | None = generated.text()
        self.open_work_raises: Exception | None = None
        self.open_work_asked: list[str] = []
        self.sync_warning: messages.Text | None = None
        self.sync_warning_raises: Exception | None = None
        self.watched: list[str] = []
        self.watched_raises: Exception | None = None
        self.watched_asked: list[str] = []
        self.gits: list[str] = []
        self.synced: list[tuple[object, str | None]] = []
        self.listed_sources: list[str] = []
        self.listed_entries: list[str] = []
        self.applied: list[SkillAction] = []
        self.legacy_asked: list[str] = []
        self.protected_paths: list[str] = []
        self.set_variables: list[tuple[str, str | None]] = []
        self.quick_edits: list[tuple[list[str], str]] = []
        self.digested: list[handle.Session] = []
        self.message_found: list[str] = []
        self.message_raises: Exception | None = None
        self.message_paths: list[str] = []
        self.library_present = False
        self.library_paths: list[str] = []
        self.spans = Spans()

    def git(self, checkout: str) -> Repo:
        self.gits.append(checkout)
        return self.repo

    def sync(self, repo: session_start.SyncGit, holder: str | None) -> SyncResult:
        self.synced.append((repo, holder))
        if self.sync_raises is not None:
            raise self.sync_raises
        return self.result

    def gate_holder(self) -> str | None:
        return self.holder

    def skill_sources(self, root: str) -> list[SkillSource]:
        self.listed_sources.append(root)
        if self.sources_raise is not None:
            raise self.sources_raise
        return self.sources

    def skill_entries(self, destination: str) -> list[SkillEntry]:
        self.listed_entries.append(destination)
        return []

    def apply(self, action: SkillAction) -> str | None:
        self.applied.append(action)
        return self.link_error

    def legacy_skill_names(self, root: str) -> list[str] | None:
        self.legacy_asked.append(root)
        return self.legacy_names

    def protect(self, path: str) -> str:
        self.protected_paths.append(path)
        if self.protect_raises is not None:
            raise self.protect_raises
        return self.protected

    def windows_version(self) -> tuple[str, str] | None:
        return self.version

    def user_variable(self, name: str) -> str | None:
        return self.user_value

    def set_user_variable(self, name: str, value: str | None) -> None:
        self.set_variables.append((name, value))

    def start_quick_edit(self, command: list[str], workspace: str) -> None:
        self.quick_edits.append((command, workspace))

    def quick_edit_command(self) -> list[str]:
        command = [word(), word()]
        self.environ[env_names.HARNESS_QUICK_EDIT_COMMAND] = json.dumps(command)
        return command

    def answered_digest(self, transcript: handle.Session) -> str | None:
        self.digested.append(transcript)
        if self.digest_raises is not None:
            raise self.digest_raises
        return self.digest

    def open_work_digest(self, session_id: str) -> str | None:
        self.open_work_asked.append(session_id)
        if self.open_work_raises is not None:
            raise self.open_work_raises
        return self.open_work

    def record_sync_warning(self) -> messages.Text | None:
        if self.sync_warning_raises is not None:
            raise self.sync_warning_raises
        return self.sync_warning

    def watched_files(self, session_id: str) -> list[str]:
        self.watched_asked.append(session_id)
        if self.watched_raises is not None:
            raise self.watched_raises
        return self.watched

    def message_problems(self, path: str) -> list[str]:
        self.message_paths.append(path)
        if self.message_raises is not None:
            raise self.message_raises
        return self.message_found

    def library_file(self, path: str) -> bool:
        self.library_paths.append(path)
        return self.library_present

    def start(self) -> session_start.Start:
        return session_start.Start(
            environ=self.environ,
            checkout=self.checkout,
            workspace=self.workspace,
            skill_source=self.source,
            legacy_skills=self.legacy,
            scratch_root=self.scratch,
            account_root=self.account,
            git=self.git,
            sync=self.sync,
            gate_holder=self.gate_holder,
            skill_sources=self.skill_sources,
            skill_entries=self.skill_entries,
            apply_skill_action=self.apply,
            legacy_skill_names=self.legacy_skill_names,
            protect_temp_root=self.protect,
            windows_version=self.windows_version,
            user_variable=self.user_variable,
            set_user_variable=self.set_user_variable,
            start_quick_edit=self.start_quick_edit,
            answered_digest=self.answered_digest,
            open_work_digest=self.open_work_digest,
            record_sync_warning=self.record_sync_warning,
            watched_files=self.watched_files,
            message_problems=self.message_problems,
            library_file=self.library_file,
            catalog=self.read_catalog,
        )

    def read_catalog(self) -> dict[str, object]:
        return self.catalog

    def gather(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return session_start.gather(payload or {}, self.spans, self.start())

    def context(self, payload: dict[str, Any] | None = None) -> str:
        return str(self.gather(payload)[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT])


def test_must_time_every_step_under_its_own_span_in_order() -> None:
    desk = Desk()
    desk.gather()
    order = [
        session_start.SPAN_ORIGIN_ASKED,
        session_start.SPAN_MACHINE_TYPE,
        session_start.SPAN_RULES_CARD,
        session_start.SPAN_TEMP_ROOT,
        session_start.SPAN_RENDERER,
        session_start.SPAN_GATE_LIBRARY,
        session_start.SPAN_RECORD_SYNC,
        session_start.SPAN_CHECKOUT_SYNC,
        session_start.SPAN_MESSAGES,
        session_start.SPAN_LEGACY_SKILLS,
        session_start.SPAN_SKILL_LINKS,
    ]
    assert desk.spans.names == order


def test_must_name_the_files_whose_change_wakes_the_session() -> None:
    desk, session_id = Desk(), generated.session_id()
    desk.watched = [folder(word())]
    gathered = desk.gather({protocol.SESSION_ID: session_id})
    named = gathered[protocol.HOOK_SPECIFIC_OUTPUT][protocol.WATCH_PATHS]
    assert (named, desk.watched_asked) == (desk.watched, [session_id])


def test_control_a_start_with_no_session_watches_nothing() -> None:
    desk = Desk()
    gathered = desk.gather()
    assert (protocol.WATCH_PATHS in gathered[protocol.HOOK_SPECIFIC_OUTPUT], desk.watched_asked) == (False, [])


def test_must_warn_when_the_operators_file_cannot_be_watched() -> None:
    desk, error = Desk(), OSError(word())
    desk.watched_raises = error
    expected = session_start.NOT_WATCHED.format(error=session_start.error_text(error))
    assert expected in desk.context({protocol.SESSION_ID: generated.session_id()})


def test_must_look_for_a_relative_gate_library_under_the_workspace() -> None:
    desk, named = Desk(), word()
    desk.environ[gates_checkout.GATE_LIBRARY] = named
    desk.gather()
    assert desk.library_paths == [os.path.join(desk.workspace, named)]


def test_must_look_for_an_absolute_gate_library_where_it_names() -> None:
    desk, named = Desk(), folder(word())
    desk.environ[gates_checkout.GATE_LIBRARY] = named
    desk.gather()
    assert desk.library_paths == [named]


def test_control_a_gate_library_holding_a_file_tells_the_operator_nothing() -> None:
    desk, named = Desk(), word()
    desk.environ[gates_checkout.GATE_LIBRARY] = named
    desk.library_present = True
    setting_line = picks.first(session_start.gate_library_report(named, folder(word()), True).context)
    gathered = desk.gather()
    shown = setting_line in gathered[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    assert (shown, protocol.SYSTEM_MESSAGE in gathered) == (True, False)


def test_must_tell_the_operator_a_gate_library_naming_no_file() -> None:
    desk, named = Desk(), word()
    desk.environ[gates_checkout.GATE_LIBRARY] = named
    path = os.path.join(desk.workspace, named)
    missing = picks.first(session_start.gate_library_report(named, path, False).told)
    assert missing in desk.gather()[protocol.SYSTEM_MESSAGE]


def test_must_open_a_missing_gate_library_report_with_the_operator_action_marker() -> None:
    report = session_start.gate_library_report(word(), folder(word()), False)
    assert picks.first(report.context).startswith(start_lines.OPERATOR_ACTION)


def test_must_warn_an_unset_gate_library_without_an_operator_action() -> None:
    desk = Desk()
    gathered = desk.gather()
    warning = picks.first(session_start.gate_library_report(None, None, False).context)
    shown = warning in gathered[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    assert (shown, desk.library_paths, protocol.SYSTEM_MESSAGE in gathered) == (True, [], False)


def test_control_no_override_named_checks_no_messages() -> None:
    desk = Desk()
    desk.gather()
    assert desk.message_paths == []


def test_must_check_the_override_the_settings_name_against_the_workspace() -> None:
    desk, named = Desk(), word()
    desk.environ[env_names.HARNESS_MESSAGES] = named
    desk.gather()
    assert desk.message_paths == [os.path.join(desk.workspace, named)]


def test_must_tell_the_operator_each_problem_an_override_holds() -> None:
    desk, named, problems = Desk(), word(), [generated.text(), generated.text()]
    desk.environ[env_names.HARNESS_MESSAGES] = named
    desk.message_found = problems
    expected = picks.first(session_start.messages_report(os.path.join(desk.workspace, named), problems, None).told)
    assert expected in desk.gather()[protocol.SYSTEM_MESSAGE]


def test_must_open_a_broken_override_report_with_the_operator_action_marker() -> None:
    path, problem = folder(word()), generated.text()
    report = session_start.messages_report(path, [problem], None)
    assert picks.first(report.context).startswith(start_lines.OPERATOR_ACTION)


def test_control_an_override_with_no_problem_reports_nothing() -> None:
    desk = Desk()
    desk.environ[env_names.HARNESS_MESSAGES] = word()
    assert protocol.SYSTEM_MESSAGE not in desk.gather()


def test_must_report_an_override_check_that_raised() -> None:
    desk, named, text = Desk(), word(), word()
    desk.environ[env_names.HARNESS_MESSAGES] = named
    desk.message_raises = LookupError(text)
    error = LookupError.__name__ + session_start.ERROR_JOIN + text
    expected = picks.first(session_start.messages_report(os.path.join(desk.workspace, named), None, error).context)
    assert expected in desk.context()


def test_must_render_the_output_under_the_catalog_the_start_reads() -> None:
    desk, override = Desk(), line(word(), session_start.SETTING_LINE, word())
    desk.catalog = {session_start.SETTING_LINE.key: override}
    assert override.format(variable=env_names.AGENT_MACHINE_TYPE, value=desk.machine) in desk.context()


def test_must_hand_the_sync_no_holder_when_no_gate_holds_the_slot() -> None:
    desk = Desk()
    desk.holder = None
    desk.gather()
    assert desk.synced == [(desk.repo, None)]


def test_must_report_the_machine_type_the_environment_names() -> None:
    desk = Desk()
    assert picks.first(session_start.machine_report(desk.machine).context) in desk.context()


def test_must_sync_the_checkout_through_its_git_under_the_gate_holder() -> None:
    desk = Desk()
    reported = picks.first(session_start.sync_report(desk.result, desk.checkout).context) in desk.context()
    assert (desk.gits, desk.synced, reported) == ([desk.checkout], [(desk.repo, desk.holder)], True)


def test_must_ask_origin_before_any_other_step_runs() -> None:
    desk = Desk()
    desk.repo.spans = desk.spans
    desk.gather()
    assert desk.repo.asked_during == [session_start.SPAN_ORIGIN_ASKED]


def test_must_report_a_question_to_origin_that_never_started_as_not_checked() -> None:
    desk, text = Desk(), word()
    desk.repo.ask_raises = LookupError(text)
    error = LookupError.__name__ + session_start.ERROR_JOIN + text
    reported = picks.first(session_start.sync_failure_report(desk.checkout, error).context) in desk.context()
    assert (reported, desk.synced) == (True, [])


def test_must_report_a_sync_that_raised_as_not_checked() -> None:
    desk, text = Desk(), word()
    desk.sync_raises = LookupError(text)
    error = LookupError.__name__ + session_start.ERROR_JOIN + text
    assert picks.first(session_start.sync_failure_report(desk.checkout, error).context) in desk.context()


def test_must_point_the_rules_card_at_the_checkouts_own_file() -> None:
    desk = Desk()
    rules = os.path.normpath(os.path.join(desk.checkout, session_start.RULES_CARD_LABEL))
    assert picks.first(session_start.rules_card_report(rules).context) in desk.context()


def compacted() -> dict[str, Any]:
    return transcript_fixtures.carrying(handle.named(folder(word())), {protocol.SOURCE: session_start.COMPACT})


def test_control_an_ordinary_start_is_shown_whole() -> None:
    desk = Desk()
    context = desk.context(compacted())
    assert (session_start.CONTEXT_CUT in context, session_start.ANSWERS_CUT in context) == (False, False)


def test_must_show_the_machine_type_and_the_card_inline_however_long_every_other_step_runs() -> None:
    desk = Desk()
    long = generated.lowercase_token(protocol.ADDITIONAL_CONTEXT_LIMIT)
    desk.environ[env_names.HARNESS_MESSAGES] = word()
    desk.message_found, desk.legacy_names, desk.digest = [long], [long], long
    desk.sources = [SkillSource(long, folder(word()), True)]
    context = desk.context(compacted())
    machine = picks.first(session_start.machine_report(desk.machine).context)
    card = picks.first(session_start.rules_card_step(desk.start()).context)
    shown = (len(context) <= protocol.ADDITIONAL_CONTEXT_LIMIT, machine in context, card in context)
    assert shown == (True, True, True)


def test_must_list_skills_from_the_source_and_into_the_workspace() -> None:
    desk = Desk()
    desk.gather()
    destination = os.path.join(desk.workspace, *session_start.SKILL_DESTINATION)
    assert (desk.listed_sources, desk.listed_entries) == ([desk.source], [destination])


def test_must_apply_a_link_the_plan_makes() -> None:
    desk, name, path = Desk(), word(), folder(word())
    desk.sources = [SkillSource(name, path, True)]
    context = desk.context()
    (action,) = desk.applied
    link = os.path.join(desk.workspace, *session_start.SKILL_DESTINATION, name)
    assert (action.kind, action.path, action.target, action.note in context) == (session_start.LINK, link, path, True)


def test_must_report_a_link_that_could_not_be_made() -> None:
    desk = Desk()
    desk.sources = [SkillSource(word(), folder(word()), True)]
    desk.link_error = word()
    context = desk.context()
    failed = session_start.skill_link_report(session_start.Report(), [(picks.first(desk.applied), desk.link_error)])
    assert picks.first(failed.context) in context


def test_must_report_skills_unchecked_when_listing_them_failed() -> None:
    desk, text = Desk(), word()
    desk.sources_raise = OSError(text)
    assert picks.first(session_start.skills_unchecked_report(text).context) in desk.context()


def test_must_ask_the_legacy_folder_for_its_skills() -> None:
    desk = Desk()
    desk.legacy_names = [word()]
    reported = picks.first(session_start.legacy_skill_report(desk.legacy_names).context) in desk.context()
    assert (desk.legacy_asked, reported) == ([desk.legacy], True)


def test_must_protect_the_temp_root_the_environment_names() -> None:
    desk, root = Desk(), folder(word())
    desk.environ[env_names.CLAUDE_CODE_TMPDIR] = root
    line = picks.first(
        session_start.temp_root_report(root, session_start.SECURED, None, desk.scratch, desk.account).context
    )
    assert (line in desk.context(), desk.protected_paths) == (True, [root])


def test_must_report_a_temp_root_that_could_not_be_protected() -> None:
    desk, root, text = Desk(), folder(word()), word()
    desk.environ[env_names.CLAUDE_CODE_TMPDIR] = root
    desk.protect_raises = OSError(text)
    line = picks.first(session_start.temp_root_report(root, None, text, desk.scratch, desk.account).context)
    assert line in desk.context()


def test_control_no_temp_root_protects_nothing_and_names_the_account_folders() -> None:
    desk = Desk()
    line = picks.first(session_start.temp_root_report(None, None, None, desk.scratch, desk.account).context)
    assert (line in desk.context(), desk.protected_paths) == (True, [])


def test_must_set_the_renderer_and_run_the_quick_edit_command_in_the_workspace_on_server_2019() -> None:
    desk = Desk()
    desk.version = (session_start.SERVER_INSTALLATION, session_start.SERVER_2019_BUILD)
    command = desk.quick_edit_command()
    desk.gather()
    written = [(env_names.CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN, session_start.RENDERER_ON)]
    assert (desk.set_variables, desk.quick_edits) == (written, [(command, desk.workspace)])


def test_control_server_2019_already_holding_the_renderer_writes_nothing() -> None:
    desk = Desk()
    desk.version = (session_start.SERVER_INSTALLATION, session_start.SERVER_2019_BUILD)
    desk.user_value = session_start.RENDERER_ON
    command = desk.quick_edit_command()
    desk.gather()
    assert (desk.set_variables, desk.quick_edits) == ([], [(command, desk.workspace)])


def test_control_server_2019_with_no_quick_edit_command_starts_nothing() -> None:
    desk = Desk()
    desk.version = (session_start.SERVER_INSTALLATION, session_start.SERVER_2019_BUILD)
    desk.gather()
    assert desk.quick_edits == []


def test_control_server_2019_with_an_unreadable_quick_edit_command_starts_nothing_and_says_so() -> None:
    desk = Desk()
    desk.version = (session_start.SERVER_INSTALLATION, session_start.SERVER_2019_BUILD)
    desk.environ[env_names.HARNESS_QUICK_EDIT_COMMAND] = word()
    unreadable = session_start.QUICK_EDIT_UNREADABLE.format(variable=env_names.HARNESS_QUICK_EDIT_COMMAND)
    assert (unreadable in desk.context(), desk.quick_edits) == (True, [])


def test_must_remove_the_renderer_the_user_holds_on_another_build() -> None:
    desk = Desk()
    desk.user_value = session_start.RENDERER_ON
    desk.quick_edit_command()
    desk.gather()
    assert (desk.set_variables, desk.quick_edits) == ([(env_names.CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN, None)], [])


def test_control_a_renderer_plan_changing_nothing_writes_nothing() -> None:
    desk = Desk()
    desk.gather()
    assert (desk.set_variables, desk.quick_edits) == ([], [])


def test_must_leave_the_renderer_alone_where_the_system_reports_no_windows_version() -> None:
    desk = Desk()
    desk.version = None
    desk.user_value = session_start.RENDERER_ON
    desk.quick_edit_command()
    desk.gather()
    assert (desk.set_variables, desk.quick_edits) == ([], [])


def test_must_restore_the_answers_after_a_compaction() -> None:
    desk, transcript = Desk(), handle.named(folder(word()))
    payload = transcript_fixtures.carrying(transcript, {protocol.SOURCE: session_start.COMPACT})
    restored = narrowed(desk.digest, str) in narrowed(desk.context(payload), str)
    assert (desk.digested, restored) == ([transcript], True)


def test_must_restore_the_answers_while_origin_answers() -> None:
    desk = Desk()
    desk.gather(compacted())
    names = desk.spans.names
    assert names.index(session_start.SPAN_ANSWERED_DIGEST) < names.index(session_start.SPAN_CHECKOUT_SYNC)


def test_control_a_startup_reads_no_answers() -> None:
    desk = Desk()
    desk.gather(transcript_fixtures.carrying(handle.named(folder(word())), {protocol.SOURCE: word()}))
    assert desk.digested == []


def test_control_a_compaction_naming_no_transcript_reads_no_answers() -> None:
    desk = Desk()
    desk.gather({protocol.SOURCE: session_start.COMPACT})
    assert desk.digested == []


def test_must_warn_answers_that_could_not_be_read() -> None:
    desk, text = Desk(), word()
    desk.digest_raises = LookupError(text)
    payload = transcript_fixtures.carrying(handle.named(folder(word())), {protocol.SOURCE: session_start.COMPACT})
    error = LookupError.__name__ + session_start.ERROR_JOIN + text
    assert picks.first(session_start.answered_report(session_start.COMPACT, None, error).context) in desk.context(
        payload
    )


@pytest.mark.parametrize("source", session_start.CARRYING_ON)
def test_must_restore_the_open_work_of_a_session_that_carries_on(source: str) -> None:
    desk, session_id = Desk(), generated.session_id()
    context = desk.context({protocol.SOURCE: source, protocol.SESSION_ID: session_id})
    assert (desk.open_work_asked, narrowed(desk.open_work, str) in context) == ([session_id], True)


def test_control_a_new_session_restores_no_open_work() -> None:
    desk = Desk()
    desk.gather({protocol.SOURCE: word(), protocol.SESSION_ID: generated.session_id()})
    assert desk.open_work_asked == []


def test_control_a_payload_naming_no_session_restores_no_open_work() -> None:
    desk = Desk()
    desk.gather({protocol.SOURCE: session_start.COMPACT})
    assert desk.open_work_asked == []


def test_control_a_session_with_no_open_work_adds_no_line() -> None:
    desk = Desk()
    desk.open_work = None
    payload = {protocol.SOURCE: session_start.RESUME, protocol.SESSION_ID: generated.session_id()}
    assert desk.context(payload) == desk.context()


def test_must_warn_open_work_that_could_not_be_read() -> None:
    desk, text = Desk(), word()
    desk.open_work_raises = LookupError(text)
    context = desk.context({protocol.SOURCE: session_start.RESUME, protocol.SESSION_ID: generated.session_id()})
    error = LookupError.__name__ + session_start.ERROR_JOIN + text
    assert picks.first(session_start.open_work_report(None, error).context) in context


def told_and_context(desk: Desk) -> tuple[str, str]:
    gathered = desk.gather()
    return gathered[protocol.SYSTEM_MESSAGE], gathered[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]


def test_must_tell_both_readers_a_record_sync_warning_at_every_start() -> None:
    desk, warning = Desk(), messages.Text(generated.text())
    desk.sync_warning = warning
    told, context = told_and_context(desk)
    assert (warning in told, warning in context) == (True, True)


def test_must_tell_both_readers_a_record_sync_status_that_could_not_be_read() -> None:
    desk, text = Desk(), word()
    desk.sync_warning_raises = LookupError(text)
    unread = session_start.RECORD_SYNC_UNREAD.format(error=LookupError.__name__ + session_start.ERROR_JOIN + text)
    told, context = told_and_context(desk)
    assert (unread in told, unread in context) == (True, True)


def test_must_tell_the_operator_a_session_started_in_the_checkout() -> None:
    desk = Desk()
    assert protocol.SYSTEM_MESSAGE in desk.gather({protocol.CWD: desk.checkout})


def test_control_a_session_in_the_workspace_tells_the_operator_nothing() -> None:
    desk = Desk()
    assert protocol.SYSTEM_MESSAGE not in desk.gather({protocol.CWD: folder(desk.workspace, word())})


def test_must_read_a_setting_trimmed() -> None:
    name, value = word(), word()
    assert session_start.setting({name: plain_words.SPACE + value + plain_words.SPACE}, name) == value


def test_control_a_blank_setting_is_unset() -> None:
    name = word()
    assert session_start.setting({name: generated.blank()}, name) is None


def test_must_answer_payload_text_with_the_json_output_and_its_source() -> None:
    desk, source = Desk(), word()
    text, read = session_start.respond(json.dumps({protocol.SOURCE: source}), desk.spans, desk.start())
    event = json.loads(text)[protocol.HOOK_SPECIFIC_OUTPUT][protocol.HOOK_EVENT_NAME_OUTPUT]
    assert (event, read) == (protocol.SESSION_START, source)


def test_must_read_a_payload_that_is_no_mapping_as_empty() -> None:
    desk = Desk()
    read = picks.second(session_start.respond(json.dumps([word()]), desk.spans, desk.start()))
    assert read == session_start.UNKNOWN_SOURCE


def test_must_read_text_that_is_no_json_as_empty() -> None:
    desk = Desk()
    assert picks.second(session_start.respond(word(), desk.spans, desk.start())) == session_start.UNKNOWN_SOURCE


def test_must_answer_a_start_and_log_it_as_a_timed_session_start() -> None:
    desk, files, shown = Desk(), FakeFiles(), list[str]()
    adapters, given = fake_adapters(files), json.dumps({protocol.SOURCE: word(), protocol.SESSION_ID: word()})
    session_start.run(given, hook_timings.Clock(), desk.start(), adapters, shown.append)
    log = hook_timings.log_path(session_start.TIMING_HOOK, None, claude_temp.account_root_of(adapters))
    runs = [span_report.line_run(entry) for entry in files.read_text(log).splitlines()]
    assert [event for event, _ in filter(None, runs)] == [protocol.SESSION_START]
    assert [json.loads(output)[protocol.HOOK_SPECIFIC_OUTPUT][protocol.HOOK_EVENT_NAME_OUTPUT] for output in shown] == [
        protocol.SESSION_START
    ]


def test_must_name_an_error_by_its_type_and_its_text() -> None:
    text = word()
    expected = LookupError.__name__ + session_start.ERROR_JOIN + text
    assert session_start.error_text(LookupError(text)) == expected
