from harness.hooks import stop_check as gate
from harness.shared import text_lines
from tests import picks
from tests.hooks.stop_bench import quiet
from tests.words import phrase, word


def first_refusal(**fired: object) -> tuple[str, str]:
    return picks.first(gate.every_refusal(quiet(**fired)))


def trailed() -> str:
    trailer = gate.CO_AUTHOR_TRAILER + " " + gate.ATTRIBUTION_NAME + " " + word()
    return text_lines.LINE_END.join((phrase(), trailer))


def test_must_veto_a_stop_carrying_an_attribution_trailer() -> None:
    assert gate.vetoes_trailer(trailed(), gate.QUESTION_SIGNAL, True) is True


def test_control_the_trailer_veto_switched_off_lets_a_trailer_through() -> None:
    assert gate.vetoes_trailer(trailed(), gate.QUESTION_SIGNAL, False) is False


def test_control_the_operator_s_grant_outranks_the_trailer_veto() -> None:
    assert gate.vetoes_trailer(trailed(), gate.GRANT_SIGNAL, True) is False


def test_control_a_refusal_outranks_the_trailer_veto() -> None:
    assert gate.vetoes_trailer(trailed(), gate.REFUSAL_PREFIX + word(), True) is False


def test_control_a_stop_with_no_trailer_is_no_veto() -> None:
    assert gate.vetoes_trailer(phrase(), gate.QUESTION_SIGNAL, True) is False


def test_must_refuse_a_trailer_under_its_own_tag() -> None:
    assert picks.second(first_refusal(**{gate.TRAILER: True})) == gate.TRAILER_TAG


def test_must_refuse_a_session_named_by_its_name_naming_it() -> None:
    name = word()
    reason, tag = first_refusal(**{gate.SESSION_NAMES: [name]})
    assert (tag, name in reason) == (gate.SESSION_NAME_TAG, True)


def test_must_refuse_a_refusal_with_no_basis_naming_the_problem() -> None:
    problem = phrase()
    reason, tag = first_refusal(refusal_problem=problem)
    assert (tag, problem in reason) == (gate.REFUSAL_UNQUOTED_TAG, True)
