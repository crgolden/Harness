import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.hooks import stop_tokens
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, exit_codes, harness_root, plain_words, python_args, text_lines
from harness.testing import generated
from integration.entry_runs import BOARD, ROOT, entry_environment, entry_run, legacy_encoding, unboarded


def payload(tool: str, event: str = protocol.PRE_TOOL_USE) -> dict[str, Any]:
    return {
        protocol.HOOK_EVENT_NAME: event,
        protocol.TOOL_NAME: tool,
        protocol.TOOL_INPUT: {generated.lowercase_token(): generated.text()},
        protocol.SESSION_ID: generated.session_id(),
    }


def launched(sent: dict[str, Any], root: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, python_args.INLINE_OPTION, dispatcher.LAUNCHER],
        input=json.dumps(sent).encode(text_lines.UTF8),
        capture_output=True,
        env={**os.environ, env_names.CLAUDE_PROJECT_DIR: harness_root.INTEGRATION_DATA, env_names.HARNESS_ROOT: root},
    )


def shell_call(command: str) -> dict[str, Any]:
    return {
        protocol.HOOK_EVENT_NAME: protocol.PRE_TOOL_USE,
        protocol.TOOL_NAME: protocol.POWERSHELL,
        protocol.TOOL_INPUT: {protocol.COMMAND: command},
        protocol.SESSION_ID: generated.session_id(),
    }


def decision_of(done: subprocess.CompletedProcess[bytes]) -> tuple[int, str]:
    return done.returncode, json.loads(done.stdout)[protocol.HOOK_SPECIFIC_OUTPUT][protocol.PERMISSION_DECISION]


def names_board(done: subprocess.CompletedProcess[bytes]) -> bool:
    output = json.loads(done.stdout or json.dumps({})).get(protocol.HOOK_SPECIFIC_OUTPUT, {})
    reason = output.get(protocol.PERMISSION_DECISION_REASON)
    return isinstance(reason, str) and BOARD in reason


def goal_call(state: Path) -> dict[str, Any]:
    session = generated.session_id()
    path = state / protocol.PROJECTS_FOLDER / generated.lowercase_token() / (session + protocol.TRANSCRIPT_SUFFIX)
    path.parent.mkdir(parents=True)
    goal = stop_tokens.GOAL_TOKEN + stop_tokens.TOKEN_COLON + plain_words.SPACE + generated.text()
    record = {
        protocol.TYPE: protocol.USER,
        protocol.TIMESTAMP: datetime.now(UTC).isoformat(),
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: goal},
    }
    path.write_text(json.dumps(record) + text_lines.LINE_END, encoding=text_lines.UTF8)
    return {**shell_call(generated.text()), protocol.SESSION_ID: session, protocol.TRANSCRIPT_PATH: str(path)}


def test_must_hold_a_goal_session_to_the_board_its_setting_names(tmp_path: Path) -> None:
    done = entry_run(dispatcher.LAUNCHER, goal_call(tmp_path), entry_environment(str(tmp_path)))
    assert (decision_of(done), names_board(done)) == ((exit_codes.SUCCEEDED, dispatcher.DENY), True)


def test_control_no_board_setting_holds_no_goal_session_to_a_board(tmp_path: Path) -> None:
    environment = unboarded(entry_environment(str(tmp_path)))
    done = entry_run(dispatcher.LAUNCHER, goal_call(tmp_path), environment)
    assert (done.returncode, names_board(done)) == (exit_codes.SUCCEEDED, False)


def test_must_deny_a_call_from_a_session_with_no_goal_through_the_real_dispatcher_entry(tmp_path: Path) -> None:
    done = entry_run(dispatcher.LAUNCHER, shell_call(generated.text()), entry_environment(str(tmp_path)))
    assert decision_of(done) == (exit_codes.SUCCEEDED, dispatcher.DENY)


def test_must_judge_a_non_ascii_payload_under_the_legacy_stdin_encoding(tmp_path: Path) -> None:
    environment = legacy_encoding(entry_environment(str(tmp_path)))
    done = entry_run(dispatcher.LAUNCHER, shell_call(generated.text() + plain_words.CURLY_OPEN), environment)
    assert decision_of(done) == (exit_codes.SUCCEEDED, dispatcher.DENY)


def test_must_run_a_present_launcher_with_stdin_unread() -> None:
    sent = payload(generated.uppercase_token())
    done = launched(sent, ROOT)
    assert (done.returncode, json.loads(done.stdout)) == (exit_codes.SUCCEEDED, sent)


def test_must_deny_a_call_when_harness_root_names_no_launcher() -> None:
    done = launched(payload(generated.uppercase_token()), generated.lowercase_token())
    assert decision_of(done) == (exit_codes.SUCCEEDED, dispatcher.DENY)


def test_control_a_reply_tool_passes_a_launcher_that_finds_no_harness() -> None:
    done = launched(payload(protocol.SEND_MESSAGE), generated.lowercase_token())
    assert (done.returncode, not done.stdout) == (exit_codes.SUCCEEDED, True)


def test_control_a_posttooluse_call_is_never_denied_by_a_launcher_that_finds_no_harness() -> None:
    done = launched(payload(generated.uppercase_token(), protocol.POST_TOOL_USE), generated.lowercase_token())
    assert (done.returncode, not done.stdout) == (exit_codes.SUCCEEDED, True)
