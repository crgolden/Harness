import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from harness.entries import hook_latency_report_cli
from harness.hooks import hook_latency_report, hook_timings, span_report
from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, harness_root, plugin_hooks, text_lines
from integration.entry_runs import entry_environment, module_run

LAUNCHED = [(event, parts) for event, parts, _, _ in plugin_hooks.LAUNCHERS if event != protocol.SESSION_START]


def launch(event: str, parts: tuple[str, ...], state: Path) -> int:
    done = subprocess.run(
        [sys.executable, os.path.join(harness_root.ROOT, *parts)],
        input=json.dumps({protocol.HOOK_EVENT_NAME: event}).encode(text_lines.UTF8),
        capture_output=True,
        env=entry_environment(str(state)),
    )
    return done.returncode


def timed_events(state: Path) -> set[str]:
    logs = [log for folder in state.rglob(hook_timings.FOLDER) for log in folder.iterdir()]
    lines = [line for log in logs for line in log.read_text(text_lines.UTF8).splitlines()]
    return {event for event, _ in filter(None, map(span_report.line_run, lines))}


@pytest.mark.parametrize(("event", "parts"), LAUNCHED)
def test_must_log_a_timed_run_of_every_registered_hook(event: str, parts: tuple[str, ...], tmp_path: Path) -> None:
    returned = launch(event, parts, tmp_path)
    assert (returned, timed_events(tmp_path)) == (exit_codes.SUCCEEDED, {event})


def test_must_budget_every_registered_event(tmp_path: Path) -> None:
    environment = entry_environment(str(tmp_path))
    done = module_run(hook_latency_report_cli.__name__, [hook_latency_report.BUDGETS], environment)
    assert done.returncode == exit_codes.SUCCEEDED
