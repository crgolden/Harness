from harness.hooks import answered_questions as answered
from harness.hooks import parking_lot_fields
from harness.shared import messages, text_lines
from harness.testing import generated
from tests import picks
from tests.words import line, word


def question(answer: object) -> dict[str, object]:
    return {parking_lot_fields.ROW_ID: word(), parking_lot_fields.ANSWER: answer}


def rows(text: str) -> list[str]:
    return text.split(text_lines.LINE_END)


def test_must_render_one_line_per_answered_question_naming_its_id_and_answer() -> None:
    first, second = question(word()), question(word())
    expected = [
        answered.HEADING,
        answered.ROW.format(first[parking_lot_fields.ROW_ID], first[parking_lot_fields.ANSWER]),
        answered.ROW.format(second[parking_lot_fields.ROW_ID], second[parking_lot_fields.ANSWER]),
    ]
    assert rows(answered.render([first, second])) == expected


def test_control_a_question_carrying_no_answer_is_left_out() -> None:
    assert answered.render([question(None)]) == messages.text(answered.HEADING)


def test_control_a_blank_answer_is_left_out() -> None:
    assert answered.render([question(generated.blank())]) == messages.text(answered.HEADING)


def test_must_cut_a_long_answer_ending_in_the_cut_mark() -> None:
    long_answer = generated.lowercase_token(answered.ANSWER_CHARS + generated.count())
    found = picks.second(rows(answered.render([question(long_answer)])))
    kept = long_answer[: answered.ANSWER_CHARS - len(answered.CUT_MARK)] + answered.CUT_MARK
    assert found.endswith(kept)


def test_control_an_answer_at_the_limit_is_not_cut() -> None:
    exact = question(generated.lowercase_token(answered.ANSWER_CHARS))
    found = picks.second(rows(answered.render([exact])))
    assert found == answered.ROW.format(exact[parking_lot_fields.ROW_ID], exact[parking_lot_fields.ANSWER])


def test_must_fold_a_multi_line_answer_onto_one_line() -> None:
    first, second = word(), word()
    folded = question(first + text_lines.LINE_END + text_lines.LINE_END + second)
    assert picks.second(rows(answered.render([folded]))) == answered.ROW.format(
        folded[parking_lot_fields.ROW_ID], line(first, second)
    )
