import pytest

from harness.hooks import goal_clear, goal_pin, landing_claims, stop_tokens
from harness.hooks import stop_check as gate
from harness.hooks import stop_hook_card_lint as lint
from harness.shared import text_lines
from harness.testing import generated
from tests.words import SPACE, phrase, word


def words() -> str:
    return phrase(generated.count())


def token() -> str:
    return word().upper() + stop_tokens.TOKEN_COLON


def lines(*texts: str) -> str:
    return text_lines.LINE_END.join(texts) + text_lines.LINE_END


def lines_of(count: int) -> str:
    return text_lines.LINE_END.join(word() for _ in range(count))


def missing(text: str, needed: tuple[str, ...]) -> list[str]:
    return [item for item in needed if item not in text]


def test_control_a_card_teaching_every_phrase_and_token_has_no_problem() -> None:
    taught, named = words(), token()
    card = lines(words(), taught.upper(), named)
    assert lint.card_problems(card, [taught], [named], [words()]) == []


def test_must_fail_a_card_missing_a_phrase_names_it() -> None:
    untaught = words()
    assert lint.card_problems(words(), [untaught], [], []) == [lint.UNTAUGHT_PHRASE_PROBLEM.format(untaught)]


def test_must_fail_a_card_naming_a_token_in_another_case_lacks_it_verbatim() -> None:
    named = token()
    assert lint.card_problems(named.lower(), [], [named], []) == [lint.UNNAMED_TOKEN_PROBLEM.format(named)]


def test_must_fail_a_card_offering_a_dropped_phrase_names_it() -> None:
    dropped = words()
    assert lint.card_problems(dropped, [], [], [dropped]) == [lint.DROPPED_PHRASE_PROBLEM.format(dropped)]


@pytest.mark.parametrize("asserting", lint.TURN_ASSERTING)
def test_must_fail_a_reason_read_in_any_turn_that_assumes_its_turn(asserting: str) -> None:
    reason = SPACE.join([words(), asserting.upper(), words()])
    assert lint.turn_asserting(reason) == [lint.TURN_ASSERTING_PROBLEM.format(asserting)]


def test_control_a_reason_that_assumes_no_turn_has_no_problem() -> None:
    assert lint.turn_asserting(words()) == []


def test_must_fail_a_refusal_running_past_its_line_limit() -> None:
    name = word()
    found = {name: lines_of(lint.REASON_LINE_LIMIT + generated.count())}
    assert lint.long_refusals(found) == [lint.LONG_REFUSAL_PROBLEM.format(name=name, limit=lint.REASON_LINE_LIMIT)]


def test_control_a_refusal_at_its_line_limit_has_no_problem() -> None:
    assert lint.long_refusals({word(): lines_of(lint.REASON_LINE_LIMIT)}) == []


GENERIC_TOKENS = (
    landing_claims.NEEDED,
    lint.REFUSING,
    gate.QUEUED_TOKEN,
    gate.WAITING_TOKEN,
    stop_tokens.DONE + stop_tokens.TOKEN_COLON,
    lint.VERIFIED,
    lint.STOP_HOOK_RULES_TXT,
)


def test_the_generic_reason_names_every_token_and_the_card() -> None:
    assert missing(gate.refused(gate.GATE_REASON), GENERIC_TOKENS) == []


def test_must_fail_a_tree_whose_session_audit_skill_is_not_read_only() -> None:
    assert lint.read_only_problems({goal_pin.READER}) == [lint.NOT_READ_ONLY_PROBLEM.format(goal_clear.SESSION_AUDIT)]


def test_control_a_tree_whose_session_audit_skill_is_read_only_passes() -> None:
    assert lint.read_only_problems({goal_clear.SESSION_AUDIT}) == []
