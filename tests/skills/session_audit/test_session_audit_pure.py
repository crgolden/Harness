import os

import pytest

from harness.shared import audit_catalog, claude_code_protocol, cli_paths, session_home, text_lines
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, RefusingLines
from tests.skills.session_audit.bench import (
    Bench,
    assistant,
    compact_boundary,
    folder,
    line,
    tool_result,
    tool_use,
    typed,
    uid,
    user,
    words,
)
from tests.transcripts import transcript_fixtures
from tests.words import drive


def window_records_of(raw: bytes) -> list[session.WindowRecord | None]:
    files, transcript = FakeFiles(), transcript_fixtures.placed(folder())
    transcript_fixtures.write_bytes(files, transcript, raw)
    return [line.record for line in session.WindowWalk(files=files).lines(transcript, text_lines.FILE_START)]


def window_record_of(raw: bytes) -> session.WindowRecord:
    *_, record = window_records_of(raw)
    assert record is not None
    return record


def answered_window(said: str, tool: str, error: bool) -> list[str]:
    call = uid()
    raw = assistant(uid(), tool_use(call, tool, {})) + user(uid(), [tool_result(call, said, error=error)])
    return audit.window_lines(window_record_of(raw), uid())


def test_must_show_a_peer_message_with_no_text_and_no_name_as_no_field() -> None:
    record = window_record_of(
        line(
            {
                claude_code_protocol.TYPE: claude_code_protocol.USER,
                claude_code_protocol.ORIGIN: {claude_code_protocol.ORIGIN_KIND: claude_code_protocol.PEER},
            }
        )
    )
    expected = audit.PEER_LINE.format(name=audit_catalog.NO_FIELD, text=audit_catalog.NO_FIELD)
    assert audit.window_lines(record, uid()) == [expected]


def test_must_join_the_message_id_and_its_tool_suffix() -> None:
    base, suffix = generated.session_id(), generated.lowercase_token()
    assert audit_catalog.row_id(base, suffix) == base + suffix


def test_control_no_message_id_and_no_suffix_is_no_id() -> None:
    assert audit_catalog.row_id(None, None) is None


def test_must_show_a_window_line_with_no_id_by_its_mark() -> None:
    assert audit.window_id(None) == audit.NO_WINDOW_ID


def test_must_show_a_window_line_by_its_short_id() -> None:
    message_id = generated.session_id()
    assert audit.window_id(message_id) == audit.short_id(message_id)


def test_must_append_each_fragment_that_is_held_to_its_head() -> None:
    head, fragment = words(), words()
    assert audit.trailed(head, None, fragment) == head + fragment


def test_control_a_head_with_no_fragment_held_reads_as_itself() -> None:
    head = words()
    assert audit.trailed(head, None) == head


def test_must_cut_an_error_result_in_a_context_window_at_its_width() -> None:
    tool, said = generated.lowercase_token(), generated.lowercase_token(audit.ERROR_TEXT + audit.ERROR_TEXT)
    expected = audit.ERROR_LINE.format(tool=tool, text=audit.excerpt(said, audit.ERROR_TEXT))
    assert expected in answered_window(said, tool, error=True)


def test_control_a_result_that_is_no_error_adds_no_error_line() -> None:
    tool, said = generated.lowercase_token(), words()
    assert audit.ERROR_LINE.format(tool=tool, text=said) not in answered_window(said, tool, error=False)


def test_must_name_an_error_whose_call_the_window_never_saw_by_the_unknown_label() -> None:
    said = words()
    record = window_record_of(user(uid(), [tool_result(uid(), said, error=True)]))
    assert audit.ERROR_LINE.format(tool=session.UNKNOWN_LABEL, text=said) in audit.window_lines(record, uid())


def test_must_list_the_base_then_each_child_folder_holding_a_git_entry() -> None:
    files, base = FakeFiles(), folder()
    repo = os.path.join(base, generated.repo_name())
    files.make_dirs(os.path.join(repo, session_home.DOT_GIT))
    files.make_dirs(os.path.join(base, generated.lowercase_token()))
    assert audit.workspace_bases(base, files) == [base, repo]


def test_control_a_base_that_is_not_a_folder_is_its_own_only_base() -> None:
    base = folder()
    assert audit.workspace_bases(base, FakeFiles()) == [base]


def transcript_holding(*records: bytes) -> tuple[FakeFiles, handle.Session]:
    files, transcript = FakeFiles(), transcript_fixtures.placed(folder())
    return files, transcript_fixtures.write_bytes(files, transcript, b"".join(records))


def unparsable() -> bytes:
    return (generated.lowercase_token() + text_lines.LINE_END).encode(text_lines.UTF8)


def not_an_object() -> bytes:
    return (str(generated.number()) + text_lines.LINE_END).encode(text_lines.UTF8)


