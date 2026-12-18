import contextlib
import dataclasses
import io
import json
import operator
from collections.abc import Iterator
from typing import Any, BinaryIO

import pytest

from harness.hooks import checkpoints
from harness.hooks import transcript_index as index
from harness.shared import claude_code_protocol as protocol
from harness.shared import code_digest, json_fields, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RecordedFiles, fake_adapters
from tests.words import folder, word

CHUNK = index.CHECK_BYTES + generated.count()


def recorded() -> RecordedFiles:
    return RecordedFiles(CHUNK)


def indexes(files: FakeFiles) -> index.Indexes:
    return index.Indexes(files=files, memo={}, root=None, chunk_bytes=CHUNK)


def transcript() -> str:
    return folder(word(), word() + protocol.TRANSCRIPT_SUFFIX)


def json_line(value: str) -> str:
    return json.dumps({word(): value})


def ended(*lines: str) -> str:
    return text_lines.LINE_END.join(lines) + text_lines.LINE_END


def raw(line: str) -> bytes:
    return (line + text_lines.LINE_END).encode()


def candidate_lines(
    path: str | None, needles: index.Needles, cache_root: str | None, *, indexes: index.Indexes
) -> Iterator[bytes]:
    return (line for _, line in index.candidate_entries(path, needles, cache_root, indexes=indexes))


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
    found = list(candidate_lines(path, [needle.encode()], folder(word()), indexes=indexes(files)))
    assert found == [raw(first), raw(second)]


def bookkeeping_line(value: str) -> str:
    record = {protocol.TYPE: protocol.DATA_FLOW_RECORDS, word(): value}
    return json.dumps(record, separators=json_fields.COMPACT_SEPARATORS)


def test_must_skip_a_bookkeeping_line_that_holds_the_needle() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    wanted = json_line(needle)
    files.write_text(path, ended(bookkeeping_line(needle), wanted))
    found = list(candidate_lines(path, [needle.encode()], folder(word()), indexes=indexes(files)))
    assert found == [raw(wanted)]


def test_must_skip_a_bookkeeping_line_a_saved_index_lists() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    wanted = json_line(needle)
    files.write_text(path, ended(bookkeeping_line(needle), wanted))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    saved = saved_index(files, root, path, kind)
    listed = {index.LINES: [text_lines.FILE_START, *saved[index.LINES]]}
    rewrite_index(files, root, path, kind, saved | listed)
    new_process = dataclasses.replace(given, memo={})
    assert list(candidate_lines(path, [needle.encode()], root, indexes=new_process)) == [raw(wanted)]


def test_control_a_line_quoting_the_bookkeeping_type_past_its_start_is_found() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    quoting = json.dumps(
        {word(): needle, protocol.TYPE: protocol.DATA_FLOW_RECORDS}, separators=json_fields.COMPACT_SEPARATORS
    )
    files.write_text(path, ended(quoting))
    found = list(candidate_lines(path, [needle.encode()], folder(word()), indexes=indexes(files)))
    assert found == [raw(quoting)]


def test_must_find_a_line_only_when_it_holds_every_part_of_an_all_of_needle() -> None:
    files, path, part, other = FakeFiles(), transcript(), word(), word()
    wanted = json.dumps({part: other})
    files.write_text(path, ended(json_line(part), wanted, json_line(other)))
    found = list(candidate_lines(path, [(part.encode(), other.encode())], folder(word()), indexes=indexes(files)))
    assert found == [raw(wanted)]


def test_must_lose_no_line_across_chunk_boundaries() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    first, second, third = json_line(needle), json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second, third))
    smallest = dataclasses.replace(indexes(files), chunk_bytes=generated.positive_below(len(raw(first))))
    assert list(candidate_lines(path, [needle.encode()], None, indexes=smallest)) == [
        raw(first),
        raw(second),
        raw(third),
    ]


def test_must_scan_nothing_of_an_unchanged_transcript() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    files.write_text(path, ended(json_line(needle), json_line(word())))
    given = indexes(files)
    first = list(candidate_lines(path, [needle.encode()], root, indexes=given))
    files.chunks.clear()
    again = list(candidate_lines(path, [needle.encode()], root, indexes=given))
    assert (again, [bool(chunk) for chunk in files.chunks]) == (first, [False])


