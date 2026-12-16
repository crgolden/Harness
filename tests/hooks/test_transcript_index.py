import dataclasses
import io
import json
import operator
from typing import Any

from harness.hooks import checkpoints
from harness.hooks import transcript_index as index
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RecordedFiles
from tests.words import folder, word

CHUNK = index.CHECK_BYTES + generated.count()


def recorded() -> RecordedFiles:
    return RecordedFiles(CHUNK)


def indexes(files: FakeFiles) -> index.Indexes:
    return index.Indexes(files=files, source=generated.hex_token(), memo={}, root=None, chunk_bytes=CHUNK)


def transcript() -> str:
    return folder(word(), word() + protocol.TRANSCRIPT_SUFFIX)


def json_line(value: str) -> str:
    return json.dumps({word(): value})


def ended(*lines: str) -> str:
    return text_lines.LINE_END.join(lines) + text_lines.LINE_END


def raw(line: str) -> bytes:
    return (line + text_lines.LINE_END).encode()


def result_line(*ids: str) -> str:
    blocks = [{protocol.TOOL_USE_ID: tool_id, protocol.TYPE: protocol.TOOL_RESULT} for tool_id in ids]
    return json.dumps({protocol.MESSAGE: {protocol.CONTENT: blocks}})


def saved_checkpoints(files: FakeFiles, root: str, path: str, kind: str) -> list[str]:
    return checkpoints.newest_first(index.index_file(root, path, kind, files), files)


def saved_index(files: FakeFiles, root: str, path: str, kind: str) -> dict[str, Any]:
    newest, *_ = saved_checkpoints(files, root, path, kind)
    loaded: dict[str, Any] = json.loads(files.stored(newest))
    return loaded


def rewrite_index(files: FakeFiles, root: str, path: str, kind: str, saved: dict[str, Any]) -> None:
    newest, *_ = saved_checkpoints(files, root, path, kind)
    files.write_text(newest, json.dumps(saved))


def test_must_find_every_line_holding_a_needle_in_file_order() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, json_line(word()), second))
    found = index.candidate_lines(path, [needle.encode()], folder(word()), indexes=indexes(files))
    assert found == [raw(first), raw(second)]


def test_must_find_a_line_only_when_it_holds_every_part_of_an_all_of_needle() -> None:
    files, path, part, other = FakeFiles(), transcript(), word(), word()
    wanted = json.dumps({part: other})
    files.write_text(path, ended(json_line(part), wanted, json_line(other)))
    found = index.candidate_lines(path, [(part.encode(), other.encode())], folder(word()), indexes=indexes(files))
    assert found == [raw(wanted)]


def test_must_lose_no_line_across_chunk_boundaries() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    first, second, third = json_line(needle), json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second, third))
    smallest = dataclasses.replace(indexes(files), chunk_bytes=generated.positive_below(len(raw(first))))
    assert index.candidate_lines(path, [needle.encode()], None, indexes=smallest) == [
        raw(first),
        raw(second),
        raw(third),
    ]


def test_must_scan_nothing_of_an_unchanged_transcript() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    files.write_text(path, ended(json_line(needle), json_line(word())))
    given = indexes(files)
    first = index.candidate_lines(path, [needle.encode()], root, indexes=given)
    files.chunks.clear()
    again = index.candidate_lines(path, [needle.encode()], root, indexes=given)
    assert (again, [bool(chunk) for chunk in files.chunks]) == (first, [False])


def test_must_find_an_appended_line_once_and_wait_for_a_half_written_one() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first, second, third = json_line(needle), json_line(needle), json_line(needle)
    files.write_text(path, ended(first))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], root, indexes=given)
    last = picks.last(third)
    files.append_text(path, ended(second) + third.removesuffix(last))
    waiting = index.candidate_lines(path, [needle.encode()], root, indexes=given)
    files.append_text(path, last + text_lines.LINE_END)
    whole = index.candidate_lines(path, [needle.encode()], root, indexes=given)
    assert [waiting, whole] == [[raw(first), raw(second)], [raw(first), raw(second), raw(third)]]


def test_must_scan_a_file_rewritten_past_its_head_from_the_start() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    head = json_line(word() * index.CHECK_BYTES)
    files.write_text(path, ended(head, json_line(needle)))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], root, indexes=given)
    rewritten = json_line(needle)
    files.write_text(path, ended(head, json_line(word()), rewritten))
    files.chunks.clear()
    found = index.candidate_lines(path, [needle.encode()], root, indexes=given)
    assert [found, b"".join(files.chunks)] == [[raw(rewritten)], files.read_bytes(path)]


