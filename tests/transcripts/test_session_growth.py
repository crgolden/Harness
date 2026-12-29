import inspect
import typing
from collections import abc
from collections.abc import Callable, Sized
from typing import Any

import pytest

from harness.hooks import parking_lot_fields, transcript_read_lint
from harness.shared import artifact_db_calls, plain_words
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import columns, handle, session, store
from tests.transcripts.growth_traffic import (
    CALLED_TOOLS,
    EDIT_MARKS,
    EDITED_FILE,
    FEEDBACK_MARK,
    LATE_PHRASE,
    PAGE_COLLECTION,
    PAGE_URL,
    PLANTED_GOAL,
    PLANTED_ID,
    PLANTED_SAID,
    QUESTION_ID,
    REPEATED_PROMPT,
    REREAD_BYTES,
    RUNNING_CALL,
    RUNNING_TASK,
    TIMES,
    WITHDRAWN_ID,
    Mark,
    Question,
    sized,
)

NAMES = frozenset(CALLED_TOOLS)
PAGE_KEY = artifact_db_calls.page_key(PAGE_URL)
QUESTION_KEY = session.DocKey(parking_lot_fields.QUESTIONS, QUESTION_ID, PAGE_KEY)
JUDGE = generated.lowercase_token()
HISTORY_JUDGE = generated.lowercase_token()
EDIT_JUDGE = generated.lowercase_token()
EVERY_SHELL_JUDGE = generated.uppercase_token()
KEPT_HISTORY_JUDGE = generated.hex_token()
KEPT_EDIT_JUDGE = generated.hex_token()
JUDGED_COMMAND = generated.text()
UNPLANTED_MARK = generated.lowercase_token()


def every_call(_name: str, _given: object) -> bool:
    return True


def no_call(_name: str, _given: object) -> bool:
    return False


def every_window_start(_given: object, _text: str | None) -> bool:
    return True


def no_window_start(_given: object, _text: str | None) -> bool:
    return False


def every_body(_body: str) -> bool:
    return True


def no_body(_body: str) -> bool:
    return False


def any_file(_path: str) -> bool:
    return True


def no_file(_path: str) -> bool:
    return False


def any_doc(_call: session.DocCall) -> bool:
    return True


def no_doc(_call: session.DocCall) -> bool:
    return False


def said_exactly(text: str, key: str) -> bool:
    return text == key


def judged(_command: str) -> bool:
    return True


def unjudged(_command: str) -> bool:
    return False


def launched_command(_call: session.ToolCall) -> str:
    return JUDGED_COMMAND


def keyed_nowhere(_command: str) -> None:
    return None


def planted_target(call: session.ToolCall) -> tuple[str, ...]:
    return (EDITED_FILE,) if call.id == RUNNING_CALL else ()


def edited_target(_call: session.ToolCall) -> tuple[str, ...]:
    return (EDITED_FILE,)


HISTORY_JUDGING = session.HistoryJudging(
    tuple(CALLED_TOOLS), launched_command, JUDGE, judged, HISTORY_JUDGE, judged, keyed_nowhere, unjudged
)
NEWEST_OF_ANY = session.HistoryAsk(None, None)
EDIT_JUDGING = session.EditJudging((protocol.EDIT,), (protocol.POWERSHELL,), planted_target, EDIT_JUDGE)
EVERY_SHELL_JUDGING = session.EditJudging((), (protocol.POWERSHELL,), edited_target, EVERY_SHELL_JUDGE)
KEPT_HISTORY_JUDGING = HISTORY_JUDGING._replace(gate_name=KEPT_HISTORY_JUDGE)
KEPT_EDIT_JUDGING = EVERY_SHELL_JUDGING._replace(judge_name=KEPT_EDIT_JUDGE)


