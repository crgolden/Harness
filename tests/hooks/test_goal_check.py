import json
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from harness.hooks import coordination, goal_check, goal_clear, goal_pin, session_start, transcript_index
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, messages, safe_names, text_lines, workspace_names
from harness.shared.safe_names import safe_name
from harness.testing import generated
from tests import picks, transcript_records
from tests.fakes import FakeFiles, RefusingFolders

type Record = dict[str, Any]
type State = dict[str, Any]


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.workspace = self.place()
        self.profile: str | None = self.place()
        self.skill_folder = self.place()
        self.gate_file = os.path.join(self.place(), generated.lowercase_token())
        self.account_root = self.place()
        self.transcript = os.path.join(self.place(), generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.session: str | None = generated.session_id()
        self.board: tuple[str | None, str | None] = (generated.host(), generated.lowercase_token())
        self.registered = True
        self.consented = True
        self.under_rule = True
        self.goal: str | None = generated.text()
        self.page: str | None = generated.host()
        self.first: Record | None = None
        self.unregistered = generated.text()
        self.unconsented = generated.text()
        self.asked: list[tuple[Any, ...]] = []
        self.kinds: list[str] = []
        self.write([status(generated.text())])

    def place(self) -> str:
        return os.path.join(self.files.temp, generated.lowercase_token())

    @property
    def state_root(self) -> str:
        return claude_temp.stop_gate_state_under(self.account_root)

    def goals(self) -> goal_check.Goals:
        return goal_check.Goals(
            files=self.files,
            profile=self.profile,
            workspace=self.workspace,
            skill_folder=self.skill_folder,
            gate_file=self.gate_file,
            account_root=self.account_root,
            registration=goal_check.Registration(
                config=self.config,
                registered=self.is_registered,
                consented=self.is_consented,
                unregistered_reason=self.unregistered_reason,
                unconsented_reason=self.unconsented_reason,
            ),
            rule_in_force=self.under_rule,
            goal_in_force=self.in_force,
            fold_head=self.fold_head,
            first_stamped=self.first_stamped,
            recorded_page=self.recorded_page,
        )

    def config(self) -> tuple[str | None, str | None]:
        return self.board

    def is_registered(self, path: str | None, session: str | None, root: str) -> bool:
        self.asked.append((self.is_registered, path, session, root))
        return self.registered

    def is_consented(self, path: str | None, session: str | None, root: str) -> bool:
        self.asked.append((self.is_consented, path, session, root))
        return self.consented

    def unregistered_reason(self, session: str | None) -> messages.Text:
        return messages.Text(self.unregistered)

    def unconsented_reason(self, session: str | None) -> messages.Text:
        return messages.Text(self.unconsented)

    def in_force(self, path: str | None, root: str, session: str) -> str | None:
        self.asked.append((self.in_force, path, root, session))
        return self.goal

    def fold_head(
        self,
        path: str,
        kind: str,
        initial: Callable[[], State],
        step: Callable[[State, bytes, int], State],
        finished: Callable[[State], bool],
    ) -> State:
        self.kinds.append(kind)
        state = initial()
        offset = text_lines.FILE_START
        for raw in self.files.byte_lines_from(path, text_lines.FILE_START):
            if finished(state):
                return state
            state = step(state, raw, offset)
            offset += len(raw)
        return state

    def first_stamped(self, path: str) -> Record | None:
        self.asked.append((self.first_stamped, path))
        return self.first

    def recorded_page(self, session: str | None) -> str | None:
        return self.page

    def write(self, records: list[Record]) -> None:
        self.files.write_text(self.transcript, "".join(line(record) for record in records))

    def rule_at(self, moment: datetime) -> None:
        self.files.write_text(self.gate_file, generated.text())
        self.files.stamps[os.path.normpath(self.gate_file)] = moment.timestamp()

    def clear(self) -> None:
        latch = goal_clear.latch_path(self.account_root, safe_name(self.session))
        self.files.write_text(latch, generated.text())

    def judge(self, tool: object, tool_input: Record | None = None) -> tuple[str, messages.Text | None]:
        return goal_check.evaluate(tool, self.transcript, self.session, tool_input, goals=self.goals())

    def registration(self, tool: object, tool_input: object) -> bool:
        return goal_check.is_registration_call(tool, tool_input, self.session, self.goals())

    def start(self) -> Any:
        return goal_check.session_start(self.transcript, self.cache(), self.goals())

    def cache(self) -> str:
        return goal_check.start_cache_path(self.state_root, str(self.session))

    def save_cache(self, cache: Record) -> None:
        self.files.write_text(self.cache(), json.dumps(cache))


def line(record: object) -> str:
    return json.dumps(record) + text_lines.LINE_END


def status(condition: str) -> Record:
    attachment = {protocol.TYPE: protocol.GOAL_STATUS, protocol.GOAL_MET: False, protocol.GOAL_CONDITION: condition}
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def operator(text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def pin(goal: str) -> str:
    return goal_pin.PIN_MARK + generated.blank() + goal


def assistant() -> Record:
    return {protocol.TYPE: protocol.ASSISTANT}


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def later(than: datetime) -> datetime:
    return than + timedelta(seconds=generated.number())


def stamped(at: datetime) -> Record:
    return {protocol.TYPE: protocol.ASSISTANT, protocol.TIMESTAMP: at.isoformat()}


def context(text: object, at: object = None) -> Record:
    attachment = {
        protocol.TYPE: protocol.HOOK_ADDITIONAL_CONTEXT,
        protocol.HOOK_EVENT: protocol.SESSION_START,
        protocol.CONTENT: text,
    }
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.TIMESTAMP: at, protocol.ATTACHMENT: attachment}


def test_must_pass_over_a_line_opening_as_bookkeeping_that_holds_a_session_start() -> None:
    planted = transcript_records.bookkeeping_opened_where_json_loads_keeps_the_last_type(context(generated.text()))
    assert goal_check.scanned_record(planted, generated.text()) is None


def test_control_the_same_session_start_opening_as_itself_is_read() -> None:
    record = context(generated.text())
    assert goal_check.scanned_record(transcript_records.compact_line(record), generated.text()) == record


def preview(saved: str) -> str:
    return (
        protocol.PERSISTED_OPEN + text_lines.LINE_END + generated.text() + generated.blank() + protocol.SAVED_TO + saved
    )


def saved_start(saved: str, at: object = None) -> Record:
    return context([preview(saved)], at)


def read_call(use_id: str, path: str) -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: use_id,
        protocol.TOOL_NAME_FIELD: protocol.READ,
        protocol.TOOL_INPUT_FIELD: {protocol.FILE_PATH: path},
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def result(use_id: str, error: bool) -> Record:
    part = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: use_id, protocol.IS_ERROR: error}
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def unread(bench: Bench) -> str:
    saved = os.path.join(bench.place(), generated.lowercase_token())
    bench.write([status(generated.text()), saved_start(saved)])
    return saved


