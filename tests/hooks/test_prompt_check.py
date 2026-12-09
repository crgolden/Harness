import json
import os
from typing import Any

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
        self.in_force = True
        self.answer = False
        self.notice: messages.Text | None = None
        self.catalog: dict[str, object] = {}
        self.failure: Exception | None = None
        self.asked: list[tuple[list[str], str | None]] = []
        self.swept: list[tuple[object, object]] = []
        self.noticed: list[dict[str, Any]] = []
        self.errors: list[BaseException] = []

    def prompts(self) -> prompt_check.Prompts:
        return prompt_check.Prompts(
            files=self.files,
            registered=self.registered,
            rule_in_force=self.in_force,
            sweep=self.sweep,
            reminder=self.reminder,
            record=self.errors.append,
            catalog=self.catalog_read,
        )

    def catalog_read(self) -> dict[str, object]:
        return self.catalog

    def registered(self, paths: list[str], session: str | None) -> bool:
        self.asked.append((paths, session))
        return self.answer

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

    def judge(self, prompt: str) -> messages.Text | None:
        return prompt_check.evaluate(self.payload(prompt), prompts=self.prompts())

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


def test_must_hold_a_goal_command_from_a_session_not_registered() -> None:
    assert new_session(Desk()).judge(goal_command()) == messages.text(prompt_check.REASON)


def test_must_hold_a_goal_line_from_a_session_not_registered() -> None:
    assert new_session(Desk()).judge(goal_line()) == messages.text(prompt_check.REASON)


def test_must_let_a_goal_from_a_registered_session_through() -> None:
    desk = new_session(Desk())
    desk.answer = True
    assert desk.judge(goal_command()) is None


def test_must_ask_registration_for_the_transcript_and_session() -> None:
    desk = new_session(Desk())
    desk.judge(goal_command())
    assert desk.asked == [([desk.transcript], desk.session)]


def test_must_ask_registration_of_no_transcript_when_it_is_no_file() -> None:
    desk = Desk()
    assert (desk.judge(goal_command()), desk.asked) == (messages.text(prompt_check.REASON), [([], desk.session)])


def test_control_a_plain_prompt_passes_and_reads_nothing() -> None:
    desk = new_session(Desk())
    assert (desk.judge(generated.text()), desk.asked) == (None, [])


def test_control_a_payload_that_is_no_mapping_passes() -> None:
    desk = Desk()
    assert prompt_check.evaluate([goal_command()], prompts=desk.prompts()) is None


def test_control_no_board_configured_lets_every_goal_through_unasked() -> None:
    desk = new_session(Desk())
    desk.in_force = False
    assert (desk.judge(goal_command()), desk.asked) == (None, [])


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
    prompts = prompt_check.process_prompts(adapters)
    assert (prompts.files, prompts.record) == (adapters.files, adapters.record)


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
    outside = os.path.join(generated.uppercase_token(1) + ":" + os.sep, generated.lowercase_token())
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


def test_must_block_a_held_goal_with_its_reason() -> None:
    desk = new_session(Desk())
    out = desk.printed(goal_command(), desk.transcript)
    assert out == {protocol.DECISION: protocol.DECISION_BLOCK, protocol.DECISION_REASON: prompt_check.REASON}


def test_must_block_a_held_goal_with_its_reason_rendered_under_the_catalog() -> None:
    desk, override = new_session(Desk()), generated.text()
    desk.catalog[prompt_check.REASON.key] = override
    out = desk.printed(goal_command(), desk.transcript)
    assert out[protocol.DECISION_REASON] == override


def test_must_sweep_before_a_held_goal_is_blocked() -> None:
    desk = new_session(Desk())
    desk.respond(goal_command(), desk.transcript)
    assert desk.swept == [(desk.session, desk.transcript)]


def test_must_hand_the_notice_on_as_context_when_nothing_is_held() -> None:
    desk = Desk()
    desk.notice = messages.Text(generated.text())
    output = {
        protocol.HOOK_EVENT_NAME_OUTPUT: protocol.USER_PROMPT_SUBMIT,
        protocol.ADDITIONAL_CONTEXT: desk.notice,
    }
    assert desk.printed(generated.text(), desk.transcript) == {protocol.HOOK_SPECIFIC_OUTPUT: output}


def test_control_nothing_held_and_nothing_owed_writes_nothing() -> None:
    desk = Desk()
    assert desk.respond(generated.text(), desk.transcript) is None


def test_must_judge_the_transcript_the_confinement_resolves() -> None:
    desk = new_session(Desk())
    resolved = desk.transcript
    desk.transcript = os.path.join(desk.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
    desk.respond(goal_command(), resolved)
    assert desk.asked == [([resolved], desk.session)]


def test_control_a_transcript_outside_every_allowed_folder_reads_as_absent() -> None:
    desk = new_session(Desk())
    desk.respond(goal_command(), None)
    assert [desk.asked, desk.swept] == [[([], desk.session)], [(desk.session, None)]]
