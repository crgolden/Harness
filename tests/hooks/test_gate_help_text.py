import ast

import pytest

from harness.hooks import stop_bugged, stop_tokens
from harness.hooks import stop_check as gate
from harness.hooks import stop_hook_card_lint as lint
from harness.testing import generated
from tests import picks
from tests.words import line, word


def reason_name() -> str:
    return generated.uppercase_token() + stop_tokens.REASON_SUFFIX


def refusal(*parts: str) -> str:
    return line(generated.text(), *parts)


def message_source(name: str, text: str) -> str:
    return f"{name} = {word()}.{word()}({word()!r}, {text!r})\n"


def refusing_source(refuser: str, name: str) -> str:
    keyword = ast.keyword(arg=word(), value=ast.Constant(word()))
    call = ast.Call(func=ast.Name(refuser), args=[ast.Name(name)], keywords=[keyword])
    function = ast.FunctionDef(name=word(), args=ast.arguments(), body=[ast.Return(call)])
    return ast.unparse(ast.fix_missing_locations(ast.Module(body=[function]))) + "\n"


def found(name: str, text: str, refuser: str) -> dict[str, str]:
    return lint.refusals(message_source(name, text) + refusing_source(refuser, name), refuser)


def hindering_word(hindering_word_member: str = picks.first(lint.HINDERING_WORDS)) -> str:
    return hindering_word_member


def card(*paragraphs: str) -> str:
    return lint.PARAGRAPH_BREAK.join(paragraphs)


def test_control_a_refusal_holding_the_help_line_and_bugged_has_no_problem() -> None:
    helps = generated.text()
    assert lint.refusal_problems({reason_name(): refusal(helps, lint.BUGGED_MARK)}, (helps,), ()) == []


def test_control_a_refusal_holding_a_help_slot_and_a_bugged_slot_has_no_problem() -> None:
    helps, bugged = word(), word()
    assert lint.refusal_problems({reason_name(): refusal(helps, bugged)}, (word(), helps), (bugged,)) == []


def test_must_name_a_refusal_lacking_the_help_line() -> None:
    name = reason_name()
    assert lint.refusal_problems({name: refusal(lint.BUGGED_MARK)}, (generated.text(),), ()) == [
        lint.UNHELPFUL_REFUSAL_PROBLEM.format(name)
    ]


def test_must_name_a_refusal_lacking_bugged() -> None:
    helps, name = generated.text(), reason_name()
    assert lint.refusal_problems({name: refusal(helps)}, (helps,), (word(),)) == [
        lint.UNHELPFUL_REFUSAL_PROBLEM.format(name)
    ]


def test_must_name_each_unhelpful_refusal_in_name_order() -> None:
    first, second = sorted((reason_name(), reason_name()))
    problems = lint.refusal_problems({second: refusal(), first: refusal()}, (generated.text(),), ())
    assert problems == [lint.UNHELPFUL_REFUSAL_PROBLEM.format(first), lint.UNHELPFUL_REFUSAL_PROBLEM.format(second)]


def test_must_report_judging_no_refusal_at_all() -> None:
    assert lint.refusal_problems({}, (generated.text(),), ()) == [lint.NO_REFUSALS_PROBLEM]


def test_must_read_a_refused_message_by_its_name_and_default_text() -> None:
    name, text, refuser = reason_name(), refusal(), word()
    assert found(name, text, refuser) == {name: text}


def test_control_a_message_never_handed_to_the_refuser_is_no_refusal() -> None:
    name, refuser = reason_name(), word()
    assert lint.refusals(message_source(name, refusal()) + refusing_source(word(), name), refuser) == {}


def test_control_a_name_without_the_reason_suffix_is_no_refusal() -> None:
    assert found(generated.uppercase_token(), refusal(), word()) == {}


def test_control_the_crash_reason_is_no_refusal() -> None:
    assert found(lint.CRASH_REASON, refusal(), word()) == {}


def test_control_a_refused_name_holding_no_message_is_no_refusal() -> None:
    name, refuser = reason_name(), word()
    assert lint.refusals(f"{name} = {word()}\n" + refusing_source(refuser, name), refuser) == {}


def test_control_a_help_line_saying_the_gate_helps_has_no_problem() -> None:
    assert lint.help_line_problems((line(word(), lint.OPENING_HELP, word()),)) == []


def test_control_a_help_line_saying_it_in_capitals_has_no_problem() -> None:
    assert lint.help_line_problems((line(word(), lint.OPENING_HELP.upper()),)) == []


def test_must_name_a_help_line_never_saying_the_gate_helps() -> None:
    assert lint.help_line_problems((generated.text(),)) == [lint.HELP_LINE_LACKS_PROBLEM.format(lint.OPENING_HELP)]


@pytest.mark.parametrize("hindering_word_member", lint.HINDERING_WORDS)
def test_must_name_a_help_line_reading_as_hindering(hindering_word_member: str) -> None:
    hinders = hindering_word(hindering_word_member=hindering_word_member)
    found = lint.help_line_problems((line(lint.OPENING_HELP, hinders, word()),))
    assert found == [lint.HELP_LINE_HINDERS_PROBLEM.format(hinders)]


def test_must_point_a_stop_refusal_at_the_bugged_review() -> None:
    pointer = gate.said(gate.STOP_RULES_POINTER)
    assert (stop_bugged.REVIEW_SCRIPT in pointer, lint.BUGGED_MARK in pointer) == (True, True)


def test_control_an_opening_that_says_the_gate_helps_has_no_problem() -> None:
    assert lint.opening_problems(card(word(), line(word(), lint.OPENING_HELP), word())) == []


def test_must_block_an_opening_that_never_says_the_gate_helps() -> None:
    found = lint.opening_problems(card(word(), word(), line(word(), lint.OPENING_HELP)))
    assert found == [lint.OPENING_LACKS_HELP_PROBLEM.format(lint.OPENING_HELP)]


def test_must_block_a_card_with_no_opening() -> None:
    assert lint.opening_problems(word()) == [lint.OPENING_LACKS_HELP_PROBLEM.format(lint.OPENING_HELP)]


def test_must_block_an_opening_that_reads_as_hindering() -> None:
    hinders = hindering_word()
    found = lint.opening_problems(card(word(), line(lint.OPENING_HELP, hinders, word())))
    assert found == [lint.OPENING_HINDERS_PROBLEM.format(hinders)]
