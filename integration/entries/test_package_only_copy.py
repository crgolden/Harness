import os
import shutil
import subprocess
import sys
from pathlib import Path

from harness.hooks import parking_lot_commits
from harness.shared import exit_codes, harness_root, python_args, session_home, workspace_names
from harness.testing import generated
from integration.entry_runs import entry_environment

PACKAGE = os.path.dirname(os.path.dirname(os.path.abspath(parking_lot_commits.__file__)))
PROBE = """\
import sys
_, copy, workspace, session = sys.argv
sys.path = [copy, *sys.path]
from harness.entries import live_adapters
from harness.hooks import parking_lot_commits
print(parking_lot_commits.problems(workspace, session, commits=live_adapters.live()))
"""
NO_PROBLEMS = str([])


def test_must_run_the_commit_check_from_a_copy_holding_only_the_harness_package(tmp_path: Path) -> None:
    copy = os.path.join(str(tmp_path), generated.lowercase_token())
    shutil.copytree(
        PACKAGE,
        os.path.join(copy, os.path.basename(PACKAGE)),
        ignore=shutil.ignore_patterns(workspace_names.PYTHON_CACHE),
    )
    workspace = os.path.join(copy, session_home.WORKSPACE)
    os.makedirs(workspace)
    ran = subprocess.run(
        [
            sys.executable,
            python_args.ISOLATED_OPTION,
            python_args.INLINE_OPTION,
            PROBE,
            copy,
            workspace,
            generated.session_id(),
        ],
        capture_output=True,
        text=True,
        env=entry_environment(str(tmp_path), harness_root.ROOT),
    )
    assert (ran.returncode, ran.stdout.strip()) == (exit_codes.SUCCEEDED, NO_PROBLEMS)
