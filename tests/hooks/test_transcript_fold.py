import contextlib
import dataclasses
import functools
import io
import itertools
import json
import math
import operator
import os
import re
from collections.abc import Callable, Iterator
from typing import Any, BinaryIO

import pytest

from harness.hooks import checkpoints, transcript_fold, transcript_index
from harness.shared import claude_code_protocol, session_home, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import (
    FakeFiles,
    GrowingFiles,
    RecordedFiles,
    RefusedReads,
    RefusingFolders,
)
from tests.shared.test_process_liveness import State
from tests.words import folder, word

GROWS_AT_INDEX_OPEN = (False, True)
NEEDLE = json.dumps(claude_code_protocol.TOOL_USE).encode()
KEY = word()
FILLER = generated.count()


class StampedFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.replaced: list[str] = []

    def replace(self, source: str, target: str) -> None:
        super().replace(source, target)
        self.replaced.append(target)
        self.stamps[os.path.normpath(target)] = float(len(self.replaced))


def folds(files: FakeFiles, chunk_bytes: int = transcript_index.CHUNK_BYTES) -> transcript_fold.Folds:
    return transcript_fold.Folds(files=files, memo={}, root=folder(word()), chunk_bytes=chunk_bytes)


def transcript() -> str:
    return folder(word(), word() + claude_code_protocol.TRANSCRIPT_SUFFIX)


def marked(value: str) -> dict[str, Any]:
    return {claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE, KEY: value}


def filler() -> dict[str, Any]:
    return {word(): word()}


def text_of(records: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(record) + text_lines.LINE_END for record in records)


def mixed(values: list[str], fillers: int = FILLER) -> list[dict[str, Any]]:
    return [record for value in values for record in [*(filler() for _ in range(fillers)), marked(value)]]


def written(files: FakeFiles, records: list[dict[str, Any]]) -> str:
    path = transcript()
    files.write_text(path, text_of(records))
    return path


def appended(files: FakeFiles, path: str, records: list[dict[str, Any]]) -> None:
    files.write_text(path, files.read_text(path) + text_of(records))


def collect(state: list[str], record: dict[str, Any]) -> list[str]:
    return [*state, record[KEY]]


def words(count: int) -> list[str]:
    return [word() for _ in range(count)]


class Steps:
    def __init__(self) -> None:
        self.lines: list[bytes] = []

    def step(self, state: list[int], line: bytes, _offset: int) -> list[int]:
        self.lines.append(line)
        return [*state, len(line)]


def keys_of(lines: list[bytes]) -> list[str]:
    return [json.loads(line)[KEY] for line in lines]


def saved_states(files: FakeFiles, root: str, path: str, kind: str) -> list[str]:
    return checkpoints.newest_first(transcript_fold.state_file(root, path, kind, files), files)


def forget_states(files: FakeFiles, root: str, path: str, kind: str) -> None:
    for saved in saved_states(files, root, path, kind):
        files.remove(saved)


def planted_state(files: FakeFiles, root: str, path: str, kind: str) -> str:
    return checkpoints.checkpoint_name(transcript_fold.state_file(root, path, kind, files), generated.count())


class RefusedOpens(FakeFiles):
    def __init__(self, refusals: int) -> None:
        super().__init__()
        self.refusals = [PermissionError] * refusals

    @contextlib.contextmanager
    def opened(self, path: str) -> Iterator[tuple[BinaryIO, int, int]]:
        if self.refusals:
            raise self.refusals.pop()(path)
        with super().opened(path) as found:
            yield found


def counted(held: transcript_fold.Folds, path: str, root: str, kind: str) -> Steps:
    steps = Steps()
    transcript_fold.fold_lines(path, kind, list, steps.step, root, folds=held)
    return steps


def bookkeeping() -> str:
    record = {claude_code_protocol.TYPE: claude_code_protocol.DATA_FLOW_RECORDS, word(): marked(word())}
    return json.dumps(record, separators=claude_code_protocol.RECORD_SEPARATORS) + text_lines.LINE_END


def planted(records: list[dict[str, Any]]) -> str:
    return "".join(bookkeeping() + text_of([record]) for record in records) + bookkeeping()


def folded_lines(text: str, groups: transcript_index.Groups | None) -> list[bytes]:
    files, steps = FakeFiles(), Steps()
    path = transcript()
    files.write_text(path, text)
    transcript_fold.fold_lines(path, word(), list, steps.step, folder(word()), folds=folds(files), groups=groups)
    return steps.lines


def head_lines(text: str) -> list[bytes]:
    files, steps = FakeFiles(), Steps()
    path = transcript()
    files.write_text(path, text)
    transcript_fold.fold_head(path, word(), list, steps.step, lambda _state: False, folder(word()), folds=folds(files))
    return steps.lines


@pytest.mark.parametrize("needles", [(NEEDLE,), ()])
def test_must_hand_every_line_step_the_same_lines_with_bookkeeping_lines_planted(needles: tuple[bytes, ...]) -> None:
    records, groups = mixed(words(FILLER)), transcript_index.as_groups(needles)
    assert folded_lines(planted(records), groups) == folded_lines(text_of(records), groups)


def test_must_hand_a_head_fold_the_same_lines_with_bookkeeping_lines_planted() -> None:
    records = mixed(words(FILLER))
    assert head_lines(planted(records)) == head_lines(text_of(records))


def test_control_a_record_naming_the_bookkeeping_type_past_its_first_key_reaches_the_step() -> None:
    record = {KEY: word(), claude_code_protocol.TYPE: claude_code_protocol.DATA_FLOW_RECORDS}
    line = json.dumps(record, separators=claude_code_protocol.RECORD_SEPARATORS) + text_lines.LINE_END
    assert folded_lines(line, None) == [line.encode()]


def test_must_hand_a_needle_fold_only_the_lines_holding_its_needle() -> None:
    files, values, steps = FakeFiles(), words(FILLER), Steps()
    path = written(files, mixed(values))
    groups = transcript_index.as_groups((NEEDLE,))
    transcript_fold.fold_lines(path, word(), list, steps.step, folder(word()), folds=folds(files), groups=groups)
    assert keys_of(steps.lines) == values


def test_control_a_fold_with_no_needles_hands_its_step_every_line() -> None:
    files, records = FakeFiles(), mixed(words(FILLER))
    path = written(files, records)
    steps = counted(folds(files), path, folder(word()), word())
    assert len(steps.lines) == len(records)


def test_must_fold_the_records_holding_its_needle_in_order() -> None:
    files, values = FakeFiles(), words(FILLER)
    path = written(files, mixed(values))
    assert transcript_fold.fold(path, word(), (NEEDLE,), list, collect, folder(word()), folds=folds(files)) == values


def test_must_find_a_needle_line_that_straddles_a_read_chunk() -> None:
    files, values = FakeFiles(), words(FILLER)
    path = written(files, mixed(values))
    held = folds(files, chunk_bytes=len(json.dumps(marked(word()))) // FILLER)
    assert transcript_fold.fold(path, word(), (NEEDLE,), list, collect, folder(word()), folds=held) == values


def test_must_fold_only_the_lines_appended_since_the_saved_state() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, kind)
    added = [filler()]
    appended(files, path, added)
    assert len(counted(folds(files), path, root, kind).lines) == len(added)


def test_control_a_rewritten_transcript_is_folded_again_from_its_first_line() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, kind)
    rewritten = mixed([word()])
    files.write_text(path, text_of(rewritten))
    assert len(counted(folds(files), path, root, kind).lines) == len(rewritten)


