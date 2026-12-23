import os
import sys

from harness.adapters import process_io
from harness.shared import claude_code_protocol, cli_paths, exit_codes, harness_root, session_home, text_lines
from harness.skills.session_audit import session_audit
from integration.entry_runs import skill_script
from tests.transcripts import transcript_fixtures

SCRIPT = skill_script(session_audit)


def audit(environment: dict[str, str], *arguments: str) -> process_io.ProcessRun:
    return process_io.run(
        [sys.executable, SCRIPT, *arguments],
        env={
            **environment,
            session_home.WORKSPACE_VARIABLE: harness_root.INTEGRATION_DATA,
            claude_code_protocol.CONFIG_DIR_ENV: harness_root.INTEGRATION_DATA,
        },
    )


def without_session() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name != claude_code_protocol.SESSION_ENV}


def test_must_refuse_a_cache_root_inside_the_clones_worktree() -> None:
    done = audit(
        without_session(),
        session_audit.SYNC_COMMAND,
        session_audit.SESSION,
        os.path.basename(harness_root.INTEGRATION_DATA),
        session_audit.CACHE_ROOT,
        harness_root.INTEGRATION_DATA,
        cli_paths.TRANSCRIPT_FLAG,
        transcript_fixtures.cli_path(
            transcript_fixtures.placed(harness_root.INTEGRATION_DATA, os.path.basename(harness_root.INTEGRATION_DATA))
        ),
    )
    refusal = session_audit.CACHE_IN_WORKTREE.format(
        root=os.path.realpath(harness_root.INTEGRATION_DATA), worktree=harness_root.ROOT
    )
    assert (done.returncode, bool(done.stdout), done.stderr) == (
        exit_codes.FAILED,
        False,
        refusal + text_lines.LINE_END,
    )
