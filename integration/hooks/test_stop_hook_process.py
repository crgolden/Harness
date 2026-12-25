import json
import subprocess
from pathlib import Path
from typing import Any

from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, plain_words
from harness.testing import generated
from harness.transcripts import handle
from integration.entry_runs import entry_environment, entry_run, legacy_encoding
from tests.transcripts import transcript_fixtures

NON_ASCII = plain_words.CURLY_OPEN + plain_words.CURLY_CLOSE


def stop_payload(message: str) -> dict[str, Any]:
    return transcript_fixtures.carrying(
        handle.EMPTY,
        {
            protocol.HOOK_EVENT_NAME: protocol.STOP_EVENT,
            protocol.SESSION_ID: generated.session_id(),
            protocol.STOP_HOOK_ACTIVE: False,
            protocol.LAST_ASSISTANT_MESSAGE: message,
        },
    )


def judged(done: subprocess.CompletedProcess[bytes]) -> tuple[int, str, bool]:
    output = json.loads(done.stdout)[protocol.HOOK_SPECIFIC_OUTPUT]
    context = output[protocol.ADDITIONAL_CONTEXT]
    return done.returncode, output[protocol.HOOK_EVENT_NAME_OUTPUT], check.UNEARNED_MARK in context


def test_must_judge_a_stop_through_the_real_launcher_and_entry(tmp_path: Path) -> None:
    done = entry_run(check.STOP_LAUNCHER, stop_payload(generated.text()), entry_environment(str(tmp_path)))
    assert judged(done) == (exit_codes.SUCCEEDED, protocol.STOP_EVENT, True)


def test_must_judge_a_non_ascii_message_under_the_legacy_stdin_encoding(tmp_path: Path) -> None:
    environment = legacy_encoding(entry_environment(str(tmp_path)))
    done = entry_run(check.STOP_LAUNCHER, stop_payload(generated.text() + NON_ASCII), environment)
    assert judged(done) == (exit_codes.SUCCEEDED, protocol.STOP_EVENT, True)


def test_must_block_every_stop_when_harness_root_names_no_launcher(tmp_path: Path) -> None:
    environment = entry_environment(str(tmp_path), generated.lowercase_token())
    done = entry_run(check.STOP_LAUNCHER, stop_payload(generated.text()), environment)
    decision = json.loads(done.stdout)[protocol.DECISION]
    assert (done.returncode, decision) == (exit_codes.SUCCEEDED, protocol.DECISION_BLOCK)
