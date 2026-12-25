import pytest

from harness.hooks import stop_bugged, work_product_closure
from harness.hooks import stop_check as check
from harness.hooks import stop_hook_card_lint as lint
from harness.testing import generated
from tests import picks


def wording_tag(wording_only_remedy: str = picks.first(check.WORDING_ONLY_REMEDIES)) -> str:
    return wording_only_remedy


def refused(kind: str | None) -> dict[str, str | None]:
    return {check.STATE_KIND: kind, check.STATE_TAG: wording_tag()}


@pytest.mark.parametrize("wording_only_remedy", check.WORDING_ONLY_REMEDIES)
def test_must_count_a_retry_after_a_wording_only_refusal_as_its_remedy(wording_only_remedy: str) -> None:
    assert check.followed_wording_remedy(wording_tag(wording_only_remedy=wording_only_remedy)) is True


def test_must_count_a_wording_refusal_behind_the_repeat_prefix_as_its_remedy() -> None:
    assert check.followed_wording_remedy(check.REPEAT_REFUSED_TAG + wording_tag()) is True


def test_control_a_refusal_whose_remedy_is_work_is_no_wording_remedy() -> None:
    assert check.followed_wording_remedy(check.OPEN_ITEM) is False


def test_control_a_bare_repeat_is_no_wording_remedy() -> None:
    assert check.followed_wording_remedy(check.REPEAT_REFUSED_TAG) is False


def test_control_a_tag_naming_no_wording_refusal_is_no_wording_remedy() -> None:
    assert check.followed_wording_remedy(check.NO_STOP_TAG) is False


def test_control_no_refusal_is_no_wording_remedy() -> None:
    assert check.followed_wording_remedy(None) is False


def test_must_count_a_token_added_after_a_message_that_carried_none_as_its_remedy() -> None:
    assert check.added_missing_token(refused(None), check.WAITING_TOKEN) is True


def test_control_a_second_message_with_no_token_is_no_remedy() -> None:
    assert check.added_missing_token(refused(None), None) is False


def test_control_the_same_token_again_is_no_remedy() -> None:
    assert check.added_missing_token(refused(check.WAITING_TOKEN), check.WAITING_TOKEN) is False


def test_control_a_stop_after_no_refused_stop_is_no_remedy() -> None:
    assert check.added_missing_token({}, check.WAITING_TOKEN) is False


def test_must_tag_an_unnamed_operator_wait_as_a_wording_remedy() -> None:
    why = work_product_closure.STANDING_OPERATOR_UNNAMED_REASON.format(items=generated.text())
    assert check.wait_claim_tag(why) == check.PEER_UNNAMED_TAG


def test_must_tag_an_unnamed_peer_wait_as_a_wording_remedy() -> None:
    why = work_product_closure.STANDING_UNNAMED_REASON.format(
        token=generated.uppercase_token(), items=generated.text(), peers=generated.session_id()
    )
    assert check.wait_claim_tag(why) == check.PEER_UNNAMED_TAG


def test_control_a_wait_claim_refused_for_its_state_is_tagged_as_one() -> None:
    why = work_product_closure.STANDING_CANCELS_REASON.format(
        repo=generated.repo_name(),
        checkout=generated.text(),
        state=generated.uppercase_token(),
        items=generated.text(),
        peers=generated.session_id(),
    )
    assert check.wait_claim_tag(why) == check.WAIT_CLAIM


def test_must_count_naming_the_peer_after_an_unnamed_wait_as_its_remedy() -> None:
    why = work_product_closure.STANDING_OPERATOR_UNNAMED_REASON.format(items=generated.text())
    assert check.followed_wording_remedy(check.wait_claim_tag(why)) is True


def test_must_point_the_repeat_refusal_at_bugged_and_its_review() -> None:
    opening = check.refused(check.REPEAT_REFUSED_OPENING)
    assert (lint.BUGGED_MARK in opening, stop_bugged.REVIEW_SCRIPT in opening) == (True, True)


def test_must_point_the_filler_streak_eject_at_bugged_and_its_review() -> None:
    reason = check.said(
        check.FILLER_STREAK_REASON, count=check.FILLER_STREAK_LIMIT, streak=generated.number(), tag=check.NO_STOP_TAG
    )
    assert (lint.BUGGED_MARK in reason, stop_bugged.REVIEW_SCRIPT in reason) == (True, True)
