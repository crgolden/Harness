import dataclasses
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

import pytest

from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from harness.transcripts import columns, handle, session, store, transcript_file
from tests.fakes import NOTHING_COUNTED, FakeFiles, FakeStores, LookedUpFiles, fake_adapters
from tests.transcript_records import (
    Record,
    background_launch,
    compact_lines,
    task_notification,
    tool_result,
    tool_use,
    user,
)
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

EDIT_TOOLS = (protocol.EDIT,)


@dataclasses.dataclass
class Bench:
    files: FakeFiles = dataclasses.field(default_factory=FakeFiles)
    stores: FakeStores = dataclasses.field(default_factory=FakeStores)
    errors: list[BaseException] = dataclasses.field(default_factory=list)

    def __post_init__(self) -> None:
        self.adapters = fake_adapters(self.files, self.errors, stores=self.stores)
        self.transcript = transcript_fixtures.placed(folder(word()), word())
        self.write(self.transcript, user(word()))

    def write(self, transcript: handle.Session, *records: Record) -> handle.Session:
        return transcript_fixtures.write_bytes(self.files, transcript, compact_lines(*records))

    def subagent(self, *records: Record) -> handle.Session:
        return self.write(transcript_fixtures.subagent(self.transcript, word()), *records)

    def store_of(self, transcript: handle.Session) -> str:
        root = store.process_transcripts(self.adapters).root
        return store.store_file(root, transcript_fixtures.cli_path(transcript), self.files)

    def opened(self, transcript: handle.Session, ask: Callable[[], object]) -> int:
        held = self.store_of(transcript)
        before = self.stores.snapshots.count(held)
        with session.one_read():
            ask()
        return self.stores.snapshots.count(held) - before

    def edited(self) -> dict[str, session.EditedFile]:
        return session.known(session.edited_files(self.transcript, EDIT_TOOLS, transcripts=self.adapters))

    def edited_at(self, target: str) -> dict[str, session.EditedFile]:
        targets = [columns.spelled_path(target)]
        return session.known(session.edited_files_at(self.transcript, EDIT_TOOLS, targets, transcripts=self.adapters))

    def running(self) -> dict[str, str | None]:
        return session.known(session.running_tasks(self.transcript, transcripts=self.adapters))


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def at_time(record: Record, at: datetime) -> Record:
    return {**record, protocol.TIMESTAMP: at.isoformat()}


def edit(target: str, at: datetime | None = None) -> list[Record]:
    tool_id = generated.lowercase_token()
    called = tool_use(protocol.EDIT, {protocol.FILE_PATH: target}, tool_id)
    return [at_time(called, at or moment()), tool_result(word(), tool_id)]


def shell(at: datetime | None = None) -> list[Record]:
    tool_id = generated.lowercase_token()
    called = at_time(tool_use(protocol.POWERSHELL, {protocol.COMMAND: word()}, tool_id), at or moment())
    return [called, tool_result(word(), tool_id)]


def failed_shell(at: datetime) -> list[Record]:
    called, answered = shell(at)
    answered[protocol.MESSAGE][protocol.CONTENT][0][protocol.IS_ERROR] = True
    return [called, answered]


def judging(target: str) -> session.EditJudging:
    return session.EditJudging((), (protocol.POWERSHELL,), lambda _call: (target,), word())


def test_must_open_no_finished_subagent_asked_the_same_question_again() -> None:
    bench = Bench()
    helper = bench.subagent(*edit(folder(word())))
    assert [bench.opened(helper, bench.edited) for _ in range(store.PREVIOUS)] == [store.NEWEST, NOTHING_COUNTED]


def test_must_answer_from_the_session_what_a_finished_subagent_edited() -> None:
    bench, target = Bench(), folder(word())
    bench.subagent(*edit(target))
    first = bench.edited()
    assert (list(first), bench.edited()) == ([columns.spelled_path(target)], first)


