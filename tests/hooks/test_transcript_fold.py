import contextlib
import dataclasses
import functools
import io
import json
import operator
import os
import re
import types
import zlib
from collections.abc import Iterator
from typing import Any, BinaryIO

import pytest

from harness.hooks import checkpoints, transcript_fold, transcript_index
from harness.shared import claude_code_protocol, session_home, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RecordedFiles, RefusedReads, RefusingFolders
from tests.words import folder, word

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


def stamped(names: list[str]) -> list[tuple[float, str]]:
    return [(float(moment), name) for moment, name in enumerate(names)]


def version_names(stem: str, count: int) -> list[str]:
    return [stem + word() + session_home.JSON_SUFFIX for _ in range(count)]


def saved_states(files: FakeFiles, root: str, path: str, kind: str, digest: str) -> list[str]:
    return checkpoints.newest_first(transcript_fold.state_file(root, path, kind, digest, files), files)


def forget_states(files: FakeFiles, root: str, path: str, kind: str, digest: str) -> None:
    for saved in saved_states(files, root, path, kind, digest):
        files.remove(saved)


def planted_state(files: FakeFiles, root: str, path: str, kind: str, digest: str) -> str:
    return checkpoints.checkpoint_name(transcript_fold.state_file(root, path, kind, digest, files), generated.count())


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


def counted(held: transcript_fold.Folds, path: str, root: str, digest: str, kind: str) -> Steps:
    steps = Steps()
    transcript_fold.fold_lines(path, kind, list, steps.step, digest, root, folds=held)
    return steps


def test_must_hand_a_needle_fold_only_the_lines_holding_its_needle() -> None:
    files, values, steps = FakeFiles(), words(FILLER), Steps()
    path = written(files, mixed(values))
    groups = transcript_index.as_groups((NEEDLE,))
    transcript_fold.fold_lines(
        path, word(), list, steps.step, word(), folder(word()), folds=folds(files), groups=groups
    )
    assert keys_of(steps.lines) == values


def test_control_a_fold_with_no_needles_hands_its_step_every_line() -> None:
    files, records = FakeFiles(), mixed(words(FILLER))
    path = written(files, records)
    steps = counted(folds(files), path, folder(word()), word(), word())
    assert len(steps.lines) == len(records)


def test_must_fold_the_records_holding_its_needle_in_order() -> None:
    files, values = FakeFiles(), words(FILLER)
    path = written(files, mixed(values))
    assert (
        transcript_fold.fold(path, word(), (NEEDLE,), list, collect, word(), folder(word()), folds=folds(files))
        == values
    )


def test_must_find_a_needle_line_that_straddles_a_read_chunk() -> None:
    files, values = FakeFiles(), words(FILLER)
    path = written(files, mixed(values))
    held = folds(files, chunk_bytes=len(json.dumps(marked(word()))) // FILLER)
    assert transcript_fold.fold(path, word(), (NEEDLE,), list, collect, word(), folder(word()), folds=held) == values


def test_must_fold_only_the_lines_appended_since_the_saved_state() -> None:
    files, root, digest, kind = FakeFiles(), folder(word()), word(), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, digest, kind)
    added = [filler()]
    appended(files, path, added)
    assert len(counted(folds(files), path, root, digest, kind).lines) == len(added)


def test_control_a_rewritten_transcript_is_folded_again_from_its_first_line() -> None:
    files, root, digest, kind = FakeFiles(), folder(word()), word(), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, digest, kind)
    rewritten = mixed([word()])
    files.write_text(path, text_of(rewritten))
    assert len(counted(folds(files), path, root, digest, kind).lines) == len(rewritten)


def test_must_fold_again_from_the_first_line_once_the_reader_digest_changed() -> None:
    files, root, kind, records = FakeFiles(), folder(word()), word(), mixed(words(FILLER))
    path = written(files, records)
    counted(folds(files), path, root, word(), kind)
    assert len(counted(folds(files), path, root, word(), kind).lines) == len(records)


def test_must_resume_each_reader_version_from_its_own_state_when_two_alternate() -> None:
    files, root, kind, first, second = FakeFiles(), folder(word()), word(), word(), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, first, kind)
    counted(folds(files), path, root, second, kind)
    assert counted(folds(files), path, root, first, kind).lines == []