class ChangedSteps(Steps):
    def step(self, state: list[int], line: bytes, _offset: int) -> list[int]:
        self.lines.append(line)
        return [*state, len(state)]


def recorded_chunk() -> int:
    return transcript_index.CHECK_BYTES + generated.count()


def appended_bytes(files: RecordedFiles, path: str) -> tuple[int, int]:
    added = [filler()]
    appended(files, path, added)
    files.chunks.clear()
    return len(text_of(added).encode(text_lines.UTF8)), len(added)


def bytes_read(files: RecordedFiles) -> int:
    return sum(len(read) for read in files.chunks)


def test_must_read_only_the_appended_bytes_when_a_fold_step_changed() -> None:
    chunk = recorded_chunk()
    files, root, kind, changed = RecordedFiles(chunk), folder(word()), word(), ChangedSteps()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files, chunk), path, root, kind)
    added = appended_bytes(files, path)
    transcript_fold.fold_lines(path, kind, list, changed.step, root, folds=folds(files, chunk))
    read_and_stepped = bytes_read(files), len(changed.lines)
    assert read_and_stepped == added


def test_control_a_saved_state_the_changed_fold_rejects_is_read_past_the_appended_bytes() -> None:
    chunk = recorded_chunk()
    files, root, kind = RecordedFiles(chunk), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files, chunk), path, root, kind)
    added, _ = appended_bytes(files, path)
    transcript_fold.fold_lines(path, kind, blank_with_key, GrowingKeys().step, root, folds=folds(files, chunk))
    assert bytes_read(files) > added


class GrowingKeys:
    def __init__(self) -> None:
        self.lines: list[bytes] = []

    def step(self, state: dict[str, int], line: bytes, _offset: int) -> dict[str, int]:
        self.lines.append(line)
        return {**state, line.decode(): len(line)}


def blank_with_key() -> dict[str, int]:
    return {KEY: FILLER}


def test_must_resume_a_fold_whose_state_gains_a_key_per_line() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    transcript_fold.fold_lines(path, kind, dict, GrowingKeys().step, root, folds=folds(files))
    added, again = [filler()], GrowingKeys()
    appended(files, path, added)
    transcript_fold.fold_lines(path, kind, dict, again.step, root, folds=folds(files))
    assert len(again.lines) == len(added)


def test_control_a_saved_state_missing_a_key_its_initial_state_holds_is_folded_again_from_the_first_line() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(FILLER))
    path, again = written(files, records), GrowingKeys()
    transcript_fold.fold_lines(path, kind, dict, GrowingKeys().step, root, folds=folds(files))
    transcript_fold.fold_lines(path, kind, blank_with_key, again.step, root, folds=folds(files))
    assert len(again.lines) == len(records)


def test_control_a_saved_state_of_another_container_is_folded_again_from_the_first_line() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(FILLER))
    path, again = written(files, records), GrowingKeys()
    counted(folds(files), path, root, kind)
    transcript_fold.fold_lines(path, kind, dict, again.step, root, folds=folds(files))
    assert len(again.lines) == len(records)


def test_must_keep_the_states_of_one_kind_folded_over_two_needle_groups_apart() -> None:
    files, root, kind, values = FakeFiles(), folder(word()), word(), words(FILLER)
    path, other = written(files, mixed(values)), transcript_index.as_groups((json.dumps(word()).encode(),))
    transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=folds(files), groups=other)
    assert transcript_fold.fold(path, kind, (NEEDLE,), list, collect, root, folds=folds(files)) == values


def test_must_seed_nothing_on_a_second_call_of_the_same_kind() -> None:
    files, root, kind, groups = FakeFiles(), folder(word()), word(), transcript_index.as_groups((NEEDLE,))
    path, lines = written(files, mixed(words(FILLER))), list[str]()
    held = dataclasses.replace(folds(files), index_root=folder(word()), log=lines.append)
    transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held, groups=groups)
    appended(files, path, [filler()])
    again = dataclasses.replace(held, memo={})
    transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=again, groups=groups)
    first, second = (transcript_fold.fold_log_line(line) for line in lines)
    assert (first.outcome, second.outcome) == (transcript_fold.SEEDED, transcript_fold.RESUMED)


def test_must_return_the_held_state_while_the_transcript_is_unchanged() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    held = folds(files)
    first = transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held)
    forget_states(files, root, path, kind)
    assert transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held) == first


def test_control_a_new_process_with_no_saved_state_folds_from_the_first_line() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(FILLER))
    path = written(files, records)
    counted(folds(files), path, root, kind)
    forget_states(files, root, path, kind)
    assert len(counted(folds(files), path, root, kind).lines) == len(records)


def test_control_an_unreadable_saved_state_is_folded_again_from_the_first_line() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(FILLER))
    path = written(files, records)
    files.write_text(planted_state(files, root, path, kind), word())
    assert len(counted(folds(files), path, root, kind).lines) == len(records)


def test_must_still_return_the_fold_when_its_state_cannot_be_saved() -> None:
    files, values = RefusingFolders(), words(FILLER)
    path = written(files, mixed(values))
    assert transcript_fold.fold(path, word(), (NEEDLE,), list, collect, folder(word()), folds=folds(files)) == values


def test_control_no_transcript_folds_to_the_initial_state() -> None:
    files = FakeFiles()
    assert transcript_fold.fold(None, word(), (NEEDLE,), list, collect, folder(word()), folds=folds(files)) == []


def test_control_a_missing_transcript_folds_to_the_initial_state() -> None:
    files = FakeFiles()
    path = transcript()
    assert transcript_fold.fold(path, word(), (NEEDLE,), list, collect, folder(word()), folds=folds(files)) == []


@dataclasses.dataclass(frozen=True)
class Grown:
    path: str
    every: list[dict[str, Any]]
    since_older: list[dict[str, Any]]


def appended_twice(files: FakeFiles, root: str, kind: str) -> Grown:
    records = mixed(words(FILLER))
    path = written(files, records)
    counted(folds(files), path, root, kind)
    first = [filler()]
    appended(files, path, first)
    counted(folds(files), path, root, kind)
    second = [filler()]
    appended(files, path, second)
    return Grown(path=path, every=[*records, *first, *second], since_older=[*first, *second])


def test_must_resume_from_an_older_checkpoint_when_the_newest_cannot_be_read() -> None:
    files, root, kind = RefusedReads(), folder(word()), word()
    grown = appended_twice(files, root, kind)
    newest, *_ = saved_states(files, root, grown.path, kind)
    files.refused.add(newest)
    assert len(counted(folds(files), grown.path, root, kind).lines) == len(grown.since_older)


def test_control_with_every_checkpoint_unreadable_the_fold_starts_from_the_first_line() -> None:
    files, root, kind = RefusedReads(), folder(word()), word()
    grown = appended_twice(files, root, kind)
    files.refused.update(saved_states(files, root, grown.path, kind))
    assert len(counted(folds(files), grown.path, root, kind).lines) == len(grown.every)


def test_must_fold_only_appended_lines_after_a_rewrite_left_checkpoints_past_its_end() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, kind)
    files.write_text(path, text_of([filler()]))
    counted(folds(files), path, root, kind)
    added = [filler()]
    appended(files, path, added)
    assert len(counted(folds(files), path, root, kind).lines) == len(added)


