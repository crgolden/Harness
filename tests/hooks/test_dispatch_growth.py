import dataclasses
import functools
import importlib
import json
import os
import string
import types
from typing import Any

import pytest

from harness.hooks import (
    artifact_check,
    gate_cadence_check,
    parking_lot_fields,
    peer_message_check,
    prompt_check,
    stop_check,
)
from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, plain_words, session_home, stop_tokens, text_lines
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import top_part
from tests.hooks import artifact_bench
from tests.hooks.dispatch_bench import SteppingClock
from tests.transcripts import transcript_fixtures
from tests.transcripts.growth_traffic import (
    EDITED_FILE,
    PAGE_URL,
    QUESTION_ID,
    SESSION_ID,
    TIMES,
    Mark,
    Question,
    gate_command,
    peer_address,
    sized,
)
from tests.words import folder, word

CALLS = {
    protocol.POWERSHELL: {protocol.COMMAND: gate_command()},
    protocol.EDIT: {protocol.FILE_PATH: folder(word()), protocol.OLD_STRING: word(), protocol.NEW_STRING: word()},
    protocol.WRITE: {protocol.FILE_PATH: folder(word()), protocol.CONTENT: word()},
    protocol.READ: {protocol.FILE_PATH: folder(word())},
    protocol.ARTIFACT_DATA: artifact_bench.write(
        PAGE_URL, parking_lot_fields.QUESTIONS, QUESTION_ID, artifact_bench.question_data()
    ),
    protocol.SEND_MESSAGE: {protocol.SEND_TO: peer_address(), protocol.MESSAGE: word()},
    protocol.TASK_STOP: {protocol.TASK_ID: generated.lowercase_token()},
}
CHECKS = {protocol.PRE_TOOL_USE: dispatcher.PRE_CHECKS, protocol.POST_TOOL_USE: dispatcher.POST_REMINDERS}
HOOK_CALLS = [(event, tool) for event in CHECKS for tool in CALLS]
SETTINGS = {session_home.WORKSPACE_VARIABLE: folder(word())}
STATE_ROOT = folder(word())


def said(token: str, *lines: str) -> str:
    return token + stop_tokens.TOKEN_COLON + plain_words.SPACE + text_lines.LINE_END.join(lines)


STOPS = {
    stop_tokens.NEEDED: said(stop_tokens.NEEDED, artifact_check.short_id(QUESTION_ID) + plain_words.SPACE + word()),
    stop_tokens.QUEUED: said(stop_tokens.QUEUED, generated.session_id() + plain_words.SPACE + word()),
    stop_tokens.DONE: said(stop_tokens.DONE, word(), said(stop_tokens.VERIFIED, word())),
}
RENAMED = {stop_check.PEER_MESSAGE_MODULE: peer_message_check.__name__}
FAILURE_OPENINGS = tuple(
    next(iter(string.Formatter().parse(reason)))[0]
    for reason in (dispatcher.FAILURE_REASON, gate_cadence_check.FAILED_REASON)
)


def called(transcript: handle.Session, event: str, tool: str) -> dict[str, Any]:
    return transcript_fixtures.carrying(
        transcript,
        {
            protocol.HOOK_EVENT_NAME: event,
            protocol.TOOL_NAME: tool,
            protocol.TOOL_INPUT: CALLS[tool],
            protocol.TOOL_RESPONSE: {},
            protocol.SESSION_ID: SESSION_ID,
            protocol.TOOL_USE_ID: generated.hex_token(),
            dispatcher.CWD: folder(word()),
        },
    )


def imported(module_name: str, _path: str) -> types.ModuleType:
    return importlib.import_module(RENAMED.get(module_name, module_name))


def loading(held: Adapters) -> Adapters:
    return dataclasses.replace(held, load=imported)


def dispatched(adapters: Adapters, clock: SteppingClock) -> dispatcher.Dispatch:
    return dispatcher.Dispatch(
        importlib.import_module,
        adapters.record,
        adapters.environ,
        clock,
        folder(word()),
        folder(word()),
        adapters.files,
        adapters,
        functools.cache(functools.partial(messages.process_catalog, adapters)),
        session.one_read,
    )