QUESTIONS: dict[Callable[..., object], Question] = {
    session.result_texts: lambda t, a, m: session.result_texts(t, {PLANTED_ID}, transcripts=a),
    session.newest_write: lambda t, a, m: session.newest_write(t, QUESTION_KEY, any_doc, transcripts=a),
    session.newest_write_on_any_page: lambda t, a, m: session.newest_write_on_any_page(
        t, parking_lot_fields.QUESTIONS, WITHDRAWN_ID, any_doc, transcripts=a
    ),
    session.read_done_after: lambda t, a, m: session.read_done_after(
        t, PAGE_KEY, parking_lot_fields.QUESTIONS, session.TranscriptOrder(store.NO_ROW), transcripts=a
    ),
    session.bare_doc_calls: lambda t, a, m: session.bare_doc_calls(t, parking_lot_fields.QUESTIONS, transcripts=a),
    session.field_doc_calls: lambda t, a, m: session.field_doc_calls(
        t, parking_lot_fields.WITHDRAWN_REASON, parking_lot_fields.QUESTIONS, transcripts=a
    ),
    session.found_versions: lambda t, a, m: session.found_versions(
        t, parking_lot_fields.QUESTIONS, PAGE_KEY, transcripts=a
    ),
    session.published_pages: lambda t, a, m: session.published_pages(t, any_file, transcripts=a),
    session.page_calls: lambda t, a, m: session.page_calls(
        t, PAGE_URL, PAGE_COLLECTION, every_window_start, transcripts=a
    ),
    session.operator_lines_at_most: lambda t, a, m: session.operator_lines_at_most(t, store.NEWEST, transcripts=a),
    session.newest_result: lambda t, a, m: session.newest_result(t, transcripts=a),
    session.sweep_mark: lambda t, a, m: session.sweep_mark(t, transcripts=a),
    session.audited_messages: lambda t, a, m: session.audited_messages(
        t, session.TranscriptMark(m.offset), transcripts=a
    ),
    session.tool_calls: lambda t, a, m: session.tool_calls(t, NAMES, session.CallsSince(m.at), transcripts=a),
    session.judged_calls: lambda t, a, m: session.judged_calls(
        t, JUDGE, {PLANTED_ID: JUDGED_COMMAND}, judged, transcripts=a
    ),
    session.operator_messages_saying: lambda t, a, m: session.operator_messages_saying(
        t, said_exactly, PLANTED_SAID, transcripts=a
    ),
    session.operator_messages_since: lambda t, a, m: session.operator_messages_since(t, m.at, transcripts=a),
    session.newest_said: lambda t, a, m: session.newest_said(t, frozenset({session.Said.TYPED}), transcripts=a),
    session.pinned_goal: lambda t, a, m: session.pinned_goal(t, transcripts=a),
    session.goal_set_at: lambda t, a, m: session.goal_set_at(t, transcripts=a),
    session.opening_goal: lambda t, a, m: session.opening_goal(t, transcripts=a),
    session.first_goal_pin: lambda t, a, m: session.first_goal_pin(t, PLANTED_GOAL, transcripts=a),
    session.stop_goal_verdict: lambda t, a, m: session.stop_goal_verdict(t, transcripts=a),
    session.shown_since_last_call: lambda t, a, m: session.shown_since_last_call(t, None, transcripts=a),
    session.current_turn: lambda t, a, m: session.current_turn(t, transcripts=a),
    session.turn_origin: lambda t, a, m: session.turn_origin(t, transcripts=a),
    session.turn_opening: lambda t, a, m: session.turn_opening(t, transcripts=a),
    session.turn_tool_calls: lambda t, a, m: session.turn_tool_calls(t, NAMES, transcripts=a),
    session.quotable_since_operator: lambda t, a, m: session.quotable_since_operator(t, transcripts=a),
    session.matrix_requests: lambda t, a, m: session.matrix_requests(t, transcripts=a),
    session.reviewer_session: lambda t, a, m: session.reviewer_session(t, transcripts=a),
    session.newest_operator_time: lambda t, a, m: session.newest_operator_time(t, transcripts=a),
    session.first_stamp: lambda t, a, m: session.first_stamp(t, transcripts=a),
    session.session_start: lambda t, a, m: session.session_start(t, transcripts=a),
    session.opened_unprompted: lambda t, a, m: session.opened_unprompted(
        t, session.TranscriptOrder(m.offset), transcripts=a
    ),
    session.unanswered_peer_messages: lambda t, a, m: session.unanswered_peer_messages(t, every_body, transcripts=a),
    session.halts: lambda t, a, m: session.halts(t, transcripts=a),
    session.newest_goal_clear: lambda t, a, m: session.newest_goal_clear(t, transcripts=a),
    session.marked_feedback_count: lambda t, a, m: session.marked_feedback_count(
        t, FEEDBACK_MARK, store.NEWEST, transcripts=a
    ),
    session.doc_write_calls: lambda t, a, m: session.doc_write_calls(t, QUESTION_KEY, NAMES, transcripts=a),
    session.prefixed_writes: lambda t, a, m: session.prefixed_writes(
        t, parking_lot_fields.QUESTIONS, (QUESTION_ID,), transcripts=a
    ),
    session.found_docs: lambda t, a, m: session.found_docs(
        t, parking_lot_fields.QUESTIONS, (QUESTION_ID,), transcripts=a
    ),
    session.newest_doc_writes: lambda t, a, m: session.newest_doc_writes(
        t, parking_lot_fields.QUESTIONS, PAGE_KEY, any_doc, transcripts=a
    ),
    session.edited_files: lambda t, a, m: session.edited_files(t, (protocol.EDIT,), transcripts=a),
    session.edited_files_named: lambda t, a, m: session.edited_files_named(
        t, (protocol.EDIT,), (EDITED_FILE,), transcripts=a
    ),
    session.edited_paths: lambda t, a, m: session.edited_paths(t, (protocol.EDIT,), transcripts=a),
    session.edited_files_at: lambda t, a, m: session.edited_files_at(
        t, (protocol.EDIT,), (columns.spelled_path(EDITED_FILE),), transcripts=a
    ),
    session.edits_past: lambda t, a, m: EDIT_MARKS.past(
        t, lambda marks: session.edits_past(t, (protocol.EDIT,), marks, transcripts=a)
    ),
    session.store_sweep: lambda t, a, m: session.store_sweep(transcripts=a),
    session.judged_targets: lambda t, a, m: session.judged_targets(t, EDIT_JUDGING, transcripts=a),
    session.judged_targets_since: lambda t, a, m: session.judged_targets_since(
        t, m.at, EVERY_SHELL_JUDGING, transcripts=a
    ),
    session.said_before: lambda t, a, m: session.said_before(
        t, protocol.PUSH_NOTIFICATION, generated.text(), None, transcripts=a
    ),
    session.judged_before: lambda t, a, m: session.judged_before(t, EDIT_JUDGING, EDITED_FILE, None, transcripts=a),
    session.sent_since: lambda t, a, m: session.sent_since(t, m.at, transcripts=a),
    session.file_edit_calls: lambda t, a, m: session.file_edit_calls(t, EDITED_FILE, (protocol.EDIT,), transcripts=a),
    session.turn_facts: lambda t, a, m: session.turn_facts(t, transcripts=a),
    session.newest_operator_input: lambda t, a, m: session.newest_operator_input(t, transcripts=a),
    session.held_calls: lambda t, a, m: session.held_calls(t, transcripts=a),
    session.turn_call_results: lambda t, a, m: session.turn_call_results(t, NAMES, every_call, transcripts=a),
    session.call_results_since_operator: lambda t, a, m: session.call_results_since_operator(
        t, NAMES, every_call, transcripts=a
    ),
    session.worked_since_operator: lambda t, a, m: session.worked_since_operator(t, transcripts=a),
    session.work_since: lambda t, a, m: session.work_since(t, session.WorkMark(m.offset), transcripts=a),
    session.silently_rejected: lambda t, a, m: session.silently_rejected(t, transcripts=a),
    session.calls_since_input: lambda t, a, m: session.calls_since_input(t, transcripts=a),
    session.newest_said_before: lambda t, a, m: session.newest_said_before(
        t, session.TranscriptMark(m.offset), transcripts=a
    ),
    session.running_tasks: lambda t, a, m: session.running_tasks(t, transcripts=a),
    session.running_agents: lambda t, a, m: session.running_agents(t, transcripts=a),
    session.open_launches: lambda t, a, m: session.open_launches(t, NAMES, transcripts=a),
    session.task_launch: lambda t, a, m: session.task_launch(t, RUNNING_TASK, NAMES, transcripts=a),
    session.known_uses: lambda t, a, m: session.known_uses(t, {PLANTED_ID}, transcripts=a),
    session.newest_history_gates: lambda t, a, m: session.newest_history_gates(
        t, HISTORY_JUDGING, NEWEST_OF_ANY, transcripts=a
    ),
    session.edits_named: lambda t, a, m: session.edits_named(t, EDITED_FILE, EDIT_JUDGING, transcripts=a),
    session.edits_since: lambda t, a, m: session.edits_since(t, m.at, EDIT_JUDGING, transcripts=a),
    session.keep_judged: lambda t, a, m: session.keep_judged(
        t, KEPT_HISTORY_JUDGING, (KEPT_EDIT_JUDGING,), transcripts=a
    ),
}