def read_back(bench: Bench) -> str:
    saved = os.path.join(bench.place(), generated.lowercase_token())
    use_id = generated.lowercase_token()
    bench.write([status(generated.text()), saved_start(saved), read_call(use_id, saved), result(use_id, False)])
    return saved


def get_date(*options: str) -> Record:
    return {protocol.COMMAND: generated.blank().join([goal_check.GET_DATE, *options])}


@pytest.mark.parametrize("exempt_tool", goal_check.EXEMPT_TOOLS)
def test_must_defer_an_exempt_tool_before_any_read(exempt_tool: str) -> None:
    assert goal_check.evaluate(exempt_tool, None, None, goals=Bench().goals()) == (
        goal_check.DEFER,
        None,
    )


def test_must_defer_a_registered_session_with_a_goal_and_a_page() -> None:
    assert Bench().judge(generated.uppercase_token()) == (goal_check.DEFER, None)


def test_must_defer_a_registration_call_with_no_goal_set() -> None:
    bench = Bench()
    bench.goal = None
    bench.write([operator(generated.text()), operator(generated.text())])
    skill = {protocol.SKILL_FIELD: goal_check.COORDINATION_SKILL}
    assert bench.judge(protocol.SKILL, skill) == (goal_check.DEFER, None)


def test_must_deny_a_session_that_did_not_open_with_a_goal() -> None:
    bench = Bench()
    bench.write([operator(generated.text()), operator(generated.text())])
    assert bench.judge(generated.uppercase_token()) == (goal_check.DENY, messages.text(goal_check.OPENING_REASON))


def test_must_read_the_opening_goal_through_the_head_fold() -> None:
    bench = Bench()
    bench.judge(generated.uppercase_token())
    assert bench.kinds == [goal_check.OPENING_KIND]


def test_control_a_session_opened_before_the_rule_owes_no_opening_goal() -> None:
    bench = Bench()
    opened = moment()
    bench.rule_at(later(opened))
    bench.first = stamped(opened)
    bench.write([operator(generated.text()), operator(generated.text())])
    assert bench.judge(generated.uppercase_token()) == (goal_check.DEFER, None)


def test_must_deny_a_session_with_no_goal_in_force() -> None:
    bench = Bench()
    bench.goal = None
    assert bench.judge(generated.uppercase_token()) == (goal_check.DENY, messages.text(goal_check.REASON))


def test_must_ask_the_goal_pin_with_the_stop_gate_state_and_the_session() -> None:
    bench = Bench()
    bench.judge(generated.uppercase_token())
    assert (bench.in_force, bench.transcript, bench.state_root, bench.session) in bench.asked


