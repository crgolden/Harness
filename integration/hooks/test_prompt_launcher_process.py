import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from harness import launch_prompt
from harness.hooks import prompt_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, plain_words, text_lines
from harness.testing import generated
from integration.entry_runs import entry_environment, entry_run, legacy_encoding, unboarded

NON_ASCII = plain_words.CURLY_OPEN + plain_words.CURLY_CLOSE
LAUNCHER_FILE = os.path.basename(launch_prompt.__file__)


def prompt_payload(prompt: str) -> dict[str, Any]:
    return {
        protocol.HOOK_EVENT_NAME: protocol.USER_PROMPT_SUBMIT,
        protocol.PROMPT: prompt,
        protocol.SESSION_ID: generated.session_id(),
        protocol.TRANSCRIPT_PATH: None,
    }


def goal() -> str:
    return plain_words.SPACE.join((launch_prompt.GOAL_COMMAND, generated.text()))


def blocked(done: subprocess.CompletedProcess[bytes]) -> tuple[int, str, str]:
    answer = json.loads(done.stdout)
    return done.returncode, answer[protocol.DECISION], answer[protocol.DECISION_REASON]


def launched_alone(folder: Path, prompt: str) -> subprocess.CompletedProcess[bytes]:
    launcher = str(folder / LAUNCHER_FILE)
    shutil.copy(launch_prompt.__file__, launcher)
    return subprocess.run(
        [sys.executable, launcher],
        input=json.dumps(prompt_payload(prompt)).encode(text_lines.UTF8),
        capture_output=True,
    )


def test_must_hold_back_a_goal_from_an_unregistered_session_through_the_real_entry(tmp_path: Path) -> None:
    done = entry_run(gate.PROMPT_LAUNCHER, prompt_payload(goal()), entry_environment(str(tmp_path)))
    assert blocked(done) == (exit_codes.SUCCEEDED, protocol.DECISION_BLOCK, gate.REASON)


def test_control_a_goal_passes_the_real_entry_when_no_board_is_configured(tmp_path: Path) -> None:
    done = entry_run(gate.PROMPT_LAUNCHER, prompt_payload(goal()), unboarded(entry_environment(str(tmp_path))))
    assert (done.returncode, not done.stdout) == (exit_codes.SUCCEEDED, True)


def test_control_a_plain_prompt_passes_the_real_entry(tmp_path: Path) -> None:
    done = entry_run(gate.PROMPT_LAUNCHER, prompt_payload(generated.text()), entry_environment(str(tmp_path)))
    assert (done.returncode, not done.stdout) == (exit_codes.SUCCEEDED, True)


def test_must_judge_a_non_ascii_goal_under_the_legacy_stdin_encoding(tmp_path: Path) -> None:
    environment = legacy_encoding(entry_environment(str(tmp_path)))
    done = entry_run(gate.PROMPT_LAUNCHER, prompt_payload(goal() + NON_ASCII), environment)
    assert blocked(done) == (exit_codes.SUCCEEDED, protocol.DECISION_BLOCK, gate.REASON)


def test_must_hold_back_a_goal_when_harness_root_names_no_launcher(tmp_path: Path) -> None:
    environment = entry_environment(str(tmp_path), generated.lowercase_token())
    done = entry_run(gate.PROMPT_LAUNCHER, prompt_payload(goal()), environment)
    code, decision, _ = blocked(done)
    assert (code, decision) == (exit_codes.SUCCEEDED, protocol.DECISION_BLOCK)


def test_control_a_plain_prompt_passes_when_harness_root_names_no_launcher(tmp_path: Path) -> None:
    environment = entry_environment(str(tmp_path), generated.lowercase_token())
    done = entry_run(gate.PROMPT_LAUNCHER, prompt_payload(generated.text()), environment)
    assert (done.returncode, not done.stdout) == (exit_codes.SUCCEEDED, True)


def test_must_hold_back_a_goal_when_the_launcher_has_no_check_beside_it(tmp_path: Path) -> None:
    done = launched_alone(tmp_path, goal())
    code, decision, _ = blocked(done)
    assert (code, decision) == (exit_codes.SUCCEEDED, protocol.DECISION_BLOCK)


def test_control_a_plain_prompt_passes_a_launcher_with_no_check_beside_it(tmp_path: Path) -> None:
    done = launched_alone(tmp_path, generated.text())
    assert (done.returncode, not done.stdout) == (exit_codes.SUCCEEDED, True)