MATCHING_NOTHING: dict[Callable[..., object], Question] = {
    session.newest_write: lambda t, a, m: session.newest_write(t, QUESTION_KEY, no_doc, transcripts=a),
    session.newest_write_on_any_page: lambda t, a, m: session.newest_write_on_any_page(
        t, parking_lot_fields.QUESTIONS, WITHDRAWN_ID, no_doc, transcripts=a
    ),
    session.published_pages: lambda t, a, m: session.published_pages(t, no_file, transcripts=a),
    session.page_calls: lambda t, a, m: session.page_calls(
        t, PAGE_URL, PAGE_COLLECTION, no_window_start, transcripts=a
    ),
    session.newest_doc_writes: lambda t, a, m: session.newest_doc_writes(
        t, parking_lot_fields.QUESTIONS, PAGE_KEY, no_doc, transcripts=a
    ),
    session.unanswered_peer_messages: lambda t, a, m: session.unanswered_peer_messages(t, no_body, transcripts=a),
    session.turn_call_results: lambda t, a, m: session.turn_call_results(t, NAMES, no_call, transcripts=a),
    session.call_results_since_operator: lambda t, a, m: session.call_results_since_operator(
        t, NAMES, no_call, transcripts=a
    ),
    session.tool_calls: lambda t, a, m: session.tool_calls(
        t, NAMES, session.CallsAfter(session.TranscriptOrder(m.offset)), transcripts=a, whole=no_call
    ),
    session.judged_calls: lambda t, a, m: session.judged_calls(
        t, JUDGE, {PLANTED_ID: JUDGED_COMMAND}, unjudged, transcripts=a
    ),
    session.operator_messages_saying: lambda t, a, m: session.operator_messages_saying(
        t, said_exactly, UNPLANTED_MARK, transcripts=a
    ),
}


