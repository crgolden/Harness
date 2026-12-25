import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import goal_clear, goal_pin, stop_bugged, stop_check, work_product_closure
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, safe_names, session_home, text_lines, utc_marks
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import Raising, Recorder
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures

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
        self.opened = transcript_fixtures.placed(self.files.temp, self.session)
        self.transcript: list[Record] = []
        self.asked: list[handle.Session] = []
        self.moment = datetime.fromtimestamp(generated.number(), UTC)
        self.marked = session.TranscriptMark(generated.number())
        self.marked_for: list[handle.Session] = []

    def newest_clear(self, transcript: handle.Session) -> session.LocalCommand | None:
        self.asked.append(transcript)
        transcript_fixtures.write_bytes(self.files, self.opened, compact_lines(*self.transcript))
        return goal_clear.process_sweep(fake_adapters(self.files)).newest_clear(transcript)

    def mark(self, transcript: handle.Session) -> session.TranscriptMark:
        self.marked_for.append(transcript)
        return self.marked

    def place(self) -> goal_clear.Sweep:
        return goal_clear.Sweep(
            self.root,
            self.local_root,
            self.files,
            self.newest_clear,
            self.mark,
            lambda: self.moment,
            generated.lowercase_token(),
        )

    def sweep(self) -> list[str]:
        return goal_clear.sweep(self.session, self.opened, self.place())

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
        protocol.SUBTYPE: protocol.LOCAL_COMMAND,
        protocol.CONTENT: text_lines.LINE_END.join(
            (
                protocol.GOAL_COMMAND_LINE,
                protocol.GOAL_MESSAGE_LINE,
                protocol.COMMAND_ARGS_OPEN + protocol.GOAL_CLEAR_ARGUMENT + protocol.COMMAND_ARGS_CLOSE,
            )
        ),
        protocol.UUID: generated.session_id(),
        protocol.TIMESTAMP: utc_marks.record_stamp(at),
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


def test_must_sweep_only_files_a_writer_names() -> None:
    bench = Bench()
    stop_hook = os.path.join(bench.local_root, claude_temp.CLAUDE_STOP_HOOK)
    declaration = os.path.join(session_home.work_products_dir(bench.root), bench.session + session_home.JSON_SUFFIX)
    assert bench.bound(bench.session) == [
        declaration,
        declaration + claude_temp.EVENTS_SUFFIX,
        work_product_closure.standing_ledger_path(
            os.path.join(bench.local_root, claude_temp.GATE_CADENCE_CACHE), bench.session
        ),
        os.path.join(stop_hook, bench.session + session_home.JSON_SUFFIX),
        os.path.join(stop_hook, bench.session + session_home.QUESTION_SUFFIX),
        goal_pin.latch_path(stop_hook, bench.session, handle.EMPTY),
        stop_bugged.verdict_path(stop_hook, bench.session),
        goal_clear.audit_folder(bench.root, bench.session),
    ]


def test_must_ask_the_sessions_own_transcript_for_the_clear() -> None:
    bench, _ = cleared()
    bench.sweep()
    assert bench.asked == [bench.opened]