def test_control_a_subagent_whose_file_changed_is_opened_again_and_its_new_edit_answered() -> None:
    bench, first, second = Bench(), folder(word()), folder(word())
    held = edit(first)
    helper = bench.subagent(*held)
    bench.edited()
    bench.write(helper, *held, *edit(second))
    keys = {columns.spelled_path(first), columns.spelled_path(second)}
    assert (bench.opened(helper, bench.edited), set(bench.edited())) == (store.NEWEST, keys)


def test_must_open_no_finished_subagent_for_a_file_never_asked_about_that_it_never_edited() -> None:
    bench = Bench()
    helper = bench.subagent(*edit(folder(word())))
    bench.edited_at(folder(word()))
    assert bench.opened(helper, lambda: bench.edited_at(folder(word()))) == NOTHING_COUNTED


def test_control_a_file_never_asked_about_that_a_finished_subagent_edited_is_found() -> None:
    bench, target = Bench(), folder(word())
    bench.subagent(*edit(target))
    bench.edited_at(folder(word()))
    assert list(bench.edited_at(target)) == [columns.spelled_path(target)]


def test_must_open_each_subagent_once_however_many_questions_one_read_asks() -> None:
    bench = Bench()
    helper = bench.subagent(*edit(folder(word())))

    def both() -> None:
        bench.edited()
        bench.running()

    assert bench.opened(helper, both) == store.NEWEST


def test_must_find_a_task_a_finished_subagent_heard_end_when_the_session_launches_it_later() -> None:
    bench = Bench()
    records, task, _ = background_launch(folder(word()), word())
    bench.subagent(task_notification(task))
    bench.running()
    bench.write(bench.transcript, user(word()), *records)
    assert bench.running() == {}


def test_must_ask_a_finished_subagent_again_after_its_shell_calls_were_judged() -> None:
    bench, target = Bench(), folder(word())
    helper = bench.subagent(*shell())
    judged = judging(target)

    def ask() -> dict[str, session.EditedFile]:
        return session.known(session.judged_targets(bench.transcript, judged, transcripts=bench.adapters))

    opened = [bench.opened(helper, ask) for _ in range(store.PREVIOUS + store.NEWEST)]
    assert (opened, list(ask())) == ([store.NEWEST, store.NEWEST, NOTHING_COUNTED], [target])


def test_must_drop_a_subagents_kept_answers_when_another_judge_writes_its_verdicts() -> None:
    bench, first, second = Bench(), folder(word()), folder(word())
    bench.subagent(*shell())
    earlier, newer = judging(first), judging(second)
    found = [
        list(session.known(session.judged_targets(bench.transcript, judged, transcripts=bench.adapters)))
        for judged in (earlier, earlier, newer, newer)
    ]
    assert found == [[first], [first], [second], [second]]


def commanded(call: session.ToolCall) -> str:
    return str(call.input[protocol.COMMAND])


def judged_gate(_command: str) -> bool:
    return True


def no_probe(_command: str) -> bool:
    return False


def gates_of(bench: Bench, judged: session.HistoryJudging, checkout: str) -> list[str]:
    ask = session.HistoryAsk(checkout, None)
    found = session.known(session.newest_history_gates(bench.transcript, judged, ask, transcripts=bench.adapters))
    return [gate.command for gate in found]


def gate_judging(checkout_of: session.CheckoutOf) -> session.HistoryJudging:
    return session.HistoryJudging(
        (protocol.POWERSHELL,), commanded, word(), judged_gate, word(), judged_gate, checkout_of, no_probe
    )


def test_must_open_no_finished_subagent_for_a_checkout_never_asked_about_that_it_never_gated() -> None:
    bench, judged = Bench(), gate_judging(lambda command: command)
    helper = bench.subagent(*shell())
    first = [gates_of(bench, judged, word()) for _ in range(store.PREVIOUS)]
    opened = bench.opened(helper, lambda: gates_of(bench, judged, word()))
    assert ([len(found) for found in first], opened) == ([store.NEWEST] * store.PREVIOUS, NOTHING_COUNTED)


