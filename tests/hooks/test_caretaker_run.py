import json
from datetime import UTC, datetime

import pytest

from harness.hooks import (
    caretaker_hooks,
    caretaker_instructions,
    caretaker_run,
    caretaker_state,
    declaration_fields,
    goal_pin,
    master_session,
    record_rules,
    recorded_questions,
    redaction,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, utc_marks
from harness.testing import generated
from tests import picks
from tests.hooks.caretaker_bench import Bench, Ran, instructed, printed, recordless
from tests.transcript_records import goal_status
from tests.words import line, word


def follow_up(bench: Bench, name: str, due: str, body: str, section: str | None = None) -> tuple[int, str]:
    environ = {
        **bench.adapters.environ,
        protocol.SESSION_ENV: bench.session,
        master_session.CARETAKER_RUN_VARIABLE: master_session.SET,
    }
    return caretaker_run.follow_up(name, due, body, bench.adapters._replace(environ=environ), section)


def moment() -> str:
    return utc_marks.record_stamp(datetime.fromtimestamp(generated.number(), UTC))


def test_must_complete_with_the_runs_reply_once_its_items_are_closed() -> None:
    bench, said = Bench(), generated.text()
    bench.during, bench.ran = bench.finish_items, printed(said=said)
    assert bench.outcome() == {
        caretaker_run.KIND: caretaker_run.COMPLETED,
        caretaker_run.REPLY: said,
        caretaker_state.FOLLOW_UPS: [],
    }


def test_must_fail_a_run_that_says_it_is_finished_with_its_item_open() -> None:
    bench = Bench()
    found = bench.outcome()
    left = caretaker_run.ITEMS_LEFT.format(picks.first(bench.items()))
    assert found == {caretaker_run.KIND: caretaker_run.FAILED, caretaker_run.FAILURE: left}


def test_must_fail_a_run_whose_acceptance_check_prints_something_else() -> None:
    bench = Bench()
    bench.during = lambda: bench.finish_items_expecting(word())
    assert bench.outcome()[caretaker_run.KIND] == caretaker_run.FAILED


def test_control_a_run_whose_acceptance_check_passes_completes() -> None:
    bench, said = Bench(), word()
    bench.during, bench.ran = lambda: bench.finish_items_expecting(said), printed(said=said)
    assert bench.outcome()[caretaker_run.KIND] == caretaker_run.COMPLETED


def test_must_declare_one_item_for_an_event_tried_twice() -> None:
    bench, event = Bench(), generated.number()
    bench.outcome(eventId=event)
    bench.outcome(eventId=event)
    texts = [found[declaration_fields.TEXT] for found in bench.items().values()]
    assert texts == [caretaker_run.EVENT_ITEM.format(id=event)]


def test_must_wait_on_the_question_the_run_deferred() -> None:
    bench = Bench()
    asked: list[str] = []
    bench.during = lambda: asked.append(bench.defer())
    found = bench.outcome()
    assert found == {caretaker_run.KIND: caretaker_run.WAITING, caretaker_run.QUESTION: picks.first(asked)}


def test_must_wait_on_a_parked_question_that_blocks_every_open_item() -> None:
    bench = Bench()
    asked: list[str] = []
    bench.during = lambda: asked.append(bench.park_blocking())
    found = bench.outcome()
    assert found == {caretaker_run.KIND: caretaker_run.WAITING, caretaker_run.QUESTION: picks.first(asked)}


def test_must_resume_a_deferred_question_with_no_prompt() -> None:
    bench = Bench()
    bench.during = bench.defer
    bench.outcome()
    bench.outcome()
    assert bench.started_run.prompt is None


@pytest.mark.parametrize("ending", caretaker_run.NOTHING_LEFT_DEFERRED)
def test_must_prompt_again_once_nothing_is_left_deferred(ending: str) -> None:
    bench = Bench()
    bench.during = bench.defer
    bench.outcome()
    bench.during, bench.ran = bench.finish_items, printed(ending)
    bench.outcome()
    bench.outcome()
    assert bench.started_run.prompt is not None


def test_must_postpone_a_run_a_passing_failure_ended() -> None:
    bench, said = Bench(), generated.text()
    bench.during = lambda: bench.hook(caretaker_hooks.FAILED)
    bench.ran = printed(said=said, failed=True)
    assert bench.outcome() == {caretaker_run.KIND: caretaker_run.POSTPONED, caretaker_run.FAILURE: said}


def test_control_a_later_attempt_is_not_postponed_for_an_earlier_failure() -> None:
    bench = Bench()
    bench.during = lambda: bench.hook(caretaker_hooks.FAILED)
    bench.outcome()
    bench.during = bench.finish_items
    assert bench.outcome()[caretaker_run.KIND] == caretaker_run.COMPLETED


@pytest.mark.parametrize(
    "ran",
    [
        printed(failed=True),
        Ran(exit_codes.FAILED, json.dumps({}), generated.text()),
        Ran(exit_codes.SUCCEEDED, generated.text(), None),
        Ran(None, None, generated.text()),
    ],
    ids=["error", "exit", "not-json", "never-started"],
)
def test_must_fail_a_run_with_no_good_result(ran: Ran) -> None:
    bench = Bench()
    bench.during, bench.ran = bench.finish_items, ran
    assert bench.outcome()[caretaker_run.KIND] == caretaker_run.FAILED


def test_must_postpone_while_an_earlier_run_of_the_session_works() -> None:
    bench = Bench()
    bench.run_here()
    found = bench.outcome()
    assert (found[caretaker_run.FAILURE], bench.starts) == (caretaker_run.STILL_RUNNING, [])


def test_must_postpone_while_the_program_that_started_the_last_run_lives() -> None:
    bench = Bench()
    found: list[object] = []
    bench.during = lambda: found.append(caretaker_run.running(bench.session, bench.adapters))
    bench.outcome()
    assert (found, caretaker_run.running(bench.session, bench.adapters)) == ([True], False)


def test_must_start_the_record_on_this_machine_where_nothing_carries_it() -> None:
    bench = recordless()
    bench.during = bench.finish_items
    found = bench.outcome()
    kept = bench.files.is_file(recorded_questions.record_path(bench.folder, bench.session))
    assert (found[caretaker_run.KIND], kept) == (caretaker_run.COMPLETED, True)


def test_must_give_a_trusted_events_text_as_the_work() -> None:
    bench, body = Bench(), generated.text()
    bench.outcome(body=body)
    assert caretaker_run.TRUSTED_BODY.format(body=body) in str(bench.started_run.prompt)


@pytest.mark.parametrize("source", [word(), caretaker_run.FOLLOW_UP], ids=["outside", "follow-up"])
def test_must_keep_the_text_of_an_event_nobody_vouches_for_out_of_the_prompt(source: str) -> None:
    bench, body, event = Bench(), generated.text(), generated.number()
    bench.outcome(source=source, body=body, eventId=event)
    path = caretaker_state.event_path(bench.session, event, bench.adapters)
    prompt = str(bench.started_run.prompt)
    assert (body in prompt, path in prompt, bench.files.read_text(path)) == (False, True, body)


def test_must_follow_the_section_written_for_an_outside_source_and_keep_its_text_as_data() -> None:
    source, body = word(), generated.text()
    section = caretaker_run.SOURCE_SECTION.format(source)
    bench = instructed(section)
    bench.outcome(source=source, body=body)
    prompt = str(bench.started_run.prompt)
    said = caretaker_run.SECTION.format(path=caretaker_instructions.path_of(bench.adapters), section=section)
    assert (said in prompt, body in prompt) == (True, False)


def test_control_an_outside_source_with_no_section_is_given_only_its_text() -> None:
    source = word()
    bench = instructed(word())
    bench.outcome(source=source, body=generated.text())
    assert caretaker_run.SOURCE_SECTION.format(source) not in str(bench.started_run.prompt)


def test_must_follow_the_section_a_follow_up_names_and_keep_its_note_as_data() -> None:
    section, note = line(word(), word()), generated.text()
    bench = instructed(section)
    body = caretaker_instructions.with_section(section, note)
    bench.outcome(source=caretaker_run.FOLLOW_UP, body=body)
    prompt = str(bench.started_run.prompt)
    said = caretaker_run.SECTION.format(path=caretaker_instructions.path_of(bench.adapters), section=section)
    assert (said in prompt, note in prompt) == (True, False)


def test_control_a_section_the_committed_instructions_lack_is_never_followed() -> None:
    named = line(word(), word())
    bench = instructed(word())
    body = caretaker_instructions.with_section(named, generated.text())
    bench.outcome(source=caretaker_run.FOLLOW_UP, body=body)
    assert named not in str(bench.started_run.prompt)


def test_control_a_section_of_instructions_git_cannot_show_is_never_followed() -> None:
    section = line(word(), word())
    bench = instructed(section)
    bench.instructions = bench.instructions._replace(returncode=exit_codes.FAILED)
    body = caretaker_instructions.with_section(section, generated.text())
    bench.outcome(source=caretaker_run.FOLLOW_UP, body=body)
    assert section not in str(bench.started_run.prompt)


def test_must_put_the_section_a_follow_up_names_in_what_it_queues() -> None:
    section, body = line(word(), word()), generated.text()
    bench = instructed(section)
    follow_up(bench, word(), moment(), body, section)
    (row,) = bench.state()[caretaker_state.FOLLOW_UPS]
    assert row[caretaker_run.BODY] == caretaker_instructions.with_section(section, body)


def test_control_a_follow_up_naming_no_known_section_is_refused() -> None:
    section, named = word(), line(word(), word())
    found = follow_up(instructed(section), word(), moment(), word(), named)
    assert found == (exit_codes.FAILED, caretaker_run.NO_SECTION.format(section=named, sections=section))


def test_must_offer_an_event_the_workspaces_skills_without_its_hooks() -> None:
    bench = Bench()
    bench.outcome()
    arguments = bench.started_run.arguments
    given = (caretaker_run.EVENT_SETTING_SOURCES in arguments, caretaker_run.EVERY_SETTING_SOURCE in arguments)
    assert given == (True, False)


def test_must_run_a_commanded_session_with_the_workspaces_own_hooks() -> None:
    bench = Bench()
    bench.outcome(commanded=True)
    started = bench.started_run
    held = (caretaker_run.EVERY_SETTING_SOURCE in started.arguments, caretaker_run.SETTINGS_OPTION in started.arguments)
    marked = master_session.CARETAKER_RUN_VARIABLE in started.env
    assert (held, marked, bench.files.is_file(bench.declaration_path)) == ((True, False), False, False)


def test_must_leave_a_commanded_sessions_open_items_to_its_own_stop_hook() -> None:
    bench, said = Bench(), generated.text()
    bench.declare()
    bench.ran = printed(said=said)
    found = bench.outcome(commanded=True)
    assert (found[caretaker_run.KIND], found[caretaker_run.REPLY]) == (caretaker_run.COMPLETED, said)


def test_must_fail_a_commanded_session_that_ended_in_an_error() -> None:
    bench, said = Bench(), generated.text()
    bench.ran = printed(said=said, failed=True)
    failed = {caretaker_run.KIND: caretaker_run.FAILED, caretaker_run.FAILURE: said}
    assert bench.outcome(commanded=True) == failed


def test_must_send_a_message_as_written_where_a_goal_is_in_force() -> None:
    bench, body = Bench(), generated.text()
    bench.said(goal_status())
    bench.outcome(commanded=True, body=body)
    assert bench.started_run.prompt == body


def test_must_open_a_goal_where_the_last_one_was_met() -> None:
    bench, body, goal = Bench(), generated.text(), generated.text()
    bench.said(goal_status(goal), goal_status(goal, met=True))
    bench.outcome(commanded=True, body=body)
    assert bench.started_run.prompt == caretaker_run.GOAL_COMMAND + body


def test_control_a_message_that_sets_a_goal_itself_is_sent_as_written() -> None:
    bench, body = Bench(), caretaker_run.GOAL_COMMAND + generated.text()
    bench.outcome(commanded=True, body=body)
    assert bench.started_run.prompt == body


def recorded_goal(bench: Bench) -> object:
    path = recorded_questions.record_path(bench.folder, bench.session)
    return json.loads(bench.files.read_text(path))[record_rules.GOAL]


@pytest.mark.parametrize("message", ["{}", caretaker_run.GOAL_COMMAND + "{}"], ids=["message", "goal-command"])
def test_must_record_the_goal_before_the_commanded_run_ends(message: str) -> None:
    bench, goal, found = Bench(), generated.text(), list[object]()
    bench.during = lambda: found.append(recorded_goal(bench))
    bench.outcome(commanded=True, body=message.format(goal))
    assert (found, recorded_goal(bench)) == ([goal], goal)


def test_control_a_message_that_retires_the_goal_records_none() -> None:
    bench = Bench()
    bench.outcome(commanded=True, body=caretaker_run.GOAL_COMMAND + picks.first(goal_pin.RETIRING_WORDS))
    assert recorded_goal(bench) is None


def test_must_refuse_a_message_too_long_to_be_a_goal() -> None:
    bench, body = Bench(), generated.letter() * (caretaker_run.LONGEST_GOAL + generated.count())
    found = bench.outcome(commanded=True, body=body)
    refusal = caretaker_run.GOAL_TOO_LONG.format(limit=caretaker_run.LONGEST_GOAL, length=len(body))
    assert (found[caretaker_run.FAILURE], bench.starts) == (refusal, [])


def test_must_keep_a_session_that_works_events_a_caretaker_run_when_a_message_reaches_it() -> None:
    bench = Bench()
    bench.outcome()
    bench.outcome(commanded=True)
    env = bench.started_run.env
    assert env[master_session.CARETAKER_RUN_VARIABLE] == master_session.SET


def test_must_remove_a_known_credential_from_what_the_run_replied() -> None:
    bench = Bench()
    bench.during, bench.ran = bench.finish_items, printed(said=line(word(), bench.credential))
    reply = caretaker_run.kept_outcome(bench.request(), bench.place)[caretaker_run.REPLY]
    assert (bench.credential in reply, redaction.REDACTED in reply) == (False, True)


def test_must_say_why_the_last_attempt_ended() -> None:
    bench, failure = Bench(), generated.text()
    bench.outcome(failure=failure)
    assert caretaker_run.RETRY.format(failure=failure) in str(bench.started_run.prompt)


def test_must_start_a_session_it_never_ran_and_resume_one_it_did() -> None:
    bench = Bench()
    bench.outcome()
    first = bench.started_run.arguments
    bench.said({})
    bench.outcome()
    again = bench.started_run.arguments
    assert (caretaker_run.SESSION_OPTION in first, caretaker_run.RESUME_OPTION in again) == (True, True)


def test_must_mark_the_run_and_hand_on_no_other_sessions_id() -> None:
    bench = Bench()
    bench.adapters = bench.adapters._replace(environ={**bench.adapters.environ, protocol.SESSION_ENV: word()})
    bench.outcome()
    env = bench.started_run.env
    assert (env[master_session.CARETAKER_RUN_VARIABLE], protocol.SESSION_ENV in env) == (master_session.SET, False)


def test_must_hand_over_a_follow_up_once() -> None:
    bench, name, due, body = Bench(), word(), moment(), generated.text()

    def works() -> None:
        follow_up(bench, name, due, body)
        bench.finish_items()

    bench.during = works
    first = bench.outcome()
    bench.during = bench.finish_items
    second = bench.outcome()
    row = {caretaker_run.NAME: name, caretaker_run.BODY: body, caretaker_run.DUE_AT: due}
    assert (first[caretaker_state.FOLLOW_UPS], second[caretaker_state.FOLLOW_UPS]) == ([row], [])


def test_must_replace_a_follow_up_of_the_same_name() -> None:
    bench, name, body = Bench(), word(), generated.text()
    follow_up(bench, name, moment(), generated.text())
    follow_up(bench, name, moment(), body)
    assert [row[caretaker_run.BODY] for row in bench.state()[caretaker_state.FOLLOW_UPS]] == [body]


def test_control_a_follow_up_time_with_no_zone_is_refused() -> None:
    due = datetime.fromtimestamp(generated.number(), UTC).replace(tzinfo=None).isoformat()
    assert follow_up(Bench(), word(), due, word()) == (exit_codes.FAILED, caretaker_run.NO_ZONE.format(due))


def test_control_a_session_that_is_no_caretaker_run_sets_no_follow_up() -> None:
    bench = Bench()
    found = caretaker_run.follow_up(word(), moment(), word(), bench.adapters)
    assert found == (exit_codes.FAILED, caretaker_run.NOT_A_RUN)
