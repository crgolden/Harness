import dataclasses
import functools
import json
import os
import re
import types
import zlib
from typing import Any

from harness.hooks import transcript_fold, transcript_index
from harness.shared import claude_code_protocol, session_home, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RefusingFolders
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
    files.remove(transcript_fold.state_file(root, path, kind, digest))
    assert transcript_fold.fold_lines(path, kind, list, Steps().step, digest, root, folds=held) == first


def test_control_a_new_process_with_no_saved_state_folds_from_the_first_line() -> None:
    files, root, digest, kind, records = FakeFiles(), folder(word()), word(), word(), mixed(words(FILLER))
    path = written(files, records)
    counted(folds(files), path, root, digest, kind)
    files.remove(transcript_fold.state_file(root, path, kind, digest))
    assert len(counted(folds(files), path, root, digest, kind).lines) == len(records)


def test_control_an_unreadable_saved_state_is_folded_again_from_the_first_line() -> None:
    files, root, digest, kind, records = FakeFiles(), folder(word()), word(), word(), mixed(words(FILLER))
    path = written(files, records)
    files.write_text(transcript_fold.state_file(root, path, kind, digest), word())
    assert len(counted(folds(files), path, root, digest, kind).lines) == len(records)


def test_control_a_saved_state_of_another_reader_is_folded_again_from_the_first_line() -> None:
    files, root, digest, kind, records = FakeFiles(), folder(word()), word(), word(), mixed(words(FILLER))
    path = written(files, records)
    saved = {transcript_fold.DIGEST: word(), transcript_fold.OFFSET: text_lines.FILE_START, transcript_fold.STATE: []}
    files.write_bytes(transcript_fold.state_file(root, path, kind, digest), zlib.compress(json.dumps(saved).encode()))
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
    return [files.exists(transcript_fold.state_file(root, path, kind, digest)) for digest in digests]


def test_must_keep_only_the_newest_reader_versions_states() -> None:
    kept = states_kept(StampedFiles(), words(transcript_fold.KEPT_READER_VERSIONS + FILLER))
    assert kept == [False] * FILLER + [True] * transcript_fold.KEPT_READER_VERSIONS


def test_must_name_the_stale_versions_past_the_newest_kept() -> None:
    stem = word() + transcript_fold.VERSION_JOIN
    stale = version_names(stem, generated.count())
    names = [*stale, *version_names(stem, transcript_fold.KEPT_READER_VERSIONS)]
    assert transcript_fold.stale_versions(stamped(names), stem) == list(reversed(stale))


def test_control_another_kind_or_suffix_is_never_a_stale_version() -> None:
    stem = word() + transcript_fold.VERSION_JOIN
    others = [word() + transcript_fold.VERSION_JOIN + word() + session_home.JSON_SUFFIX, stem + word()]
    assert transcript_fold.stale_versions(stamped(others * transcript_fold.KEPT_READER_VERSIONS), stem) == []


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
