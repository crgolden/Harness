import json
import os
import subprocess
import sys
from pathlib import Path

from harness.adapters import file_io
from harness.entries import live_adapters, run_results_cli
from harness.shared import (
    claude_temp,
    env_names,
    exit_codes,
    gate_status,
    run_results,
    session_home,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from integration.entry_runs import entry_environment


def test_must_print_the_recorded_run_of_a_gated_checkout(tmp_path: Path) -> None:
    repo, machine = generated.repo_name(), generated.uppercase_token()
    workspace = tmp_path / generated.lowercase_token()
    checkout = str(workspace / repo)
    file_io.make_dirs(checkout)
    file_io.write_text(os.path.join(checkout, workspace_names.GATE_PS1), generated.text())
    environ = {
        **entry_environment(str(tmp_path)),
        session_home.WORKSPACE_VARIABLE: str(workspace),
        env_names.COMPUTERNAME: machine,
        claude_temp.GATE_STATE_ROOT: str(tmp_path / generated.lowercase_token()),
    }
    statuses = gate_status.process_statuses(live_adapters.live())._replace(environ=environ)
    path = gate_status.record_path(
        repo, gate_status.checkout_state_dir(checkout, statuses=statuses), machine, statuses=statuses
    )
    started = generated.text()
    file_io.make_dirs(os.path.dirname(path))
    file_io.write_text(
        path,
        json.dumps({gate_status.FIELD_VERDICT: gate_status.VERDICT_FAILED, gate_status.STARTEDAT: started}),
    )
    run = subprocess.run(
        [sys.executable, str(run_results_cli.__file__)],
        capture_output=True,
        encoding=text_lines.UTF8,
        env=environ,
        check=False,
    )
    assert run.returncode == exit_codes.SUCCEEDED, run.stderr
    assert [
        (found[run_results.CHECKOUT], found[gate_status.STARTEDAT], found[gate_status.FIELD_VERDICT])
        for found in json.loads(run.stdout)
    ] == [(checkout, started, run_results.VERDICTS[gate_status.VERDICT_FAILED])]