def test_must_fold_a_new_kind_from_the_needle_index_without_reading_the_transcript() -> None:
    chunk = transcript_index.CHECK_BYTES + generated.count()
    files, root, kind, values = RecordedFiles(chunk), folder(word()), word(), words(FILLER)
    path = written(files, mixed(values))
    held = dataclasses.replace(folds(files, chunk), index_root=folder(word()))
    transcript_fold.fold(path, kind, (NEEDLE,), list, collect, root, folds=held)
    files.chunks.clear()
    found = transcript_fold.fold(path, word(), (NEEDLE,), list, collect, root, folds=held)
    assert (found, any(files.chunks)) == (values, False)


class LinkedFiles(FakeFiles):
    def __init__(self, linked: str, resolved: str) -> None:
        super().__init__()
        self.targets = {linked: resolved}

    def real_path(self, path: str) -> str:
        return os.path.normpath(self.targets.get(path, path))


def test_must_resume_a_transcript_reached_through_a_link_from_the_checkpoint_its_target_saved() -> None:
    root, kind, name = folder(word()), word(), word() + claude_code_protocol.TRANSCRIPT_SUFFIX
    linked, resolved = os.path.join(folder(word()), name), os.path.join(folder(word()), name)
    files, text = LinkedFiles(linked, resolved), text_of(mixed(words(FILLER)))
    files.write_text(linked, text)
    files.write_text(resolved, text)
    counted(folds(files), linked, root, kind)
    assert counted(folds(files), resolved, root, kind).lines == []


class Interrupted(Exception):
    pass


class InterruptedCollect:
    def __init__(self, after: int | None = None) -> None:
        self.after = after
        self.taken: list[str] = []

    def step(self, state: list[str], record: dict[str, Any]) -> list[str]:
        if len(self.taken) == self.after:
            raise Interrupted
        self.taken.append(record[KEY])
        return collect(state, record)


def test_must_resume_a_seed_killed_partway_from_its_last_checkpoint() -> None:
    every, seeded_before_kill = generated.count(), generated.count()
    interrupt_at = every * seeded_before_kill
    files, root, kind, values = FakeFiles(), folder(word()), word(), words(interrupt_at + generated.count())
    path = written(files, mixed(values))
    held = dataclasses.replace(folds(files), index_root=folder(word()), seed_checkpoint_lines=every)
    transcript_fold.fold(path, kind, (NEEDLE,), list, collect, root, folds=held)
    added, killed, resumed = word(), InterruptedCollect(interrupt_at), InterruptedCollect()
    with pytest.raises(Interrupted):
        transcript_fold.fold(path, added, (NEEDLE,), list, killed.step, root, folds=held)
    found = transcript_fold.fold(
        path, added, (NEEDLE,), list, resumed.step, root, folds=dataclasses.replace(held, memo={})
    )
    assert (found, resumed.taken) == (values, values[interrupt_at:])


def logged_fields(files: FakeFiles, path: str, root: str, kind: str) -> transcript_fold.FoldLogLine:
    lines: list[str] = []
    held = dataclasses.replace(folds(files), log=lines.append)
    transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held)
    (line,) = lines
    return transcript_fold.fold_log_line(line)


def test_must_log_a_resumed_fold_with_the_bytes_it_scanned() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, kind)
    before = len(files.read_bytes(path))
    appended(files, path, [filler()])
    logged = logged_fields(files, path, root, kind)
    added = len(files.read_bytes(path)) - before
    assert [logged.outcome, logged.loaded, logged.scanned] == [transcript_fold.RESUMED, str(before), str(added)]


def test_control_a_fold_with_no_checkpoint_logs_a_fresh_start_over_the_whole_transcript() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    logged = logged_fields(files, path, root, kind)
    whole = str(len(files.read_bytes(path)))
    assert [logged.outcome, logged.loaded, logged.scanned] == [
        transcript_fold.FRESH,
        str(text_lines.FILE_START),
        whole,
    ]


def test_must_log_how_long_seeding_a_fold_from_the_index_took() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    started = float(generated.count())
    took = float(generated.count())
    lines: list[str] = []
    held = dataclasses.replace(
        folds(files), index_root=folder(word()), log=lines.append, clock=iter([started, started + took]).__next__
    )
    transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held, groups=((NEEDLE,),))
    (line,) = lines
    logged = transcript_fold.fold_log_line(line)
    assert (logged.outcome, logged.seeded) == (
        transcript_fold.SEEDED,
        transcript_fold.SEED_SECONDS_FIELD.format(seconds=took),
    )


def outcome_after_growth(files: GrowingFiles) -> str:
    root, kind, lines = folder(word()), word(), list[str]()
    path = written(files, mixed(words(FILLER)))
    held = dataclasses.replace(folds(files), index_root=folder(word()), log=lines.append)
    transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held, groups=((NEEDLE,),))
    (line,) = lines
    return transcript_fold.fold_log_line(line).outcome


def test_must_seed_a_fold_from_an_index_that_read_past_the_size_the_fold_opened_at() -> None:
    assert outcome_after_growth(GrowingFiles(text_of([filler()]), GROWS_AT_INDEX_OPEN)) == transcript_fold.SEEDED


def test_control_a_fold_is_not_seeded_from_an_index_past_the_transcripts_end() -> None:
    files = GrowingFiles(text_of([filler()]), GROWS_AT_INDEX_OPEN, grows_store=False)
    assert outcome_after_growth(files) == transcript_fold.FRESH


def test_control_a_fold_with_nothing_to_seed_logs_no_seed_time() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    *_, seeded, _ = logged_fields(files, path, root, kind)
    assert seeded == transcript_fold.SEED_SECONDS_FIELD.format(seconds=transcript_fold.NO_SEED_SECONDS)


def test_must_log_a_checkpoint_rejected_because_the_transcript_under_it_changed() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, kind)
    files.write_text(path, text_of(mixed(words(FILLER))))
    _, outcome, reasons, *_ = logged_fields(files, path, root, kind)
    assert [outcome, reasons] == [transcript_fold.FRESH, transcript_fold.TRANSCRIPT_CHANGED]


def test_must_log_an_unreadable_checkpoint_and_resume_from_the_one_before_it() -> None:
    files, root, kind = RefusedReads(), folder(word()), word()
    grown = appended_twice(files, root, kind)
    newest, *_ = saved_states(files, root, grown.path, kind)
    files.refused.add(newest)
    _, outcome, reasons, *_ = logged_fields(files, grown.path, root, kind)
    unreadable = transcript_fold.UNREADABLE + transcript_fold.REASON_PART_JOIN + PermissionError.__name__
    assert [outcome, reasons] == [transcript_fold.RESUMED, unreadable]


def rejected_for(saved: object, initial: Callable[[], Any] = list) -> str | None:
    data = word().encode()
    return transcript_fold.rejection(saved, initial, io.BytesIO(data), len(data))


def test_must_reject_a_checkpoint_that_decodes_to_no_object() -> None:
    assert rejected_for(None) == transcript_fold.UNDECODED


def test_must_reject_a_checkpoint_with_no_offset() -> None:
    assert rejected_for({}) == transcript_fold.NO_OFFSET


def test_must_reject_a_checkpoint_with_no_state() -> None:
    assert rejected_for({transcript_fold.OFFSET: text_lines.FILE_START}) == transcript_fold.NO_STATE


