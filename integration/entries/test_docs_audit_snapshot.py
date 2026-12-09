import sys
from pathlib import Path

from harness.adapters import process_io
from harness.entries import docs_audit_snapshot
from harness.shared import allowed_paths, cli_paths, harness_root, python_args, text_lines
from harness.testing import generated
from integration.entry_runs import entry_environment


def test_must_end_a_snapshot_of_a_folder_outside_every_allowed_one_naming_it(tmp_path: Path) -> None:
    state, outside = tmp_path / generated.lowercase_token(), str(tmp_path / generated.lowercase_token())
    state.mkdir()
    done = process_io.run(
        [sys.executable, python_args.MODULE_OPTION, docs_audit_snapshot.__name__, outside, str(state)],
        cwd=harness_root.ROOT,
        env=entry_environment(str(state)),
    )
    refusal = allowed_paths.OUTSIDE.format(path=outside) + text_lines.LINE_END
    assert (done.returncode, done.stderr) == (cli_paths.USAGE_EXIT, refusal)