def test_must_ask_the_goal_pin_for_an_unknown_session_when_none_is_named() -> None:
    bench = Bench()
    bench.session = None
    bench.judge(generated.uppercase_token())
    assert (bench.in_force, bench.transcript, bench.state_root, safe_names.UNKNOWN) in bench.asked


def test_must_let_a_cleared_session_read_its_own_state() -> None:
    bench = Bench()
    bench.goal = None
    bench.clear()
    target = {protocol.FILE_PATH: os.path.join(bench.account_root, generated.lowercase_token())}
    assert bench.judge(protocol.READ, target) == (goal_check.DEFER, None)


def test_control_a_cleared_session_may_not_write_its_own_state() -> None:
    bench = Bench()
    bench.goal = None
    bench.clear()
    target = {protocol.FILE_PATH: os.path.join(bench.account_root, generated.lowercase_token())}
    assert bench.judge(generated.uppercase_token(), target) == (goal_check.DENY, messages.text(goal_check.REASON))


def test_must_deny_an_unregistered_session_under_the_prompt_rule() -> None:
    bench = Bench()
    bench.registered = False
    assert bench.judge(generated.uppercase_token()) == (
        goal_check.DENY,
        messages.text(goal_check.BLOCKED, reason=bench.unregistered),
    )


def test_must_ask_registration_with_the_stop_gate_state() -> None:
    bench = Bench()
    bench.judge(generated.uppercase_token())
    assert (bench.is_registered, bench.transcript, bench.session, bench.state_root) in bench.asked


def test_must_deny_an_unconsented_session_its_work() -> None:
    bench = Bench()
    bench.consented = False
    assert bench.judge(generated.uppercase_token()) == (
        goal_check.DENY,
        messages.text(goal_check.BLOCKED, reason=bench.unconsented),
    )


def test_must_ask_consent_with_the_stop_gate_state() -> None:
    bench = Bench()
    bench.judge(generated.uppercase_token())
    assert (bench.is_consented, bench.transcript, bench.session, bench.state_root) in bench.asked


@pytest.mark.parametrize("consent_free_tool", goal_check.CONSENT_FREE_TOOLS)
def test_control_an_unconsented_session_still_reads(consent_free_tool: str) -> None:
    bench = Bench()
    bench.consented = False
    assert bench.judge(consent_free_tool) == (goal_check.DEFER, None)


def test_control_no_board_configured_owes_no_registration() -> None:
    bench = Bench()
    bench.under_rule = False
    bench.registered = False
    assert bench.judge(generated.uppercase_token()) == (goal_check.DEFER, None)


def test_must_take_loading_the_coordination_skill_as_registration() -> None:
    assert Bench().registration(protocol.SKILL, {protocol.SKILL_FIELD: goal_check.COORDINATION_SKILL})


def test_control_loading_another_skill_is_no_registration() -> None:
    assert not Bench().registration(protocol.SKILL, {protocol.SKILL_FIELD: generated.lowercase_token()})


def test_control_a_call_with_no_input_mapping_is_no_registration() -> None:
    assert not Bench().registration(protocol.SKILL, generated.text())


@pytest.mark.parametrize("read_action", coordination.READ_ACTIONS)
def test_must_take_a_read_of_the_board_as_registration(read_action: str) -> None:
    bench = Bench()
    call = {protocol.ARTIFACT_URL: picks.first(bench.board), protocol.ACTION: read_action}
    assert bench.registration(protocol.ARTIFACT_DATA, call)


@pytest.mark.parametrize("own_row_action", coordination.OWN_ROW_ACTIONS)
def test_must_take_a_write_of_the_sessions_own_row_as_registration(own_row_action: str) -> None:
    bench = Bench()
    call = {
        protocol.ARTIFACT_URL: picks.first(bench.board),
        protocol.ACTION: own_row_action,
        protocol.COLLECTION: picks.second(bench.board),
        protocol.DOC_ID: bench.session,
    }
    assert bench.registration(protocol.ARTIFACT_DATA, call)


@pytest.mark.parametrize("own_row_action", coordination.OWN_ROW_ACTIONS)
def test_control_a_write_of_another_row_is_no_registration(own_row_action: str) -> None:
    bench = Bench()
    call = {
        protocol.ARTIFACT_URL: picks.first(bench.board),
        protocol.ACTION: own_row_action,
        protocol.COLLECTION: picks.second(bench.board),
        protocol.DOC_ID: generated.session_id(),
    }
    assert not bench.registration(protocol.ARTIFACT_DATA, call)


