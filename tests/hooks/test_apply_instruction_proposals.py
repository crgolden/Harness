import hashlib
import json
import os
from typing import Any

from harness.hooks import apply_instruction_proposals as applier
from harness.shared import claude_code_protocol, exit_codes, session_home, text_lines, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

OTHER_KIND = applier.KIND + "-" + generated.lowercase_token()


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def line() -> str:
    return generated.text()


class Export:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.allowed = drive_folder()
        self.rows = drive_folder()
        self.once, self.twice = line(), line()
        self.target = os.path.join(self.allowed, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.content = applier.CRLF.join((self.once, self.twice, self.twice)) + applier.CRLF
        self.files.write_text(self.target, self.content)
        self.files.make_dirs(self.rows)
        self.sha = hashlib.sha256(self.content.encode()).hexdigest()
        self.why = generated.text()

    def base(self, **fields: Any) -> dict[str, Any]:
        row = {applier.KIND_FIELD: applier.KIND, applier.TARGET: self.target, applier.SHA256: self.sha}
        row[applier.WHY] = self.why
        return dict(row, **fields)

    def export(self, row: dict[str, Any], envelope: bool = True) -> str:
        doc_id = generated.lowercase_token()
        document = (
            {
                claude_code_protocol.BLOCK_ID: doc_id,
                claude_code_protocol.DOCUMENT_DATA: row,
                generated.lowercase_token(): generated.number(),
            }
            if envelope
            else row
        )
        self.files.write_text(os.path.join(self.rows, doc_id + session_home.JSON_SUFFIX), json.dumps(document))
        return doc_id

    def run(self, environ: dict[str, str] | None = None) -> tuple[int, list[str], str | None]:
        return applier.run([self.rows], self.files, [self.allowed], environ or {})

    def verdicts(self, environ: dict[str, str] | None = None) -> dict[str, str]:
        _, report, _ = self.run(environ)
        found = {}
        for text in report:
            verdict, _, rest = text.partition(" ")
            if verdict in VERDICTS:
                found[picks.first(rest.split())] = verdict
        return found

    def edit(self, old: str | None, new: str | None = None) -> dict[str, str | None]:
        return {applier.OLD: old, applier.NEW: new if new is not None else line()}


VERDICTS = {
    applier.READY,
    applier.STALE,
    applier.SKIPPED,
    applier.AMBIGUOUS,
    applier.BY_HAND,
    applier.MISSING,
    applier.NOT_FOUND,
    applier.OUTSIDE,
}


def test_control_a_structured_edit_on_an_unchanged_target_across_crlf_is_ready() -> None:
    export = Export()
    doc_id = export.export(export.base(edit=export.edit(export.once)))
    assert export.verdicts()[doc_id] == applier.READY


def test_control_a_row_exported_without_the_envelope_is_ready() -> None:
    export = Export()
    doc_id = export.export(export.base(edit=export.edit(export.once)), envelope=False)
    assert export.verdicts()[doc_id] == applier.READY


def test_control_an_edit_with_no_old_text_appends() -> None:
    export = Export()
    added = line()
    export.export(export.base(edit=export.edit(None, added + text_lines.LINE_END)))
    _, report, _ = export.run()
    assert "+" + added + text_lines.LINE_END in report


def test_must_report_a_target_whose_sha256_differs_as_stale() -> None:
    export = Export()
    doc_id = export.export(export.base(sha256=generated.lowercase_token(), edit=export.edit(export.once)))
    assert export.verdicts()[doc_id] == applier.STALE


def test_must_report_old_text_that_does_not_occur() -> None:
    export = Export()
    doc_id = export.export(export.base(edit=export.edit(line())))
    assert export.verdicts()[doc_id] == applier.NOT_FOUND


def test_must_report_old_text_that_occurs_twice() -> None:
    export = Export()
    doc_id = export.export(export.base(edit=export.edit(export.twice)))
    assert export.verdicts()[doc_id] == applier.AMBIGUOUS


def test_must_report_a_target_that_does_not_exist() -> None:
    export = Export()
    gone = os.path.join(export.allowed, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    doc_id = export.export(export.base(target=gone, edit=export.edit(export.once)))
    assert export.verdicts()[doc_id] == applier.MISSING


def test_must_block_a_target_outside_every_allowed_folder_unread() -> None:
    export = Export()
    outside = os.path.join(drive_folder(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    export.files.write_text(outside, export.content)
    doc_id = export.export(export.base(target=outside, edit=export.edit(export.once)))
    assert export.verdicts()[doc_id] == applier.OUTSIDE


def test_must_report_a_free_text_edit_as_by_hand() -> None:
    export = Export()
    doc_id = export.export(export.base(edit=generated.text()))
    assert export.verdicts()[doc_id] == applier.BY_HAND


def test_must_skip_a_row_of_another_kind() -> None:
    export = Export()
    doc_id = export.export({applier.KIND_FIELD: OTHER_KIND})
    assert export.verdicts()[doc_id] == applier.SKIPPED


def test_must_expand_a_target_variable_the_environment_holds() -> None:
    export = Export()
    name = generated.uppercase_token()
    named = applier.PERCENT + name + applier.PERCENT + os.sep + os.path.basename(export.target)
    doc_id = export.export(export.base(target=named, edit=export.edit(export.once)))
    assert export.verdicts({name: export.allowed})[doc_id] == applier.READY


def test_must_report_a_target_variable_the_environment_lacks_as_missing() -> None:
    export = Export()
    named = applier.PERCENT + generated.uppercase_token() + applier.PERCENT
    doc_id = export.export(export.base(target=named, edit=export.edit(export.once)))
    assert export.verdicts()[doc_id] == applier.MISSING


def test_the_ready_diff_shows_the_replacement() -> None:
    export = Export()
    corrected = line()
    export.export(export.base(edit=export.edit(export.once, corrected)))
    _, report, _ = export.run()
    assert "+" + corrected + text_lines.LINE_END in report


def test_the_checker_writes_nothing() -> None:
    export = Export()
    export.export(export.base(edit=export.edit(export.once)))
    export.run()
    assert export.files.stored(export.target) == export.content


def test_the_checker_exits_0_over_a_folder_of_rows() -> None:
    export = Export()
    export.export(export.base(edit=export.edit(export.once)))
    assert picks.first(export.run()) == exit_codes.SUCCEEDED


def test_control_a_folder_holding_no_rows_says_so() -> None:
    export = Export()
    assert export.run() == (
        exit_codes.SUCCEEDED,
        [applier.NO_ROWS.format(folder=export.rows) + text_lines.LINE_END],
        None,
    )


def test_must_report_a_row_naming_no_target_as_missing() -> None:
    export = Export()
    doc_id = export.export({applier.KIND_FIELD: applier.KIND, applier.EDIT: export.edit(export.once)})
    _, report, _ = export.run()
    assert report == [
        applier.ROW_LINE.format(verdict=applier.MISSING, doc_id=doc_id, detail=applier.NO_TARGET) + text_lines.LINE_END
    ]


def test_must_report_a_row_recording_no_sha256_as_stale() -> None:
    export = Export()
    doc_id = export.export(export.base(sha256=None, edit=export.edit(export.once)))
    assert export.verdicts()[doc_id] == applier.STALE


def test_must_name_only_the_target_of_a_ready_row_giving_no_reason() -> None:
    export = Export()
    doc_id = export.export(export.base(why=None, edit=export.edit(export.once)))
    _, report, _ = export.run()
    assert (
        picks.first(report)
        == applier.ROW_LINE.format(verdict=applier.READY, doc_id=doc_id, detail=export.target) + text_lines.LINE_END
    )


def test_must_report_a_folder_that_does_not_exist_as_a_usage_error() -> None:
    assert applier.run([drive_folder()], FakeFiles(), [], {}) == (
        applier.USAGE_EXIT,
        [],
        applier.USAGE + text_lines.LINE_END,
    )