def test_must_reject_a_checkpoint_whose_state_is_another_container() -> None:
    saved = {transcript_fold.OFFSET: text_lines.FILE_START, transcript_fold.STATE: {}}
    assert rejected_for(saved) == transcript_fold.OTHER_SHAPE


def test_must_reject_a_checkpoint_whose_state_lacks_a_key_its_initial_state_holds() -> None:
    saved = {transcript_fold.OFFSET: text_lines.FILE_START, transcript_fold.STATE: {}}
    assert rejected_for(saved, blank_with_key) == transcript_fold.OTHER_SHAPE


def test_control_a_checkpoint_whose_state_holds_more_keys_than_its_initial_state_is_accepted() -> None:
    saved = {transcript_fold.OFFSET: text_lines.FILE_START, transcript_fold.STATE: {KEY: FILLER, word(): FILLER}}
    assert rejected_for(saved, blank_with_key) is None


def test_control_a_whole_checkpoint_at_the_first_byte_is_accepted() -> None:
    saved = {transcript_fold.OFFSET: text_lines.FILE_START, transcript_fold.STATE: []}
    assert rejected_for(saved) is None


RESTART_KEY = word()
RESTART_NEEDLE = json.dumps(RESTART_KEY).encode()


def restart_record(value: str) -> dict[str, Any]:
    return {**marked(value), RESTART_KEY: True}


def keyed(state: list[str], line: bytes, _offset: int) -> list[str]:
    return [*state, json.loads(line)[KEY]]


class CountingHandle(io.BytesIO):
    def __init__(self, data: bytes, counts: list[int]) -> None:
        super().__init__(data)
        self.counts = counts

    def read(self, size: int | None = None) -> bytes:
        data = super().read(size)
        self.counts.append(len(data))
        return data


