import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

from harness.entries import caretaker_hook, caretaker_run_cli, permission_host_cli, session_command_cli
from harness.hooks import caretaker_hooks, caretaker_run, parking_lot_fields, session_command
from harness.shared import claude_code_protocol, env_names, exit_codes, permission_host, text_lines
from harness.testing import generated
from integration.entry_runs import entry_environment


def ran(
    entry: ModuleType, arguments: list[str], sent: object, environ: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(entry.__file__), *arguments],
        input=json.dumps(sent) + text_lines.LINE_END,
        capture_output=True,
        encoding=text_lines.UTF8,
        env=environ,
        check=False,
    )


def test_must_deny_a_question_nobody_parked(tmp_path: Path) -> None:
    asked = {caretaker_hooks.QUESTIONS: [{parking_lot_fields.QUESTION: generated.text()}]}
    call = {claude_code_protocol.SESSION_ID: generated.session_id(), claude_code_protocol.TOOL_INPUT: asked}
    run = ran(caretaker_hook, [caretaker_hooks.ASK], call, entry_environment(str(tmp_path)))
    assert run.returncode == exit_codes.SUCCEEDED, run.stderr
    printed = json.loads(run.stdout)[claude_code_protocol.HOOK_SPECIFIC_OUTPUT]
    assert printed[claude_code_protocol.PERMISSION_DECISION] == claude_code_protocol.DENY


def test_must_answer_the_permission_request_a_run_sends_its_host(tmp_path: Path) -> None:
    request = {
        permission_host.ID: generated.number(),
        permission_host.METHOD: permission_host.CALL_TOOL,
        permission_host.PARAMS: {},
    }
    run = ran(permission_host_cli, [], request, entry_environment(str(tmp_path)))
    assert run.returncode == exit_codes.SUCCEEDED, run.stderr
    assert json.loads(run.stdout) == json.loads(str(permission_host.answer(json.dumps(request).encode())))


def test_must_fail_an_event_where_the_agent_is_not_installed(tmp_path: Path) -> None:
    environ = {**entry_environment(str(tmp_path)), env_names.PATH: str(tmp_path)}
    run = ran(caretaker_run_cli, [caretaker_run_cli.RUN], {}, environ)
    assert (run.returncode, run.stderr) == (exit_codes.FAILED, caretaker_run_cli.NO_PROGRAM)


def test_must_refuse_to_stop_a_session_that_is_not_running(tmp_path: Path) -> None:
    request = {
        session_command.ID: generated.session_id(),
        session_command.SESSION_ID: generated.session_id(),
        session_command.ACTION: session_command.STOP,
        session_command.MESSAGE: None,
    }
    environ = {**entry_environment(str(tmp_path)), env_names.COMPUTERNAME: generated.uppercase_token()}
    run = ran(session_command_cli, [], request, environ)
    assert run.returncode == exit_codes.SUCCEEDED, run.stderr
    assert json.loads(run.stdout) == session_command.ended(session_command.REFUSED, session_command.NOT_RUNNING)


def test_must_refuse_a_follow_up_outside_a_caretaker_run(tmp_path: Path) -> None:
    arguments = [caretaker_run.FOLLOW_UP, generated.lowercase_token(), generated.text(), generated.text()]
    environ = {**entry_environment(str(tmp_path)), env_names.COMPUTERNAME: generated.uppercase_token()}
    run = ran(caretaker_run_cli, arguments, {}, environ)
    assert (run.returncode, run.stdout.strip()) == (exit_codes.FAILED, caretaker_run.NOT_A_RUN)