def test_must_read_the_fork_parent_past_unparsable_and_non_object_lines() -> None:
    parent = uid()
    files, path = transcript_holding(unparsable(), not_an_object(), compact_boundary(uid(), parent))
    assert session.compacted_from(path, files=files) == parent


def test_control_a_transcript_with_no_record_has_no_fork_parent() -> None:
    files, path = transcript_holding(unparsable())
    assert session.compacted_from(path, files=files) is None


def test_control_a_system_record_that_is_not_a_compact_boundary_has_no_fork_parent() -> None:
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.SYSTEM,
        claude_code_protocol.SUBTYPE: generated.lowercase_token(),
        claude_code_protocol.LOGICAL_PARENT_UUID: uid(),
    }
    files, path = transcript_holding(line(record))
    assert session.compacted_from(path, files=files) is None


def test_control_a_user_record_first_has_no_fork_parent() -> None:
    files, path = transcript_holding(typed(uid(), words()), compact_boundary(uid(), uid()))
    assert session.compacted_from(path, files=files) is None


def test_must_locate_a_uuid_at_the_offset_past_its_record() -> None:
    wanted = uid()
    first = typed(wanted, words())
    files, path = transcript_holding(first, typed(uid(), words()))
    assert audit.locate_uuid(path, wanted, set(), files) == (path, len(first))


def test_control_a_uuid_no_transcript_holds_is_not_located() -> None:
    files, path = transcript_holding(typed(uid(), words()))
    assert audit.locate_uuid(path, uid(), set(), files) is None


def test_must_refuse_an_id_prefix_that_names_two_messages() -> None:
    bench = Bench()
    prefix = generated.lowercase_token()
    cache = bench.cache()
    rows = [
        {claude_code_protocol.BLOCK_ID: prefix + generated.lowercase_token()},
        {claude_code_protocol.BLOCK_ID: prefix + generated.lowercase_token()},
    ]
    cache.append_jsonl(cache.messages_path, rows)
    with pytest.raises(audit.Refused) as refused:
        audit.resolve_message(cache, prefix)
    assert str(refused.value) == audit.AMBIGUOUS_ID.format(prefix=prefix, count=len(rows))


def file_holding(text: str) -> tuple[FakeFiles, str]:
    files, path = FakeFiles(), os.path.join(folder(), generated.file_name(generated.extension()))
    files.write_text(path, text)
    return files, path


def test_must_count_a_final_line_that_has_no_newline() -> None:
    lines = (words(), words())
    files, path = file_holding(text_lines.LINE_END.join(lines))
    assert audit.line_count(path, files) == len(lines)


def test_control_a_file_ending_in_a_newline_counts_no_extra_line() -> None:
    lines = (words(), words())
    files, path = file_holding(text_lines.LINE_END.join(lines) + text_lines.LINE_END)
    assert audit.line_count(path, files) == len(lines)


def test_must_read_a_cited_line_with_its_whitespace_collapsed() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    lines = (words(), first + generated.blank() + second)
    files, path = file_holding(text_lines.LINE_END.join(lines) + text_lines.LINE_END)
    assert audit.cited_line_text(path, len(lines), files) == f"{first} {second}"


def test_must_read_the_first_line_of_a_file_whole_as_line_one() -> None:
    lines = (words(), words())
    files, path = file_holding(text_lines.LINE_END.join(lines) + text_lines.LINE_END)
    assert audit.cited_line_text(path, text_lines.FIRST_LINE, files) == picks.first(lines)


def test_control_a_line_past_the_end_of_a_file_cites_no_text() -> None:
    files, path = file_holding(words() + text_lines.LINE_END)
    assert audit.cited_line_text(path, generated.number(), files) is None


def test_must_resolve_a_relative_cite_under_the_base_that_holds_it() -> None:
    files, base = FakeFiles(), folder()
    name = generated.file_name(generated.extension())
    files.write_text(os.path.join(base, name), words() + text_lines.LINE_END)
    assert audit.resolve_file_line(name, text_lines.FIRST_LINE, [folder(), base], files) == os.path.join(base, name)


def test_control_a_cite_past_the_files_last_line_resolves_nowhere() -> None:
    files, path = file_holding(words() + text_lines.LINE_END)
    assert audit.resolve_file_line(path, generated.number(), [], files) is None


def test_must_read_a_cited_file_that_cannot_be_opened_as_unresolved() -> None:
    files = RefusingLines()
    path = os.path.join(drive(), generated.file_name(generated.extension()))
    files.write_text(path, words() + text_lines.LINE_END)
    assert audit.resolve_file_line(path, text_lines.FIRST_LINE, [], files) is None


def test_must_end_a_record_naming_no_status_through_the_parser() -> None:
    with pytest.raises(SystemExit) as ended:
        Bench().options(audit.RECORD_COMMAND, uid(), audit.EVIDENCE_FLAG, words())
    assert ended.value.code == cli_paths.USAGE_EXIT