def unjudged(event: str, tool: str, clock: SteppingClock) -> list[str]:
    timed = {name for name, _, _ in clock.added}
    expected = [dispatcher.CHECK + name for name, _ in dispatcher.applicable(CHECKS[event], tool)]
    return [name for name in expected if name not in timed]


def texts(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for held in value.values() for text in texts(held)]
    return []


def failures(response: object) -> list[str]:
    return [opening for opening in FAILURE_OPENINGS if any(opening in text for text in texts(response))]


def hook_call(event: str, tool: str) -> Any:
    def asked(transcript: handle.Session, held: Adapters, _mark: Mark) -> list[str]:
        clock = SteppingClock()
        response = dispatcher.respond(called(transcript, event, tool), dispatched(loading(held), clock))
        return unjudged(event, tool, clock) + failures(response)

    return asked


def on_the_drive_of(path: str) -> str:
    return os.path.join(top_part(path) + os.sep, word())


def stop_call(text: str, state_root: str = STATE_ROOT) -> Any:
    def asked(transcript: handle.Session, held: Adapters, _mark: Mark) -> object:
        payload = transcript_fixtures.carrying(
            transcript,
            {
                protocol.HOOK_EVENT_NAME: protocol.STOP_EVENT,
                protocol.SESSION_ID: SESSION_ID,
                protocol.LAST_ASSISTANT_MESSAGE: text,
            },
        )
        with session.one_read():
            return stop_check.judged_stop(payload, transcript, state_root, protocol.STOP_BLOCK_CAP, stop=loading(held))

    return asked


def prompt_call(transcript: handle.Session, held: Adapters, _mark: Mark) -> object:
    payload = transcript_fixtures.carrying(
        transcript,
        {
            protocol.HOOK_EVENT_NAME: protocol.USER_PROMPT_SUBMIT,
            protocol.SESSION_ID: SESSION_ID,
            protocol.PROMPT: word(),
        },
    )
    return prompt_check.respond(json.dumps(payload), prompt_check.process_prompts(loading(held)), unconfined)


def unconfined(transcript: handle.Session) -> handle.Session:
    return transcript


def start_call(transcript: handle.Session, held: Adapters, _mark: Mark) -> object:
    with session.one_read():
        return artifact_check.page_questions(transcript, loading(held))


EVENTS = {protocol.USER_PROMPT_SUBMIT: prompt_call, protocol.SESSION_START: start_call}


def history_call(transcript: handle.Session, held: Adapters, _mark: Mark) -> object:
    cadence = gate_cadence_check.process_cadence(loading(held))
    command = gate_command()
    with session.one_read():
        return gate_cadence_check.session_history_decision(
            command,
            transcript,
            generated.hex_token(),
            float(generated.number()),
            cadence.state_root,
            cadence.workspace,
            folder(word()),
            gate_cadence_check.caching_classifier(cadence=cadence),
            gate_cadence_check.GateShape(command, cadence),
        )


def edits_call(transcript: handle.Session, held: Adapters, _mark: Mark) -> object:
    with session.one_read():
        return gate_cadence_check.session_file_edits(
            transcript, cadence=gate_cadence_check.process_cadence(loading(held))
        )


def edited_paths_call(transcript: handle.Session, held: Adapters, _mark: Mark) -> object:
    with session.one_read():
        return gate_cadence_check.session_edited_paths(
            transcript, cadence=gate_cadence_check.process_cadence(loading(held))
        )


def landed_edits_call(transcript: handle.Session, held: Adapters, _mark: Mark) -> object:
    with session.one_read():
        return gate_cadence_check.session_landed_edits(
            transcript, [EDITED_FILE], cadence=gate_cadence_check.process_cadence(loading(held))
        )


def checkout_changes_call(transcript: handle.Session, held: Adapters, _mark: Mark) -> object:
    cadence = gate_cadence_check.process_cadence(loading(held))
    with session.one_read():
        return list(cadence.judged(transcript, gate_cadence_check.CHECKOUT_CHANGES))


