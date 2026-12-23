import os
import subprocess
import sys
from pathlib import Path

from harness.entries import declaration_cli, live_adapters
from harness.hooks import declaration, declaration_fields, work_product_closure
from harness.shared import cli_paths, exit_codes, session_home
from harness.testing import generated
from tests import picks
from tests.transcripts import transcript_fixtures


def cli(path: Path, transcript: str, *arguments: str) -> str:
    run = subprocess.run(
        [
            sys.executable,
            declaration_cli.__file__,
            declaration.PATH,
            str(path),
            cli_paths.TRANSCRIPT_FLAG,
            transcript,
            *arguments,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == exit_codes.SUCCEEDED, run.stdout + run.stderr
    return run.stdout.strip()


def test_must_read_an_item_the_cli_marked_done_as_done(tmp_path: Path) -> None:
    path = tmp_path / generated.file_name(os.extsep + generated.lowercase_token())
    transcript = transcript_fixtures.cli_path(transcript_fixtures.placed(str(tmp_path), generated.session_id()))
    Path(transcript).touch()
    repo = generated.repo_name()
    os.makedirs(os.path.join(os.environ[session_home.WORKSPACE_VARIABLE], repo, session_home.DOT_GIT))
    cli(path, transcript, declaration.DECLARE)
    item_id = picks.second(cli(path, transcript, declaration_fields.ADD, repo, generated.text()).split())
    cli(path, transcript, declaration.DONE_COMMAND, item_id)
    data = work_product_closure.read_declaration(str(path), closure=live_adapters.live())
    assert data is not None
    entries = data[declaration_fields.REPOS][repo]
    assert [entry[declaration_fields.DONE] for entry in entries if entry[declaration_fields.ID] == item_id] == [True]
