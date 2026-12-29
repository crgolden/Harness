import json
import os
import types
import uuid
from datetime import UTC, datetime

from harness.hooks import find_stop_hook_misfires as finder
from harness.hooks import parking_lot_fields
from harness.hooks import stop_check as check
from harness.shared import hook_marks, plain_words, session_home, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests import picks, words
from tests.fakes import FakeFiles, RefusingAppends, fake_adapters
from tests.transcripts import transcript_fixtures
from tests.words import word

ITEM_JOIN = ": "
PATH_JOIN = "/"


class RefusingWrites(FakeFiles):
    def write_text(self, path: str, text: str) -> None:
        raise PermissionError(path)


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.errors: list[BaseException] = []
        self.moment = datetime.now(UTC)
        self.root = os.path.join(word(), word())
        self.safe_id = generated.session_id()
        self.refused = check.Refused(
            files=self.files, clock=lambda: self.moment, record=self.errors.append, deferred={}
        )

    @property
    def path(self) -> str:
        return os.path.join(self.root, self.safe_id + session_home.JSON_SUFFIX)

    def holds(self, state: object) -> str:
        self.files.write_text(self.path, json.dumps(state))
        return self.path

    def state(self) -> object:
        return json.loads(self.files.read_text(self.path))


def open_item() -> tuple[str, str]:
    path = PATH_JOIN.join((word(), word() + plain_words.FULL_STOP + word()))
    return word(), path + ITEM_JOIN + word()


def refused_then_resent(
    first_items: list[tuple[str, str]],
    then_items: list[tuple[str, str]],
    first_kind: str = stop_tokens.QUEUED,
    then_kind: str = stop_tokens.QUEUED,
) -> bool:
    bench = Bench()
    first = check.refusal_fact(first_kind, first_items)
    check.save_refused_fact(bench.root, bench.safe_id, first_kind, first, refused=bench.refused)
    then = check.refusal_fact(then_kind, then_items)
    return check.resends_refused_fact(bench.root, bench.safe_id, then_kind, then, refused=bench.refused)


def test_must_read_a_stored_mapping_past_a_byte_order_mark() -> None:
    state = {word(): word()}
    assert check.stored_mapping(plain_words.BYTE_ORDER_MARK + json.dumps(state)) == state


def test_must_read_a_stored_value_that_is_no_mapping_as_empty() -> None:
    assert check.stored_mapping(json.dumps([word()])) == {}


def test_must_flag_a_queued_resent_while_the_same_open_item_waits_on_nothing() -> None:
    items = [open_item()]
    assert refused_then_resent(items, list(items))


def test_control_a_resend_once_the_item_is_done_is_not_flagged() -> None:
    assert not refused_then_resent([open_item()], [])


def test_control_a_different_open_item_is_not_the_same_fact() -> None:
    assert not refused_then_resent([open_item()], [open_item()])


def test_control_another_token_is_not_this_checks() -> None:
    items = [open_item()]
    assert not refused_then_resent(items, list(items), then_kind=stop_tokens.DONE)


def test_control_no_saved_fact_is_no_resend() -> None:
    bench = Bench()
    fact = check.refusal_fact(stop_tokens.QUEUED, [open_item()])
    assert not check.resends_refused_fact(bench.root, bench.safe_id, stop_tokens.QUEUED, fact, refused=bench.refused)


def test_control_a_saved_fact_that_is_no_json_is_no_resend() -> None:
    bench = Bench()
    bench.files.write_text(os.path.join(bench.root, bench.safe_id + check.SAME_REFUSAL_SUFFIX), word())
    fact = check.refusal_fact(stop_tokens.QUEUED, [open_item()])
    assert not check.resends_refused_fact(bench.root, bench.safe_id, stop_tokens.QUEUED, fact, refused=bench.refused)


def test_must_save_no_fact_for_a_stop_that_claims_no_finished_work() -> None:
    bench = Bench()
    check.save_refused_fact(bench.root, bench.safe_id, stop_tokens.NEEDED, None, refused=bench.refused)
    assert bench.files.texts == {}


def test_control_a_needed_stop_has_no_fact() -> None:
    assert check.refusal_fact(stop_tokens.NEEDED, [open_item()]) is None


def test_control_a_waiting_stop_has_no_fact() -> None:
    assert check.refusal_fact(stop_tokens.WAITING, [open_item()]) is None


def test_control_a_question_has_no_fact() -> None:
    assert check.refusal_fact(parking_lot_fields.QUESTION, [open_item()]) is None