@pytest.mark.parametrize("read_action", coordination.READ_ACTIONS)
def test_control_a_read_of_another_artifact_is_no_registration(read_action: str) -> None:
    call = {protocol.ARTIFACT_URL: generated.host(), protocol.ACTION: read_action}
    assert not Bench().registration(protocol.ARTIFACT_DATA, call)


@pytest.mark.parametrize("read_action", coordination.READ_ACTIONS)
def test_control_no_board_named_takes_no_artifact_call_as_registration(read_action: str) -> None:
    bench = Bench()
    bench.board = (None, None)
    call = {protocol.ARTIFACT_URL: None, protocol.ACTION: read_action}
    assert not bench.registration(protocol.ARTIFACT_DATA, call)


def test_must_take_a_read_of_the_skill_in_this_checkout_as_registration() -> None:
    bench = Bench()
    path = os.path.join(bench.skill_folder, generated.lowercase_token())
    assert bench.registration(protocol.READ, {protocol.FILE_PATH: path})


def test_must_take_a_read_of_the_skill_through_the_workspace_junction_as_registration() -> None:
    bench = Bench()
    folder = os.path.join(
        bench.workspace, claude_temp.CLAUDE_FOLDER, workspace_names.SKILLS_FOLDER, goal_check.COORDINATION_SKILL
    )
    assert bench.registration(protocol.READ, {protocol.FILE_PATH: os.path.join(folder, generated.lowercase_token())})


def test_must_take_a_read_of_the_skill_through_the_profile_as_registration() -> None:
    bench = Bench()
    folder = os.path.join(
        str(bench.profile), claude_temp.CLAUDE_FOLDER, workspace_names.SKILLS_FOLDER, goal_check.COORDINATION_SKILL
    )
    assert bench.registration(protocol.READ, {protocol.FILE_PATH: os.path.join(folder, generated.lowercase_token())})


def test_control_with_no_profile_no_profile_skill_read_is_registration() -> None:
    bench = Bench()
    profile = bench.place()
    bench.profile = None
    folder = os.path.join(
        profile, claude_temp.CLAUDE_FOLDER, workspace_names.SKILLS_FOLDER, goal_check.COORDINATION_SKILL
    )
    assert not bench.registration(
        protocol.READ, {protocol.FILE_PATH: os.path.join(folder, generated.lowercase_token())}
    )


def test_control_a_read_of_the_skill_folder_itself_is_no_registration() -> None:
    bench = Bench()
    assert not bench.registration(protocol.READ, {protocol.FILE_PATH: bench.skill_folder})


def test_control_a_read_of_a_folder_the_skill_folder_prefixes_is_no_registration() -> None:
    bench = Bench()
    sibling = bench.skill_folder + generated.lowercase_token()
    assert not bench.registration(
        protocol.READ, {protocol.FILE_PATH: os.path.join(sibling, generated.lowercase_token())}
    )


def test_control_a_read_naming_no_file_is_no_registration() -> None:
    assert not Bench().registration(protocol.READ, {})


def test_must_take_a_bare_get_date_as_registration() -> None:
    assert Bench().registration(protocol.POWERSHELL, get_date())


def test_must_take_a_round_trip_utc_get_date_as_registration() -> None:
    command = get_date(goal_check.AS_UTC, goal_check.FORMAT, goal_check.ROUND_TRIP)
    assert Bench().registration(protocol.POWERSHELL, command)


def test_control_get_date_with_other_arguments_is_no_registration() -> None:
    assert not Bench().registration(protocol.POWERSHELL, get_date(generated.lowercase_token()))


def test_control_another_tool_is_no_registration() -> None:
    assert not Bench().registration(generated.uppercase_token(), get_date())


def test_must_name_the_file_a_read_reads() -> None:
    path = generated.lowercase_token()
    assert goal_check.read_target(protocol.READ, {protocol.FILE_PATH: path}) == path


@pytest.mark.parametrize("member", [protocol.GLOB, protocol.GREP])
def test_must_name_the_path_a_search_reads(member: str) -> None:
    path = generated.lowercase_token()
    tool = member
    assert goal_check.read_target(tool, {protocol.SEARCH_PATH: path}) == path


def test_control_a_read_naming_only_a_search_path_names_nothing() -> None:
    assert goal_check.read_target(protocol.READ, {protocol.SEARCH_PATH: generated.lowercase_token()}) is None


def test_control_a_blank_path_names_nothing() -> None:
    assert goal_check.read_target(protocol.READ, {protocol.FILE_PATH: generated.blank()}) is None


def test_control_a_path_that_is_no_text_names_nothing() -> None:
    assert goal_check.read_target(protocol.READ, {protocol.FILE_PATH: generated.number()}) is None


def test_control_an_input_that_is_no_mapping_names_nothing() -> None:
    assert goal_check.read_target(protocol.READ, generated.text()) is None


