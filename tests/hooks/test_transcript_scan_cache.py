import dataclasses
import json
from typing import Any, cast

import pytest

from harness.hooks import checkpoints, transcript_index
from harness.hooks import transcript_scan as scan
from harness.shared import claude_code_protocol as protocol
from harness.shared import code_digest, json_fields, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import (
    FakeFiles,
    GrowingFiles,
    ModuleDigests,
    RecordedFiles,
    RefusingFolders,
    fake_adapters,
)
from tests.words import folder, word

GROWS_AT_INDEX_OPEN = (False, True)


class RefusedTexts(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.refused: set[str] = set()

    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        if path in self.refused:
            raise PermissionError(path)
        return super().read_text(path, errors)


def recorded() -> list[BaseException]:
    return []


def transcript() -> str:
    return folder(word(), word() + protocol.TRANSCRIPT_SUFFIX)


def scans(files: FakeFiles, errors: list[BaseException]) -> scan.Scans:
    return scan.Scans(files=files, producer=generated.hex_token(), record=errors.append)


def call_line(name: str, call: str, command: str) -> str:
    block = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call,
        protocol.TOOL_NAME_FIELD: name,
        protocol.TOOL_INPUT_FIELD: {protocol.COMMAND: command},
    }
    return json.dumps({protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [block]}})


def result_line(call: str) -> str:
    block = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: call, protocol.CONTENT: word()}
    return json.dumps({protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [block]}})


def long_shell_line() -> str:
    return call_line(protocol.POWERSHELL, word(), word() * scan.SCAN_HEAD_BYTES)


def ended(*lines: str) -> str:
    return text_lines.LINE_END.join(lines) + text_lines.LINE_END


def saved_scan(path: str, root: str, given: scan.Scans) -> dict[str, Any]:
    found, _ = scan.read_scan(path, root, scans=given)
    scan.save_scan(root, path, found, scans=given)
    return found


def walked(path: str, given: scan.Scans) -> dict[str, Any]:
    found, _ = scan.read_scan(path, folder(word()), scans=given)
    return found


def bookkeeping_copy(line: str) -> str:
    record = {**json.loads(line), protocol.TYPE: protocol.DATA_FLOW_RECORDS}
    return json.dumps(record, separators=json_fields.COMPACT_SEPARATORS)


def scan_parity_transcript(files: FakeFiles) -> str:
    path, call = transcript(), word()
    shell = call_line(protocol.POWERSHELL, call, word())
    files.write_text(path, ended(shell, json.dumps({word(): word()}), bookkeeping_copy(shell), result_line(call)))
    return path


def seeded(given: scan.Scans, files: FakeFiles) -> scan.Scans:
    indexes = transcript_index.Indexes(files=files, memo={}, root=folder(word()))
    return dataclasses.replace(given, indexes=indexes)


def test_must_seed_a_new_scan_from_the_index_to_the_same_state_as_a_whole_read() -> None:
    files = FakeFiles()
    path, whole = scan_parity_transcript(files), scans(files, recorded())
    assert walked(path, seeded(whole, files)) == walked(path, whole)


def test_must_report_a_scan_seeded_to_the_transcript_end_as_advanced_so_it_is_saved() -> None:
    files = FakeFiles()
    path = scan_parity_transcript(files)
    found, advanced = scan.read_scan(path, folder(word()), scans=seeded(scans(files, recorded()), files))
    assert (found[scan.OFFSET], advanced) == (files.size(path), True)


def test_must_seed_a_scan_from_an_index_that_read_past_the_size_the_scan_measured() -> None:
    files = GrowingFiles(ended(result_line(word())), GROWS_AT_INDEX_OPEN)
    path = scan_parity_transcript(files)
    walked(path, seeded(scans(files, recorded()), files))
    assert files.offsets == [files.size(path)]


def test_control_a_scan_reads_the_whole_transcript_when_the_index_ran_past_its_end() -> None:
    files = GrowingFiles(ended(result_line(word())), GROWS_AT_INDEX_OPEN, grows_store=False)
    path = scan_parity_transcript(files)
    walked(path, seeded(scans(files, recorded()), files))
    assert files.offsets == [text_lines.FILE_START]


def test_must_fold_the_index_source_into_the_scan_key() -> None:
    digests = ModuleDigests()
    code_digest.code_key((scan.read_scan,), digests.digest)
    assert transcript_index.__name__ in digests.digests


def test_must_skip_a_bookkeeping_copy_of_a_call_in_a_whole_read() -> None:
    files, errors, path, call = FakeFiles(), recorded(), transcript(), word()
    files.write_text(path, ended(bookkeeping_copy(call_line(protocol.POWERSHELL, call, word()))))
    assert call not in json.dumps(walked(path, scans(files, errors)))