def test_must_ignore_a_tampered_offset_into_the_middle_of_a_line() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    inside = len(raw(first)) + generated.positive_below(len(raw(second)))
    saved = saved_index(files, root, path, kind) | {index.LINES: [inside]}
    rewrite_index(files, root, path, kind, saved)
    assert index.candidate_lines(path, [needle.encode()], root, indexes=dataclasses.replace(given, memo={})) == []


def test_must_return_nothing_for_an_index_naming_a_line_without_the_needle() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first = json_line(needle)
    files.write_text(path, ended(first, json_line(word())))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    rewrite_index(files, root, path, kind, saved_index(files, root, path, kind) | {index.LINES: [len(raw(first))]})
    assert index.candidate_lines(path, [needle.encode()], root, indexes=dataclasses.replace(given, memo={})) == []


def test_must_find_a_result_by_its_tool_use_id_whatever_its_text_or_spacing() -> None:
    files, path, spaced, compact = FakeFiles(), transcript(), word(), word()
    compact_line = json.dumps(json.loads(result_line(compact)), separators=json_fields.COMPACT_SEPARATORS)
    files.write_text(path, ended(json_line(word()), result_line(spaced), compact_line))
    given = indexes(files)
    found = (
        index.result_lines(path, [spaced], folder(word()), indexes=given),
        index.result_lines(path, [compact], None, indexes=given),
    )
    assert list(found) == [[raw(result_line(spaced))], [raw(compact_line)]]


def test_must_find_a_result_line_holding_two_ids_by_either() -> None:
    files, path, first, second = FakeFiles(), transcript(), word(), word()
    both = result_line(first, second)
    files.write_text(path, ended(both))
    assert index.result_lines(path, [second], folder(word()), indexes=indexes(files)) == [raw(both)]


def test_control_an_id_no_result_holds_finds_nothing() -> None:
    files, path = FakeFiles(), transcript()
    files.write_text(path, ended(result_line(word())))
    assert index.result_lines(path, [word()], folder(word()), indexes=indexes(files)) == []


def test_must_return_nothing_for_a_result_entry_naming_another_line() -> None:
    files, path, root, wanted = FakeFiles(), transcript(), folder(word()), word()
    first = result_line(wanted)
    files.write_text(path, ended(first, result_line(word())))
    given = indexes(files)
    index.result_lines(path, [wanted], root, indexes=given)
    moved = {index.LINES: [[len(raw(first)), [wanted]]]}
    rewrite_index(files, root, path, index.RESULTS_KIND, saved_index(files, root, path, index.RESULTS_KIND) | moved)
    assert index.result_lines(path, [wanted], root, indexes=dataclasses.replace(given, memo={})) == []


def test_control_asking_for_only_absent_or_blank_ids_finds_nothing() -> None:
    files, path, blank = FakeFiles(), transcript(), generated.blank()
    files.write_text(path, ended(result_line(blank)))
    assert index.result_entries(path, [None, blank], folder(word()), indexes=indexes(files)) == []


def test_must_read_a_missing_transcript_as_no_lines() -> None:
    assert index.candidate_lines(transcript(), [word().encode()], folder(word()), indexes=indexes(FakeFiles())) == []


def test_must_read_no_transcript_path_as_no_lines() -> None:
    assert index.candidate_lines(None, [word().encode()], folder(word()), indexes=indexes(FakeFiles())) == []


def test_must_answer_every_read_from_one_load_while_nothing_changed() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    files.write_text(path, ended(json_line(needle)))
    given = indexes(files)
    first = index.candidate_lines(path, [needle.encode()], root, indexes=given)
    files.loads.clear()
    again = index.candidate_lines(path, [needle.encode()], root, indexes=given)
    assert [again, files.loads] == [first, []]


def test_must_load_again_once_the_transcript_grows() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    first, appended = json_line(needle), json_line(needle)
    files.write_text(path, ended(first))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    held = saved_checkpoints(files, root, path, kind)
    files.append_text(path, ended(appended))
    files.loads.clear()
    found = index.candidate_lines(path, [needle.encode()], root, indexes=given)
    assert [found, files.loads] == [[raw(first), raw(appended)], held]


def test_must_read_an_index_changed_on_disk_in_a_new_process() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first = json_line(needle)
    files.write_text(path, ended(first, json_line(needle)))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    rewrite_index(
        files, root, path, kind, saved_index(files, root, path, kind) | {index.LINES: [text_lines.FILE_START]}
    )
    new_process = dataclasses.replace(given, memo={})
    assert index.candidate_lines(path, [needle.encode()], root, indexes=new_process) == [raw(first)]


def test_must_rebuild_an_index_another_producer_wrote() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    foreign = {index.LINES: [text_lines.FILE_START], index.PRODUCER: generated.hex_token()}
    rewrite_index(files, root, path, kind, saved_index(files, root, path, kind) | foreign)
    new_process = dataclasses.replace(given, memo={})
    assert index.candidate_lines(path, [needle.encode()], root, indexes=new_process) == [raw(first), raw(second)]


