from harness.hooks import stop_check as gate
from tests import picks
from tests.hooks.stop_bench import quiet
from tests.words import phrase


def test_must_refuse_a_landing_claim_with_no_fetch_naming_its_token_and_claim() -> None:
    token, claim = gate.QUEUED_TOKEN, phrase()
    reason, tag = picks.first(gate.every_refusal(quiet(stale_landing=(token, claim))))
    assert (tag, claim in reason) == (gate.STALE_LANDING_TAG, True)