def test_control_a_checkout_never_asked_about_that_a_finished_subagent_gated_is_found() -> None:
    bench, judged = Bench(), gate_judging(lambda command: command)
    older, newer = shell(), shell()
    bench.subagent(*older, *newer)
    gated = older[0][protocol.MESSAGE][protocol.CONTENT][0][protocol.TOOL_INPUT_FIELD][protocol.COMMAND]
    before = [gated in gates_of(bench, judged, word()) for _ in range(store.PREVIOUS)]
    assert (before, gated in gates_of(bench, judged, gated)) == ([False] * store.PREVIOUS, True)


def test_must_save_no_answer_under_a_generation_that_moved_on() -> None:
    bench = Bench()
    helper = bench.subagent(*edit(folder(word())))
    bench.edited()
    own, asked = bench.store_of(bench.transcript), bench.store_of(helper)
    key = (asked, word(), word())
    bench.stores.write(own, [(store.NEXT_GENERATION, (asked,))])
    bench.stores.write(own, [(store.ADD_ANSWER, (*key, word(), asked, store.FIRST_GENERATION))])
    assert bench.stores.read(own, store.READ_ANSWER, key) == []


def test_control_an_answer_is_saved_under_the_generation_it_was_read_in() -> None:
    bench, kept = Bench(), word()
    helper = bench.subagent(*edit(folder(word())))
    bench.edited()
    own, asked = bench.store_of(bench.transcript), bench.store_of(helper)
    key = (asked, word(), word())
    bench.stores.write(own, [(store.ADD_ANSWER, (*key, kept, asked, store.FIRST_GENERATION))])
    assert bench.stores.read(own, store.READ_ANSWER, key) == [(kept,)]


def test_must_answer_the_newest_edit_of_a_file_the_session_and_a_subagent_both_edited() -> None:
    bench, target, earlier = Bench(), folder(word()), moment()
    later = datetime.fromtimestamp(earlier.timestamp() + generated.number(), UTC)
    bench.write(bench.transcript, *edit(target, earlier))
    bench.subagent(*edit(target, later))
    assert bench.edited()[columns.spelled_path(target)].at == later


def test_control_an_older_edit_by_a_subagent_leaves_the_sessions_own_newest() -> None:
    bench, target, earlier = Bench(), folder(word()), moment()
    later = datetime.fromtimestamp(earlier.timestamp() + generated.number(), UTC)
    bench.write(bench.transcript, *edit(target, later))
    bench.subagent(*edit(target, earlier))
    assert bench.edited()[columns.spelled_path(target)].at == later


def test_control_a_session_asked_about_alone_leaves_its_subagents_out() -> None:
    bench = Bench()
    bench.subagent(*shell())
    judged = judging(folder(word()))
    assert session.judged_targets(bench.transcript, judged, transcripts=bench.adapters, alone=True) == {}


def test_must_answer_unavailable_when_the_session_itself_is_missing() -> None:
    bench = Bench()
    transcript_fixtures.remove(bench.files, bench.transcript)
    found = session.edited_files(bench.transcript, EDIT_TOOLS, transcripts=bench.adapters)
    assert found is session.Unavailable.MISSING


def test_must_answer_the_newest_landed_shell_edit_since_a_moment() -> None:
    bench, target, since = Bench(), folder(word()), moment()
    first = datetime.fromtimestamp(since.timestamp() + generated.number(), UTC)
    second = datetime.fromtimestamp(first.timestamp() + generated.number(), UTC)
    bench.write(bench.transcript, *shell(first), *shell(second))
    found = session.judged_targets_since(bench.transcript, since, judging(target), transcripts=bench.adapters)
    assert session.known(found)[target].at == second


def test_control_a_shell_edit_before_the_moment_is_not_answered() -> None:
    bench, earlier = Bench(), moment()
    since = datetime.fromtimestamp(earlier.timestamp() + generated.number(), UTC)
    bench.write(bench.transcript, *shell(earlier))
    judged = judging(folder(word()))
    assert session.judged_targets_since(bench.transcript, since, judged, transcripts=bench.adapters) == {}


