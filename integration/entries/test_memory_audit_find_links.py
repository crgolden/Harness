from pathlib import Path

from harness.entries import memory_audit_find_links
from harness.shared import exit_codes, text_lines
from harness.skills.memory_audit import find_links
from integration.checked_in import ROOT
from integration.entry_runs import entry_environment, module_run


def test_a_tree_with_no_link_prints_a_summary_of_none(tmp_path: Path) -> None:
    done, found = module_run(memory_audit_find_links.__name__, [ROOT], entry_environment(str(tmp_path))), list[str]()
    summary = find_links.SUMMARY.format(found=len(found), root=ROOT) + text_lines.LINE_END
    assert (done.returncode, done.stdout) == (exit_codes.SUCCEEDED, summary)
