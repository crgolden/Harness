import json
import os
import subprocess
import sys
from pathlib import Path

from harness.adapters import file_io
from harness.entries import declaration_cli, session_record_cli
from harness.hooks import (
    declaration,
    declaration_fields,
    record_rules,
    recorded_questions,
    session_board,
    session_record,
)
from harness.shared import claude_code_protocol, claude_temp, exit_codes, session_home, text_lines
from harness.testing import generated
from integration.entry_runs import entry_environment
from tests import picks


def ran(script: str, environ: dict[str, str], *arguments: str) -> str:
    run = subprocess.run(
        [sys.executable, script, *arguments], capture_output=True, encoding=text_lines.UTF8, env=environ, check=False
    )
    assert run.returncode == exit_codes.SUCCEEDED, run.stdout + run.stderr
    return run.stdout


def test_must_carry_an_item_the_declaration_command_added_after_the_record_started(tmp_path: Path) -> None:
    session_id = generated.session_id()
    environ = {**entry_environment(str(tmp_path)), claude_code_protocol.SESSION_ENV: session_id}
    repo, text = generated.repo_name(), generated.text()
    (tmp_path / repo / session_home.DOT_GIT).mkdir(parents=True)
    folder = recorded_questions.records_folder(claude_temp.account_root_in(environ, file_io))
    os.makedirs(folder)
    started = json.dumps(session_record.new_record(generated.text()))
    Path(recorded_questions.record_path(folder, session_id)).write_text(started, encoding=text_lines.UTF8)
    ran(str(declaration_cli.__file__), environ, declaration.DECLARE)
    ran(str(declaration_cli.__file__), environ, declaration_fields.ADD, repo, text)
    record = json.loads(ran(str(session_record_cli.__file__), environ, declaration.SHOW))
    row = picks.first(record[declaration_fields.ITEMS])
    assert (row[session_board.REPOSITORY], row[record_rules.SUMMARY]) == (repo, text)