def test_control_the_call_itself_is_read_in_a_whole_read() -> None:
    files, errors, path, call = FakeFiles(), recorded(), transcript(), word()
    files.write_text(path, ended(call_line(protocol.POWERSHELL, call, word())))
    assert call in json.dumps(walked(path, scans(files, errors)))


def test_must_demand_a_cache_root_of_every_read_scan_caller() -> None:
    read_scan = cast(Any, scan.read_scan)
    path = transcript()
    given = scans(FakeFiles(), recorded())
    with pytest.raises(TypeError):
        read_scan(path, scans=given)


def loaded(root: str, path: str, head: str, size: int, given: scan.Scans) -> dict[str, Any] | None:
    return scan.load_scan(root, path, head, size, scans=given)


def test_control_a_transcript_never_scanned_has_no_cache_and_records_no_error() -> None:
    errors: list[BaseException] = []
    given = scans(FakeFiles(), errors)
    assert loaded(folder(word()), transcript(), generated.hex_token(), generated.number(), given) is None
    assert errors == []


def test_must_record_a_cache_that_cannot_be_parsed() -> None:
    files, errors, root, path = FakeFiles(), recorded(), folder(word()), transcript()
    files.write_text(checkpoints.checkpoint_name(scan.scan_cache_file(root, path, files), generated.number()), word())
    assert loaded(root, path, generated.hex_token(), generated.number(), scans(files, errors)) is None
    assert isinstance(errors.pop(), ValueError)
    assert errors == []


def saved_record(producer: str, head: str, offset: int) -> dict[str, Any]:
    return {scan.PRODUCER: producer, scan.HEAD: head, scan.OFFSET: offset}


def test_must_read_a_saved_scan_back() -> None:
    files, errors, root, path, head = FakeFiles(), recorded(), folder(word()), transcript(), generated.hex_token()
    given = scans(files, errors)
    saved = saved_record(given.producer, head, generated.number())
    scan.save_scan(root, path, saved, scans=given)
    assert loaded(root, path, head, saved[scan.OFFSET], given) == saved
    assert errors == []


def test_must_read_a_scan_another_producer_wrote_as_no_cache() -> None:
    files, errors, root, path, head = FakeFiles(), recorded(), folder(word()), transcript(), generated.hex_token()
    offset = generated.number()
    scan.save_scan(root, path, saved_record(generated.hex_token(), head, offset), scans=scans(files, errors))
    assert loaded(root, path, head, offset, scans(files, errors)) is None
    assert errors == []


def test_must_resume_from_an_older_scan_when_the_newest_cannot_be_read() -> None:
    files, errors, root, path, head = RefusedTexts(), recorded(), folder(word()), transcript(), generated.hex_token()
    given = scans(files, errors)
    older = saved_record(given.producer, head, generated.count())
    newer = saved_record(given.producer, head, older[scan.OFFSET] + generated.count())
    scan.save_scan(root, path, older, scans=given)
    scan.save_scan(root, path, newer, scans=given)
    files.refused.add(checkpoints.checkpoint_name(scan.scan_cache_file(root, path, files), newer[scan.OFFSET]))
    assert loaded(root, path, head, newer[scan.OFFSET], given) == older
    assert isinstance(errors.pop(), PermissionError)


def test_must_record_a_scan_that_cannot_be_saved() -> None:
    errors: list[BaseException] = []
    scan.save_scan(folder(word()), transcript(), scan.empty_scan(), scans=scans(RefusingFolders(), errors))
    assert isinstance(errors.pop(), OSError)
    assert errors == []


def test_must_record_a_transcript_that_cannot_be_read_and_read_it_as_an_empty_scan() -> None:
    errors: list[BaseException] = []
    given = scans(FakeFiles(), errors)
    assert scan.read_scan(transcript(), folder(word()), scans=given) == (scan.empty_scan(given.producer), False)
    assert isinstance(errors.pop(), OSError)


def test_must_record_a_line_holding_a_needle_that_does_not_parse() -> None:
    files, errors, path = FakeFiles(), recorded(), transcript()
    files.write_text(path, ended(json.dumps(protocol.TOOL_USE) + word()))
    scan.read_scan(path, folder(word()), scans=scans(files, errors))
    assert isinstance(errors.pop(), ValueError)
    assert errors == []


def test_must_name_its_producer_and_the_bytes_it_consumed() -> None:
    files, errors, path = FakeFiles(), recorded(), transcript()
    files.write_text(path, ended(call_line(protocol.POWERSHELL, word(), word())))
    given = scans(files, errors)
    found, advanced = scan.read_scan(path, folder(word()), scans=given)
    assert [found[scan.PRODUCER], found[scan.OFFSET], advanced] == [given.producer, files.size(path), True]


