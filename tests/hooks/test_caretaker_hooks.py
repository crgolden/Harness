from harness.hooks import caretaker_hooks, caretaker_state, parking_lot_fields
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, text_lines
from tests.hooks.caretaker_bench import Bench
from tests.hooks.record_post import Row
from tests.words import line, word


def blocked_record() -> Row:
    feedback = protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + line(caretaker_hooks.MARKER, word())
    return {
        protocol.TYPE: protocol.USER,
        protocol.IS_META: True,
        protocol.MESSAGE: {protocol.CONTENT: feedback},
    }


def test_must_defer_an_open_parked_question_and_remember_it() -> None:
    bench = Bench()
    name = bench.park()
    found = bench.ask(line(name, word()))
    assert (found[protocol.PERMISSION_DECISION], bench.state()[caretaker_state.DEFERRED]) == (
        caretaker_hooks.DEFER,
        name,
    )


def test_must_not_end_a_run_on_a_question_while_another_item_can_be_worked() -> None:
    bench = Bench()
    item = bench.declare()
    found = bench.ask(line(bench.park(), word()))
    assert (found[protocol.PERMISSION_DECISION], found[protocol.PERMISSION_DECISION_REASON]) == (
        protocol.DENY,
        caretaker_hooks.STILL_OPEN.format(items=item),
    )


def test_must_hand_the_run_the_operators_signed_answer() -> None:
    bench = Bench()
    asked = line(bench.park(), word())
    bench.ask(asked)
    given = bench.answer()
    found = bench.ask(asked)
    assert (found[protocol.PERMISSION_DECISION], found[caretaker_hooks.UPDATED_INPUT]) == (
        protocol.ALLOW,
        {
            caretaker_hooks.QUESTIONS: [{parking_lot_fields.QUESTION: asked}],
            caretaker_hooks.ANSWERS: {asked: given},
        },
    )


def test_control_a_question_never_parked_is_denied() -> None:
    found = Bench().ask(line(word(), word()))
    assert (found[protocol.PERMISSION_DECISION], found[protocol.PERMISSION_DECISION_REASON]) == (
        protocol.DENY,
        caretaker_hooks.NOT_PARKED,
    )


def test_control_two_questions_at_once_are_denied() -> None:
    bench = Bench()
    asked = line(bench.park(), word())
    assert bench.ask(asked, asked)[protocol.PERMISSION_DECISION] == protocol.DENY


def test_must_refuse_a_stop_while_an_item_can_be_worked() -> None:
    bench = Bench()
    reason = caretaker_hooks.STILL_OPEN.format(items=bench.declare())
    assert bench.hook(caretaker_hooks.STOP) == {
        protocol.DECISION: protocol.DECISION_BLOCK,
        protocol.DECISION_REASON: caretaker_hooks.MARKER + plain_words.SPACE + reason,
    }


def test_must_refuse_a_stop_once_the_blocking_question_is_answered() -> None:
    bench = Bench()
    bench.declare()
    bench.park_blocking()
    bench.answer()
    assert bench.hook(caretaker_hooks.STOP) is not None


def test_control_a_stop_with_every_item_waiting_on_an_open_question_goes_through() -> None:
    bench = Bench()
    bench.declare()
    bench.park_blocking()
    assert bench.hook(caretaker_hooks.STOP) is None


def test_control_a_stop_with_every_item_closed_goes_through() -> None:
    bench = Bench()
    bench.declare()
    bench.finish_items()
    assert bench.hook(caretaker_hooks.STOP) is None


def test_control_a_stop_goes_through_after_the_cap_of_refusals() -> None:
    bench = Bench()
    bench.declare()
    bench.said(*[blocked_record() for _ in range(caretaker_hooks.MAX_BLOCKS)])
    assert bench.hook(caretaker_hooks.STOP) is None


def test_control_a_payload_naming_no_session_gets_no_answer() -> None:
    bench = Bench()
    assert caretaker_hooks.respond(caretaker_hooks.STOP, {}, bench.adapters, {}) is None