def test_control_another_kind_is_its_own_index() -> None:
    files, path, root, needle, other = recorded(), transcript(), folder(word()), word(), word()
    files.write_text(path, ended(json.dumps({needle: other})))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], root, indexes=given)
    files.loads.clear()
    index.candidate_lines(path, [other.encode()], root, indexes=given)
    other_kind = index.needles_kind(index.as_groups([other.encode()]))
    assert (files.loads, bool(saved_checkpoints(files, root, path, other_kind))) == ([], True)


def test_control_an_unchanged_index_is_never_saved_again() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    files.write_text(path, ended(json_line(needle)))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], root, indexes=given)
    files.saves.clear()
    index.candidate_lines(path, [needle.encode()], root, indexes=dataclasses.replace(given, memo={}))
    assert files.saves == []


def test_control_no_cache_root_remembers_nothing() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    files.write_text(path, ended(json_line(needle)))
    given = indexes(files)
    index.candidate_lines(path, [needle.encode()], None, indexes=given)
    assert [given.memo, files.file_paths()] == [{}, {path}]


def test_must_digest_the_same_select_code_alike_and_another_apart() -> None:
    source = generated.hex_token()
    kept = index.producer_digest(index.offset_and_ids, source)
    again = index.producer_digest(index.offset_and_ids, source)
    other = index.producer_digest(index.offset_of_match(index.as_groups([word().encode()])), source)
    assert [kept == again, kept == other] == [True, False]


def test_must_digest_another_source_apart() -> None:
    first = index.producer_digest(index.offset_and_ids, generated.hex_token())
    assert first != index.producer_digest(index.offset_and_ids, generated.hex_token())


def test_must_parse_only_lines_holding_a_json_object() -> None:
    record = {word(): word()}
    lines = json.dumps(record).encode(), word().encode(), json.dumps([word()]).encode()
    assert index.parsed(lines) == [record]


def test_must_place_each_chained_entry_by_its_transcript_and_offset() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second))
    found = index.chained_entries(path, [needle.encode()], None, indexes=indexes(files))
    assert found == [
        ((index.FIRST_IN_CHAIN, text_lines.FILE_START), raw(first)),
        ((index.FIRST_IN_CHAIN, len(raw(first))), raw(second)),
    ]


def test_must_read_candidate_records_as_parsed_objects() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    record = {word(): needle}
    files.write_text(path, ended(json.dumps(record)))
    assert index.candidate_records(path, [needle.encode()], None, indexes=indexes(files)) == [record]


def test_must_read_result_records_as_parsed_objects() -> None:
    files, path, wanted = FakeFiles(), transcript(), word()
    line = result_line(wanted)
    files.write_text(path, ended(line))
    assert index.result_records(path, [wanted], None, indexes=indexes(files)) == [json.loads(line)]


@dataclasses.dataclass(frozen=True)
class Backward:
    data: bytes
    groups: index.Groups
    older: int
    newest: int


def backward() -> Backward:
    needle, fillers = word(), [json_line(word()) for _ in range(generated.count())]
    older, newest = json_line(needle), json_line(needle)
    head = ended(*fillers, older, *fillers).encode()
    data = head + ended(newest, *fillers).encode()
    return Backward(data, index.as_groups([needle.encode()]), len(ended(*fillers).encode()), len(head))


def last(found: Backward, accept: Any) -> int | None:
    return index.last_line(io.BytesIO(found.data), len(found.data), found.groups, accept, generated.count())


def test_must_find_the_newest_qualifying_line_reading_back_across_chunks_shorter_than_a_line() -> None:
    found = backward()
    assert last(found, bool) == found.newest


def test_must_pass_over_a_newest_line_its_caller_rejects_to_the_one_before() -> None:
    found = backward()
    newest_line, _, _ = found.data[found.newest :].partition(index.LF)
    assert last(found, lambda line: not line.startswith(newest_line)) == found.older


def test_must_find_the_qualifying_line_one_back_from_the_newest_when_asked_for_the_second() -> None:
    found = backward()
    data = io.BytesIO(found.data)
    second = index.NEWEST + index.NEWEST
    assert index.last_line(data, len(found.data), found.groups, bool, generated.count(), second) == found.older


def test_control_no_qualifying_line_finds_nothing() -> None:
    assert last(backward(), operator.not_) is None


def test_control_a_last_line_with_no_end_is_never_found() -> None:
    found = backward()
    newest_line, _, _ = found.data[found.newest :].partition(index.LF)
    partial = dataclasses.replace(found, data=found.data[: found.newest] + newest_line)
    assert last(partial, bool) == found.older
