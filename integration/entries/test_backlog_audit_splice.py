import os
from pathlib import Path

import pytest

from harness.entries import backlog_audit_splice
from harness.shared import claude_code_protocol, cli_paths, env_names, session_home, text_lines, workspace_names
from harness.skills.backlog_audit.splice import DELETE, FIRST, LAST
from harness.testing import generated


def text_of(*lines: str) -> str:
    return text_lines.LINE_END.join(lines) + text_lines.LINE_END


def document(folder: Path) -> tuple[Path, str, str, str]:
    kept, first, last = generated.text(), generated.text(), generated.text()
    doc = folder / generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    doc.write_text(text_of(kept, first, last), encoding=text_lines.UTF8)
    return doc, kept, first, last


def test_a_confined_document_is_spliced_on_disk() -> None:
    doc, kept, first, last = document(Path(os.environ[session_home.WORKSPACE_VARIABLE]))
    backlog_audit_splice.main([str(doc), FIRST, first, LAST, last, DELETE])
    assert doc.read_text(encoding=text_lines.UTF8) == text_of(kept)


def test_must_refuse_a_document_outside_every_allowed_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(env_names.USERPROFILE, str(tmp_path / generated.lowercase_token()))
    monkeypatch.delenv(claude_code_protocol.CONFIG_DIR_ENV, raising=False)
    doc, _, first, last = document(tmp_path)
    original = doc.read_text(encoding=text_lines.UTF8)
    with pytest.raises(SystemExit) as stop:
        backlog_audit_splice.main([str(doc), FIRST, first, LAST, last, DELETE])
    assert (stop.value.code, doc.read_text(encoding=text_lines.UTF8)) == (cli_paths.USAGE_EXIT, original)