class CountedReads(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.counts: list[int] = []

    def handle(self, data: bytes) -> BinaryIO:
        return CountingHandle(data, self.counts)


@dataclasses.dataclass(frozen=True)
class LongTurn:
    files: CountedReads
    path: str
    before: int
    earlier: list[str]
    turn: list[str]


def long_turn() -> LongTurn:
    files, earlier, turn = CountedReads(), words(FILLER), words(FILLER)
    earlier_records = mixed(earlier, fillers=transcript_index.CHECK_BYTES)
    first, *rest = turn
    path = written(files, [*earlier_records, restart_record(first), *mixed(rest)])
    return LongTurn(files, path, len(text_of(earlier_records)), earlier, turn)


def restart_fold(turn: LongTurn, restart: transcript_fold.Restart | None) -> list[str]:
    turn.files.counts.clear()
    found: list[str] = transcript_fold.fold_lines(
        turn.path,
        word(),
        list,
        keyed,
        folder(word()),
        folds=folds(turn.files, transcript_index.CHECK_BYTES + generated.count()),
        groups=transcript_index.as_groups((NEEDLE,)),
        restart=restart,
    )
    return found


def test_must_start_a_cold_restartable_fold_at_the_newest_restart_line_reading_only_the_tail() -> None:
    turn = long_turn()
    found = restart_fold(turn, transcript_fold.Restart(transcript_index.as_groups((RESTART_NEEDLE,)), bool))
    assert (found, sum(turn.files.counts) < turn.before) == (turn.turn, True)


def test_control_a_cold_fold_without_a_restart_reads_every_earlier_byte() -> None:
    turn = long_turn()
    found = restart_fold(turn, None)
    assert (found, sum(turn.files.counts) >= turn.before) == ([*turn.earlier, *turn.turn], True)


def test_control_a_restart_whose_lines_never_qualify_folds_from_the_first_line() -> None:
    turn = long_turn()
    never = transcript_fold.Restart(transcript_index.as_groups((RESTART_NEEDLE,)), operator.not_)
    assert restart_fold(turn, never) == [*turn.earlier, *turn.turn]


@dataclasses.dataclass(frozen=True)
class WarmTurn:
    found: list[str]
    every: list[str]
    turn: list[str]


type Scope = Callable[[], contextlib.AbstractContextManager[Any]]

WATCHED: Scope = functools.partial(transcript_index.watched, transcript_index.CHECK_BYTES)


def warm_then_long_turn(scope: Scope, opener: Callable[[str], dict[str, Any]]) -> WarmTurn:
    files, root, kind, opening = FakeFiles(), folder(word()), word(), words(FILLER)
    path = written(files, mixed(opening, fillers=transcript_index.CHECK_BYTES))
    restart = transcript_fold.Restart(transcript_index.as_groups((RESTART_NEEDLE,)), bool)
    held = folds(files)
    groups = transcript_index.as_groups((NEEDLE,))
    transcript_fold.fold_lines(path, kind, list, keyed, root, folds=held, groups=groups, restart=restart)
    earlier, turn = words(FILLER), words(FILLER)
    first, *rest = turn
    appended(files, path, [*mixed(earlier, fillers=transcript_index.CHECK_BYTES), opener(first), *mixed(rest)])
    fresh = dataclasses.replace(held, memo={})
    with scope():
        found = transcript_fold.fold_lines(path, kind, list, keyed, root, folds=fresh, groups=groups, restart=restart)
    return WarmTurn(found, [*opening, *earlier, *turn], turn)


def test_must_restart_a_warm_restartable_fold_left_past_its_budget_at_the_newest_restart_line() -> None:
    warm = warm_then_long_turn(WATCHED, restart_record)
    assert warm.found == warm.turn


def test_control_a_warm_restartable_fold_with_no_budget_resumes_through_every_line() -> None:
    warm = warm_then_long_turn(contextlib.nullcontext, restart_record)
    assert warm.found == warm.every


def test_must_resume_a_warm_restartable_fold_left_exactly_its_budget_behind() -> None:
    files, root, kind, opening = FakeFiles(), folder(word()), word(), words(FILLER)
    path = written(files, mixed(opening))
    restart = transcript_fold.Restart(transcript_index.as_groups((RESTART_NEEDLE,)), bool)
    groups = transcript_index.as_groups((NEEDLE,))
    held = folds(files)
    transcript_fold.fold_lines(path, kind, list, keyed, root, folds=held, groups=groups, restart=restart)
    first, *rest = words(FILLER)
    added = [restart_record(first), *mixed(rest)]
    appended(files, path, added)
    with transcript_index.watched(len(text_of(added).encode())):
        found = transcript_fold.fold_lines(
            path, kind, list, keyed, root, folds=dataclasses.replace(held, memo={}), groups=groups, restart=restart
        )
    assert found == [*opening, first, *rest]


def test_must_keep_a_far_behind_warm_fold_from_its_offset_when_no_restart_line_follows_it() -> None:
    warm = warm_then_long_turn(WATCHED, marked)
    assert warm.found[:FILLER] == warm.every[:FILLER]


class ScanKilled(Exception):
    pass


def offsets(state: list[int], _line: bytes, offset: int) -> list[int]:
    return [*state, offset]


def killed_at(limit: int) -> transcript_fold.LineStep:
    def step(state: list[int], line: bytes, offset: int) -> list[int]:
        if offset >= limit:
            raise ScanKilled
        return offsets(state, line, offset)

    return step


@dataclasses.dataclass
class Counted:
    seen: list[int] = dataclasses.field(default_factory=list)

    def step(self, state: list[int], line: bytes, offset: int) -> list[int]:
        self.seen.append(offset)
        return offsets(state, line, offset)


@dataclasses.dataclass(frozen=True)
class Scanned:
    files: FakeFiles
    path: str
    root: str
    kind: str
    starts: list[int]
    owner: str

    def folds(
        self, checkpoint_bytes: int = transcript_fold.SCAN_CHECKPOINT_BYTES, **changes: Any
    ) -> transcript_fold.Folds:
        built = transcript_fold.Folds(
            files=self.files,
            memo={},
            root=self.root,
            chunk_bytes=transcript_index.LF_LENGTH,
            scan_checkpoint_bytes=checkpoint_bytes,
            owner=functools.partial(str, self.owner),
        )
        return dataclasses.replace(built, **changes)

    def state(self) -> str:
        return transcript_fold.state_file(self.root, self.path, self.kind, self.files)

    def lock(self) -> str:
        return transcript_fold.lock_file(self.state())

    def fold(self, step: transcript_fold.LineStep, folds: transcript_fold.Folds) -> list[int]:
        found: list[int] = transcript_fold.fold_lines(self.path, self.kind, list, step, folds=folds)
        return found

    def counted(self) -> Counted:
        counted = Counted()
        self.fold(counted.step, self.folds())
        return counted

    def hold(self, folds: transcript_fold.Folds) -> str:
        lines: list[str] = []
        self.fold(offsets, dataclasses.replace(folds, log=lines.append))
        (line,) = lines
        return transcript_fold.fold_log_line(line).held


class CreateCounted(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.created_paths: list[str] = []

    def create_new(self, path: str) -> None:
        self.created_paths.append(path)
        super().create_new(path)


class LockReadRefusedOnce(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.refusals = [PermissionError]

    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        if path.endswith(transcript_fold.LOCK_SUFFIX) and self.refusals:
            raise self.refusals.pop()(path)
        return super().read_text(path, errors)


def scanned(files: FakeFiles) -> Scanned:
    path = written(files, mixed(words(FILLER)))
    *ended, _ = files.read_bytes(path).splitlines(keepends=True)
    starts = list(itertools.accumulate((len(line) for line in ended), initial=text_lines.FILE_START))
    return Scanned(files, path, folder(word()), word(), starts, word())


def killed(scan: Scanned, checkpoint_bytes: int) -> None:
    *_, last = scan.starts
    step, held = killed_at(last), scan.folds(checkpoint_bytes)
    with pytest.raises(ScanKilled):
        scan.fold(step, held)


def beyond_the_file(scan: Scanned) -> int:
    return scan.files.size(scan.path) + generated.count()


def occupied(scan: Scanned, holder: str | None, age: float) -> float:
    now = float(generated.count()) + transcript_fold.LOCK_STALE_SECONDS + age
    lock = scan.lock()
    scan.files.make_dirs(os.path.dirname(lock))
    if holder is None:
        scan.files.create_new(lock)
    else:
        scan.files.write_text(lock, holder)
    scan.files.stamps[os.path.normpath(lock)] = now - age
    return now


def started_at(created: int | None) -> Callable[[int], State]:
    return lambda pid: State(created=created)


def test_must_own_a_lock_by_pid_and_start_so_a_reused_pid_reads_as_gone() -> None:
    pid, created = generated.count(), generated.number()
    token = transcript_fold.owner_token(pid, started_at(created))
    reused = started_at(created + generated.SMALLEST_POSITIVE)
    assert (transcript_fold.token_runs(token, started_at(created)), transcript_fold.token_runs(token, reused)) == (
        True,
        False,
    )


def test_control_an_owner_with_no_known_start_holds_its_pid_alone_and_runs_while_it_does() -> None:
    pid = generated.count()
    token = transcript_fold.owner_token(pid, started_at(None))
    assert (token, transcript_fold.token_runs(token, started_at(generated.number()))) == (str(pid), True)


def fresh_age() -> float:
    return float(generated.natural_below(int(transcript_fold.LOCK_STALE_SECONDS)))


def runs(_token: str) -> bool:
    return True


def gone(_token: str) -> bool:
    return False


def test_must_resume_a_killed_scan_from_its_last_mid_scan_checkpoint() -> None:
    scan = scanned(FakeFiles())
    killed(scan, transcript_index.LF_LENGTH)
    counted = Counted()
    found = scan.fold(counted.step, scan.folds())
    assert (found, len(counted.seen) < len(scan.starts)) == (scan.starts, True)


def test_must_resume_a_scan_killed_on_a_line_spanning_chunk_edges_from_that_line_once() -> None:
    scan = scanned(FakeFiles())
    _, spanning, *later = scan.starts
    step, held = killed_at(spanning), scan.folds(transcript_index.LF_LENGTH)
    with pytest.raises(ScanKilled):
        scan.fold(step, held)
    counted = Counted()
    found = scan.fold(counted.step, scan.folds())
    assert (found, counted.seen) == (scan.starts, [spanning, *later])


def test_control_a_killed_scan_shorter_than_one_checkpoint_resumes_from_the_first_line() -> None:
    scan = scanned(FakeFiles())
    killed(scan, beyond_the_file(scan))
    assert scan.counted().seen == scan.starts


def test_must_release_the_lock_when_the_scan_raises() -> None:
    scan = scanned(FakeFiles())
    killed(scan, transcript_index.LF_LENGTH)
    assert not scan.files.exists(scan.lock())


def test_must_take_the_lock_for_a_pending_scan_of_one_checkpoint_or_more() -> None:
    files = CreateCounted()
    scan = scanned(files)
    scan.fold(offsets, scan.folds(transcript_index.LF_LENGTH))
    assert files.created_paths == [scan.lock()]


def test_control_a_tail_shorter_than_one_checkpoint_takes_no_lock() -> None:
    files = CreateCounted()
    scan = scanned(files)
    scan.fold(offsets, scan.folds())
    assert files.created_paths == []


def test_must_save_and_release_the_lock_when_it_is_free() -> None:
    scan = scanned(FakeFiles())
    first = scan.fold(offsets, scan.folds(transcript_index.LF_LENGTH))
    assert (first, scan.counted().seen, scan.files.exists(scan.lock())) == (scan.starts, [], False)


def test_must_answer_without_saving_while_a_running_fold_holds_the_lock() -> None:
    scan = scanned(FakeFiles())
    now = occupied(scan, word(), fresh_age())
    found = scan.fold(
        offsets, scan.folds(transcript_index.LF_LENGTH, now=functools.partial(float, now), holder_runs=runs)
    )
    assert (found, scan.files.exists(scan.lock()), scan.counted().seen) == (scan.starts, True, scan.starts)


def test_must_take_over_a_lock_whose_holder_no_longer_runs() -> None:
    scan = scanned(FakeFiles())
    now = occupied(scan, word(), fresh_age())
    found = scan.fold(
        offsets, scan.folds(transcript_index.LF_LENGTH, now=functools.partial(float, now), holder_runs=gone)
    )
    assert (found, scan.files.exists(scan.lock()), scan.counted().seen) == (scan.starts, False, [])


def test_control_an_empty_lock_younger_than_the_stale_limit_is_held() -> None:
    scan = scanned(FakeFiles())
    now = occupied(scan, None, fresh_age())
    found = scan.fold(
        offsets, scan.folds(transcript_index.LF_LENGTH, now=functools.partial(float, now), holder_runs=gone)
    )
    assert (found, scan.files.exists(scan.lock()), scan.counted().seen) == (scan.starts, True, scan.starts)


def test_must_take_over_an_empty_lock_older_than_the_stale_limit() -> None:
    scan = scanned(FakeFiles())
    now = occupied(scan, None, transcript_fold.LOCK_STALE_SECONDS + generated.count())
    found = scan.fold(
        offsets, scan.folds(transcript_index.LF_LENGTH, now=functools.partial(float, now), holder_runs=runs)
    )
    assert (found, scan.files.exists(scan.lock()), scan.counted().seen) == (scan.starts, False, [])


def test_must_leave_a_lock_another_owner_took_when_releasing() -> None:
    scan = scanned(FakeFiles())
    other = word()
    occupied(scan, other, fresh_age())
    transcript_fold.released(scan.state(), scan.owner, scan.folds())
    assert scan.files.read_text(scan.lock()) == other


def test_must_keep_a_lock_another_owner_took_after_it_was_judged_stale() -> None:
    scan = scanned(FakeFiles())
    stale, taken = word(), word()
    occupied(scan, taken, fresh_age())
    transcript_fold.discard_unchanged(scan.lock(), stale, scan.folds())
    assert scan.files.read_text(scan.lock()) == taken


def test_control_a_lock_still_naming_the_holder_judged_stale_is_discarded() -> None:
    scan = scanned(FakeFiles())
    stale = word()
    occupied(scan, stale, fresh_age())
    transcript_fold.discard_unchanged(scan.lock(), stale, scan.folds())
    assert not scan.files.exists(scan.lock())


def test_must_keep_a_running_holder_lock_it_could_not_read_once() -> None:
    scan = scanned(LockReadRefusedOnce())
    holder = word()
    now = occupied(scan, holder, fresh_age())
    held = scan.folds(now=functools.partial(float, now), holder_runs=runs)
    taken = transcript_fold.took_lock(scan.state(), held)
    assert (taken, scan.files.read_text(scan.lock())) == (None, holder)


def test_must_log_a_long_scan_that_took_the_lock_as_locked() -> None:
    scan = scanned(FakeFiles())
    assert scan.hold(scan.folds(transcript_index.LF_LENGTH)) == transcript_fold.LOCKED


def test_control_a_tail_shorter_than_one_checkpoint_logs_unlocked() -> None:
    scan = scanned(FakeFiles())
    assert scan.hold(scan.folds()) == transcript_fold.UNLOCKED


def test_must_log_shared_while_a_running_fold_holds_the_lock() -> None:
    scan = scanned(FakeFiles())
    now = occupied(scan, word(), fresh_age())
    held = scan.folds(transcript_index.LF_LENGTH, now=functools.partial(float, now), holder_runs=runs)
    assert scan.hold(held) == transcript_fold.SHARED


def test_must_fold_through_a_transcript_open_refused_fewer_times_than_its_attempts() -> None:
    files, values = RefusedOpens(refusals=generated.positive_below(transcript_fold.OPEN_ATTEMPTS)), words(FILLER)
    path = written(files, mixed(values))
    assert transcript_fold.fold(path, word(), (NEEDLE,), list, collect, folder(word()), folds=folds(files)) == values


def test_control_a_transcript_open_refused_every_time_is_an_error_never_an_empty_fold() -> None:
    files = RefusedOpens(refusals=transcript_fold.OPEN_ATTEMPTS)
    path = written(files, mixed(words(FILLER)))
    kind, root, held = word(), folder(word()), folds(files)
    with pytest.raises(OSError, match=re.escape(path)):
        transcript_fold.fold(path, kind, (NEEDLE,), list, collect, root, folds=held)


class ListedFiles(StampedFiles):
    def __init__(self) -> None:
        super().__init__()
        self.listed: list[str] = []
        self.stats: list[str] = []

    def list_dir(self, path: str) -> list[str]:
        found = super().list_dir(path)
        self.listed.extend(found)
        return found

    def modified(self, path: str) -> float:
        self.stats.append(path)
        return super().modified(path)


def crowded(files: FakeFiles, root: str, others: int) -> None:
    for _ in range(others):
        files.write_text(checkpoints.key_file(root, word()), word())
        files.write_text(os.path.join(root, word() + session_home.JSON_SUFFIX), word())


def fold_cost(others: int) -> tuple[int, int]:
    files, root, kind = ListedFiles(), folder(word()), word()
    crowded(files, root, others)
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, kind)
    appended(files, path, mixed(words(FILLER)))
    counted(folds(files), path, root, kind)
    return len(files.listed), len(files.stats)


def indexes(files: FakeFiles) -> transcript_index.Indexes:
    return transcript_index.Indexes(files=files, memo={}, root=folder(word()))


def index_cost(others: int) -> tuple[int, int]:
    files, root = ListedFiles(), folder(word())
    crowded(files, root, others)
    path = written(files, mixed(words(FILLER)))
    transcript_index.candidate_entries(path, (NEEDLE,), root, indexes=indexes(files))
    appended(files, path, mixed(words(FILLER)))
    transcript_index.candidate_entries(path, (NEEDLE,), root, indexes=indexes(files))
    return len(files.listed), len(files.stats)


def test_must_cost_a_fold_the_same_however_many_other_cache_files_its_root_holds() -> None:
    assert fold_cost(FILLER) == fold_cost(FILLER * generated.count())


def test_must_cost_an_index_the_same_however_many_other_cache_files_its_root_holds() -> None:
    assert index_cost(FILLER) == index_cost(FILLER * generated.count())


BUDGET_SHARE = (FILLER + FILLER) * FILLER
CHUNK_SHARE = BUDGET_SHARE * generated.count()


def still_behind(_state: object) -> None:
    return None


def budgeted(files: FakeFiles, path: str, root: str) -> transcript_fold.Folds:
    size = len(files.read_bytes(path))
    held = dataclasses.replace(folds(files, size // CHUNK_SHARE), root=root, index_root=folder(word()))
    return dataclasses.replace(held, scan_budget_bytes=size // BUDGET_SHARE)


def line_lengths(records: list[dict[str, Any]]) -> list[int]:
    return [len((json.dumps(record) + text_lines.LINE_END).encode(text_lines.UTF8)) for record in records]


def budgeted_lines(path: str, kind: str, held: transcript_fold.Folds) -> Any:
    fresh = dataclasses.replace(held, memo={})
    return transcript_fold.fold_lines(path, kind, list, Steps().step, held.root, folds=fresh, behind=still_behind)


def test_must_read_a_behind_fold_once_for_two_callers_in_one_process() -> None:
    files, root, kind = RecordedFiles(), folder(word()), word()
    path = written(files, mixed(words(CHUNK_SHARE)))
    held = budgeted(files, path, root)
    files.chunk_bytes = held.chunk_bytes
    transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held, behind=still_behind)
    files.chunks.clear()
    second = transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held, behind=still_behind)
    assert (second, files.chunks) == (None, [])


def test_control_a_behind_fold_is_read_again_by_a_caller_that_names_no_behind_rule() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(CHUNK_SHARE))
    path = written(files, records)
    held = budgeted(files, path, root)
    transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held, behind=still_behind)
    assert transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held) == line_lengths(records)


