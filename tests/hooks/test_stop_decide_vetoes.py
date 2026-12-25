from harness.hooks import stop_check as check
from harness.shared import text_lines
from tests import picks
from tests.hooks.stop_bench import quiet
from tests.words import phrase, word


def first_refusal(**fired: object) -> tuple[str, str]:
    return picks.first(check.every_refusal(quiet(**fired)))


def trailed() -> str:
    trailer = check.CO_AUTHOR_TRAILER + " " + check.ATTRIBUTION_NAME + " " + word()
    return text_lines.LINE_END.join((phrase(), trailer))


def test_must_veto_a_stop_carrying_an_attribution_trailer() -> None:
    assert check.vetoes_trailer(trailed(), check.QUESTION_SIGNAL, True) is True


def test_control_the_trailer_veto_switched_off_lets_a_trailer_through() -> None:
    assert check.vetoes_trailer(trailed(), check.QUESTION_SIGNAL, False) is False


def test_control_the_operator_s_grant_outranks_the_trailer_veto() -> None:
    assert check.vetoes_trailer(trailed(), check.GRANT_SIGNAL, True) is False


def test_control_a_refusal_outranks_the_trailer_veto() -> None:
    assert check.vetoes_trailer(trailed(), check.REFUSAL_PREFIX + word(), True) is False


def test_control_a_stop_with_no_trailer_is_no_veto() -> None:
    assert check.vetoes_trailer(phrase(), check.QUESTION_SIGNAL, True) is False


def test_must_refuse_a_trailer_under_its_own_tag() -> None:
    assert picks.second(first_refusal(**{check.TRAILER: True})) == check.TRAILER_TAG


def test_must_refuse_a_session_named_by_its_name_naming_it() -> None:
    name = word()
    reason, tag = first_refusal(**{check.SESSION_NAMES: [name]})
    assert (tag, name in reason) == (check.SESSION_NAME_TAG, True)


def test_must_refuse_a_refusal_with_no_basis_naming_the_problem() -> None:
    problem = phrase()
    reason, tag = first_refusal(refusal_problem=problem)
    assert (tag, problem in reason) == (check.REFUSAL_UNQUOTED_TAG, True)