def test_must_answer_a_shell_edit_with_no_result_yet() -> None:
    bench, target, since = Bench(), folder(word()), moment()
    later = datetime.fromtimestamp(since.timestamp() + generated.number(), UTC)
    called, _ = shell(later)
    bench.write(bench.transcript, called)
    found = session.judged_targets_since(bench.transcript, since, judging(target), transcripts=bench.adapters)
    assert session.known(found)[target].at == later


def test_control_a_shell_edit_whose_result_failed_is_not_answered() -> None:
    bench, since = Bench(), moment()
    later = datetime.fromtimestamp(since.timestamp() + generated.number(), UTC)
    bench.write(bench.transcript, *failed_shell(later))
    judged = judging(folder(word()))
    assert session.judged_targets_since(bench.transcript, since, judged, transcripts=bench.adapters) == {}


def edits_past(bench: Bench, marks: Mapping[str, session.EditMark]) -> session.EditsPast:
    return session.known(session.edits_past(bench.transcript, EDIT_TOOLS, marks, transcripts=bench.adapters))


def failed_edit(target: str) -> list[Record]:
    called, answered = edit(target)
    answered[protocol.MESSAGE][protocol.CONTENT][0][protocol.IS_ERROR] = True
    return [called, answered]


def test_must_answer_only_the_edits_recorded_past_the_marks() -> None:
    bench, first, second = Bench(), folder(word()), folder(word())
    held = edit(first)
    bench.write(bench.transcript, *held)
    before = edits_past(bench, {})
    bench.write(bench.transcript, *held, *edit(second))
    after = edits_past(bench, before.marks)
    assert (list(before.landed), list(after.landed)) == ([columns.spelled_path(first)], [columns.spelled_path(second)])


def test_control_with_nothing_recorded_past_the_marks_no_edit_is_answered() -> None:
    bench = Bench()
    bench.write(bench.transcript, *edit(folder(word())))
    before = edits_past(bench, {})
    assert edits_past(bench, before.marks) == session.EditsPast({}, {}, before.marks)


def test_must_answer_every_edit_of_a_transcript_rewritten_since_the_marks() -> None:
    bench, second = Bench(), folder(word())
    bench.write(bench.transcript, *edit(folder(word())))
    before = edits_past(bench, {})
    bench.write(bench.transcript, *edit(second))
    assert list(edits_past(bench, before.marks).landed) == [columns.spelled_path(second)]


def test_must_answer_an_edit_as_waiting_until_its_result_lands_past_the_marks() -> None:
    bench, target = Bench(), folder(word())
    called, answered = edit(target)
    bench.write(bench.transcript, called)
    before = edits_past(bench, {})
    bench.write(bench.transcript, called, answered)
    after = edits_past(bench, before.marks)
    key = columns.spelled_path(target)
    assert (list(before.waiting), list(before.landed), list(after.waiting), list(after.landed)) == (
        [key],
        [],
        [],
        [key],
    )


def test_control_a_waiting_edit_whose_result_failed_is_answered_no_more() -> None:
    bench = Bench()
    called, answered = failed_edit(folder(word()))
    bench.write(bench.transcript, called)
    before = edits_past(bench, {})
    bench.write(bench.transcript, called, answered)
    after = edits_past(bench, before.marks)
    assert (after.waiting, after.landed) == ({}, {})


def test_must_mark_a_finished_subagents_edits_apart_from_the_sessions_own() -> None:
    bench, target = Bench(), folder(word())
    helper = bench.subagent(*edit(target))
    before = edits_past(bench, {})
    after = edits_past(bench, before.marks)
    assert (list(before.landed), set(before.marks), after.landed) == (
        [columns.spelled_path(target)],
        {session.session_id(helper)},
        {},
    )


def test_must_open_no_finished_subagent_again_once_its_edits_are_marked() -> None:
    bench = Bench()
    helper = bench.subagent(*edit(folder(word())))
    marks = edits_past(bench, {}).marks
    edits_past(bench, marks)
    assert bench.opened(helper, lambda: edits_past(bench, marks)) == NOTHING_COUNTED