def test_must_find_an_appended_line_once_and_wait_for_a_half_written_one() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first, second, third = json_line(needle), json_line(needle), json_line(needle)
    files.write_text(path, ended(first))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    last = picks.last(third)
    files.append_text(path, ended(second) + third.removesuffix(last))
    waiting = list(candidate_lines(path, [needle.encode()], root, indexes=given))
    files.append_text(path, last + text_lines.LINE_END)
    whole = list(candidate_lines(path, [needle.encode()], root, indexes=given))
    assert [waiting, whole] == [[raw(first), raw(second)], [raw(first), raw(second), raw(third)]]


def test_must_scan_a_file_rewritten_past_its_head_from_the_start() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    head = json_line(word() * index.CHECK_BYTES)
    files.write_text(path, ended(head, json_line(needle)))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    rewritten = json_line(needle)
    files.write_text(path, ended(head, json_line(word()), rewritten))
    files.chunks.clear()
    found = list(candidate_lines(path, [needle.encode()], root, indexes=given))
    assert [found, b"".join(files.chunks)] == [[raw(rewritten)], files.read_bytes(path)]


def test_must_ignore_a_tampered_offset_into_the_middle_of_a_line() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    inside = len(raw(first)) + generated.positive_below(len(raw(second)))
    saved = saved_index(files, root, path, kind) | {index.LINES: [inside]}
    rewrite_index(files, root, path, kind, saved)
    assert list(candidate_lines(path, [needle.encode()], root, indexes=dataclasses.replace(given, memo={}))) == []


def test_must_return_nothing_for_an_index_naming_a_line_without_the_needle() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first = json_line(needle)
    files.write_text(path, ended(first, json_line(word())))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    rewrite_index(files, root, path, kind, saved_index(files, root, path, kind) | {index.LINES: [len(raw(first))]})
    assert list(candidate_lines(path, [needle.encode()], root, indexes=dataclasses.replace(given, memo={}))) == []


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
    assert list(candidate_lines(transcript(), [word().encode()], folder(word()), indexes=indexes(FakeFiles()))) == []


def test_must_read_no_transcript_path_as_no_lines() -> None:
    assert list(candidate_lines(None, [word().encode()], folder(word()), indexes=indexes(FakeFiles()))) == []


def test_must_answer_every_read_from_one_load_while_nothing_changed() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    files.write_text(path, ended(json_line(needle)))
    given = indexes(files)
    first = list(candidate_lines(path, [needle.encode()], root, indexes=given))
    files.loads.clear()
    again = list(candidate_lines(path, [needle.encode()], root, indexes=given))
    assert [again, files.loads] == [first, []]


def test_must_load_again_once_the_transcript_grows() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    first, appended = json_line(needle), json_line(needle)
    files.write_text(path, ended(first))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    held = saved_checkpoints(files, root, path, kind)
    files.append_text(path, ended(appended))
    files.loads.clear()
    found = list(candidate_lines(path, [needle.encode()], root, indexes=given))
    assert [found, files.loads] == [[raw(first), raw(appended)], held]


def test_must_read_an_index_changed_on_disk_in_a_new_process() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first = json_line(needle)
    files.write_text(path, ended(first, json_line(needle)))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    rewrite_index(
        files, root, path, kind, saved_index(files, root, path, kind) | {index.LINES: [text_lines.FILE_START]}
    )
    new_process = dataclasses.replace(given, memo={})
    assert list(candidate_lines(path, [needle.encode()], root, indexes=new_process)) == [raw(first)]


def test_must_build_again_an_index_another_code_wrote() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    rewrite_index(
        files, root, path, kind, saved_index(files, root, path, kind) | {index.LINES: [text_lines.FILE_START]}
    )
    other_code = dataclasses.replace(given, memo={}, producer=word())
    assert list(candidate_lines(path, [needle.encode()], root, indexes=other_code)) == [raw(first), raw(second)]


def remembered_first_line_only(path: str, root: str, needle: str, given: index.Indexes) -> None:
    candidate_lines(path, [needle.encode()], root, indexes=given)
    for _stamp, saved in given.memo.values():
        saved[index.LINES] = [text_lines.FILE_START]


