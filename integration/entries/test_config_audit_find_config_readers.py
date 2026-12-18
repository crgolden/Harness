from pathlib import Path

from harness.entries import config_audit_find_config_readers
from harness.shared import exit_codes, text_lines
from harness.skills.config_audit import find_config_readers
from integration.checked_in import ROOT
from integration.entry_runs import entry_environment, module_run


def test_a_report_goes_to_stdout_with_exit_code_zero(tmp_path: Path) -> None:
    done = module_run(config_audit_find_config_readers.__name__, [ROOT], entry_environment(str(tmp_path)))
    assert (done.returncode, done.stdout) == (
        exit_codes.SUCCEEDED,
        find_config_readers.report({}, False, False) + text_lines.LINE_END,
    )