def test_control_no_stop_kind_has_no_fact() -> None:
    assert check.refusal_fact(None, [open_item()]) is None


def test_must_name_gaming_and_the_items_file_in_the_one_line_refusal() -> None:
    repo, item = open_item()
    reason = check.same_refusal_reason(stop_tokens.QUEUED, [(repo, item)], hook_marks.STOP_HOOK_MARK + word())
    line = check.unearned_text(reason, None, uuid.uuid4().hex)
    opening = check.opening(check.SAME_REFUSAL_OPENING).strip()
    file = repo + PATH_JOIN + picks.first(item.split(ITEM_JOIN))
    assert (file in line, opening in line) == (True, True)


def test_must_read_a_missing_stop_state_as_empty_and_record_nothing() -> None:
    bench = Bench()
    assert (check.read_stop_state(bench.path, refused=bench.refused), bench.errors) == ({}, [])


def test_must_read_a_stop_state_that_is_no_json_as_empty_and_record_it() -> None:
    bench = Bench()
    bench.files.write_text(bench.path, word())
    state = check.read_stop_state(bench.path, refused=bench.refused)
    assert (state, [type(error) for error in bench.errors]) == ({}, [json.JSONDecodeError])


def test_must_read_a_stop_state_that_is_no_object_as_empty() -> None:
    bench = Bench()
    assert check.read_stop_state(bench.holds([word()]), refused=bench.refused) == {}


def test_control_a_stop_state_object_is_read() -> None:
    bench = Bench()
    state = {check.STATE_TAG: word()}
    assert check.read_stop_state(bench.holds(state), refused=bench.refused) == state


def test_must_read_the_refused_stops_state_after_a_refusal() -> None:
    bench = Bench()
    state = {check.STATE_KIND: stop_tokens.WAITING, check.STATE_TAG: word()}
    assert check.refused_stop_state(bench.holds(state), True, refused=bench.refused) == state


def test_control_a_first_stop_reads_no_refused_state() -> None:
    bench = Bench()
    assert check.refused_stop_state(bench.holds({check.STATE_TAG: word()}), False, refused=bench.refused) == {}


def test_control_a_missing_refused_state_is_empty() -> None:
    bench = Bench()
    assert check.refused_stop_state(bench.path, True, refused=bench.refused) == {}


def test_control_a_refused_state_that_is_no_json_is_empty() -> None:
    bench = Bench()
    bench.files.write_text(bench.path, word())
    assert check.refused_stop_state(bench.path, True, refused=bench.refused) == {}


def ejected(bench: Bench, marker: str, tag: str) -> str:
    return bench.holds({check.EJECTED: True, check.EJECTMARKER: marker, check.STATE_TAG: tag + stop_tokens.TOKEN_COLON})


def test_must_owe_an_eject_with_no_tool_call_since_and_the_same_operator_message() -> None:
    bench, marker, tag = Bench(), word(), word()
    assert check.eject_owed(ejected(bench, marker, tag), check.NO_COUNT, marker, refused=bench.refused) == tag


def test_must_forget_an_eject_a_tool_call_paid() -> None:
    bench, marker = Bench(), word()
    paid = check.eject_owed(ejected(bench, marker, word()), generated.number(), marker, refused=bench.refused)
    state = bench.state()
    assert (paid, isinstance(state, dict) and check.EJECTED in state) == (None, False)


def test_must_pay_an_eject_with_an_operator_message_since() -> None:
    bench = Bench()
    assert check.eject_owed(ejected(bench, word(), word()), check.NO_COUNT, word(), refused=bench.refused) is None


def test_must_record_a_paid_eject_whose_state_cannot_be_written_and_still_pay_it() -> None:
    bench, marker = Bench(RefusingWrites()), word()
    bench.files.texts[bench.path] = json.dumps({check.EJECTED: True, check.EJECTMARKER: marker})
    paid = check.eject_owed(bench.path, generated.number(), marker, refused=bench.refused)
    assert (paid, [type(error) for error in bench.errors]) == (None, [PermissionError])


def test_control_no_eject_in_the_state_owes_nothing() -> None:
    bench, marker = Bench(), word()
    assert (
        check.eject_owed(bench.holds({check.EJECTMARKER: marker}), check.NO_COUNT, marker, refused=bench.refused)
        is None
    )


def test_control_a_missing_state_owes_no_eject() -> None:
    bench = Bench()
    assert check.eject_owed(bench.path, check.NO_COUNT, word(), refused=bench.refused) is None