def test_must_let_a_cleared_session_read_the_state_root_itself() -> None:
    bench = Bench()
    bench.clear()
    target = {protocol.SEARCH_PATH: bench.account_root}
    assert goal_check.cleared_state_read(protocol.GLOB, target, bench.session, bench.goals())


def test_must_let_a_cleared_session_read_its_state_through_a_short_name() -> None:
    bench = Bench()
    bench.clear()
    short = bench.place()
    bench.files.make_dirs(short)
    bench.files.long_names[os.path.normpath(short)] = bench.account_root
    target = {protocol.FILE_PATH: os.path.join(short, generated.lowercase_token())}
    assert goal_check.cleared_state_read(protocol.READ, target, bench.session, bench.goals())


def test_control_a_session_never_cleared_reads_nothing_of_its_state() -> None:
    bench = Bench()
    target = {protocol.FILE_PATH: os.path.join(bench.account_root, generated.lowercase_token())}
    assert not goal_check.cleared_state_read(protocol.READ, target, bench.session, bench.goals())


def test_control_a_cleared_session_reads_nothing_outside_its_state() -> None:
    bench = Bench()
    bench.clear()
    target = {protocol.FILE_PATH: os.path.join(bench.place(), generated.lowercase_token())}
    assert not goal_check.cleared_state_read(protocol.READ, target, bench.session, bench.goals())


def test_control_a_cleared_session_with_no_id_reads_nothing() -> None:
    bench = Bench()
    bench.clear()
    target = {protocol.FILE_PATH: os.path.join(bench.account_root, generated.lowercase_token())}
    assert not goal_check.cleared_state_read(protocol.READ, target, None, bench.goals())


def test_control_a_cleared_read_naming_no_path_reads_nothing() -> None:
    bench = Bench()
    bench.clear()
    assert not goal_check.cleared_state_read(protocol.GREP, {}, bench.session, bench.goals())


def test_must_open_on_a_goal_line_in_the_first_message() -> None:
    bench = Bench()
    goal = generated.text()
    bench.write([operator(pin(goal))])
    assert goal_check.opening_goal(bench.transcript, bench.goals()) == goal


def test_must_open_on_a_goal_line_in_the_second_message() -> None:
    bench = Bench()
    goal = generated.text()
    bench.write([operator(generated.text()), operator(pin(goal))])
    assert goal_check.opening_goal(bench.transcript, bench.goals()) == goal


def test_control_a_goal_line_in_the_third_message_opens_nothing() -> None:
    bench = Bench()
    bench.write([operator(generated.text()), operator(generated.text()), operator(pin(generated.text()))])
    assert goal_check.opening_goal(bench.transcript, bench.goals()) is None


def test_must_open_on_a_goal_command() -> None:
    bench = Bench()
    goal = generated.text()
    bench.write([operator(generated.text()), status(goal)])
    assert goal_check.opening_goal(bench.transcript, bench.goals()) == goal


def test_control_records_that_are_not_the_operators_count_no_message() -> None:
    bench = Bench()
    goal = generated.text()
    bench.write([assistant(), assistant(), operator(generated.text()), operator(pin(goal))])
    assert goal_check.opening_goal(bench.transcript, bench.goals()) == goal


def test_control_a_line_that_is_no_record_counts_no_message() -> None:
    bench = Bench()
    goal = generated.text()
    bench.files.write_text(
        bench.transcript, generated.text() + text_lines.LINE_END + line([generated.text()]) + line(operator(pin(goal)))
    )
    assert goal_check.opening_goal(bench.transcript, bench.goals()) == goal


def test_control_a_missing_transcript_opens_nothing_and_folds_nothing() -> None:
    bench = Bench()
    missing = os.path.join(bench.place(), generated.lowercase_token())
    assert (goal_check.opening_goal(missing, bench.goals()), bench.kinds) == (None, [])


def test_must_keep_a_decided_state_whatever_line_follows() -> None:
    state = {goal_check.SEEN: generated.number(), goal_check.DECIDED: True, goal_check.LINE: None}
    raw = line(operator(pin(generated.text()))).encode()
    assert goal_check.opening_goal_step(state, raw, generated.number()) is state


def test_must_take_the_rule_time_from_the_gate_files_time() -> None:
    bench = Bench()
    at = moment()
    bench.rule_at(at)
    assert goal_check.rule_effective_at(bench.goals()) == at


def test_control_a_missing_gate_file_has_no_rule_time() -> None:
    assert goal_check.rule_effective_at(Bench().goals()) is None


def test_must_hold_a_stamp_at_the_rule_time_to_the_rule() -> None:
    at = moment()
    assert goal_check.stamped_since(at.isoformat(), at)


def test_control_a_stamp_before_the_rule_time_is_not_held() -> None:
    at = moment()
    assert not goal_check.stamped_since(at.isoformat(), later(at))


