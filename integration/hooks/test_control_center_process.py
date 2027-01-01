import contextlib
import json
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.adapters import file_io
from harness.entries import session_states_cli
from harness.hooks import (
    invoke_session_activity,
    parking_lot_fields,
    permission_requests,
    recorded_questions,
    session_board,
    session_record,
    session_states,
    signed_words,
)
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    exit_codes,
    harness_root,
    python_args,
    text_lines,
    utc_marks,
)
from harness.testing import generated
from integration.entry_runs import entry_environment
from tests import operator_signer, picks
from tests.hooks import parked_bench


class Machine:
    def __init__(self, root: Path) -> None:
        self.session = generated.session_id()
        self.environ = {
            **entry_environment(str(root)),
            env_names.COMPUTERNAME: generated.uppercase_token(),
            env_names.CLAUDE_PROJECT_DIR: harness_root.ROOT,
            env_names.HARNESS_OPERATOR_PUBLIC_KEY: operator_signer.operator().public_key,
        }
        self.folder = recorded_questions.records_folder(claude_temp.account_root_in(self.environ, file_io))
        self.seen = utc_marks.record_stamp(datetime.now(UTC))
        self.path = Path(recorded_questions.record_path(self.folder, self.session))
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps(session_record.new_record(self.seen)), encoding=text_lines.UTF8)

    def request(self) -> dict[str, Any]:
        return picks.first(self.requests())

    def requests(self) -> list[dict[str, Any]]:
        record = recorded_questions.read_doc(str(self.path), file_io) or {}
        return list(record.get(permission_requests.PERMISSIONS, []))

    def decide(self, decision: str, hook: subprocess.Popen[str]) -> None:
        while not self.requests():
            assert hook.poll() is None
        path = Path(recorded_questions.operator_path(self.folder, self.session))
        path.parent.mkdir(parents=True)
        decided = operator_signer.decided(self.session, self.request(), decision)
        held = path.with_suffix(generated.extension())
        held.write_text(json.dumps({signed_words.DECIDED: [decided]}), encoding=text_lines.UTF8)
        held.replace(path)


@contextlib.contextmanager
def waiting_hook(environ: dict[str, str]) -> Iterator[subprocess.Popen[str]]:
    hook = subprocess.Popen(
        [sys.executable, python_args.INLINE_OPTION, permission_requests.PERMISSION_REQUEST_LAUNCHER],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding=text_lines.UTF8,
        env=environ,
    )
    with hook:
        try:
            yield hook
        except BaseException:
            hook.kill()
            raise


def test_must_print_the_decision_the_operator_signed_while_the_hook_waits(tmp_path: Path) -> None:
    machine = Machine(tmp_path)
    call = {
        claude_code_protocol.SESSION_ID: machine.session,
        claude_code_protocol.TOOL_NAME: generated.lowercase_token(),
        claude_code_protocol.TOOL_INPUT: {claude_code_protocol.COMMAND: generated.text()},
    }
    with waiting_hook(machine.environ) as hook:
        assert hook.stdin is not None
        hook.stdin.write(json.dumps(call))
        hook.stdin.close()
        machine.decide(claude_code_protocol.ALLOW, hook)
        assert hook.stdout is not None
        printed = json.loads(hook.stdout.read())
    decision = printed[claude_code_protocol.HOOK_SPECIFIC_OUTPUT][claude_code_protocol.DECISION]
    assert (decision, machine.request()[permission_requests.CLOSED_AT] is None) == (
        {claude_code_protocol.PERMISSION_BEHAVIOR: claude_code_protocol.ALLOW},
        False,
    )


def changed_file(machine: Machine) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, python_args.INLINE_OPTION, invoke_session_activity.FILE_CHANGED_LAUNCHER],
        input=json.dumps(
            {
                claude_code_protocol.HOOK_EVENT_NAME: claude_code_protocol.FILE_CHANGED,
                claude_code_protocol.SESSION_ID: machine.session,
            }
        ),
        capture_output=True,
        encoding=text_lines.UTF8,
        env=machine.environ,
        check=False,
    )


def test_must_wake_the_session_with_what_the_operator_wrote_and_only_once(tmp_path: Path) -> None:
    machine, document = Machine(tmp_path), parked_bench.doc_id()
    row = {**parked_bench.recorded_question(document), **parked_bench.recorded_answer(document)}
    path = Path(recorded_questions.operator_path(machine.folder, machine.session))
    path.parent.mkdir(parents=True)
    signed = operator_signer.answered(machine.session, row)
    path.write_text(json.dumps({parking_lot_fields.ANSWERED: [signed]}), encoding=text_lines.UTF8)
    first, second = changed_file(machine), changed_file(machine)
    assert (first.returncode, row[parking_lot_fields.ANSWER] in first.stderr, second.returncode) == (
        claude_code_protocol.WAKES_THE_SESSION,
        True,
        exit_codes.SUCCEEDED,
    )


def test_must_print_a_stopped_session_and_close_the_request_it_left(tmp_path: Path) -> None:
    machine = Machine(tmp_path)
    left = {
        parking_lot_fields.ROW_ID: generated.lowercase_token(),
        signed_words.TOOL: generated.lowercase_token(),
        signed_words.DETAIL: generated.text(),
        permission_requests.REQUESTED_AT: machine.seen,
        permission_requests.CLOSED_AT: None,
    }
    record = {**session_record.new_record(machine.seen), permission_requests.PERMISSIONS: [left]}
    machine.path.write_text(json.dumps(record), encoding=text_lines.UTF8)
    run = subprocess.run(
        [sys.executable, str(session_states_cli.__file__)],
        capture_output=True,
        encoding=text_lines.UTF8,
        env=machine.environ,
        check=False,
    )
    assert run.returncode == exit_codes.SUCCEEDED, run.stderr
    assert json.loads(run.stdout) == [
        {
            session_states.SESSION_ID: machine.session,
            session_states.STOPPED_AT: record[session_board.LAST_SEEN_AT],
            session_states.TIMELINE: [],
        }
    ]
    assert machine.request()[permission_requests.CLOSED_AT] is not None