def test_must_return_the_held_state_while_the_transcript_is_unchanged() -> None:
    files, root, digest, kind = FakeFiles(), folder(word()), word(), word()
    path = written(files, mixed(words(FILLER)))
    held = folds(files)
    first = transcript_fold.fold_lines(path, kind, list, Steps().step, digest, root, folds=held)
    forget_states(files, root, path, kind, digest)
    assert transcript_fold.fold_lines(path, kind, list, Steps().step, digest, root, folds=held) == first


def test_control_a_new_process_with_no_saved_state_folds_from_the_first_line() -> None:
    files, root, digest, kind, records = FakeFiles(), folder(word()), word(), word(), mixed(words(FILLER))
    path = written(files, records)
    counted(folds(files), path, root, digest, kind)
    forget_states(files, root, path, kind, digest)
    assert len(counted(folds(files), path, root, digest, kind).lines) == len(records)


def test_control_an_unreadable_saved_state_is_folded_again_from_the_first_line() -> None:
    files, root, digest, kind, records = FakeFiles(), folder(word()), word(), word(), mixed(words(FILLER))
    path = written(files, records)
    files.write_text(planted_state(files, root, path, kind, digest), word())
    assert len(counted(folds(files), path, root, digest, kind).lines) == len(records)


def test_control_a_saved_state_of_another_reader_is_folded_again_from_the_first_line() -> None:
    files, root, digest, kind, records = FakeFiles(), folder(word()), word(), word(), mixed(words(FILLER))
    path = written(files, records)
    saved = {transcript_fold.DIGEST: word(), transcript_fold.OFFSET: text_lines.FILE_START, transcript_fold.STATE: []}
    files.write_bytes(planted_state(files, root, path, kind, digest), zlib.compress(json.dumps(saved).encode()))
    assert len(counted(folds(files), path, root, digest, kind).lines) == len(records)


def test_must_still_return_the_fold_when_its_state_cannot_be_saved() -> None:
    files, values = RefusingFolders(), words(FILLER)
    path = written(files, mixed(values))
    assert (
        transcript_fold.fold(path, word(), (NEEDLE,), list, collect, word(), folder(word()), folds=folds(files))
        == values
    )


def test_control_no_transcript_folds_to_the_initial_state() -> None:
    files = FakeFiles()
    assert (
        transcript_fold.fold(None, word(), (NEEDLE,), list, collect, word(), folder(word()), folds=folds(files)) == []
    )


def test_control_a_missing_transcript_folds_to_the_initial_state() -> None:
    files = FakeFiles()
    path = transcript()
    assert (
        transcript_fold.fold(path, word(), (NEEDLE,), list, collect, word(), folder(word()), folds=folds(files)) == []
    )


def states_kept(files: StampedFiles, digests: list[str]) -> list[bool]:
    root, kind = folder(word()), word()
    path = written(files, mixed([word()]))
    for digest in digests:
        counted(folds(files), path, root, digest, kind)
    return [bool(saved_states(files, root, path, kind, digest)) for digest in digests]


def test_must_keep_only_the_newest_reader_versions_states() -> None:
    kept = states_kept(StampedFiles(), words(transcript_fold.KEPT_READER_VERSIONS + FILLER))
    assert kept == [False] * FILLER + [True] * transcript_fold.KEPT_READER_VERSIONS


def test_must_prune_every_checkpoint_of_a_stale_version_and_keep_every_one_of_a_kept_version() -> None:
    stem = word() + transcript_fold.VERSION_JOIN
    versions = [stem + word() for _ in range(transcript_fold.KEPT_READER_VERSIONS + FILLER)]
    names = [
        version + checkpoints.OFFSET_MARK + str(offset) + session_home.JSON_SUFFIX
        for version in versions
        for offset in range(FILLER)
    ]
    stale = set(transcript_fold.stale_versions(stamped(names), stem))
    expected = {name for name in names if transcript_fold.version_of(name) in versions[:FILLER]}
    assert stale == expected


@dataclasses.dataclass(frozen=True)
class Grown:
    path: str
    every: list[dict[str, Any]]
    since_older: list[dict[str, Any]]


def appended_twice(files: FakeFiles, root: str, kind: str, digest: str) -> Grown:
    records = mixed(words(FILLER))
    path = written(files, records)
    counted(folds(files), path, root, digest, kind)
    first = [filler()]
    appended(files, path, first)
    counted(folds(files), path, root, digest, kind)
    second = [filler()]
    appended(files, path, second)
    return Grown(path=path, every=[*records, *first, *second], since_older=[*first, *second])