def repeated_lines(path: str, kind: str, held: transcript_fold.Folds) -> list[Any]:
    return [budgeted_lines(path, kind, held) for _ in range(BUDGET_SHARE + BUDGET_SHARE)]


def budgeted_values(path: str, kind: str, held: transcript_fold.Folds) -> Any:
    fresh = dataclasses.replace(held, memo={})
    return transcript_fold.fold(path, kind, (NEEDLE,), list, collect, held.root, folds=fresh, behind=still_behind)


def test_must_answer_behind_while_its_budget_leaves_lines_unread() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(CHUNK_SHARE)))
    assert budgeted_lines(path, kind, budgeted(files, path, root)) is None


def test_must_fold_every_line_once_budgeted_calls_reach_the_end() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(CHUNK_SHARE))
    path = written(files, records)
    assert picks.last(repeated_lines(path, kind, budgeted(files, path, root))) == line_lengths(records)


def test_must_read_to_the_end_in_one_call_when_the_caller_names_no_behind_rule() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(CHUNK_SHARE))
    path = written(files, records)
    held = budgeted(files, path, root)
    assert transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held) == line_lengths(records)


def test_must_answer_caught_up_when_the_budget_ends_exactly_at_the_last_line() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(CHUNK_SHARE))
    path = written(files, records)
    size = len(files.read_bytes(path))
    held = dataclasses.replace(budgeted(files, path, root), scan_budget_bytes=size, chunk_bytes=size)
    assert budgeted_lines(path, kind, held) == line_lengths(records)