def test_must_not_reuse_a_remembered_index_another_code_built() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second))
    given = indexes(files)
    remembered_first_line_only(path, root, needle, given)
    other_code = dataclasses.replace(given, producer=word())
    assert list(candidate_lines(path, [needle.encode()], root, indexes=other_code)) == [raw(first), raw(second)]


def test_control_a_remembered_index_of_the_same_code_is_reused() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first = json_line(needle)
    files.write_text(path, ended(first, json_line(needle)))
    given = indexes(files)
    remembered_first_line_only(path, root, needle, given)
    assert list(candidate_lines(path, [needle.encode()], root, indexes=given)) == [raw(first)]


def test_must_keep_each_needle_group_in_its_own_index() -> None:
    files, path, root, needle, other = FakeFiles(), transcript(), folder(word()), word(), word()
    first = json_line(needle)
    files.write_text(path, ended(first, json_line(other)))
    candidate_lines(path, [needle.encode(), other.encode()], root, indexes=indexes(files))
    kinds = [index.needles_kind(index.as_groups([value.encode()])) for value in (needle, other)]
    held = [saved_index(files, root, path, kind)[index.LINES] for kind in kinds]
    assert held == [[text_lines.FILE_START], [len(raw(first))]]


def test_must_read_a_line_two_groups_match_once_in_file_order() -> None:
    files, path, needle, other = FakeFiles(), transcript(), word(), word()
    before, both, after = json_line(other), json.dumps({needle: other}), json_line(needle)
    files.write_text(path, ended(before, both, after))
    found = list(candidate_lines(path, [needle.encode(), other.encode()], folder(word()), indexes=indexes(files)))
    assert found == [raw(before), raw(both), raw(after)]


def test_must_add_a_new_group_without_listing_a_held_group_line_twice() -> None:
    files, path, root, needle, other = FakeFiles(), transcript(), folder(word()), word(), word()
    first, later, third = json_line(needle), json_line(needle), json_line(other)
    files.write_text(path, ended(first))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    files.append_text(path, ended(later, third))
    found = list(candidate_lines(path, [needle.encode(), other.encode()], root, indexes=given))
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    held = saved_index(files, root, path, kind)[index.LINES]
    assert (found, held) == ([raw(first), raw(later), raw(third)], [text_lines.FILE_START, len(raw(first))])


class CutOff(OSError):
    pass


class CutHandle(io.BytesIO):
    def __init__(self, data: bytes, allowed: int) -> None:
        super().__init__(data)
        self.allowed = allowed

    def read(self, size: int | None = None) -> bytes:
        chunk = super().read(size)
        self.allowed -= len(chunk)
        if self.allowed < text_lines.FILE_START:
            raise CutOff(self.allowed)
        return chunk


class CutFiles(FakeFiles):
    def __init__(self, allowed: int) -> None:
        super().__init__()
        self.allowed = allowed

    def handle(self, data: bytes) -> BinaryIO:
        return CutHandle(data, self.allowed)


def cut_after_one_chunk(checkpoint_bytes: int) -> list[int]:
    head_and_tail_checks = index.CHECK_BYTES + index.CHECK_BYTES
    files, path, root, needle = CutFiles(CHUNK + head_and_tail_checks), transcript(), folder(word()), word()
    files.write_text(path, ended(*[json_line(needle) for _ in range(CHUNK)]))
    given = dataclasses.replace(indexes(files), checkpoint_bytes=checkpoint_bytes)
    needles = [needle.encode()]
    with pytest.raises(CutOff):
        candidate_lines(path, needles, root, indexes=given)
    saved = saved_checkpoints(files, root, path, index.needles_kind(index.as_groups([needle.encode()])))
    return [json.loads(files.stored(name))[index.OFFSET] for name in saved]


def test_must_find_every_line_once_when_a_pass_checkpoints_between_chunks() -> None:
    files, path, root, needle = FakeFiles(), transcript(), folder(word()), word()
    first, second, third = json_line(needle), json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second, third))
    split_line = len(raw(first)) + index.LF_LENGTH
    every_chunk = dataclasses.replace(indexes(files), chunk_bytes=split_line, checkpoint_bytes=index.LF_LENGTH)
    found = list(candidate_lines(path, [needle.encode()], root, indexes=every_chunk))
    assert found == [raw(first), raw(second), raw(third)]