def test_must_resume_from_an_older_checkpoint_when_the_newest_cannot_be_read() -> None:
    files, root, digest, kind = RefusedReads(), folder(word()), word(), word()
    grown = appended_twice(files, root, kind, digest)
    newest, *_ = saved_states(files, root, grown.path, kind, digest)
    files.refused.add(newest)
    assert len(counted(folds(files), grown.path, root, digest, kind).lines) == len(grown.since_older)


def test_control_with_every_checkpoint_unreadable_the_fold_starts_from_the_first_line() -> None:
    files, root, digest, kind = RefusedReads(), folder(word()), word(), word()
    grown = appended_twice(files, root, kind, digest)
    files.refused.update(saved_states(files, root, grown.path, kind, digest))
    assert len(counted(folds(files), grown.path, root, digest, kind).lines) == len(grown.every)


def test_must_fold_only_appended_lines_after_a_rewrite_left_checkpoints_past_its_end() -> None:
    files, root, digest, kind = FakeFiles(), folder(word()), word(), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, digest, kind)
    files.write_text(path, text_of([filler()]))
    counted(folds(files), path, root, digest, kind)
    added = [filler()]
    appended(files, path, added)
    assert len(counted(folds(files), path, root, digest, kind).lines) == len(added)


def test_must_fold_a_changed_reader_from_the_needle_index_without_reading_the_transcript() -> None:
    chunk = transcript_index.CHECK_BYTES + generated.count()
    files, root, kind, values = RecordedFiles(chunk), folder(word()), word(), words(FILLER)
    path = written(files, mixed(values))
    held = dataclasses.replace(folds(files, chunk), index_root=folder(word()))
    transcript_fold.fold(path, kind, (NEEDLE,), list, collect, word(), root, folds=held)
    files.chunks.clear()
    found = transcript_fold.fold(path, kind, (NEEDLE,), list, collect, word(), root, folds=held)
    assert (found, any(files.chunks)) == (values, False)


class LinkedFiles(FakeFiles):
    def __init__(self, linked: str, resolved: str) -> None:
        super().__init__()
        self.targets = {linked: resolved}

    def real_path(self, path: str) -> str:
        return os.path.normpath(self.targets.get(path, path))


def test_must_resume_a_transcript_reached_through_a_link_from_the_checkpoint_its_target_saved() -> None:
    root, digest, kind, name = folder(word()), word(), word(), word() + claude_code_protocol.TRANSCRIPT_SUFFIX
    linked, resolved = os.path.join(folder(word()), name), os.path.join(folder(word()), name)
    files, text = LinkedFiles(linked, resolved), text_of(mixed(words(FILLER)))
    files.write_text(linked, text)
    files.write_text(resolved, text)
    counted(folds(files), linked, root, digest, kind)
    assert counted(folds(files), resolved, root, digest, kind).lines == []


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
    transcript_fold.fold(path, kind, (NEEDLE,), list, collect, word(), root, folds=held)
    digest, killed, resumed = word(), InterruptedCollect(interrupt_at), InterruptedCollect()
    with pytest.raises(Interrupted):
        transcript_fold.fold(path, kind, (NEEDLE,), list, killed.step, digest, root, folds=held)
    found = transcript_fold.fold(
        path, kind, (NEEDLE,), list, resumed.step, digest, root, folds=dataclasses.replace(held, memo={})
    )
    assert (found, resumed.taken) == (values, values[interrupt_at:])


def logged_fields(files: FakeFiles, path: str, root: str, digest: str, kind: str) -> list[str]:
    lines: list[str] = []
    held = dataclasses.replace(folds(files), log=lines.append)
    transcript_fold.fold_lines(path, kind, list, Steps().step, digest, root, folds=held)
    (line,) = lines
    return line.split(transcript_fold.LOG_JOIN)


def test_must_log_a_resumed_fold_with_the_bytes_it_scanned() -> None:
    files, root, digest, kind = FakeFiles(), folder(word()), word(), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, digest, kind)
    before = len(files.read_bytes(path))
    appended(files, path, [filler()])
    *_, outcome, _, loaded, _, scanned = logged_fields(files, path, root, digest, kind)
    added = len(files.read_bytes(path)) - before
    assert [outcome, loaded, scanned] == [transcript_fold.RESUMED, str(before), str(added)]