def test_must_hold_a_stamp_that_is_no_text_to_the_rule() -> None:
    assert goal_check.stamped_since(None, moment())


def test_must_hold_an_unreadable_stamp_to_the_rule() -> None:
    assert goal_check.stamped_since(generated.text(), moment())


def test_must_hold_a_session_opened_after_the_rule_to_it() -> None:
    bench = Bench()
    at = moment()
    bench.rule_at(at)
    bench.first = stamped(later(at))
    assert goal_check.opened_under_the_rule(bench.transcript, bench.goals())


def test_control_a_session_opened_before_the_rule_is_not_held() -> None:
    bench = Bench()
    at = moment()
    bench.rule_at(later(at))
    bench.first = stamped(at)
    assert not goal_check.opened_under_the_rule(bench.transcript, bench.goals())


def test_must_read_the_first_stamped_record_of_the_transcript() -> None:
    bench = Bench()
    bench.rule_at(moment())
    goal_check.opened_under_the_rule(bench.transcript, bench.goals())
    assert (bench.first_stamped, bench.transcript) in bench.asked


def test_must_hold_a_transcript_with_no_stamped_record_to_the_rule() -> None:
    bench = Bench()
    bench.rule_at(moment())
    assert goal_check.opened_under_the_rule(bench.transcript, bench.goals())


def test_must_hold_a_missing_transcript_to_the_rule() -> None:
    bench = Bench()
    at = moment()
    bench.rule_at(later(at))
    bench.first = stamped(at)
    assert goal_check.opened_under_the_rule(os.path.join(bench.place(), generated.lowercase_token()), bench.goals())


def test_must_hold_every_session_to_the_rule_with_no_rule_time() -> None:
    bench = Bench()
    bench.first = stamped(moment())
    assert goal_check.opened_under_the_rule(bench.transcript, bench.goals())


def test_must_keep_the_start_cache_beside_the_goal_latch() -> None:
    root = generated.lowercase_token()
    session = generated.session_id()
    expected = os.path.join(root, safe_name(session) + goal_check.START_CACHE_SUFFIX)
    assert goal_check.start_cache_path(root, session) == expected


def test_control_a_transcript_with_no_start_holds_none() -> None:
    assert Bench().start() is None


def test_control_a_missing_transcript_holds_no_start() -> None:
    bench = Bench()
    missing = os.path.join(bench.place(), generated.lowercase_token())
    assert goal_check.session_start(missing, bench.cache(), bench.goals()) is None


def test_must_read_a_start_shown_whole() -> None:
    bench = Bench()
    text = generated.text()
    at = moment().isoformat()
    bench.write([context([text], at)])
    expected = {
        session_start.START_AT: at,
        session_start.START_SAVED: None,
        session_start.START_READ: False,
        session_start.START_TEXT: text,
    }
    assert bench.start() == expected


def budgeted_start(budget_of: Callable[[int, int], int]) -> tuple[Any, str, str, list[str]]:
    bench = Bench()
    first, second = generated.text(), generated.text()
    first_line = line(context(first))
    bench.write([context(first), context(second)])
    size = bench.files.size(bench.transcript)
    with transcript_index.watched(budget_of(len(first_line.encode()), size)) as watch:
        start = bench.start()
    return start[session_start.START_TEXT], first, second, watch.behind


def test_must_read_the_start_no_further_than_the_watch_budget_and_mark_it_behind() -> None:
    found, first, _, behind = budgeted_start(lambda first_bytes, _size: first_bytes)
    assert (found, behind) == (first, [goal_check.START_KIND])


def test_control_a_start_read_whose_budget_covers_the_transcript_marks_nothing() -> None:
    found, _, second, behind = budgeted_start(lambda _first_bytes, size: size)
    assert (found, behind) == (second, [])


def test_must_read_a_start_whose_content_is_text() -> None:
    bench = Bench()
    text = generated.text()
    bench.write([context(text)])
    assert bench.start()[session_start.START_TEXT] == text


def test_must_join_a_starts_text_parts_by_line() -> None:
    bench = Bench()
    first, second = generated.text(), generated.text()
    bench.write([context([first, generated.number(), second])])
    assert bench.start()[session_start.START_TEXT] == first + text_lines.LINE_END + second


def test_must_name_the_file_a_start_was_saved_to() -> None:
    bench = Bench()
    saved = unread(bench)
    assert bench.start()[session_start.START_SAVED] == saved


def test_control_a_saved_to_line_inside_a_shown_start_names_no_file() -> None:
    bench = Bench()
    bench.write([context([generated.text() + text_lines.LINE_END + preview(bench.place())])])
    assert bench.start()[session_start.START_SAVED] is None