def test_must_keep_what_a_pass_cut_off_partway_already_scanned_up_to_no_further_than_it_read() -> None:
    newest, *_ = cut_after_one_chunk(index.LF_LENGTH)
    assert text_lines.FILE_START < newest <= CHUNK


def test_control_a_pass_cut_off_before_its_first_checkpoint_keeps_nothing() -> None:
    assert cut_after_one_chunk(index.INDEX_CHECKPOINT_BYTES) == []


def asked_then_landed(checkpoint_bytes: int) -> tuple[str, str]:
    files, path, root, needle, other = FakeFiles(), transcript(), folder(word()), word(), word()
    files.write_text(path, ended(json_line(needle), json_line(other)))
    given = dataclasses.replace(indexes(files), checkpoint_bytes=checkpoint_bytes)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    landed = dataclasses.replace(given, memo={}, producer=word())
    candidate_lines(path, [other.encode()], root, indexes=landed)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    return saved_index(files, root, path, kind)[index.PRODUCER], landed.producer


def test_must_rebuild_every_group_a_reader_asked_for_in_one_far_pass() -> None:
    held, landed = asked_then_landed(index.LF_LENGTH)
    assert held == landed


def test_control_a_near_pass_builds_only_the_groups_it_was_asked_for() -> None:
    held, landed = asked_then_landed(index.INDEX_CHECKPOINT_BYTES)
    assert held != landed


def asked_across_two_landings(asked_again: bool) -> tuple[bool, bool]:
    files, path, root, needle, other = FakeFiles(), transcript(), folder(word()), word(), word()
    files.write_text(path, ended(json_line(needle), json_line(other)))
    given = dataclasses.replace(indexes(files), checkpoint_bytes=index.LF_LENGTH)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    second = dataclasses.replace(given, memo={}, producer=word())
    again = [needle.encode()] if asked_again else []
    candidate_lines(path, [other.encode(), *again], root, indexes=second)
    third = dataclasses.replace(given, memo={}, producer=word())
    candidate_lines(path, [other.encode()], root, indexes=third)
    kind = index.needles_kind(index.as_groups([needle.encode()]))
    rebuilt = saved_index(files, root, path, kind)[index.PRODUCER] == third.producer
    manifest = saved_index(files, root, path, index.GROUPS_KIND)
    return rebuilt, [needle] in [*manifest[index.GROUPS], *manifest[index.CARRIED]]


def test_must_drop_a_group_no_reader_asked_for_since_the_last_landing_from_the_manifest() -> None:
    assert asked_across_two_landings(asked_again=False) == (False, False)


def test_control_a_group_asked_for_again_after_a_landing_is_rebuilt_and_kept_at_the_next() -> None:
    assert asked_across_two_landings(asked_again=True) == (True, True)


def test_must_not_read_a_saved_true_as_a_line_offset() -> None:
    assert index.is_offset(True) is False


def test_control_a_saved_count_is_a_line_offset() -> None:
    assert index.is_offset(generated.count()) is True


def test_must_key_the_live_indexes_by_the_index_code() -> None:
    adapters = fake_adapters()
    expected = code_digest.code_key(index.INDEX_CODE, adapters.module_digest)
    assert index.process_indexes(adapters).producer == expected


def test_control_another_kind_is_its_own_index() -> None:
    files, path, root, needle, other = recorded(), transcript(), folder(word()), word(), word()
    files.write_text(path, ended(json.dumps({needle: other})))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    files.loads.clear()
    candidate_lines(path, [other.encode()], root, indexes=given)
    other_kind = index.needles_kind(index.as_groups([other.encode()]))
    assert (files.loads, bool(saved_checkpoints(files, root, path, other_kind))) == ([], True)


def test_control_an_unchanged_index_is_never_saved_again() -> None:
    files, path, root, needle = recorded(), transcript(), folder(word()), word()
    files.write_text(path, ended(json_line(needle)))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], root, indexes=given)
    files.saves.clear()
    candidate_lines(path, [needle.encode()], root, indexes=dataclasses.replace(given, memo={}))
    assert files.saves == []


def test_control_no_cache_root_remembers_nothing() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    files.write_text(path, ended(json_line(needle)))
    given = indexes(files)
    candidate_lines(path, [needle.encode()], None, indexes=given)
    assert [given.memo, files.file_paths()] == [{}, {path}]


