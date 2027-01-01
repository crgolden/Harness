from harness.hooks import landing_claims
from harness.hooks import stop_check as check
from harness.hooks import stop_hook_card_lint as lint
from harness.shared import stop_tokens, text_lines
from harness.testing import generated
from tests.words import word


def lines_of(count: int) -> str:
    return text_lines.LINE_END.join(word() for _ in range(count))


def missing(text: str, needed: tuple[str, ...]) -> list[str]:
    return [item for item in needed if item not in text]


def test_must_fail_a_refusal_running_past_its_line_limit() -> None:
    name = word()
    found = {name: lines_of(lint.REASON_LINE_LIMIT + generated.count())}
    assert lint.long_refusals(found) == [lint.LONG_REFUSAL_PROBLEM.format(name=name, limit=lint.REASON_LINE_LIMIT)]


def test_control_a_refusal_at_its_line_limit_has_no_problem() -> None:
    assert lint.long_refusals({word(): lines_of(lint.REASON_LINE_LIMIT)}) == []


GENERIC_TOKENS = (
    landing_claims.NEEDED,
    stop_tokens.REFUSING + stop_tokens.TOKEN_COLON,
    check.QUEUED_TOKEN,
    check.WAITING_TOKEN,
    stop_tokens.DONE + stop_tokens.TOKEN_COLON,
    stop_tokens.VERIFIED + stop_tokens.TOKEN_COLON,
    stop_tokens.STOP_HOOK_RULES_TXT,
)


def test_the_generic_reason_names_every_token_and_the_card() -> None:
    assert missing(check.refused(check.UNEARNED_REASON), GENERIC_TOKENS) == []