def test_control_a_fold_with_no_checkpoint_logs_a_fresh_start_over_the_whole_transcript() -> None:
    files, root, digest, kind = FakeFiles(), folder(word()), word(), word()
    path = written(files, mixed(words(FILLER)))
    *_, outcome, _, loaded, _, scanned = logged_fields(files, path, root, digest, kind)
    whole = str(len(files.read_bytes(path)))
    assert [outcome, loaded, scanned] == [transcript_fold.FRESH, str(text_lines.FILE_START), whole]


def test_must_log_a_checkpoint_rejected_because_the_transcript_under_it_changed() -> None:
    files, root, digest, kind = FakeFiles(), folder(word()), word(), word()
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, digest, kind)
    files.write_text(path, text_of(mixed(words(FILLER))))
    _, outcome, reasons, *_ = logged_fields(files, path, root, digest, kind)
    assert [outcome, reasons] == [transcript_fold.FRESH, transcript_fold.TRANSCRIPT_CHANGED]


def test_must_log_an_unreadable_checkpoint_and_resume_from_the_one_before_it() -> None:
    files, root, digest, kind = RefusedReads(), folder(word()), word(), word()
    grown = appended_twice(files, root, kind, digest)
    newest, *_ = saved_states(files, root, grown.path, kind, digest)
    files.refused.add(newest)
    _, outcome, reasons, *_ = logged_fields(files, grown.path, root, digest, kind)
    unreadable = transcript_fold.UNREADABLE + transcript_fold.VERSION_JOIN + PermissionError.__name__
    assert [outcome, reasons] == [transcript_fold.RESUMED, unreadable]


def rejected_for(saved: object, digest: str) -> str | None:
    data = word().encode()
    return transcript_fold.rejection(saved, digest, io.BytesIO(data), len(data))


def test_must_reject_a_checkpoint_that_decodes_to_no_object() -> None:
    assert rejected_for(None, word()) == transcript_fold.UNDECODED


def test_must_reject_a_checkpoint_another_reader_wrote() -> None:
    assert rejected_for({transcript_fold.DIGEST: word()}, word()) == transcript_fold.OTHER_DIGEST


def test_must_reject_a_checkpoint_with_no_offset() -> None:
    digest = word()
    assert rejected_for({transcript_fold.DIGEST: digest}, digest) == transcript_fold.NO_OFFSET


def test_must_reject_a_checkpoint_with_no_state() -> None:
    digest = word()
    saved = {transcript_fold.DIGEST: digest, transcript_fold.OFFSET: text_lines.FILE_START}
    assert rejected_for(saved, digest) == transcript_fold.NO_STATE


def test_control_a_whole_checkpoint_at_the_first_byte_is_accepted() -> None:
    digest = word()
    saved = {transcript_fold.DIGEST: digest, transcript_fold.OFFSET: text_lines.FILE_START, transcript_fold.STATE: []}
    assert rejected_for(saved, digest) is None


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
        word(),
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


def test_must_fold_through_a_transcript_open_refused_fewer_times_than_its_attempts() -> None:
    files, values = RefusedOpens(refusals=generated.positive_below(transcript_fold.OPEN_ATTEMPTS)), words(FILLER)
    path = written(files, mixed(values))
    assert (
        transcript_fold.fold(path, word(), (NEEDLE,), list, collect, word(), folder(word()), folds=folds(files))
        == values
    )


def test_control_a_transcript_open_refused_every_time_is_an_error_never_an_empty_fold() -> None:
    files = RefusedOpens(refusals=transcript_fold.OPEN_ATTEMPTS)
    path = written(files, mixed(words(FILLER)))
    digest, kind, root, held = word(), word(), folder(word()), folds(files)
    with pytest.raises(OSError, match=re.escape(path)):
        transcript_fold.fold(path, digest, (NEEDLE,), list, collect, kind, root, folds=held)


def test_must_name_the_stale_versions_past_the_newest_kept() -> None:
    stem = word() + transcript_fold.VERSION_JOIN
    stale = version_names(stem, generated.count())
    names = [*stale, *version_names(stem, transcript_fold.KEPT_READER_VERSIONS)]
    assert transcript_fold.stale_versions(stamped(names), stem) == list(reversed(stale))