def test_must_zero_only_the_streak_and_run_on_an_earned_stop() -> None:
    bench, key, value = Bench(), word(), word()
    bench.holds({check.STREAK: generated.number(), check.IDLE_RUN: generated.number(), key: value})
    check.reset_refusal_streak(bench.root, bench.safe_id, refused=bench.refused)
    assert bench.state() == {check.STREAK: check.NO_COUNT, check.IDLE_RUN: check.NO_COUNT, key: value}


def test_must_create_the_state_an_earned_stop_resets_when_none_exists() -> None:
    bench = Bench()
    check.reset_refusal_streak(bench.root, bench.safe_id, refused=bench.refused)
    assert bench.state() == {check.STREAK: check.NO_COUNT, check.IDLE_RUN: check.NO_COUNT}


def test_must_reset_the_streak_over_a_state_that_is_no_object() -> None:
    bench = Bench()
    bench.holds([word()])
    check.reset_refusal_streak(bench.root, bench.safe_id, refused=bench.refused)
    assert bench.state() == {check.STREAK: check.NO_COUNT, check.IDLE_RUN: check.NO_COUNT}


def test_must_record_a_reset_that_cannot_be_written() -> None:
    bench = Bench(RefusingWrites())
    check.reset_refusal_streak(bench.root, bench.safe_id, refused=bench.refused)
    assert [type(error) for error in bench.errors] == [PermissionError]


def test_control_an_earned_stop_clears_the_idle_run() -> None:
    bench, marker = Bench(), word()
    bench.holds({check.STREAKMARKER: marker, check.IDLE_RUN: generated.positive_below(check.IDLE_RUN_LIMIT)})
    check.reset_refusal_streak(bench.root, bench.safe_id, refused=bench.refused)
    state = bench.state()
    assert isinstance(state, dict)
    assert check.idle_run(state, marker, check.NO_COUNT) == check.ONE_REFUSAL


def test_must_read_a_missing_state_as_a_clear_streak_and_record_nothing() -> None:
    bench = Bench()
    assert (check.streak_clear(bench.root, bench.safe_id, refused=bench.refused), bench.errors) == (True, [])


def test_must_read_a_zero_streak_as_clear() -> None:
    bench = Bench()
    bench.holds({check.STREAK: check.NO_COUNT})
    assert check.streak_clear(bench.root, bench.safe_id, refused=bench.refused)


def test_control_a_refused_streak_is_not_clear() -> None:
    bench = Bench()
    bench.holds({check.STREAK: generated.number()})
    assert not check.streak_clear(bench.root, bench.safe_id, refused=bench.refused)


def test_must_record_an_unreadable_streak_and_read_it_not_clear() -> None:
    bench = Bench()
    bench.files.write_text(bench.path, word())
    clear = check.streak_clear(bench.root, bench.safe_id, refused=bench.refused)
    assert (clear, [type(error) for error in bench.errors]) == (False, [json.JSONDecodeError])


def pending(bench: Bench, record: object) -> None:
    bench.files.write_text(os.path.join(bench.root, bench.safe_id + session_home.QUESTION_SUFFIX), json.dumps(record))


def test_must_read_back_the_asks_a_stop_saved_under_its_operator_message() -> None:
    bench, marker, asks = Bench(), word(), [word(), word()]
    check.save_pending_asks(bench.root, bench.safe_id, marker, asks, refused=bench.refused)
    assert check.load_pending_asks(bench.root, bench.safe_id, marker, refused=bench.refused) == asks


def test_must_keep_only_the_newest_pending_asks() -> None:
    bench, marker = Bench(), word()
    newest = [word() for _ in range(check.PENDING_ASKS_KEPT)]
    older = [word() for _ in range(generated.count())]
    check.save_pending_asks(bench.root, bench.safe_id, marker, [*older, *newest], refused=bench.refused)
    kept = check.load_pending_asks(bench.root, bench.safe_id, marker, refused=bench.refused)
    assert kept == newest


def test_control_asks_saved_under_another_operator_message_are_not_pending() -> None:
    bench = Bench()
    check.save_pending_asks(bench.root, bench.safe_id, word(), [word()], refused=bench.refused)
    assert check.load_pending_asks(bench.root, bench.safe_id, word(), refused=bench.refused) == []


