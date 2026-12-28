import json
import os
from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from harness import failed_launches, launch_dispatcher, launch_prompt, launch_session_start, launch_stop
from harness.hooks import (
    hook_latency_report,
    hook_timings,
    invoke_hook_dispatcher,
    prompt_check,
    session_start,
    span_report,
    stop_timings,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, env_names, hook_errors, safe_names, text_lines
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import folder, word


class Planted(LookupError):
    pass


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def same(first: str, second: str) -> bool:
    return os.path.normcase(first) == os.path.normcase(second)


def fields_of(raw: bytes, failure: BaseException, response: str | None) -> dict[str, str]:
    logged = failed_launches.line(raw, failure, response, moment()).rstrip(text_lines.LINE_END)
    pairs = [entry.partition(hook_timings.FIELD_MARK) for entry in logged.split(hook_timings.FIELD_JOIN)]
    return {key: value for key, mark, value in pairs if mark}


def payload(event: str, session: str, tool: str) -> bytes:
    given = {protocol.HOOK_EVENT_NAME: event, protocol.SESSION_ID: session, protocol.TOOL_NAME: tool}
    return json.dumps(given).encode()


def own_temp(local: str) -> str:
    return os.path.join(local, claude_temp.TEMP_FOLDER)


def in_its_own_temp() -> dict[str, str]:
    local = folder(word())
    return {env_names.LOCALAPPDATA: local, env_names.TEMP: own_temp(local)}


def in_a_numbered_temp() -> dict[str, str]:
    local = folder(word())
    return {env_names.LOCALAPPDATA: local, env_names.TEMP: os.path.join(own_temp(local), str(generated.number()))}


def redirected() -> dict[str, str]:
    return {**in_its_own_temp(), env_names.CLAUDE_CODE_TMPDIR: folder(word())}


def with_no_local_folder() -> dict[str, str]:
    return {env_names.TEMP: folder(word())}


@pytest.mark.parametrize("environment", [in_its_own_temp, in_a_numbered_temp, redirected, with_no_local_folder, dict])
def test_must_log_under_the_account_root_the_hooks_log_under(environment: Callable[[], dict[str, str]]) -> None:
    environ, files = environment(), FakeFiles()
    root = failed_launches.account_root(environ, files.temp_dir(), same)
    assert root == claude_temp.account_root_in(environ, files)


def test_must_write_to_the_log_the_hook_itself_writes() -> None:
    hook, root, now = word(), folder(word()), moment()
    assert failed_launches.log_path(hook, root, now) == hook_timings.log_path(hook, now, root)


def test_must_name_each_log_as_its_hook_does() -> None:
    assert (
        launch_dispatcher.TIMINGS_HOOK,
        launch_prompt.TIMINGS_HOOK,
        launch_session_start.TIMINGS_HOOK,
        launch_stop.TIMINGS_HOOK,
    ) == (
        invoke_hook_dispatcher.TIMINGS_HOOK,
        prompt_check.TIMINGS_HOOK,
        session_start.TIMING_HOOK,
        stop_timings.HOOK,
    )


def test_must_spell_the_fields_as_the_hooks_and_the_protocol_do() -> None:
    assert (
        failed_launches.EVENT_FIELD,
        failed_launches.SESSION_FIELD,
        failed_launches.TOOL_FIELD,
        failed_launches.STAGE,
        failed_launches.DECISION_FIELD,
        failed_launches.REASON_FIELD,
        failed_launches.REASON_WIDTH,
        failed_launches.SHORT_ID_LENGTH,
        failed_launches.DAY,
    ) == (
        hook_timings.EVENT_FIELD,
        hook_timings.SESSION_FIELD,
        invoke_hook_dispatcher.TOOL_FIELD,
        hook_timings.STAGE,
        protocol.DECISION,
        hook_timings.REASON_FIELD,
        hook_timings.REASON_WIDTH,
        safe_names.SHORT_ID_LENGTH,
        hook_errors.Y_M_D,
    )


def test_must_name_the_event_the_short_session_and_the_tool() -> None:
    event, session, tool = word(), generated.session_id(), word()
    logged = fields_of(payload(event, session, tool), Planted(), None)
    assert (
        logged[failed_launches.EVENT_FIELD],
        logged[failed_launches.SESSION_FIELD],
        logged[failed_launches.TOOL_FIELD],
    ) == (event, session[: safe_names.SHORT_ID_LENGTH], tool)


def test_must_mark_the_line_as_a_failed_load() -> None:
    logged = fields_of(payload(word(), generated.session_id(), word()), Planted(), None)
    assert logged[failed_launches.STAGE] == failed_launches.LOAD_FAILED


def test_must_give_the_failure_as_the_reason_on_one_line() -> None:
    said = word() + text_lines.LINE_END + hook_timings.FIELD_JOIN + word()
    logged = fields_of(payload(word(), generated.session_id(), word()), Planted(said), None)
    expected = failed_launches.REASON.format(error=Planted.__name__, detail=said)
    assert json.loads(logged[failed_launches.REASON_FIELD]) == expected


def test_must_cut_the_reason_at_its_width() -> None:
    said = generated.lowercase_token(failed_launches.REASON_WIDTH)
    logged = fields_of(payload(word(), generated.session_id(), word()), Planted(said), None)
    assert len(json.loads(logged[failed_launches.REASON_FIELD])) == failed_launches.REASON_WIDTH


def test_must_log_the_denial_the_dispatcher_launcher_printed() -> None:
    raw, failure = payload(protocol.PRE_TOOL_USE, generated.session_id(), generated.uppercase_token()), Planted()
    response = launch_dispatcher.failure_response(raw, failure, folder(word()))
    assert fields_of(raw, failure, response)[failed_launches.DECISION_FIELD] == invoke_hook_dispatcher.DENY


def test_must_log_the_block_the_stop_launcher_printed() -> None:
    raw, failure = payload(protocol.STOP_EVENT, generated.session_id(), word()), Planted()
    logged = fields_of(raw, failure, launch_stop.failure_response(failure))
    assert logged[failed_launches.DECISION_FIELD] == protocol.DECISION_BLOCK


def test_must_log_a_failure_that_held_nothing_back_as_failed() -> None:
    raw, failure = payload(protocol.SESSION_START, generated.session_id(), word()), Planted()
    logged = fields_of(raw, failure, launch_session_start.failure_response(failure))
    assert logged[failed_launches.DECISION_FIELD] == failed_launches.FAILED


def no_json() -> bytes:
    return word().encode()


def no_mapping() -> bytes:
    return json.dumps([word()]).encode()


@pytest.mark.parametrize("given", [no_json, no_mapping])
def test_control_a_payload_that_names_nothing_is_still_logged(given: Callable[[], bytes]) -> None:
    assert fields_of(given(), Planted(), None)[failed_launches.STAGE] == failed_launches.LOAD_FAILED


def test_control_a_failed_load_is_no_timed_run() -> None:
    logged = failed_launches.line(payload(word(), generated.session_id(), word()), Planted(), None, moment())
    assert (span_report.line_run(logged), hook_latency_report.run_spans(logged)) == (None, None)
