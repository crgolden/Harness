import json
import os
from typing import Any

from harness.hooks import hook_timings, prompt_check
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, safe_names, session_home
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.transcripts import transcript_fixtures


class Desk:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.transcript = transcript_fixtures.placed(self.files.temp)
        self.session = generated.session_id()
        self.failure: Exception | None = None
        self.swept: list[tuple[object, handle.Session]] = []
        self.marked: list[tuple[dict[str, Any], handle.Session]] = []
        self.errors: list[BaseException] = []

    def prompts(self) -> prompt_check.Prompts:
        return prompt_check.Prompts(
            sweep=self.sweep,
            prompted=self.prompted,
            record=self.errors.append,
        )

    def sweep(self, session: object, transcript: handle.Session) -> None:
        self.swept.append((session, transcript))
        if self.failure is not None:
            raise self.failure

    def prompted(self, payload: dict[str, Any], transcript: handle.Session) -> None:
        self.marked.append((payload, transcript))
        if self.failure is not None:
            raise self.failure

    def payload(self, prompt: str) -> dict[str, Any]:
        return {protocol.PROMPT: prompt, protocol.SESSION_ID: self.session}

    def respond(self, prompt: str, confined: handle.Session) -> None:
        sent = json.dumps(transcript_fixtures.carrying(self.transcript, self.payload(prompt)))
        prompt_check.respond(sent, self.prompts(), lambda _transcript: confined)


def goal_command() -> str:
    return protocol.GOAL_COMMAND + plain_words.SPACE + generated.text()


def new_session(desk: Desk) -> Desk:
    transcript_fixtures.write_text(desk.files, desk.transcript, generated.text())
    return desk


def test_must_sweep_the_sessions_cleared_goal() -> None:
    desk = Desk()
    prompt_check.sweep_cleared_goal(desk.payload(generated.text()), desk.transcript, prompts=desk.prompts())
    assert desk.swept == [(desk.session, desk.transcript)]


def test_must_record_a_sweep_that_raised() -> None:
    desk = Desk()
    desk.failure = OSError(generated.text())
    prompt_check.sweep_cleared_goal(desk.payload(generated.text()), desk.transcript, prompts=desk.prompts())
    assert desk.errors == [desk.failure]


def test_must_mark_every_prompt_with_the_confined_transcript() -> None:
    desk = new_session(Desk())
    prompt = generated.text()
    desk.respond(prompt, desk.transcript)
    assert desk.marked == [(desk.payload(prompt), desk.transcript)]


def test_must_record_a_mark_that_raised() -> None:
    desk = Desk()
    desk.failure = OSError(generated.text())
    prompt_check.mark_prompted(desk.payload(generated.text()), desk.transcript, prompts=desk.prompts())
    assert desk.errors == [desk.failure]


def test_must_build_the_live_prompts_over_the_handed_adapters() -> None:
    adapters = fake_adapters()
    assert prompt_check.process_prompts(adapters).record == adapters.record


def handed_workspace(files: FakeFiles) -> tuple[str, Adapters]:
    workspace = os.path.join(files.temp, generated.lowercase_token())
    return workspace, fake_adapters(files, environ={session_home.WORKSPACE_VARIABLE: workspace})


def test_must_confine_a_transcript_to_the_handed_workspace() -> None:
    workspace, adapters = handed_workspace(FakeFiles())
    transcript = transcript_fixtures.placed(workspace)
    assert prompt_check.confiner(adapters)(transcript) == transcript


def test_control_a_transcript_outside_the_handed_folders_is_confined_to_an_empty_handle() -> None:
    files = FakeFiles()
    _, adapters = handed_workspace(files)
    outside = os.path.join(generated.upper_letter() + ":" + os.sep, generated.lowercase_token())
    assert prompt_check.confiner(adapters)(handle.named(outside)) == handle.EMPTY


def test_must_read_a_json_object_payload_as_itself() -> None:
    payload = {protocol.PROMPT: generated.text()}
    assert prompt_check.read_payload(json.dumps(payload)) == payload


def test_control_a_json_list_reads_as_an_empty_payload() -> None:
    assert prompt_check.read_payload(json.dumps([generated.text()])) == {}


def test_control_text_that_is_no_json_reads_as_an_empty_payload() -> None:
    assert prompt_check.read_payload(generated.text()) == {}


def test_control_no_text_reads_as_an_empty_payload() -> None:
    assert prompt_check.read_payload(None) == {}


def test_must_sweep_the_transcript_the_confinement_resolves() -> None:
    desk = new_session(Desk())
    resolved = desk.transcript
    desk.transcript = transcript_fixtures.placed(desk.files.temp)
    desk.respond(goal_command(), resolved)
    assert desk.swept == [(desk.session, resolved)]


def test_control_a_transcript_outside_every_allowed_folder_reads_as_absent() -> None:
    desk = new_session(Desk())
    desk.respond(goal_command(), handle.EMPTY)
    assert desk.swept == [(desk.session, handle.EMPTY)]


def test_must_start_a_prompt_s_timing_with_its_event_and_short_session() -> None:
    session = generated.session_id()
    assert prompt_check.session_fields(json.dumps({protocol.SESSION_ID: session})) == [
        (hook_timings.EVENT_FIELD, protocol.USER_PROMPT_SUBMIT),
        (hook_timings.SESSION_FIELD, session[: safe_names.SHORT_ID_LENGTH]),
    ]


def test_control_a_prompt_with_no_session_starts_its_timing_naming_none() -> None:
    assert (hook_timings.SESSION_FIELD, None) in prompt_check.session_fields(json.dumps({}))