def test_control_another_kind_or_suffix_is_never_a_stale_version() -> None:
    stem = word() + transcript_fold.VERSION_JOIN
    others = [word() + transcript_fold.VERSION_JOIN + word() + session_home.JSON_SUFFIX, stem + word()]
    assert transcript_fold.stale_versions(stamped(others * transcript_fold.KEPT_READER_VERSIONS), stem) == []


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
    files, root, digest, kind = ListedFiles(), folder(word()), word(), word()
    crowded(files, root, others)
    path = written(files, mixed(words(FILLER)))
    counted(folds(files), path, root, digest, kind)
    appended(files, path, mixed(words(FILLER)))
    counted(folds(files), path, root, digest, kind)
    return len(files.listed), len(files.stats)


def indexes(files: FakeFiles) -> transcript_index.Indexes:
    return transcript_index.Indexes(files=files, source=transcript_index.code_source(), memo={}, root=folder(word()))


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


def test_must_read_the_first_matching_record_from_the_head() -> None:
    files, values = FakeFiles(), words(FILLER)
    path = written(files, mixed(values))
    found = transcript_fold.first_record(path, word(), (NEEDLE,), has_key, word(), folder(word()), folds=folds(files))
    assert found == marked(picks.first(values))


def has_key(record: dict[str, Any]) -> bool:
    return KEY in record


def test_control_a_transcript_with_no_matching_record_has_no_first_record() -> None:
    files = FakeFiles()
    path = written(files, [filler()])
    assert (
        transcript_fold.first_record(path, word(), (NEEDLE,), has_key, word(), folder(word()), folds=folds(files))
        is None
    )


def test_must_find_a_first_record_appended_after_a_call_that_found_none() -> None:
    files, root, digest, kind, value = FakeFiles(), folder(word()), word(), word(), word()
    path = written(files, [filler()])
    transcript_fold.first_record(path, kind, (NEEDLE,), has_key, digest, root, folds=folds(files))
    appended(files, path, [marked(value)])
    assert transcript_fold.first_record(path, kind, (NEEDLE,), has_key, digest, root, folds=folds(files)) == marked(
        value
    )


def test_control_a_rewritten_head_folds_the_first_record_again_from_the_start() -> None:
    files, root, digest, kind, value = FakeFiles(), folder(word()), word(), word(), word()
    path = written(files, mixed(words(FILLER)))
    transcript_fold.first_record(path, kind, (NEEDLE,), has_key, digest, root, folds=folds(files))
    files.write_text(path, text_of([marked(value)]))
    assert transcript_fold.first_record(path, kind, (NEEDLE,), has_key, digest, root, folds=folds(files)) == marked(
        value
    )


def test_must_not_read_a_first_record_whose_line_is_not_yet_ended() -> None:
    files = FakeFiles()
    path = transcript()
    files.write_text(path, json.dumps(marked(word())))
    assert (
        transcript_fold.first_record(path, word(), (NEEDLE,), has_key, word(), folder(word()), folds=folds(files))
        is None
    )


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
    found = transcript_fold.records_after(
        path, word(), (edge,), is_edge, (NEEDLE,), word(), folder(word()), folds=folds(files)
    )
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
        path, word(), (edge,), is_edge, word(), max_bytes, folder(word()), include_partial, folds=folds(files)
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


def test_must_give_two_files_of_the_same_bytes_one_code_digest() -> None:
    files, text = FakeFiles(), word()
    first, second = transcript(), transcript()
    files.write_text(first, text)
    files.write_text(second, text)
    assert transcript_fold.code_digest(first, folds=folds(files)) == transcript_fold.code_digest(
        second, folds=folds(files)
    )


def test_control_a_changed_file_changes_its_code_digest() -> None:
    files, path = FakeFiles(), transcript()
    files.write_text(path, word())
    before = transcript_fold.code_digest(path, folds=folds(files))
    files.write_text(path, word())
    assert transcript_fold.code_digest(path, folds=folds(files)) != before


@dataclasses.dataclass(frozen=True)
class Names:
    reader_name: str = dataclasses.field(default_factory=word)
    helper_name: str = dataclasses.field(default_factory=word)
    other_name: str = dataclasses.field(default_factory=word)
    limit_name: str = dataclasses.field(default_factory=generated.uppercase_token)
    pattern_name: str = dataclasses.field(default_factory=generated.uppercase_token)
    judge_name: str = dataclasses.field(default_factory=word)

    def holes(self) -> dict[str, str]:
        return dataclasses.asdict(self)