def test_must_parse_only_lines_holding_a_json_object() -> None:
    record = {word(): word()}
    lines = json.dumps(record).encode(), word().encode(), json.dumps([word()]).encode()
    assert list(index.parsed(lines)) == [record]


def test_must_place_each_chained_entry_by_its_transcript_and_offset() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second))
    found = list(index.chained_entries(path, [needle.encode()], None, indexes=indexes(files)))
    assert found == [
        ((index.FIRST_IN_CHAIN, text_lines.FILE_START), raw(first)),
        ((index.FIRST_IN_CHAIN, len(raw(first))), raw(second)),
    ]


def test_must_yield_only_the_indexed_lines_at_or_past_the_offset_asked() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second))
    found = index.indexed_entries(path, index.as_groups([needle.encode()]), None, indexes=indexes(files))
    assert found is not None
    assert list(found.entries(len(raw(first)))) == [(len(raw(first)), raw(second))]


def test_control_the_indexed_lines_from_the_start_are_every_match() -> None:
    files, path, needle = FakeFiles(), transcript(), word()
    first, second = json_line(needle), json_line(needle)
    files.write_text(path, ended(first, second))
    found = index.indexed_entries(path, index.as_groups([needle.encode()]), None, indexes=indexes(files))
    assert found is not None
    assert list(found.entries()) == [(text_lines.FILE_START, raw(first)), (len(raw(first)), raw(second))]


class ClosingFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.handles: list[BinaryIO] = []

    @contextlib.contextmanager
    def opened(self, path: str) -> Iterator[tuple[BinaryIO, int, int]]:
        with super().opened(path) as (handle, size, modified):
            self.handles.append(handle)
            try:
                yield handle, size, modified
            finally:
                handle.close()


def closing_entries(needle: str) -> tuple[ClosingFiles, index.Indexed]:
    files, path = ClosingFiles(), transcript()
    files.write_text(path, ended(json_line(needle), json_line(needle)))
    found = index.indexed_entries(path, index.as_groups([needle.encode()]), None, indexes=indexes(files))
    assert found is not None
    return files, found


def test_must_close_the_transcript_once_every_indexed_line_is_read() -> None:
    files, found = closing_entries(word())
    list(found.entries())
    assert [handle.closed for handle in files.handles] == [True]


def test_must_close_the_transcript_when_the_read_is_closed() -> None:
    files, found = closing_entries(word())
    found.close()
    assert [handle.closed for handle in files.handles] == [True]


def test_control_the_transcript_stays_open_while_its_lines_are_read() -> None:
    files, found = closing_entries(word())
    lines = found.entries()
    next(lines)
    assert [handle.closed for handle in files.handles] == [False]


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


class CountedOpens(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.opens: list[str] = []

    @contextlib.contextmanager
    def opened(self, path: str) -> Iterator[tuple[BinaryIO, int, int]]:
        self.opens.append(path)
        with super().opened(path) as found:
            yield found


def held_transcript(*lines: str) -> tuple[CountedOpens, str, bytes]:
    files, path = CountedOpens(), transcript()
    files.write_text(path, ended(*lines))
    return files, path, files.read_bytes(path)


def test_must_read_from_an_offset_to_the_end_through_one_open() -> None:
    files, path, data = held_transcript(json_line(word()), json_line(word()))
    offset = generated.number(text_lines.FILE_START, len(data))
    assert (index.bytes_from(path, offset, files), files.opens) == (data[offset:], [path])


def test_must_read_a_byte_range_through_one_open() -> None:
    files, path, data = held_transcript(json_line(word()), json_line(word()))
    begin = generated.number(text_lines.FILE_START, len(data))
    end = begin + generated.number(text_lines.FILE_START, len(data) - begin)
    assert (index.byte_range(path, begin, end, files), files.opens) == (data[begin:end], [path])


def test_must_read_the_lines_from_an_offset_through_one_open() -> None:
    first, second = json_line(word()), json_line(word())
    files, path, _ = held_transcript(first, second)
    found = list(index.lines_from(path, len(raw(first)), files))
    assert (found, files.opens) == ([raw(second)], [path])


def test_control_a_missing_transcript_fails_its_read() -> None:
    path, files = transcript(), FakeFiles()
    with pytest.raises(FileNotFoundError):
        index.bytes_from(path, text_lines.FILE_START, files)