def is_callable_hint(hint: object) -> bool:
    if isinstance(hint, typing.TypeAliasType):
        return is_callable_hint(hint.__value__)
    return typing.get_origin(hint) is abc.Callable or any(map(is_callable_hint, typing.get_args(hint)))


def takes_a_test(value: Callable[..., object]) -> bool:
    return any(is_callable_hint(hint) for hint in typing.get_type_hints(value).values())


def asks_the_store(value: object) -> bool:
    parameters = inspect.signature(value).parameters.values() if inspect.isfunction(value) else []
    return any(
        parameter.annotation is Adapters and parameter.kind is inspect.Parameter.KEYWORD_ONLY
        for parameter in parameters
    )


def store_questions() -> set[str]:
    return {
        name
        for name, value in vars(session).items()
        if not name.startswith(transcript_read_lint.PRIVATE_MARK) and asks_the_store(value)
    }


def holds_answer(value: object) -> bool:
    if value is None or isinstance(value, session.Unavailable):
        return False
    if isinstance(value, Sized):
        return len(value) > 0
    return type(value) is not int or value > 0


def test_must_list_every_public_question_of_the_handler() -> None:
    assert {question.__name__ for question in QUESTIONS} == store_questions()


def test_control_a_function_taking_no_adapters_is_no_store_question() -> None:
    assert asks_the_store(session.session_id) is False


def test_must_find_an_answer_to_every_question_in_the_traffic() -> None:
    held = sized(TIMES)
    unanswered = [asked.__name__ for asked, question in QUESTIONS.items() if not holds_answer(held.asked(question))]
    assert not unanswered, plain_words.SPACE.join(unanswered)


def surfaced_messages(times: int) -> int:
    held = sized(times)
    found = session.known(session.swept_operator_messages(held.transcript(), files=held.adapters.files))
    return [message.said for message in found].count(session.Said.MID_TURN)


def test_must_surface_more_mid_turn_messages_as_the_traffic_grows() -> None:
    assert surfaced_messages(TIMES * session.WALK_ROWS) > surfaced_messages(TIMES)


