import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from harness.hooks import stop_check as gate
from harness.hooks import stop_timings
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, exit_codes, plain_words
from harness.testing import generated
from integration.entry_runs import entry_environment, entry_run, legacy_encoding
from tests import picks

NON_ASCII = plain_words.CURLY_OPEN + plain_words.CURLY_CLOSE


def stop_payload(message: str) -> dict[str, Any]:
    return {
        protocol.HOOK_EVENT_NAME: protocol.STOP_EVENT,
        protocol.TRANSCRIPT_PATH: None,
        protocol.SESSION_ID: generated.session_id(),
        protocol.STOP_HOOK_ACTIVE: False,
        protocol.LAST_ASSISTANT_MESSAGE: message,
    }


def judged(done: subprocess.CompletedProcess[bytes]) -> tuple[int, str, bool]:
    output = json.loads(done.stdout)[protocol.HOOK_SPECIFIC_OUTPUT]
    context = output[protocol.ADDITIONAL_CONTEXT]
    return done.returncode, output[protocol.HOOK_EVENT_NAME_OUTPUT], gate.UNEARNED_MARK in context


def test_must_judge_a_stop_through_the_real_launcher_and_entry(tmp_path: Path) -> None:
    done = entry_run(gate.STOP_LAUNCHER, stop_payload(generated.text()), entry_environment(str(tmp_path)))
    assert judged(done) == (exit_codes.SUCCEEDED, protocol.STOP_EVENT, True)


def test_must_name_the_slowest_check_when_the_real_stop_runs_over_its_budget(tmp_path: Path) -> None:
    environment = {
        **entry_environment(str(tmp_path)),
        env_names.HARNESS_STOP_BUDGET_MILLISECONDS: str(sys.float_info.min),
    }
    done = entry_run(gate.STOP_LAUNCHER, stop_payload(generated.text()), environment)
    shown = json.loads(done.stdout)[protocol.SYSTEM_MESSAGE]
    assert shown.startswith(picks.first(stop_timings.LATENCY_ALARM.split("{")))


def test_must_judge_a_non_ascii_message_under_the_legacy_stdin_encoding(tmp_path: Path) -> None:
    environment = legacy_encoding(entry_environment(str(tmp_path)))
    done = entry_run(gate.STOP_LAUNCHER, stop_payload(generated.text() + NON_ASCII), environment)
    assert judged(done) == (exit_codes.SUCCEEDED, protocol.STOP_EVENT, True)


def test_must_block_every_stop_when_harness_root_names_no_launcher(tmp_path: Path) -> None:
    environment = entry_environment(str(tmp_path), generated.lowercase_token())
    done = entry_run(gate.STOP_LAUNCHER, stop_payload(generated.text()), environment)
    decision = json.loads(done.stdout)[protocol.DECISION]
    assert (done.returncode, decision) == (exit_codes.SUCCEEDED, protocol.DECISION_BLOCK)