def test_must_answer_behind_when_the_budget_ends_exactly_at_a_line_with_lines_after_it() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(CHUNK_SHARE))
    path = written(files, records)
    first = len(text_of(records[:FILLER]).encode())
    held = dataclasses.replace(budgeted(files, path, root), scan_budget_bytes=first, chunk_bytes=first)
    assert budgeted_lines(path, kind, held) is None


def test_must_resume_without_the_index_a_fold_left_exactly_its_budget_behind() -> None:
    files, root, kind, opening, added = RecordedFiles(), folder(word()), word(), words(FILLER), words(FILLER)
    path, index_root, added_records = written(files, mixed(opening)), folder(word()), mixed(added)
    held = dataclasses.replace(budgeted(files, path, root), index_root=index_root)
    transcript_fold.fold(path, kind, (NEEDLE,), list, collect, root, folds=held)
    appended(files, path, added_records)
    exact = dataclasses.replace(held, memo={}, scan_budget_bytes=len(text_of(added_records).encode()))
    files.loads.clear()
    found = transcript_fold.fold(path, kind, (NEEDLE,), list, collect, root, folds=exact, behind=still_behind)
    assert (found, [load for load in files.loads if load.startswith(index_root)]) == ([*opening, *added], [])


def held_elsewhere(files: FakeFiles, path: str, root: str, kind: str) -> transcript_fold.Folds:
    lock = transcript_fold.lock_file(transcript_fold.state_file(root, path, kind, files))
    files.make_dirs(os.path.dirname(lock))
    files.write_text(lock, word())
    now = float(generated.count()) + transcript_fold.LOCK_STALE_SECONDS
    files.stamps[os.path.normpath(lock)] = now
    return dataclasses.replace(budgeted(files, path, root), now=functools.partial(float, now), holder_runs=runs)


def test_must_move_a_far_behind_fold_forward_on_each_call_while_another_process_holds_its_lock() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(CHUNK_SHARE))
    path = written(files, records)
    held = held_elsewhere(files, path, root, kind)
    assert picks.last(repeated_lines(path, kind, held)) == line_lengths(records)


def watched_fold(budget_of: Callable[[int], int]) -> tuple[str, list[str]]:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(CHUNK_SHARE)))
    size = len(files.read_bytes(path))
    held = dataclasses.replace(folds(files, size // CHUNK_SHARE), root=root)
    with transcript_index.watched(budget_of(size)) as watch:
        transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held)
    return kind, watch.behind


def test_must_mark_the_watch_behind_when_a_watched_fold_ends_short() -> None:
    kind, behind = watched_fold(lambda size: size // BUDGET_SHARE)
    assert behind == [kind]


def test_control_a_watched_fold_that_reaches_the_end_marks_nothing() -> None:
    _, behind = watched_fold(lambda size: size)
    assert behind == []


def drained_fold(budget: int | None) -> tuple[Any, list[int], list[str]]:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(CHUNK_SHARE))
    path = written(files, records)
    held = dataclasses.replace(folds(files), root=root, scan_budget_bytes=budget)
    pool = transcript_index.TAIL_CLAIM_BYTES + generated.number()
    with transcript_index.watched(pool) as watch:
        transcript_index.claim(transcript_index.DATA_START, pool + transcript_index.TAIL_CLAIM_BYTES)
        found = transcript_fold.fold_lines(path, kind, list, Steps().step, root, folds=held)
    return found, line_lengths(records), watch.behind


def test_must_finish_a_budgeted_fold_whose_tail_fits_the_tail_grant_on_a_drained_pool() -> None:
    found, every, behind = drained_fold(transcript_index.HOOK_SCAN_BYTES)
    assert (found, behind) == (every, [])


def test_must_finish_an_unbudgeted_fold_whose_tail_fits_the_tail_grant_on_a_drained_pool() -> None:
    found, every, behind = drained_fold(None)
    assert (found, behind) == (every, [])


def test_control_a_fold_with_no_budget_reads_every_line_in_one_call() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(CHUNK_SHARE))
    path = written(files, records)
    held = dataclasses.replace(budgeted(files, path, root), scan_budget_bytes=None)
    assert budgeted_lines(path, kind, held) == line_lengths(records)


def seeding_calls(values: list[str], budget: int) -> int:
    return math.ceil(len(text_of([marked(value) for value in values]).encode(text_lines.UTF8)) / budget)


def repeated_values(path: str, kind: str, held: transcript_fold.Folds, calls: int) -> list[Any]:
    return [budgeted_values(path, kind, held) for _ in range(calls)]


def backfilled(path: str, held: transcript_fold.Folds) -> None:
    transcript_fold.backfill(path, folds=held)


def not_backfilled(_path: str, _held: transcript_fold.Folds) -> None:
    return None


def backfilled_values(prepare: Callable[[str, transcript_fold.Folds], None]) -> tuple[Any, list[Any], list[str]]:
    files, root, kind, values = FakeFiles(), folder(word()), word(), words(CHUNK_SHARE)
    path = written(files, mixed(values))
    held = budgeted(files, path, root)
    first = budgeted_values(path, kind, held)
    prepare(path, held)
    budget = len(files.read_bytes(path)) // BUDGET_SHARE
    return first, repeated_values(path, kind, held, seeding_calls(values, budget)), values


def test_must_catch_a_far_behind_fold_up_within_its_indexed_bytes_once_the_backfill_indexed_its_needles() -> None:
    first, calls, values = backfilled_values(backfilled)
    assert (first, picks.last(calls)) == (None, values)


def test_control_a_far_behind_fold_with_no_backfill_is_still_behind_after_as_many_calls() -> None:
    _, calls, _ = backfilled_values(not_backfilled)
    assert picks.last(calls) is None


def test_must_stop_a_seed_at_its_budget_and_answer_behind() -> None:
    first, calls, _ = backfilled_values(backfilled)
    assert (first, picks.first(calls)) == (None, None)


def test_must_fold_every_value_once_after_a_backfill_behind_a_fold_ahead_of_its_index() -> None:
    files, root, kind, values = FakeFiles(), folder(word()), word(), words(CHUNK_SHARE)
    path = written(files, mixed(values))
    held = budgeted(files, path, root)
    budgeted_values(path, kind, held)
    budgeted_values(path, kind, held)
    transcript_fold.backfill(path, folds=held)
    budget = len(files.read_bytes(path)) // BUDGET_SHARE
    assert picks.last(repeated_values(path, kind, held, seeding_calls(values, budget))) == values