def test_control_a_context_of_another_event_is_no_start() -> None:
    bench = Bench()
    record = context([generated.text()])
    record[protocol.ATTACHMENT][protocol.HOOK_EVENT] = generated.uppercase_token()
    bench.write([record])
    assert bench.start() is None


def test_must_read_the_newest_start() -> None:
    bench = Bench()
    newest = generated.text()
    bench.write([context([generated.text()]), context([newest])])
    assert bench.start()[session_start.START_TEXT] == newest


def test_must_mark_a_saved_start_read_once_its_read_comes_back() -> None:
    bench = Bench()
    read_back(bench)
    assert bench.start()[session_start.START_READ]


def test_control_a_read_that_came_back_with_an_error_reads_nothing() -> None:
    bench = Bench()
    saved = os.path.join(bench.place(), generated.lowercase_token())
    use_id = generated.lowercase_token()
    bench.write([saved_start(saved), read_call(use_id, saved), result(use_id, True)])
    assert not bench.start()[session_start.START_READ]


def test_control_a_read_of_another_file_reads_nothing() -> None:
    bench = Bench()
    saved = os.path.join(bench.place(), generated.lowercase_token())
    use_id = generated.lowercase_token()
    bench.write([saved_start(saved), read_call(use_id, bench.place()), result(use_id, False)])
    assert not bench.start()[session_start.START_READ]


def test_must_hold_a_new_start_unread_after_an_earlier_one_was_read() -> None:
    bench = Bench()
    saved = os.path.join(bench.place(), generated.lowercase_token())
    use_id = generated.lowercase_token()
    bench.write([saved_start(saved), read_call(use_id, saved), result(use_id, False), saved_start(saved)])
    assert not bench.start()[session_start.START_READ]


def test_must_save_the_scan_at_its_last_whole_line() -> None:
    bench = Bench()
    records = line(context([generated.text()]))
    bench.files.write_text(bench.transcript, records + generated.text())
    bench.start()
    assert json.loads(bench.files.read_text(bench.cache()))[goal_check.CACHE_OFFSET] == len(records.encode())


def test_must_save_the_scan_for_its_transcript() -> None:
    bench = Bench()
    bench.start()
    assert json.loads(bench.files.read_text(bench.cache()))[goal_check.CACHE_TRANSCRIPT] == bench.transcript


def test_must_resume_the_scan_from_its_saved_offset() -> None:
    bench = Bench()
    start = {session_start.START_TEXT: generated.text()}
    size = bench.files.size(bench.transcript)
    cache = {
        goal_check.CACHE_TRANSCRIPT: bench.transcript,
        goal_check.CACHE_OFFSET: size,
        goal_check.CACHE_START: start,
        goal_check.CACHE_READS: [],
    }
    bench.save_cache(cache)
    assert bench.start() == start


def test_control_a_saved_scan_of_another_transcript_starts_over() -> None:
    bench = Bench()
    cache = {
        goal_check.CACHE_TRANSCRIPT: bench.place(),
        goal_check.CACHE_OFFSET: bench.files.size(bench.transcript),
        goal_check.CACHE_START: {session_start.START_TEXT: generated.text()},
        goal_check.CACHE_READS: [],
    }
    bench.save_cache(cache)
    assert bench.start() is None


def test_control_a_saved_scan_past_the_transcripts_end_starts_over() -> None:
    bench = Bench()
    cache = {
        goal_check.CACHE_TRANSCRIPT: bench.transcript,
        goal_check.CACHE_OFFSET: bench.files.size(bench.transcript) + generated.count(),
        goal_check.CACHE_START: {session_start.START_TEXT: generated.text()},
        goal_check.CACHE_READS: [],
    }
    bench.save_cache(cache)
    assert bench.start() is None


def test_control_a_saved_start_that_is_no_mapping_starts_over() -> None:
    bench = Bench()
    cache = {
        goal_check.CACHE_TRANSCRIPT: bench.transcript,
        goal_check.CACHE_OFFSET: bench.files.size(bench.transcript),
        goal_check.CACHE_START: generated.text(),
        goal_check.CACHE_READS: [],
    }
    bench.save_cache(cache)
    assert bench.start() is None


def test_control_an_unparsable_saved_scan_starts_over() -> None:
    bench = Bench()
    text = generated.text()
    bench.write([context([text])])
    bench.files.write_text(bench.cache(), generated.text())
    assert bench.start()[session_start.START_TEXT] == text


def test_must_still_read_the_start_when_the_scan_cannot_be_saved() -> None:
    bench = Bench(RefusingFolders())
    text = generated.text()
    bench.write([context([text])])
    assert bench.start()[session_start.START_TEXT] == text


def test_must_hold_a_start_after_the_rule_to_it() -> None:
    bench = Bench()
    at = moment()
    bench.rule_at(at)
    assert goal_check.started_under_the_rule({session_start.START_AT: later(at).isoformat()}, bench.goals())