def test_must_answer_no_edits_past_the_marks_of_a_missing_transcript() -> None:
    bench = Bench()
    transcript_fixtures.remove(bench.files, bench.transcript)
    found = session.edits_past(bench.transcript, EDIT_TOOLS, {}, transcripts=bench.adapters)
    assert found is session.Unavailable.MISSING


class CountedPaths(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.resolved: list[str] = []

    def real_path(self, path: str) -> str:
        self.resolved.append(path)
        return super().real_path(path)


def resolved_asking(bench: Bench, times: int) -> int:
    counted = bench.files
    assert isinstance(counted, CountedPaths)
    path = transcript_fixtures.cli_path(bench.transcript)
    before = counted.resolved.count(path)
    for _ in range(times):
        session.newest_result(bench.transcript, transcripts=bench.adapters)
    return counted.resolved.count(path) - before


def test_must_work_out_a_transcripts_store_once_however_many_questions_one_read_asks() -> None:
    bench = Bench(CountedPaths())
    with session.one_read():
        once = resolved_asking(bench, store.NEWEST)
        assert (once > NOTHING_COUNTED, resolved_asking(bench, store.PREVIOUS)) == (True, NOTHING_COUNTED)


def test_control_questions_outside_one_read_each_work_the_store_out() -> None:
    bench = Bench(CountedPaths())
    once = resolved_asking(bench, store.NEWEST)
    assert resolved_asking(bench, store.PREVIOUS) == once * store.PREVIOUS


def helper_lookups(ask: Callable[[Bench, handle.Session], object]) -> int:
    files = LookedUpFiles()
    bench = Bench(files)
    helper = bench.subagent(*edit(folder(word())))
    bench.edited()
    files.looked_up.clear()
    with session.one_read():
        ask(bench, helper)
    return files.looked_up.count(transcript_fixtures.cli_path(helper))


def test_must_know_a_finished_subagents_file_from_its_folder_listing_alone() -> None:
    assert helper_lookups(lambda bench, _: bench.edited()) == NOTHING_COUNTED


def test_control_a_subagent_asked_about_by_itself_is_looked_up() -> None:
    def ask(bench: Bench, helper: handle.Session) -> object:
        return session.edited_paths(helper, EDIT_TOOLS, transcripts=bench.adapters)

    assert helper_lookups(ask) > NOTHING_COUNTED


def test_must_name_the_session_transcript_a_subagent_transcript_belongs_to() -> None:
    owner = transcript_fixtures.placed(folder(word()), word())
    helper = transcript_fixtures.subagent(owner, word())
    found = transcript_file.session_transcript(transcript_fixtures.cli_path(helper))
    assert found == transcript_fixtures.cli_path(owner)


def test_control_a_session_transcript_belongs_to_no_other() -> None:
    owner = transcript_fixtures.placed(folder(word()), word())
    assert transcript_file.session_transcript(transcript_fixtures.cli_path(owner)) is None


def warm_cost(subagents: int) -> int:
    bench = Bench()
    for _ in range(subagents):
        bench.subagent(*edit(folder(word())))
    bench.edited()
    before = len(bench.stores.snapshots)
    with session.one_read():
        bench.edited()
        bench.running()
        bench.running()
    with session.one_read():
        settled = len(bench.stores.snapshots)
        bench.edited()
        bench.running()
    assert settled > before
    return len(bench.stores.snapshots) - settled


@pytest.mark.parametrize("subagents", [store.NEWEST, session.WALK_ROWS])
def test_must_open_only_the_sessions_own_store_however_many_subagents_finished(subagents: int) -> None:
    assert warm_cost(subagents) == store.NEWEST


def test_must_read_no_subagent_transcript_again_once_its_answers_are_kept() -> None:
    bench = Bench()
    helper = bench.subagent(*edit(folder(word())))
    bench.edited()
    locks = bench.stores.locks.count(bench.store_of(helper))
    bench.edited()
    assert bench.stores.locks.count(bench.store_of(helper)) == locks
