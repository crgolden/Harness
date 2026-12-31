from harness.hooks import (
    answered_questions,
    declaration,
    declaration_fields,
    open_work,
    parking_lot_fields,
    session_record,
)
from harness.shared import text_lines
from tests.hooks.test_session_record import Desk, answered_line, asked_line, question, question_id, started


def shown(desk: Desk) -> list[str]:
    rendered = open_work.render(desk.records)
    return [] if rendered is None else rendered.split(text_lines.LINE_END)


def item_line(desk: Desk, item_id: str) -> str:
    found = desk.held_item(item_id)
    return open_work.ITEM_LINE.format(
        id=item_id,
        repo=found[declaration_fields.REPO],
        text=answered_questions.one_line(found[declaration_fields.TEXT]),
    )


def test_must_list_an_open_item_under_the_heading_and_the_goal_after_it() -> None:
    desk = Desk()
    line = item_line(desk, desk.declare())
    assert shown(desk) == [open_work.HEADING, line, open_work.GOAL_LINE.format(goal=desk.goal)]


def test_control_a_session_with_no_goal_names_none() -> None:
    desk = Desk()
    desk.goal = None
    line = item_line(desk, desk.declare())
    assert shown(desk) == [open_work.HEADING, line]


def test_must_name_the_question_an_item_waits_on() -> None:
    desk = Desk()
    item_id, blocking = desk.declare(), question_id()
    declaration.set_pending(desk.doc, item_id, blocking)
    desk.write_declaration()
    found = desk.held_item(item_id)
    line = open_work.BLOCKED_ITEM_LINE.format(
        id=item_id,
        repo=found[declaration_fields.REPO],
        question=blocking,
        text=answered_questions.one_line(found[declaration_fields.TEXT]),
    )
    assert line in shown(desk)


def test_control_a_finished_item_is_no_open_work() -> None:
    desk = Desk()
    declaration.set_done(desk.doc, desk.declare())
    desk.write_declaration()
    assert open_work.render(desk.records) is None


def test_control_a_session_that_declared_nothing_has_no_open_work() -> None:
    assert open_work.render(Desk().records) is None


def test_must_list_an_open_question() -> None:
    desk, asked = started(), question()
    parked = desk.park(desk.declare(), asked)
    line = open_work.QUESTION_LINE.format(
        id=parked, question=answered_questions.one_line(asked[parking_lot_fields.QUESTION])
    )
    assert line in shown(desk)


def test_must_show_a_new_answer_in_place_of_its_question() -> None:
    desk, asked = started(), question()
    parked = desk.park(desk.declare(), asked)
    row = desk.answer(parked)
    rendered = str(open_work.render(desk.records))
    line = open_work.QUESTION_LINE.format(
        id=parked, question=answered_questions.one_line(asked[parking_lot_fields.QUESTION])
    )
    assert (answered_line(row) in rendered, line in rendered) == (True, False)


def test_must_show_what_the_operator_asked() -> None:
    desk = started()
    assert asked_line(desk.ask()) in str(open_work.render(desk.records))


def test_must_list_the_items_of_a_declaration_rebuilt_from_the_record() -> None:
    desk = started()
    line = item_line(desk, desk.declare())
    session_record.refresh(desk.records)
    desk.files.remove(desk.records.declaration_path)
    session_record.refresh(desk.records)
    assert line in shown(desk)


def test_must_leave_an_answer_it_shows_unread() -> None:
    desk = started()
    row = desk.answer(desk.park(desk.declare()))
    open_work.render(desk.records)
    assert desk.done(session_record.ANSWERS) == answered_line(row)
