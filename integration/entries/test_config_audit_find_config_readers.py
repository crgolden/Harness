import os
from pathlib import Path

from harness.entries import config_audit_find_config_readers
from harness.shared import exit_codes, text_lines
from harness.skills.config_audit import find_config_readers
from integration.checked_in import MISSING, ROOT
from integration.entry_runs import entry_environment, module_run


def test_a_report_goes_to_stdout_with_exit_code_zero(tmp_path: Path) -> None:
    done = module_run(config_audit_find_config_readers.__name__, [ROOT], entry_environment(str(tmp_path)))
    assert (done.returncode, done.stdout) == (
        exit_codes.SUCCEEDED,
        find_config_readers.report({}, False, False) + text_lines.LINE_END,
    )


def test_control_a_path_that_is_no_folder_goes_to_stderr_with_the_usage_code(tmp_path: Path) -> None:
    done = module_run(config_audit_find_config_readers.__name__, [MISSING], entry_environment(str(tmp_path)))
    refusal = find_config_readers.NOT_A_DIRECTORY.format(root=os.path.abspath(MISSING)) + text_lines.LINE_END
    assert (done.returncode, done.stderr) == (find_config_readers.USAGE_EXIT, refusal)
