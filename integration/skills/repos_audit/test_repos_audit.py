import dataclasses
import os
import sys

from harness.adapters import process_io
from harness.shared import exit_codes, harness_root, session_home, verdict_ledger
from harness.skills.repos_audit import findings_ledger
from integration import checked_in
from integration.entry_runs import skill_script
from tests import picks


@dataclasses.dataclass(frozen=True)
class Layout:
    folder: str
    open: str
    open_finding: str
    judged: str


LAYOUT = Layout(**checked_in.module_data(__file__))
ROOT = os.path.join(harness_root.INTEGRATION_DATA, LAYOUT.folder)
SCRIPT = skill_script(findings_ledger)


def ledger(*arguments: str) -> process_io.ProcessRun:
    return process_io.run(
        [sys.executable, SCRIPT, *arguments], env={**os.environ, session_home.WORKSPACE_VARIABLE: ROOT}
    )


def test_must_refuse_the_check_while_a_finding_has_no_verdict() -> None:
    done = ledger(verdict_ledger.CHECK, os.path.join(ROOT, LAYOUT.open))
    named = verdict_ledger.OPEN_IDS.format(ids=LAYOUT.open_finding)
    assert done.stdout is not None
    assert (done.returncode, named in done.stdout.splitlines()) == (verdict_ledger.REFUSED_EXIT, True)


def test_control_a_judged_folder_completes_the_check() -> None:
    done = ledger(verdict_ledger.CHECK, os.path.join(ROOT, LAYOUT.judged))
    assert done.stdout is not None
    assert (done.returncode, picks.last(done.stdout.splitlines())) == (
        exit_codes.SUCCEEDED,
        verdict_ledger.COMPLETE_LINE,
    )


def test_must_print_the_usage_for_a_command_line_it_cannot_route() -> None:
    done = ledger()
    assert (done.returncode, done.stderr) == (verdict_ledger.REFUSED_EXIT, findings_ledger.USAGE)