def ruff_runs_call(transcript: handle.Session, held: Adapters, mark: Mark) -> object:
    cadence = gate_cadence_check.process_cadence(loading(held))
    with session.one_read():
        return [
            list(cadence.judged_since(transcript, mark.at, judging).values())
            for judging in gate_cadence_check.RUFF_RUNS
        ]


CADENCE_QUESTIONS = {
    gate_cadence_check.session_history_decision.__name__: history_call,
    gate_cadence_check.session_file_edits.__name__: edits_call,
    gate_cadence_check.session_edited_paths.__name__: edited_paths_call,
    gate_cadence_check.session_landed_edits.__name__: landed_edits_call,
    gate_cadence_check.session_command_checkouts.__name__: checkout_changes_call,
    gate_cadence_check.unruffed_files.__name__: ruff_runs_call,
}


def growth(question: Question, errors: list[BaseException]) -> dict[str, tuple[int, int]]:
    grown = sized(TIMES * session.WALK_ROWS, errors, SETTINGS).asked_again(question)
    return grown.grown_from(sized(TIMES, errors, SETTINGS).asked_again(question))


@pytest.mark.parametrize("opening", FAILURE_OPENINGS)
def test_control_a_response_carrying_a_failure_reason_reports_it(opening: str) -> None:
    assert failures({word(): {word(): word() + opening + word()}}) == [opening]


def test_control_a_response_with_no_failure_reason_reports_none() -> None:
    assert failures({word(): {word(): word()}}) == []


@pytest.mark.parametrize(("event", "tool"), HOOK_CALLS)
def test_control_a_hook_call_that_timed_no_check_reports_every_applicable_one(event: str, tool: str) -> None:
    expected = [dispatcher.CHECK + name for name, _ in dispatcher.applicable(CHECKS[event], tool)]
    assert unjudged(event, tool, SteppingClock()) == expected


@pytest.mark.parametrize(("event", "tool"), HOOK_CALLS)
def test_must_judge_every_applicable_check_of_a_hook_call_over_the_traffic(event: str, tool: str) -> None:
    errors: list[BaseException] = []
    assert (sized(TIMES, errors, SETTINGS).asked(hook_call(event, tool)), errors) == ([], [])


@pytest.mark.parametrize("token", STOPS)
def test_must_judge_a_stop_over_the_traffic_without_an_error(token: str) -> None:
    errors: list[BaseException] = []
    sized(TIMES, errors, SETTINGS).asked(stop_call(STOPS[token]))
    assert errors == []


@pytest.mark.parametrize("token", STOPS)
def test_must_judge_a_repeated_stop_whose_state_folder_shares_the_transcripts_drive(token: str) -> None:
    errors: list[BaseException] = []
    held = sized(TIMES, errors, SETTINGS)
    held.asked_again(stop_call(STOPS[token], on_the_drive_of(held.path)))
    assert errors == []


@pytest.mark.parametrize("event", EVENTS)
def test_must_answer_a_prompt_or_session_start_over_the_traffic_without_an_error(event: str) -> None:
    errors: list[BaseException] = []
    sized(TIMES, errors, SETTINGS).asked(EVENTS[event])
    assert errors == []


@pytest.mark.parametrize(("event", "tool"), HOOK_CALLS)
def test_must_cost_a_hook_call_the_same_after_the_traffic_grows(event: str, tool: str) -> None:
    errors: list[BaseException] = []
    assert (growth(hook_call(event, tool), errors), errors) == ({}, [])


@pytest.mark.parametrize("token", STOPS)
def test_must_cost_a_stop_the_same_after_the_traffic_grows(token: str) -> None:
    errors: list[BaseException] = []
    assert (growth(stop_call(STOPS[token]), errors), errors) == ({}, [])


@pytest.mark.parametrize("event", EVENTS)
def test_must_cost_a_prompt_or_session_start_the_same_after_the_traffic_grows(event: str) -> None:
    errors: list[BaseException] = []
    assert (growth(EVENTS[event], errors), errors) == ({}, [])


@pytest.mark.parametrize("name", CADENCE_QUESTIONS)
def test_must_cost_a_gate_history_question_the_same_after_the_traffic_grows(name: str) -> None:
    errors: list[BaseException] = []
    assert (growth(CADENCE_QUESTIONS[name], errors), errors) == ({}, [])
