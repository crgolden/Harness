from pathlib import Path

from harness.entries import memory_audit_find_links
from harness.shared import text_lines
from harness.skills.memory_audit import find_links
from integration.checked_in import ROOT
from integration.entry_runs import entry_environment, module_run


def test_a_tree_with_no_link_prints_a_summary_of_none(tmp_path: Path) -> None:
    done = module_run(memory_audit_find_links.__name__, [ROOT], entry_environment(str(tmp_path)))
    assert (done.returncode, done.stdout) == (0, find_links.SUMMARY.format(found=0, root=ROOT) + text_lines.LINE_END)