def test_must_resume_a_cached_scan_from_the_offset_it_reached() -> None:
    files, errors, root, path = RecordedFiles(), recorded(), folder(word()), transcript()
    files.write_text(path, ended(call_line(protocol.POWERSHELL, word(), word())))
    given = scans(files, errors)
    saved_scan(path, root, given)
    _, advanced = scan.read_scan(path, root, scans=given)
    assert [files.offsets, advanced] == [[text_lines.FILE_START, files.size(path)], False]


def test_must_walk_from_the_start_on_a_fresh_read_whatever_the_cache_holds() -> None:
    files, errors, root, path = RecordedFiles(), recorded(), folder(word()), transcript()
    files.write_text(path, ended(call_line(protocol.POWERSHELL, word(), word())))
    given = scans(files, errors)
    saved_scan(path, root, given)
    _, advanced = scan.read_scan(path, root, scans=given, fresh=True)
    assert [files.offsets, advanced] == [[text_lines.FILE_START, text_lines.FILE_START], True]


def test_must_wait_for_a_half_written_line_and_then_match_a_full_walk() -> None:
    files, errors, root, path = RecordedFiles(), recorded(), folder(word()), transcript()
    whole = call_line(protocol.POWERSHELL, word(), word())
    last = picks.last(whole)
    files.write_text(path, ended(long_shell_line()) + whole.removesuffix(last))
    given = scans(files, errors)
    first = saved_scan(path, root, given)
    files.append_text(path, last + text_lines.LINE_END)
    resumed, _ = scan.read_scan(path, root, scans=given)
    full, _ = scan.read_scan(path, folder(word()), scans=given)
    assert [resumed, files.offsets] == [full, [text_lines.FILE_START, first[scan.OFFSET], text_lines.FILE_START]]


def test_control_the_half_written_line_is_not_yet_in_the_scan() -> None:
    files, errors, path, call = FakeFiles(), recorded(), transcript(), word()
    whole = call_line(protocol.POWERSHELL, call, word())
    files.write_text(path, ended(long_shell_line()) + whole.removesuffix(picks.last(whole)))
    found, _ = scan.read_scan(path, folder(word()), scans=scans(files, errors))
    assert call not in found[scan.GATES]


def test_must_walk_a_rewritten_file_from_the_start() -> None:
    files, errors, root, path = RecordedFiles(), recorded(), folder(word()), transcript()
    files.write_text(path, ended(call_line(protocol.POWERSHELL, word(), word())))
    given = scans(files, errors)
    saved_scan(path, root, given)
    files.write_text(path, ended(long_shell_line(), call_line(protocol.POWERSHELL, word(), word())))
    rewritten, _ = scan.read_scan(path, root, scans=given)
    full, _ = scan.read_scan(path, folder(word()), scans=given)
    assert [rewritten, set(files.offsets)] == [full, {text_lines.FILE_START}]


def test_must_walk_a_file_shorter_than_its_cached_offset_from_the_start() -> None:
    files, errors, root, path = RecordedFiles(), recorded(), folder(word()), transcript()
    head = long_shell_line()
    files.write_text(path, ended(head, call_line(protocol.POWERSHELL, word(), word())))
    given = scans(files, errors)
    saved_scan(path, root, given)
    files.write_text(path, ended(head))
    shortened, _ = scan.read_scan(path, root, scans=given)
    full, _ = scan.read_scan(path, folder(word()), scans=given)
    assert [shortened, set(files.offsets)] == [full, {text_lines.FILE_START}]


def test_must_not_keep_the_result_of_a_call_the_scan_does_not_track() -> None:
    files, errors, path, call = FakeFiles(), recorded(), transcript(), word()
    files.write_text(path, ended(call_line(protocol.READ, call, word()), result_line(call)))
    assert walked(path, scans(files, errors))[scan.RESULTS] == {}


def test_must_build_the_live_scans_over_the_handed_adapters() -> None:
    files = FakeFiles()
    adapters = fake_adapters(files)
    built = scan.process_scans(adapters)
    producer = code_digest.code_key(scan.PRODUCER_CODE, adapters.module_digest)
    indexes = transcript_index.process_indexes(adapters)
    assert (built.files, built.producer, built.record, built.indexes) == (files, producer, adapters.record, indexes)


def test_control_the_result_of_a_tracked_shell_call_is_kept() -> None:
    files, errors, path, call = FakeFiles(), recorded(), transcript(), word()
    files.write_text(path, ended(call_line(protocol.POWERSHELL, call, word()), result_line(call)))
    assert call in walked(path, scans(files, errors))[scan.RESULTS]