def test_control_an_empty_list_holds_no_answer() -> None:
    assert holds_answer([]) is False


@pytest.mark.parametrize("asked", QUESTIONS, ids=lambda question: question.__name__)
def test_must_cost_a_question_asked_again_the_same_after_the_traffic_grows(asked: Callable[..., object]) -> None:
    question: Any = QUESTIONS[asked]
    assert sized(TIMES * session.WALK_ROWS).asked_again(question).grown_from(sized(TIMES).asked_again(question)) == {}


def test_must_ask_every_question_taking_a_test_with_one_that_matches_nothing() -> None:
    assert set(MATCHING_NOTHING) == {asked for asked in QUESTIONS if takes_a_test(asked)}


def test_control_a_question_taking_no_test_is_not_listed_as_taking_one() -> None:
    assert takes_a_test(session.newest_result) is False


def unplanted_phrase(transcript: handle.Session, adapters: Adapters, _mark: Mark) -> object:
    return session.operator_messages_saying(transcript, said_exactly, UNPLANTED_MARK, transcripts=adapters)


def planted_phrase(transcript: handle.Session, adapters: Adapters, _mark: Mark) -> object:
    return session.operator_messages_saying(transcript, said_exactly, PLANTED_SAID, transcripts=adapters)


def test_must_cost_a_phrase_never_asked_before_the_same_after_the_traffic_grows() -> None:
    grown = sized(TIMES * session.WALK_ROWS).asked_after(unplanted_phrase, planted_phrase)
    assert grown.grown_from(sized(TIMES).asked_after(unplanted_phrase, planted_phrase)) == {}


def late_phrase(transcript: handle.Session, adapters: Adapters, _mark: Mark) -> object:
    return session.operator_messages_saying(transcript, said_exactly, LATE_PHRASE, transcripts=adapters)


def test_must_cost_a_phrase_sorting_after_every_generated_word_the_same_as_any_other() -> None:
    late = sized(TIMES).asked_after(planted_phrase, late_phrase)
    assert late.grown_from(sized(TIMES).asked_after(planted_phrase, unplanted_phrase)) == {}


def repeated_prompt(transcript: handle.Session, adapters: Adapters, _mark: Mark) -> object:
    return session.operator_messages_saying(transcript, said_exactly, REPEATED_PROMPT, transcripts=adapters)


def test_must_cost_a_prompt_every_turn_records_again_the_same_after_the_traffic_grows() -> None:
    grown = sized(TIMES * session.WALK_ROWS).asked_after(unplanted_phrase, repeated_prompt)
    assert grown.grown_from(sized(TIMES).asked_after(unplanted_phrase, repeated_prompt)) == {}


def test_control_a_prompt_every_turn_records_again_is_answered_once() -> None:
    held = sized(TIMES)
    found = session.known(
        session.operator_messages_saying(held.transcript(), said_exactly, REPEATED_PROMPT, transcripts=held.adapters)
    )
    assert [message.text for message in found] == [REPEATED_PROMPT]


def swept(transcript: handle.Session, adapters: Adapters, _mark: Mark) -> object:
    return session.swept_operator_messages(transcript, files=adapters.files)


def test_control_a_sweep_of_the_whole_transcript_reads_more_again_after_the_traffic_grows() -> None:
    grown = sized(TIMES * session.WALK_ROWS).asked_again(swept).grown_from(sized(TIMES).asked_again(swept))
    assert set(grown) == {REREAD_BYTES}


def test_control_a_phrase_never_asked_before_is_answered() -> None:
    held = sized(TIMES)
    found = session.known(
        session.operator_messages_saying(held.transcript(), said_exactly, PLANTED_SAID, transcripts=held.adapters)
    )
    assert [message.text for message in found] == [PLANTED_SAID]


@pytest.mark.parametrize("asked", MATCHING_NOTHING, ids=lambda question: question.__name__)
def test_must_cost_a_question_whose_test_matches_nothing_the_same_after_the_traffic_grows(
    asked: Callable[..., object],
) -> None:
    question: Any = MATCHING_NOTHING[asked]
    assert sized(TIMES * session.WALK_ROWS).asked_again(question).grown_from(sized(TIMES).asked_again(question)) == {}
