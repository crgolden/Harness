import json
import os
from typing import Any

from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.hooks import prompt_check, stop_tokens
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, session_home, text_lines
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters

SPACE = " "


class Desk:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.transcript = os.path.join(self.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.session = generated.session_id()
        self.notice: messages.Text | None = None
        self.catalog: dict[str, object] = {}
        self.failure: Exception | None = None
        self.swept: list[tuple[object, object]] = []
        self.noticed: list[dict[str, Any]] = []
        self.errors: list[BaseException] = []

    def prompts(self) -> prompt_check.Prompts:
        return prompt_check.Prompts(
            sweep=self.sweep,
            reminder=self.reminder,
            record=self.errors.append,
            catalog=self.catalog_read,
        )

    def catalog_read(self) -> dict[str, object]:
        return self.catalog

    def sweep(self, session: object, transcript: object) -> None:
        self.swept.append((session, transcript))
        if self.failure is not None:
            raise self.failure

    def reminder(self, payload: dict[str, Any]) -> messages.Text | None:
        self.noticed.append(payload)
        if self.failure is not None:
            raise self.failure
        return self.notice

    def payload(self, prompt: str) -> dict[str, Any]:
        return {protocol.PROMPT: prompt, protocol.TRANSCRIPT_PATH: self.transcript, protocol.SESSION_ID: self.session}

    def respond(self, prompt: str, confined: str | None) -> str | None:
        return prompt_check.respond(json.dumps(self.payload(prompt)), self.prompts(), lambda _path: confined)

    def printed(self, prompt: str, confined: str | None) -> Any:
        output = self.respond(prompt, confined)
        assert output is not None
        return json.loads(output)


def goal_command() -> str:
    return protocol.GOAL_COMMAND + SPACE + generated.text()


def goal_line() -> str:
    return (
        generated.text()
        + text_lines.LINE_END
        + stop_tokens.GOAL_TOKEN
        + stop_tokens.TOKEN_COLON
        + SPACE
        + generated.text()
    )


def new_session(desk: Desk) -> Desk:
    desk.files.write_text(desk.transcript, generated.text())
    return desk


def test_must_let_the_first_goal_command_of_a_session_not_yet_registered_through() -> None:
    desk = new_session(Desk())
    assert desk.respond(goal_command(), desk.transcript) is None


def test_must_let_the_first_goal_line_of_a_session_not_yet_registered_through() -> None:
    desk = new_session(Desk())
    assert desk.respond(goal_line(), desk.transcript) is None


def test_must_hand_a_goal_prompt_the_page_read_notice_like_any_other_prompt() -> None:
    desk = new_session(Desk())
    desk.notice = messages.Text(generated.text())
    output = {
        protocol.HOOK_EVENT_NAME_OUTPUT: protocol.USER_PROMPT_SUBMIT,
        protocol.ADDITIONAL_CONTEXT: desk.notice,
    }
    assert desk.printed(goal_command(), desk.transcript) == {protocol.HOOK_SPECIFIC_OUTPUT: output}


def test_must_sweep_the_sessions_cleared_goal() -> None:
    desk = Desk()
    prompt_check.sweep_cleared_goal(desk.payload(generated.text()), prompts=desk.prompts())
    assert desk.swept == [(desk.session, desk.transcript)]


def test_must_record_a_sweep_that_raised() -> None:
    desk = Desk()
    desk.failure = OSError(generated.text())
    prompt_check.sweep_cleared_goal(desk.payload(generated.text()), prompts=desk.prompts())
    assert desk.errors == [desk.failure]


def test_must_hand_on_the_page_read_notice_for_the_payload() -> None:
    desk = Desk()
    desk.notice = messages.Text(generated.text())
    payload = desk.payload(generated.text())
    assert prompt_check.page_read_notice(payload, prompts=desk.prompts()) == desk.notice
    assert desk.noticed == [payload]


def test_must_record_a_notice_that_raised_and_name_none() -> None:
    desk = Desk()
    desk.failure = OSError(generated.text())
    assert prompt_check.page_read_notice(desk.payload(generated.text()), prompts=desk.prompts()) is None
    assert desk.errors == [desk.failure]


def test_must_build_the_live_prompts_over_the_handed_adapters() -> None:
    adapters = fake_adapters()
    assert prompt_check.process_prompts(adapters).record == adapters.record


def handed_workspace(files: FakeFiles) -> tuple[str, Adapters]:
    workspace = os.path.join(files.temp, generated.lowercase_token())
    return workspace, fake_adapters(files, environ={session_home.WORKSPACE_VARIABLE: workspace})


def test_must_confine_a_transcript_to_the_handed_workspace() -> None:
    workspace, adapters = handed_workspace(FakeFiles())
    transcript = os.path.join(workspace, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
    assert prompt_check.confiner(adapters)(transcript) == transcript


def test_control_a_transcript_outside_the_handed_folders_is_confined_to_none() -> None:
    files = FakeFiles()
    _, adapters = handed_workspace(files)
    outside = os.path.join(generated.upper_letter() + ":" + os.sep, generated.lowercase_token())
    assert prompt_check.confiner(adapters)(outside) is None


def test_must_read_a_json_object_payload_as_itself() -> None:
    payload = {protocol.PROMPT: generated.text()}
    assert prompt_check.read_payload(json.dumps(payload)) == payload


def test_control_a_json_list_reads_as_an_empty_payload() -> None:
    assert prompt_check.read_payload(json.dumps([generated.text()])) == {}


def test_control_text_that_is_no_json_reads_as_an_empty_payload() -> None:
    assert prompt_check.read_payload(generated.text()) == {}


def test_control_no_text_reads_as_an_empty_payload() -> None:
    assert prompt_check.read_payload(None) == {}


def test_must_hand_the_notice_on_as_context_when_nothing_is_held() -> None:
    desk = Desk()
    desk.notice = messages.Text(generated.text())
    output = {
        protocol.HOOK_EVENT_NAME_OUTPUT: protocol.USER_PROMPT_SUBMIT,
        protocol.ADDITIONAL_CONTEXT: desk.notice,
    }
    assert desk.printed(generated.text(), desk.transcript) == {protocol.HOOK_SPECIFIC_OUTPUT: output}


def test_control_nothing_owed_writes_nothing() -> None:
    desk = Desk()
    assert desk.respond(generated.text(), desk.transcript) is None


def test_must_sweep_the_transcript_the_confinement_resolves() -> None:
    desk = new_session(Desk())
    resolved = desk.transcript
    desk.transcript = os.path.join(desk.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
    desk.respond(goal_command(), resolved)
    assert desk.swept == [(desk.session, resolved)]


def test_control_a_transcript_outside_every_allowed_folder_reads_as_absent() -> None:
    desk = new_session(Desk())
    desk.respond(goal_command(), None)
    assert desk.swept == [(desk.session, None)]


def timed(output: str | None) -> tuple[dict[str, object], str]:
    session = generated.session_id()
    return dict(prompt_check.timing_fields(json.dumps({protocol.SESSION_ID: session}), output)), session


def test_must_time_a_held_prompt_with_its_event_session_and_block() -> None:
    fields, session = timed(json.dumps({protocol.DECISION: protocol.DECISION_BLOCK}))
    timing = (fields[dispatcher.EVENT_FIELD], fields[dispatcher.SESSION_FIELD], fields[protocol.DECISION])
    assert timing == (protocol.USER_PROMPT_SUBMIT, session[: dispatcher.SHORT_SESSION], protocol.DECISION_BLOCK)


def test_control_a_prompt_let_through_is_timed_as_deferred() -> None:
    fields, _ = timed(None)
    assert fields[protocol.DECISION] == dispatcher.DEFER


def test_control_a_prompt_given_context_is_timed_as_hook_output() -> None:
    fields, _ = timed(json.dumps({protocol.HOOK_SPECIFIC_OUTPUT: {}}))
    assert fields[protocol.DECISION] == protocol.HOOK_SPECIFIC_OUTPUT


def test_must_start_a_prompt_s_timing_with_its_event_and_short_session_and_no_decision() -> None:
    session = generated.session_id()
    assert prompt_check.session_fields(json.dumps({protocol.SESSION_ID: session})) == [
        (dispatcher.EVENT_FIELD, protocol.USER_PROMPT_SUBMIT),
        (dispatcher.SESSION_FIELD, session[: dispatcher.SHORT_SESSION]),
    ]


def test_control_a_prompt_with_no_session_starts_its_timing_naming_none() -> None:
    assert (dispatcher.SESSION_FIELD, None) in prompt_check.session_fields(json.dumps({}))