def test_control_latch_root_state_under_the_state_root_is_no_goal_bound_path() -> None:
    bench, _ = cleared()
    misplaced = bench.plant(
        [os.path.join(bench.root, claude_temp.CLAUDE_STOP_HOOK, bench.session + session_home.JSON_SUFFIX)],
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
        bench.local_root, claude_temp.CLAUDE_STOP_HOOK, bench.session + generated.file_name(session_home.JSON_SUFFIX)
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
    bench.transcript.append(dict(clear_record(bench.moment), **{protocol.SUBTYPE: generated.lowercase_token()}))
    assert bench.sweep() == []


def test_control_a_goal_whose_condition_starts_with_clear_is_no_clear() -> None:
    bench = Bench()
    arguments = (
        protocol.COMMAND_ARGS_OPEN + protocol.GOAL_CLEAR_ARGUMENT + generated.blank() + generated.lowercase_token()
    )
    content = text_lines.LINE_END.join(
        (protocol.GOAL_COMMAND_LINE, protocol.GOAL_MESSAGE_LINE, arguments + protocol.COMMAND_ARGS_CLOSE)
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
        goal_clear.MARKER_OFFSET: bench.marked,
        goal_clear.MARKER_CLEARED_AT: clear[protocol.TIMESTAMP],
    }


def test_must_ask_the_session_for_the_mark_of_the_swept_transcript() -> None:
    bench, _ = cleared()
    bench.plant([goal_clear.audit_folder(bench.root, bench.session)], before(bench.moment))
    bench.sweep()
    assert bench.marked_for == [bench.opened]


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
    log = os.path.join(bench.local_root, claude_temp.CLAUDE_STOP_HOOK, goal_clear.ERRORS_LOG)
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
    assert goal_clear.sweep(bench.session, handle.named(generated.lowercase_token()), bench.place()) == []


def test_control_an_empty_handle_sweeps_nothing() -> None:
    bench, _ = cleared()
    assert goal_clear.sweep(bench.session, handle.EMPTY, bench.place()) == []


def test_control_a_latch_that_does_not_parse_names_no_clear() -> None:
    bench = Bench()
    path = goal_clear.latch_path(bench.local_root, bench.session)
    bench.files.write_text(path, generated.text())
    assert goal_clear.swept_marker(path, bench.files) is None


def test_must_time_a_clear_by_its_records_zulu_timestamp() -> None:
    bench = Bench()
    clear = clear_record(bench.moment)
    clear[protocol.TIMESTAMP] = bench.moment.replace(tzinfo=None).isoformat() + utc_marks.ZULU
    bench.transcript.append(clear)
    found = bench.newest_clear(bench.opened)
    assert found is not None
    assert goal_clear.clear_seconds(found) == bench.moment.timestamp()


def test_control_a_clear_whose_timestamp_is_no_time_has_no_seconds() -> None:
    bench = Bench()
    clear = clear_record(bench.moment)
    clear[protocol.TIMESTAMP] = generated.text()
    bench.transcript.append(clear)
    found = bench.newest_clear(bench.opened)
    assert found is not None
    assert goal_clear.clear_seconds(found) is None


def test_must_name_the_session_by_its_id_and_its_transcripts_stem() -> None:
    session, stem = generated.session_id(), generated.lowercase_token()
    assert goal_clear.session_names(session, handle.named(transcript_fixtures.transcript_name(stem))) == [session, stem]


def test_must_name_a_session_whose_stem_is_its_id_once() -> None:
    session = generated.session_id()
    assert goal_clear.session_names(session, handle.named(transcript_fixtures.transcript_name(session))) == [session]


def test_must_make_a_session_name_safe_for_a_path() -> None:
    first, second, stem = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    names = goal_clear.session_names(first + os.sep + second, handle.named(transcript_fixtures.transcript_name(stem)))
    assert picks.first(names) == first + safe_names.SAFE_REPLACEMENT + second


def test_a_failing_sweep_never_decides_a_stop_and_is_recorded() -> None:
    errors: list[BaseException] = []
    raising, adapters = Raising(), fake_adapters(errors=errors)
    stop_check.sweep_cleared_goal(generated.session_id(), handle.EMPTY, adapters=adapters, sweep=raising)
    assert [str(error) for error in errors] == [raising.message]


def test_the_stop_hook_sweeps_its_session_and_transcript_with_its_adapters() -> None:
    session, transcript, adapters, sweep = (
        generated.session_id(),
        handle.named(generated.lowercase_token()),
        fake_adapters(),
        Recorder(),
    )
    stop_check.sweep_cleared_goal(session, transcript, adapters=adapters, sweep=sweep)
    assert sweep.args == (session, transcript, adapters)
