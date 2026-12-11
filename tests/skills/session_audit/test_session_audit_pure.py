import json
import os

import pytest

from harness.shared import claude_code_protocol, cli_paths, session_home, text_lines
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RefusingLines
from tests.skills.session_audit.bench import (
    HUMAN,
    Bench,
    compact_boundary,
    folder,
    line,
    queued,
    text_block,
    tool_result,
    typed,
    uid,
    user,
    words,
)
from tests.words import drive

IMAGE_BLOCK = {claude_code_protocol.TYPE: claude_code_protocol.IMAGE}


def record_of(raw: bytes) -> dict[str, object]:
    found: dict[str, object] = json.loads(raw)
    return found


def test_must_name_a_queued_commands_origin_and_pad_the_user_columns() -> None:
    record = record_of(queued(uid(), words(), HUMAN))
    assert audit.shape_of(record) == (
        claude_code_protocol.QUEUED_COMMAND,
        audit.HUMAN_ORIGIN,
        audit.NO_FIELD,
        audit.NO_FIELD,
        audit.NO_FIELD,
        audit.NO_FIELD,
        audit.NO_FIELD,
    )


def test_control_a_queued_command_with_no_origin_reads_as_no_field() -> None:
    record = record_of(queued(uid(), words(), None))
    assert picks.second(audit.shape_of(record)) == audit.NO_FIELD


def test_must_read_a_user_record_with_no_content_as_holding_no_text() -> None:
    record = {claude_code_protocol.TYPE: claude_code_protocol.USER}
    assert audit.TEXT_SHAPE not in audit.shape_of(record)


def test_must_show_a_peer_message_with_no_text_and_no_name_as_no_field() -> None:
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.ORIGIN: {claude_code_protocol.ORIGIN_KIND: claude_code_protocol.PEER},
    }
    assert audit.peer_message(record) == (audit.NO_FIELD, audit.NO_FIELD)


def test_must_skip_a_block_that_is_not_an_object_and_flag_an_image() -> None:
    said = words()
    assert audit.text_of([words(), text_block(said), IMAGE_BLOCK]) == (said, True)


def test_control_content_that_is_neither_text_nor_blocks_reads_as_no_text() -> None:
    assert audit.text_of(generated.number()) == (None, False)


def test_must_join_the_text_blocks_of_a_tool_result_and_drop_the_rest() -> None:
    first, second = words(), words()
    block = {claude_code_protocol.CONTENT: [text_block(first), IMAGE_BLOCK, second, text_block(second)]}
    assert audit.tool_result_text(block) == first + text_lines.LINE_END + second


def test_control_a_tool_result_with_no_content_reads_as_no_text() -> None:
    assert audit.tool_result_text({claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT}) is None


def test_must_join_the_message_id_and_its_tool_suffix() -> None:
    base, suffix = generated.session_id(), generated.lowercase_token()
    assert audit.row_id(base, suffix) == base + suffix


def test_control_no_message_id_and_no_suffix_is_no_id() -> None:
    assert audit.row_id(None, None) is None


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


def test_must_read_an_assistant_record_holding_no_text_block_as_no_text() -> None:
    record = {claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [IMAGE_BLOCK]}}
    assert audit.assistant_text(record) is None


def test_must_join_an_assistant_records_text_blocks_with_a_space() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    record = {claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [text_block(first), text_block(second)]}}
    assert audit.assistant_text(record) == f"{first} {second}"


def test_control_content_that_is_neither_text_nor_a_list_has_no_text_blocks() -> None:
    assert audit.text_blocks(generated.number()) == []


def test_control_a_user_record_of_only_whitespace_yields_no_row() -> None:
    record = record_of(user(uid(), generated.blank(), HUMAN, generated.lowercase_token()))
    assert audit.classify(record) == []


def test_must_cut_an_error_result_in_a_context_window_at_its_width() -> None:
    call, tool, said = (
        uid(),
        generated.lowercase_token(),
        generated.lowercase_token(audit.ERROR_TEXT + audit.ERROR_TEXT),
    )
    record = record_of(user(uid(), [tool_result(call, said, error=True)]))
    expected = audit.ERROR_LINE.format(tool=tool, text=audit.excerpt(said, audit.ERROR_TEXT))
    assert expected in audit.window_lines(record, {call: tool}, uid())


def test_control_a_result_that_is_no_error_adds_no_error_line() -> None:
    call, tool, said = uid(), generated.lowercase_token(), words()
    record = record_of(user(uid(), [tool_result(call, said)]))
    error = audit.ERROR_LINE.format(tool=tool, text=said)
    assert error not in audit.window_lines(record, {call: tool}, uid())


def test_must_list_the_base_then_each_child_folder_holding_a_git_entry() -> None:
    files, base = FakeFiles(), folder()
    repo = os.path.join(base, generated.repo_name())
    files.make_dirs(os.path.join(repo, session_home.DOT_GIT))
    files.make_dirs(os.path.join(base, generated.lowercase_token()))
    assert audit.workspace_bases(base, files) == [base, repo]


def test_control_a_base_that_is_not_a_folder_is_its_own_only_base() -> None:
    base = folder()
    assert audit.workspace_bases(base, FakeFiles()) == [base]


def transcript_holding(*records: bytes) -> tuple[FakeFiles, str]:
    files, path = FakeFiles(), os.path.join(folder(), generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX))
    files.write_bytes(path, b"".join(records))
    return files, path


def unparsable() -> bytes:
    return (generated.lowercase_token() + text_lines.LINE_END).encode(text_lines.UTF8)


def not_an_object() -> bytes:
    return (str(generated.number()) + text_lines.LINE_END).encode(text_lines.UTF8)


def test_must_read_the_fork_parent_past_unparsable_and_non_object_lines() -> None:
    parent = uid()
    files, path = transcript_holding(unparsable(), not_an_object(), compact_boundary(uid(), parent))
    assert audit.head_parent(path, files) == parent


def test_control_a_transcript_with_no_record_has_no_fork_parent() -> None:
    files, path = transcript_holding(unparsable())
    assert audit.head_parent(path, files) is None


def test_control_a_system_record_that_is_not_a_compact_boundary_has_no_fork_parent() -> None:
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.SYSTEM,
        claude_code_protocol.SUBTYPE: generated.lowercase_token(),
        claude_code_protocol.LOGICAL_PARENT_UUID: uid(),
    }
    files, path = transcript_holding(line(record))
    assert audit.head_parent(path, files) is None


def test_control_a_user_record_first_has_no_fork_parent() -> None:
    files, path = transcript_holding(typed(uid(), words()), compact_boundary(uid(), uid()))
    assert audit.head_parent(path, files) is None


def test_must_locate_a_uuid_at_the_offset_past_its_record() -> None:
    wanted = uid()
    first = typed(wanted, words())
    files, path = transcript_holding(first, typed(uid(), words()))
    assert audit.locate_uuid(os.path.dirname(path), wanted, set(), files) == (path, len(first))


def test_control_a_uuid_no_transcript_holds_is_not_located() -> None:
    files, path = transcript_holding(typed(uid(), words()))
    assert audit.locate_uuid(os.path.dirname(path), uid(), set(), files) is None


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