NAMES = Names()
READER_MODULE = """\
{limit_name} = {limit!r}
def {helper_name}(record):
    return record.get({helper_word!r})
def {other_name}(record):
    return record.get({other_word!r})
def {reader_name}(state, record):
    return [{helper_name}(record), {limit_name}]
"""
PATTERN_READER = """\
{pattern_name} = re.compile({pattern!r})
def {reader_name}(state, record):
    return {pattern_name}.search(record)
"""
MODULE_READER = """\
def {reader_name}(state, record):
    return {module_name}.{judge_name}(record)
"""
JUDGE = """\
def {judge_name}(record):
    return record.get({value!r})
"""


def reader_module(helper_word: str, other_word: str, limit: str) -> Any:
    namespace: dict[str, Any] = {}
    exec(READER_MODULE.format(**NAMES.holes(), helper_word=helper_word, other_word=other_word, limit=limit), namespace)
    return namespace[NAMES.reader_name]


def test_must_keep_the_reader_digest_when_only_a_function_it_never_reaches_changes() -> None:
    helper, limit = word(), word()
    before = reader_module(helper, word(), limit)
    after = reader_module(helper, word(), limit)
    assert transcript_fold.reader_digest(before) == transcript_fold.reader_digest(after)


def test_control_a_change_to_a_function_the_reader_reaches_changes_its_digest() -> None:
    other, limit = word(), word()
    before = reader_module(word(), other, limit)
    after = reader_module(word(), other, limit)
    assert transcript_fold.reader_digest(before) != transcript_fold.reader_digest(after)


def test_control_a_change_to_a_constant_the_reader_names_changes_its_digest() -> None:
    helper, other = word(), word()
    before = reader_module(helper, other, word())
    after = reader_module(helper, other, word())
    assert transcript_fold.reader_digest(before) != transcript_fold.reader_digest(after)


def test_must_digest_a_bound_reader_as_the_function_it_binds() -> None:
    reader = reader_module(word(), word(), word())
    bound = functools.partial(functools.partial(reader, word()), record=word())
    assert transcript_fold.reader_digest(bound) == transcript_fold.reader_digest(reader)


def test_control_a_bound_reader_of_changed_code_changes_its_digest() -> None:
    other, limit = word(), word()
    before = reader_module(word(), other, limit)
    after = reader_module(word(), other, limit)
    assert transcript_fold.reader_digest(functools.partial(before, word())) != transcript_fold.reader_digest(
        functools.partial(after, word())
    )


def namespaced_reader(source: str, helpers: types.ModuleType | None = None) -> Any:
    namespace: dict[str, Any] = {re.__name__: re}
    if helpers is not None:
        namespace[helpers.__name__] = helpers
    exec(source, namespace)
    return namespace[NAMES.reader_name]


def helpers_module(name: str, value: str) -> types.ModuleType:
    module = types.ModuleType(name)
    exec(JUDGE.format(**NAMES.holes(), value=value), module.__dict__)
    return module


def test_control_a_change_to_a_regex_the_reader_names_changes_its_digest() -> None:
    before = namespaced_reader(PATTERN_READER.format(**NAMES.holes(), pattern=word()))
    after = namespaced_reader(PATTERN_READER.format(**NAMES.holes(), pattern=word()))
    assert transcript_fold.reader_digest(before) != transcript_fold.reader_digest(after)


def test_control_a_change_to_a_helper_reached_through_a_module_changes_its_digest() -> None:
    name = word()
    reader_source = MODULE_READER.format(**NAMES.holes(), module_name=name)
    before = namespaced_reader(reader_source, helpers_module(name, word()))
    after = namespaced_reader(reader_source, helpers_module(name, word()))
    assert transcript_fold.reader_digest(before) != transcript_fold.reader_digest(after)


def test_must_feed_a_set_constant_in_an_order_no_hash_seed_changes() -> None:
    values = sorted(words(FILLER))
    assert transcript_fold.stable_repr(frozenset(reversed(values))) == "{" + ",".join(map(repr, values)) + "}"


def test_control_a_scalar_constant_is_fed_as_its_repr() -> None:
    value = word()
    assert transcript_fold.stable_repr(value) == repr(value)