def test_control_a_start_before_the_rule_is_not_held() -> None:
    bench = Bench()
    at = moment()
    bench.rule_at(later(at))
    assert not goal_check.started_under_the_rule({session_start.START_AT: at.isoformat()}, bench.goals())


def test_must_hold_a_start_with_no_time_to_the_rule() -> None:
    bench = Bench()
    bench.rule_at(moment())
    assert goal_check.started_under_the_rule({}, bench.goals())


def test_must_hold_every_start_to_the_rule_with_no_rule_time() -> None:
    assert goal_check.started_under_the_rule({session_start.START_AT: moment().isoformat()}, Bench().goals())


@pytest.mark.parametrize("page_setup_tool", goal_check.PAGE_SETUP_TOOLS)
def test_must_take_a_page_setup_tool_as_setup(page_setup_tool: str) -> None:
    assert goal_check.is_page_setup(page_setup_tool, None)


@pytest.mark.parametrize("member", [protocol.TOOL_SEARCH, protocol.DECLARE_CAPABILITIES])
def test_must_take_loading_tools_and_declaring_the_pages_store_as_setup(member: str) -> None:
    tool = member
    assert goal_check.is_page_setup(tool, None)


@pytest.mark.parametrize("setup_command", goal_check.SETUP_COMMANDS)
def test_must_take_a_parking_lot_setup_command_as_setup(setup_command: str) -> None:
    script = os.path.join(generated.lowercase_token(), goal_check.PARKING_LOT_SCRIPT)
    words = [goal_check.PYTHON, script, setup_command, generated.session_id()]
    command = {protocol.COMMAND: generated.blank().join(words)}
    assert goal_check.is_page_setup(protocol.POWERSHELL, command)


def test_must_take_get_date_as_setup() -> None:
    assert goal_check.is_page_setup(protocol.POWERSHELL, get_date(generated.lowercase_token()))


def test_control_another_command_is_no_setup() -> None:
    assert not goal_check.is_page_setup(protocol.POWERSHELL, {protocol.COMMAND: generated.text()})


def test_control_a_shell_call_with_no_command_is_no_setup() -> None:
    assert not goal_check.is_page_setup(protocol.POWERSHELL, None)


def test_control_another_tool_is_no_setup() -> None:
    assert not goal_check.is_page_setup(generated.uppercase_token(), get_date())


def test_must_deny_work_until_the_saved_start_is_read() -> None:
    bench = Bench()
    saved = unread(bench)
    reason = goal_check.UNREAD_START_REASON.format(path=saved)
    assert bench.judge(generated.uppercase_token(), {}) == (goal_check.DENY, reason)


def test_must_let_the_read_of_the_saved_start_run() -> None:
    bench = Bench()
    saved = unread(bench)
    assert bench.judge(protocol.READ, {protocol.FILE_PATH: saved}) == (goal_check.DEFER, None)


def test_control_a_read_of_another_file_before_the_saved_start_is_denied() -> None:
    bench = Bench()
    saved = unread(bench)
    reason = goal_check.UNREAD_START_REASON.format(path=saved)
    assert bench.judge(protocol.READ, {protocol.FILE_PATH: bench.place()}) == (goal_check.DENY, reason)


def test_must_deny_work_until_the_page_is_recorded() -> None:
    bench = Bench()
    bench.page = None
    read_back(bench)
    assert bench.judge(generated.uppercase_token(), {}) == (goal_check.DENY, messages.text(goal_check.NO_PAGE_REASON))


@pytest.mark.parametrize("page_setup_tool", goal_check.PAGE_SETUP_TOOLS)
def test_must_let_page_setup_run_before_the_page_is_recorded(page_setup_tool: str) -> None:
    bench = Bench()
    bench.page = None
    read_back(bench)
    assert bench.judge(page_setup_tool, {}) == (goal_check.DEFER, None)


def test_control_a_start_before_the_rule_owes_no_page() -> None:
    bench = Bench()
    bench.page = None
    at = moment()
    bench.rule_at(later(at))
    bench.write([status(generated.text()), context([generated.text()], at.isoformat())])
    assert bench.judge(generated.uppercase_token(), {}) == (goal_check.DEFER, None)


def test_must_keep_the_start_scan_under_the_stop_gate_state() -> None:
    bench = Bench()
    bench.judge(generated.uppercase_token(), {})
    assert bench.files.is_file(bench.cache())


def test_must_judge_the_start_of_a_session_with_no_id() -> None:
    bench = Bench()
    bench.page = None
    bench.session = None
    read_back(bench)
    assert bench.judge(generated.uppercase_token(), {}) == (goal_check.DENY, messages.text(goal_check.NO_PAGE_REASON))
