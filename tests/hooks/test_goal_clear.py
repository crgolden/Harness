import functools
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import goal_clear, stop_check
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, safe_names, session_home, text_lines, utc_marks
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import Raising, Recorder

type Record = dict[str, Any]


class FirstTreeRemovalRefused(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.refused = False

    def remove_tree(self, path: str) -> None:
        if not self.refused:
            self.refused = True
            raise OSError(path)
        super().remove_tree(path)


class RefusingRemovals(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.refuse = True

    def remove(self, path: str) -> None:
        if self.refuse:
            raise PermissionError(path)
        super().remove(path)


class RefusingWrites(FakeFiles):
    def write_text(self, path: str, text: str) -> None:
        raise PermissionError(path)


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.local_root = os.path.join(self.files.temp, generated.lowercase_token())
        self.session = generated.session_id()
        self.transcript_path = os.path.join(self.files.temp, self.session + protocol.TRANSCRIPT_SUFFIX)
        self.files.write_bytes(self.transcript_path, generated.text().encode())
        self.transcript: list[Record] = []
        self.asked: list[tuple[str | None, tuple[bytes, ...]]] = []
        self.moment = datetime.fromtimestamp(generated.number(), UTC)

    def fold(self, path: str | None, _kind: str, needles: Any, initial: Callable[[], Record], step: Any) -> Record:
        self.asked.append((path, tuple(needles)))
        return functools.reduce(step, self.transcript, initial())

    def place(self) -> goal_clear.Sweep:
        return goal_clear.Sweep(
            self.root, self.local_root, self.files, self.fold, lambda: self.moment, generated.lowercase_token()
        )

    def sweep(self) -> list[str]:
        return goal_clear.sweep(self.session, self.transcript_path, self.place())

    def bound(self, name: str) -> list[str]:
        return goal_clear.goal_bound_paths(self.root, name, self.local_root)

    def plant(self, paths: list[str], written: float) -> list[str]:
        planted = [
            os.path.join(path, generated.file_name(session_home.JSON_SUFFIX)) if path.endswith(self.session) else path
            for path in paths
        ]
        for path in planted:
            self.files.write_text(path, json.dumps({}))
            self.files.stamps[os.path.normpath(path)] = written
        return planted

    def present(self, paths: list[str]) -> list[str]:
        return [path for path in paths if self.files.exists(path)]

    def latch(self) -> Any:
        return json.loads(self.files.read_text(goal_clear.latch_path(self.local_root, self.session)))


def clear_record(at: datetime) -> Record:
    return {
        protocol.TYPE: protocol.SYSTEM,
        goal_clear.SUBTYPE: goal_clear.LOCAL_COMMAND,
        protocol.CONTENT: text_lines.LINE_END.join(
            (goal_clear.COMMAND_NAME, goal_clear.COMMAND_MESSAGE, goal_clear.COMMAND_ARGS)
        ),
        protocol.UUID: generated.session_id(),
        protocol.TIMESTAMP: at.isoformat(),
    }


def all_but_last(paths: list[str]) -> list[str]:
    *kept, _ = paths
    return kept


def before(moment: datetime) -> float:
    return (moment - timedelta(seconds=generated.number())).timestamp()


def after(moment: datetime) -> float:
    return (moment + timedelta(seconds=generated.number())).timestamp()


def cleared() -> tuple[Bench, Record]:
    bench = Bench()
    clear = clear_record(bench.moment)
    bench.transcript.append(clear)
    return bench, clear


def test_must_delete_every_goal_bound_path_after_a_typed_clear() -> None:
    bench, _ = cleared()
    planted = bench.plant(bench.bound(bench.session), before(bench.moment))
    bench.sweep()
    assert bench.present(planted) == []


def test_must_return_every_goal_bound_path_it_deleted() -> None:
    bench, _ = cleared()
    bench.plant(bench.bound(bench.session), before(bench.moment))
    assert bench.sweep() == bench.bound(bench.session)


def test_must_ask_the_transcript_for_the_clear_needle() -> None:
    bench, _ = cleared()
    bench.sweep()
    assert bench.asked == [(bench.transcript_path, (goal_clear.CLEAR_NEEDLE,))]


def test_control_latch_root_state_under_the_state_root_is_no_goal_bound_path() -> None:
    bench, _ = cleared()
    misplaced = bench.plant(
        [os.path.join(bench.root, claude_temp.CLAUDE_STOPGATE, bench.session + session_home.JSON_SUFFIX)],
        before(bench.moment),
    )
    bench.sweep()
    assert bench.present(misplaced) == misplaced


def test_must_latch_the_clear_it_acted_on() -> None:
    bench, clear = cleared()
    bench.sweep()
    assert bench.latch() == {
        protocol.UUID: clear[protocol.UUID],
        goal_clear.LATCH_AT: clear[protocol.TIMESTAMP],
    }


def test_control_state_beside_the_goal_bound_paths_survives_a_clear() -> None:
    bench, _ = cleared()
    beside = os.path.join(
        bench.local_root, claude_temp.CLAUDE_STOPGATE, bench.session + generated.file_name(session_home.JSON_SUFFIX)
    )
    kept = bench.plant([beside], before(bench.moment))
    bench.sweep()
    assert bench.present(kept) == kept


def test_control_another_sessions_state_survives_a_clear() -> None:
    bench, _ = cleared()
    peer = bench.plant(all_but_last(bench.bound(generated.session_id())), before(bench.moment))
    bench.sweep()
    assert bench.present(peer) == peer


def test_control_a_goal_met_by_the_evaluator_is_no_clear() -> None:
    bench = Bench()
    bench.transcript.append({protocol.TYPE: protocol.ATTACHMENT, protocol.UUID: generated.session_id()})
    assert bench.sweep() == []


def test_control_the_clear_text_in_a_user_record_is_no_clear() -> None:
    bench = Bench()
    bench.transcript.append(dict(clear_record(bench.moment), **{protocol.TYPE: protocol.USER}))
    assert bench.sweep() == []


def test_control_the_clear_text_in_an_assistant_record_is_no_clear() -> None:
    bench = Bench()
    bench.transcript.append(dict(clear_record(bench.moment), **{protocol.TYPE: protocol.ASSISTANT}))
    assert bench.sweep() == []


def test_control_the_clear_text_in_another_system_record_is_no_clear() -> None:
    bench = Bench()
    bench.transcript.append(dict(clear_record(bench.moment), **{goal_clear.SUBTYPE: generated.lowercase_token()}))
    assert bench.sweep() == []


def test_control_a_goal_whose_condition_starts_with_clear_is_no_clear() -> None:
    bench = Bench()
    arguments = goal_clear.ARGS_OPEN + goal_clear.CLEAR_ARGUMENT + generated.blank() + generated.lowercase_token()
    content = text_lines.LINE_END.join(
        (goal_clear.COMMAND_NAME, goal_clear.COMMAND_MESSAGE, arguments + goal_clear.ARGS_CLOSE)
    )
    bench.transcript.append(dict(clear_record(bench.moment), **{protocol.CONTENT: content}))
    assert bench.sweep() == []


def test_control_a_clear_with_no_uuid_sweeps_nothing() -> None:
    bench = Bench()
    bench.transcript.append(dict(clear_record(bench.moment), **{protocol.UUID: None}))
    assert bench.sweep() == []


def test_control_state_a_later_goal_writes_survives_the_same_clear() -> None:
    bench, _ = cleared()
    bench.sweep()
    later = bench.plant(bench.bound(bench.session), before(bench.moment))
    assert (bench.sweep(), bench.present(later)) == ([], later)


def test_control_state_written_after_the_clear_survives_a_sweep_that_never_latched() -> None:
    bench, _ = cleared()
    later = bench.plant(bench.bound(bench.session), after(bench.moment))
    assert (bench.sweep(), bench.present(later)) == ([], later)


def test_must_latch_though_state_written_after_the_clear_is_kept() -> None:
    bench, clear = cleared()
    bench.plant(bench.bound(bench.session), after(bench.moment))
    bench.sweep()
    assert bench.latch()[protocol.UUID] == clear[protocol.UUID]


def test_must_delete_a_folder_the_tree_removal_leaves_with_a_plain_delete() -> None:
    bench = Bench(FirstTreeRemovalRefused())
    bench.transcript.append(clear_record(bench.moment))
    audit = goal_clear.audit_folder(bench.root, bench.session)
    bench.plant([audit], before(bench.moment))
    bench.sweep()
    assert bench.files.exists(audit) is False


def test_must_sweep_again_on_a_newer_clear() -> None:
    bench, _ = cleared()
    bench.sweep()
    newer = bench.moment + timedelta(seconds=generated.number())
    bound = bench.plant(bench.bound(bench.session), before(newer))
    bench.transcript.append(clear_record(newer))
    bench.sweep()
    assert bench.present(bound) == []


def test_must_advance_the_latch_to_the_newer_clear() -> None:
    bench, _ = cleared()
    bench.sweep()
    newer = clear_record(bench.moment + timedelta(seconds=generated.number()))
    bench.transcript.append(newer)
    bench.sweep()
    assert bench.latch()[protocol.UUID] == newer[protocol.UUID]


def test_must_mark_a_deleted_audit_swept_with_the_transcript_and_the_clear() -> None:
    bench, clear = cleared()
    bench.plant([goal_clear.audit_folder(bench.root, bench.session)], before(bench.moment))
    bench.sweep()
    marker = goal_clear.audit_folder(bench.root, bench.session) + goal_clear.SWEPT_JSON
    assert json.loads(bench.files.read_text(marker)) == {
        goal_clear.MARKER_TRANSCRIPT: bench.transcript_path,
        goal_clear.MARKER_OFFSET: text_lines.FILE_START,
        goal_clear.MARKER_CLEARED_AT: clear[protocol.TIMESTAMP],
    }


def test_must_mark_the_offset_a_margin_before_the_transcripts_end() -> None:
    bench, _ = cleared()
    past = generated.number()
    bench.files.write_text(bench.transcript_path, generated.lowercase_token(goal_clear.SWEEP_MARGIN_BYTES + past))
    bench.plant([goal_clear.audit_folder(bench.root, bench.session)], before(bench.moment))
    bench.sweep()
    marker = goal_clear.audit_folder(bench.root, bench.session) + goal_clear.SWEPT_JSON
    assert json.loads(bench.files.read_text(marker))[goal_clear.MARKER_OFFSET] == past


def test_control_a_sweep_with_no_audit_to_delete_leaves_no_marker() -> None:
    bench, _ = cleared()
    bench.sweep()
    marker = goal_clear.audit_folder(bench.root, bench.session) + goal_clear.SWEPT_JSON
    assert bench.files.exists(marker) is False


def test_must_log_a_latch_that_cannot_be_written() -> None:
    bench = Bench(RefusingWrites())
    bench.transcript.append(clear_record(bench.moment))
    bench.sweep()
    latch = goal_clear.latch_path(bench.local_root, bench.session)
    failure = goal_clear.WRITE_FAILED.format(path=latch, error=PermissionError(latch))
    line = goal_clear.LOG_FIELDS.join(
        (
            bench.moment.astimezone().isoformat(),
            bench.session,
            goal_clear.LOG_SOURCE,
            goal_clear.LATCH_NOT_WRITTEN + failure,
        )
    )
    log = os.path.join(bench.local_root, claude_temp.CLAUDE_STOPGATE, goal_clear.ERRORS_LOG)
    assert bench.files.read_text(log) == line + text_lines.LINE_END


def test_must_keep_the_clear_unswept_while_a_path_is_left() -> None:
    bench = Bench(RefusingRemovals())
    bench.transcript.append(clear_record(bench.moment))
    bench.plant(all_but_last(bench.bound(bench.session)), before(bench.moment))
    bench.sweep()
    assert bench.files.exists(goal_clear.latch_path(bench.local_root, bench.session)) is False


def test_must_finish_a_sweep_a_left_path_held_back_on_the_next_call() -> None:
    files = RefusingRemovals()
    bench = Bench(files)
    bench.transcript.append(clear_record(bench.moment))
    bound = bench.plant(all_but_last(bench.bound(bench.session)), before(bench.moment))
    bench.sweep()
    files.refuse = False
    bench.sweep()
    assert bench.present(bound) == []


def test_control_no_transcript_sweeps_nothing() -> None:
    bench, _ = cleared()
    assert goal_clear.sweep(bench.session, generated.lowercase_token(), bench.place()) == []


def test_control_a_transcript_path_of_none_sweeps_nothing() -> None:
    bench, _ = cleared()
    assert goal_clear.sweep(bench.session, None, bench.place()) == []


def test_control_a_latch_that_does_not_parse_names_no_clear() -> None:
    bench = Bench()
    path = goal_clear.latch_path(bench.local_root, bench.session)
    bench.files.write_text(path, generated.text())
    assert goal_clear.swept_marker(path, bench.files) is None


def test_must_read_a_zulu_timestamp_as_utc_seconds() -> None:
    moment = datetime.fromtimestamp(generated.number(), UTC)
    stamp = moment.replace(tzinfo=None).isoformat() + utc_marks.ZULU
    assert goal_clear.clear_seconds({protocol.TIMESTAMP: stamp}) == moment.timestamp()


def test_control_a_timestamp_that_is_no_time_reads_as_none() -> None:
    assert goal_clear.clear_seconds({protocol.TIMESTAMP: generated.text()}) is None


def test_control_a_timestamp_that_is_no_text_reads_as_none() -> None:
    assert goal_clear.clear_seconds({protocol.TIMESTAMP: generated.number()}) is None


def test_must_name_the_session_by_its_id_and_its_transcripts_stem() -> None:
    session, stem = generated.session_id(), generated.lowercase_token()
    assert goal_clear.session_names(session, stem + protocol.TRANSCRIPT_SUFFIX) == [session, stem]


def test_must_name_a_session_whose_stem_is_its_id_once() -> None:
    session = generated.session_id()
    assert goal_clear.session_names(session, session + protocol.TRANSCRIPT_SUFFIX) == [session]


def test_must_make_a_session_name_safe_for_a_path() -> None:
    first, second, stem = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    names = goal_clear.session_names(first + os.sep + second, stem + protocol.TRANSCRIPT_SUFFIX)
    assert picks.first(names) == first + safe_names.SAFE_REPLACEMENT + second


def test_a_failing_sweep_never_decides_a_stop_and_is_recorded() -> None:
    errors: list[BaseException] = []
    raising, adapters = Raising(), fake_adapters(errors=errors)
    stop_check.sweep_cleared_goal(generated.session_id(), generated.lowercase_token(), adapters=adapters, sweep=raising)
    assert [str(error) for error in errors] == [raising.message]


def test_the_stop_hook_sweeps_its_session_and_transcript_with_its_adapters() -> None:
    session, transcript, adapters, sweep = (
        generated.session_id(),
        generated.lowercase_token(),
        fake_adapters(),
        Recorder(),
    )
    stop_check.sweep_cleared_goal(session, transcript, adapters=adapters, sweep=sweep)
    assert sweep.args == (session, transcript, adapters)