def test_must_read_a_single_pending_question() -> None:
    bench, marker, question = Bench(), word(), word()
    pending(bench, {check.MARKER: marker, parking_lot_fields.QUESTION: question})
    assert check.load_pending_asks(bench.root, bench.safe_id, marker, refused=bench.refused) == [question]


def test_control_a_blank_pending_question_is_no_ask() -> None:
    bench, marker = Bench(), word()
    pending(bench, {check.MARKER: marker, parking_lot_fields.QUESTION: plain_words.SPACE})
    assert check.load_pending_asks(bench.root, bench.safe_id, marker, refused=bench.refused) == []


def test_control_a_blank_ask_in_the_list_is_dropped() -> None:
    bench, marker, ask = Bench(), word(), word()
    pending(bench, {check.MARKER: marker, check.OPERATOR_ASKS_COLLECTION: [ask, plain_words.SPACE]})
    assert check.load_pending_asks(bench.root, bench.safe_id, marker, refused=bench.refused) == [ask]


def test_control_a_pending_record_with_no_marker_holds_no_ask() -> None:
    bench = Bench()
    pending(bench, {check.OPERATOR_ASKS_COLLECTION: [word()]})
    assert check.load_pending_asks(bench.root, bench.safe_id, None, refused=bench.refused) == []


def test_must_return_the_path_of_pending_asks_that_could_not_be_saved() -> None:
    bench = Bench(RefusingWrites())
    unsaved = check.save_pending_asks(bench.root, bench.safe_id, word(), [word()], refused=bench.refused)
    assert unsaved == os.path.join(bench.root, bench.safe_id + session_home.QUESTION_SUFFIX)


def test_must_find_asks_a_refused_stop_recorded() -> None:
    bench, marker = Bench(), word()
    check.save_pending_asks(bench.root, bench.safe_id, marker, [word()], was_refused=True, refused=bench.refused)
    assert check.pending_asks_from_refused_stop(bench.root, bench.safe_id, marker, refused=bench.refused)


def test_control_asks_an_earned_stop_recorded_are_no_refused_stops() -> None:
    bench, marker = Bench(), word()
    check.save_pending_asks(bench.root, bench.safe_id, marker, [word()], refused=bench.refused)
    assert not check.pending_asks_from_refused_stop(bench.root, bench.safe_id, marker, refused=bench.refused)


def test_control_no_pending_record_holds_no_refused_asks() -> None:
    bench = Bench()
    assert not check.pending_asks_from_refused_stop(bench.root, bench.safe_id, word(), refused=bench.refused)


def asked_while_refused(bench: Bench, marker: str, ask: str, relayed: bool) -> list[str]:
    stop = types.SimpleNamespace(
        decision=check.Decision(refused=bench.refused),
        state_root=bench.root,
        safe_id=bench.safe_id,
        operator_marker=marker,
        signal=check.QUESTION_SIGNAL,
        shown=[ask],
        pending=[],
        unparked=[],
        unparked_ask=None,
        relayed=relayed,
    )
    check.save_refused_asks(stop)
    return check.load_pending_asks(bench.root, bench.safe_id, marker, refused=bench.refused)


def test_must_record_the_ask_a_refused_stop_showed() -> None:
    bench, marker, ask = Bench(), word(), word()
    assert asked_while_refused(bench, marker, ask, False) == [ask]
    assert check.pending_asks_from_refused_stop(bench.root, bench.safe_id, marker, refused=bench.refused)


def test_control_a_relayed_ask_of_a_refused_stop_is_not_recorded() -> None:
    assert asked_while_refused(Bench(), word(), word(), True) == []


def reason_of(bench: Bench) -> str:
    return hook_marks.STOP_HOOK_MARK + plain_words.SPACE + word() + plain_words.FULL_STOP


def test_must_save_the_full_reason_with_the_help_line() -> None:
    bench, reason, text = Bench(), reason_of(Bench()), word()
    path = check.save_full_reason(bench.root, bench.safe_id, reason, text, refused=bench.refused)
    assert path is not None
    saved = bench.files.read_text(path)
    assert (
        saved
        == check.unearned_text(reason, text) + text_lines.LINE_END + check.said(check.HOOK_HELPS) + text_lines.LINE_END
    )