def test_must_skip_the_backfill_while_another_process_holds_its_claim() -> None:
    files, root = FakeFiles(), folder(word())
    path = written(files, mixed(words(CHUNK_SHARE)))
    held = budgeted(files, path, root)
    claim = transcript_fold.state_file(root, path, transcript_fold.BACKFILL_KIND, files)
    files.write_text(transcript_fold.lock_file(claim), word())
    assert transcript_fold.backfill(path, folds=held) is None


def test_control_the_backfill_runs_when_no_process_holds_its_claim() -> None:
    files, root, kind = FakeFiles(), folder(word()), word()
    path = written(files, mixed(words(CHUNK_SHARE)))
    held = budgeted(files, path, root)
    budgeted_values(path, kind, held)
    assert transcript_fold.backfill(path, folds=held) == len(files.read_bytes(path))


def test_must_read_the_first_matching_record_from_the_head() -> None:
    files, values = FakeFiles(), words(FILLER)
    path = written(files, mixed(values))
    found = transcript_fold.first_record(path, word(), (NEEDLE,), has_key, folder(word()), folds=folds(files))
    assert found == marked(picks.first(values))


def has_key(record: dict[str, Any]) -> bool:
    return KEY in record


def test_control_a_transcript_with_no_matching_record_has_no_first_record() -> None:
    files = FakeFiles()
    path = written(files, [filler()])
    assert transcript_fold.first_record(path, word(), (NEEDLE,), has_key, folder(word()), folds=folds(files)) is None


def test_must_find_a_first_record_appended_after_a_call_that_found_none() -> None:
    files, root, kind, value = FakeFiles(), folder(word()), word(), word()
    path, held = written(files, [filler()]), folds(files)
    transcript_fold.first_record(path, kind, (NEEDLE,), has_key, root, folds=held)
    appended(files, path, [marked(value)])
    fresh = dataclasses.replace(held, memo={})
    assert transcript_fold.first_record(path, kind, (NEEDLE,), has_key, root, folds=fresh) == marked(value)


def test_control_a_rewritten_head_folds_the_first_record_again_from_the_start() -> None:
    files, root, kind, value = FakeFiles(), folder(word()), word(), word()
    path, held = written(files, mixed(words(FILLER))), folds(files)
    transcript_fold.first_record(path, kind, (NEEDLE,), has_key, root, folds=held)
    files.write_text(path, text_of([marked(value)]))
    fresh = dataclasses.replace(held, memo={})
    assert transcript_fold.first_record(path, kind, (NEEDLE,), has_key, root, folds=fresh) == marked(value)


def test_must_not_read_a_first_record_whose_line_is_not_yet_ended() -> None:
    files = FakeFiles()
    path = transcript()
    files.write_text(path, json.dumps(marked(word())))
    assert transcript_fold.first_record(path, word(), (NEEDLE,), has_key, folder(word()), folds=folds(files)) is None


def test_must_read_the_first_record_carrying_a_timestamp() -> None:
    files, moment = FakeFiles(), word()
    stamped = {claude_code_protocol.TIMESTAMP: moment, KEY: word()}
    path = written(files, [filler(), stamped])
    assert transcript_fold.first_stamped_record(path, folds=folds(files)) == stamped


def test_must_take_the_first_stamp_without_reading_past_its_record() -> None:
    files, stamped = FakeFiles(), {claude_code_protocol.TIMESTAMP: word()}
    path = transcript()
    undecodable = bytes([generated.non_ascii_byte()]) + word().encode()
    files.write_bytes(
        path, (json.dumps(stamped) + text_lines.LINE_END).encode() + undecodable + text_lines.LINE_END.encode()
    )
    assert transcript_fold.first_stamped_record(path, folds=folds(files)) == stamped


def test_control_a_stamped_first_line_still_being_written_gives_no_record() -> None:
    files = FakeFiles()
    path = transcript()
    files.write_text(path, json.dumps({claude_code_protocol.TIMESTAMP: word()}))
    assert transcript_fold.first_stamped_record(path, folds=folds(files)) is None


def test_control_a_timestamp_that_is_no_text_is_no_stamp() -> None:
    files = FakeFiles()
    path = written(files, [{claude_code_protocol.TIMESTAMP: generated.number()}])
    assert transcript_fold.first_stamped_record(path, folds=folds(files)) is None


EDGE = word()


def is_edge(record: dict[str, Any]) -> bool:
    return record.get(EDGE) is True


def after_edge(files: FakeFiles, records: list[dict[str, Any]]) -> list[str]:
    path = written(files, records)
    edge = json.dumps(EDGE).encode()
    found = transcript_fold.records_after(path, word(), (edge,), is_edge, (NEEDLE,), folder(word()), folds=folds(files))
    return [record[KEY] for record in found]


def test_must_return_only_the_records_after_the_newest_boundary() -> None:
    first, second, last = word(), word(), word()
    records = [marked(first), {EDGE: True}, marked(second), {EDGE: True}, marked(last)]
    assert after_edge(FakeFiles(), records) == [last]


def test_control_with_no_boundary_every_matching_record_is_returned() -> None:
    values = words(FILLER)
    assert after_edge(FakeFiles(), mixed(values)) == values


def test_control_a_boundary_that_holds_the_needle_is_not_returned() -> None:
    value = word()
    assert after_edge(FakeFiles(), [{**marked(word()), EDGE: True}, marked(value)]) == [value]


def boundary_lines(files: FakeFiles, path: str, max_bytes: int | None, include_partial: bool) -> list[bytes]:
    edge = json.dumps(EDGE).encode()
    return transcript_fold.lines_from_boundary(
        path, word(), (edge,), is_edge, max_bytes, folder(word()), include_partial, folds=folds(files)
    )


def test_must_start_a_capped_read_at_the_first_whole_line_inside_the_cap() -> None:
    files, records = FakeFiles(), mixed(words(FILLER))
    path = written(files, records)
    *_, previous, final = [(json.dumps(record) + text_lines.LINE_END).encode() for record in records]
    cap = len(final) + generated.positive_below(len(previous))
    assert boundary_lines(files, path, cap, False) == [final]


def test_control_an_unended_last_line_is_kept_only_when_asked() -> None:
    files, first = FakeFiles(), filler()
    path = written(files, [first])
    unended = json.dumps(marked(word()))
    files.write_text(path, files.read_text(path) + unended)
    ended = (json.dumps(first) + text_lines.LINE_END).encode()
    kept = boundary_lines(files, path, None, True)
    assert (kept, boundary_lines(files, path, None, False)) == ([ended, unended.encode()], [ended])


def test_must_start_a_cold_boundary_read_at_the_newest_boundary_reading_only_the_tail() -> None:
    files, earlier, tail = CountedReads(), mixed(words(FILLER), fillers=transcript_index.CHECK_BYTES), words(FILLER)
    path = written(files, [*earlier, {EDGE: True}, *[marked(value) for value in tail]])
    files.counts.clear()
    edge = json.dumps(EDGE).encode()
    lines = transcript_fold.lines_from_boundary(
        path,
        word(),
        (edge,),
        is_edge,
        cache_root=folder(word()),
        folds=folds(files, transcript_index.CHECK_BYTES + generated.count()),
    )
    found = [json.loads(line).get(KEY) for line in lines]
    assert (found, sum(files.counts) < len(text_of(earlier))) == ([None, *tail], True)
