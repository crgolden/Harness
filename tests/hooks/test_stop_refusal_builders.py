import types

import pytest

from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol, plain_words
from harness.testing import generated
from tests import picks
from tests.words import word


def decision(**fields: object) -> types.SimpleNamespace:
    return types.SimpleNamespace(**fields)


def padded(text: str) -> str:
    return plain_words.SPACE + text + plain_words.SPACE


@pytest.mark.parametrize("member", [True, False])
def test_must_word_a_repeat_on_a_wake_as_the_wake_reason(member: bool) -> None:
    question, refused_turn = word(), member
    v = decision(repeated=padded(question), repeated_on_wake=True, refused_turn=refused_turn)
    expected = check.turn_reason(check.refused(check.REPEATED_ON_WAKE_REASON, question=question), refused_turn)
    assert check.repeated_refusal(v) == (expected, check.REPEAT_QUESTION_TAG)


def test_control_a_repeat_off_a_wake_is_the_plain_repeat() -> None:
    question = word()
    v = decision(repeated=padded(question), repeated_on_wake=False, refused_turn=True)
    expected = check.refused(check.REPEATED_QUESTION_REASON, question=question)
    assert check.repeated_refusal(v) == (expected, check.REPEAT_QUESTION_TAG)


def test_must_name_one_relayed_question_and_its_page() -> None:
    asked, page = word(), word()
    expected = check.refused(check.PEER_QUESTION_REASON, ids=asked, pronoun=check.ONE_RELAYED, urls=page)
    assert check.relayed_refusal(decision(relayed=[asked], relayed_pages=[page])) == (
        expected,
        check.PEER_QUESTION_TAG,
    )


def test_must_name_every_relayed_question_and_page_joined() -> None:
    asks, pages = [word(), word()], [word(), word()]
    expected = check.refused(
        check.PEER_QUESTION_REASON,
        ids=check.LIST_JOIN.join(asks),
        pronoun=check.MANY_RELAYED,
        urls=check.LIST_JOIN.join(pages),
    )
    assert picks.first(check.relayed_refusal(decision(relayed=asks, relayed_pages=pages))) == expected


def test_must_name_the_first_open_item_the_phase_read() -> None:
    count, first = generated.number(), word()
    v = decision(landing_left=count, landing_first=first)
    expected = check.refused(check.LANDING_WORK_REASON, count=count, first=first)
    assert check.landing_work_refusal(v) == (expected, check.LANDING_WORK_TAG)


def test_must_carry_the_registration_problem_the_phase_read() -> None:
    problem = word()
    expected = check.refused(check.UNREGISTERED_REASON, problem=problem)
    assert check.unregistered_refusal(decision(unregistered_problem=problem)) == (expected, check.UNREGISTERED_TAG)


def test_must_carry_the_consent_problem_the_phase_read() -> None:
    problem = word()
    expected = check.refused(check.UNCONSENTED_REASON, problem=problem)
    assert check.unconsented_refusal(decision(unconsented_problem=problem)) == (expected, check.UNCONSENTED_TAG)


def test_must_carry_the_owed_peer_reply_and_the_hook_help() -> None:
    peer = word()
    reason, tag = check.peer_owed_refusal(decision(peer_owed=peer))
    assert (reason, tag) == (check.refused(check.PEER_OWED_REASON, peer=peer), check.PEER_OWED_TAG)
    assert (check.said(check.HOOK_HELPS) in reason, check.said(check.BUGGED_OPTION) in reason) == (True, True)


def unreported(socket: str | None) -> types.SimpleNamespace:
    head = {claude_code_protocol.REGISTRY_SESSION_ID: word(), claude_code_protocol.REGISTRY_SOCKET: socket}
    return decision(unreported={claude_code_protocol.COMMAND: word(), check.NEXT_HEAD: head})


def test_must_address_the_unreported_head_at_its_socket() -> None:
    socket = word()
    reason, tag = check.unreported_refusal(unreported(socket))
    assert (claude_code_protocol.UDS_SCHEME + socket in reason, tag) == (True, check.UNREPORTED_GATE_TAG)


def test_control_a_head_with_no_socket_is_addressed_by_the_registry() -> None:
    reason, _ = check.unreported_refusal(unreported(None))
    assert check.REGISTRY_ADDRESS in reason