def test_must_keep_every_refusal_in_the_history_when_the_reason_file_is_overwritten() -> None:
    bench, first, second = Bench(), reason_of(Bench()), reason_of(Bench())
    check.save_full_reason(bench.root, bench.safe_id, first, word(), refused=bench.refused)
    path = check.save_full_reason(bench.root, bench.safe_id, second, word(), refused=bench.refused)
    history = bench.files.read_text(os.path.join(bench.root, bench.safe_id + check.REFUSAL_HISTORY_SUFFIX))
    shown = (picks.last(first.split(plain_words.SPACE)), picks.last(second.split(plain_words.SPACE)))
    assert path is not None
    assert picks.first(shown) not in bench.files.read_text(path)
    assert history.index(picks.first(shown)) < history.index(picks.second(shown))


def test_must_stamp_each_history_entry_with_the_stores_moment() -> None:
    bench = Bench()
    check.save_full_reason(bench.root, bench.safe_id, reason_of(bench), word(), refused=bench.refused)
    history = bench.files.read_text(os.path.join(bench.root, bench.safe_id + check.REFUSAL_HISTORY_SUFFIX))
    assert history.startswith(check.HISTORY_ENTRY_MARK + bench.moment.isoformat() + text_lines.LINE_END)


def test_control_a_reason_that_cannot_be_written_names_no_file() -> None:
    bench = Bench(RefusingWrites())
    assert check.save_full_reason(bench.root, bench.safe_id, reason_of(bench), word(), refused=bench.refused) is None


def test_control_no_state_root_saves_no_reason() -> None:
    bench = Bench()
    assert check.save_full_reason(None, bench.safe_id, reason_of(bench), word(), refused=bench.refused) is None


def test_must_write_one_facts_row_stamped_with_the_stores_moment() -> None:
    bench, signal = Bench(), word()
    facts = check.read_facts(
        handle.EMPTY,
        files=bench.files,
        lines=fake_adapters(),
        held=fake_adapters(),
        record=list[BaseException]().append,
    )
    check.write_facts(bench.root, bench.safe_id, signal, facts, handle.EMPTY, refused=bench.refused)
    written = bench.files.read_text(os.path.join(bench.root, check.FACTS_LOG))
    assert written == check.facts_line(bench.moment, bench.safe_id, signal, facts, handle.EMPTY)


def facts_fields(transcript: handle.Session) -> list[str]:
    return check.facts_line(datetime.now(UTC), word(), word(), {}, transcript).split(check.FACT_JOIN)


def test_must_name_the_transcripts_session_in_a_facts_row() -> None:
    session_id = generated.session_id()
    transcript = transcript_fixtures.placed(words.folder(word()), session_id)
    assert finder.FILE_FIELD + finder.EQUALS + session_id in facts_fields(transcript)


def test_control_a_facts_row_with_no_transcript_names_none() -> None:
    assert finder.FILE_FIELD + finder.EQUALS + check.FACT_NONE in facts_fields(handle.EMPTY)


def test_must_cut_and_flatten_the_head_of_a_facts_row() -> None:
    lines = [word() * check.FACT_HEAD_WIDTH, word()]
    facts = {check.ASSISTANT_TEXT: text_lines.LINE_END.join(lines)}
    line = check.facts_line(datetime.now(UTC), word(), word(), facts, handle.EMPTY)
    fields = line.rstrip(text_lines.LINE_END).split(check.FACT_JOIN)
    assert check.FACT_HEAD_FIELD + picks.first(lines)[: check.FACT_HEAD_WIDTH] in fields


def test_must_flatten_line_breaks_in_the_head_of_a_facts_row() -> None:
    lines = [word(), word()]
    facts = {check.ASSISTANT_TEXT: text_lines.LINE_END.join(lines)}
    line = check.facts_line(datetime.now(UTC), word(), word(), facts, handle.EMPTY)
    fields = line.rstrip(text_lines.LINE_END).split(check.FACT_JOIN)
    assert check.FACT_HEAD_FIELD + plain_words.SPACE.join(lines) in fields


def test_must_record_a_facts_row_that_cannot_be_written() -> None:
    bench = Bench(RefusingAppends())
    record = list[BaseException]().append
    facts = check.read_facts(
        handle.EMPTY, files=bench.files, lines=fake_adapters(), held=fake_adapters(), record=record
    )
    check.write_facts(bench.root, bench.safe_id, word(), facts, handle.EMPTY, refused=bench.refused)
    assert [type(error) for error in bench.errors] == [FileNotFoundError]


def test_must_build_the_live_refused_store_over_the_handed_files() -> None:
    adapters = fake_adapters()
    live = check.process_refused(adapters)
    assert (live.files, isinstance(live.clock(), datetime)) == (adapters.files, True)
