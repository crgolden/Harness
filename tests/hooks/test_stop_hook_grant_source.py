import json

import pytest

from harness.hooks import peer_message_check
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from tests import picks
from tests.transcript_records import Record, assistant, tool_result, tool_use, user
from tests.words import QUOTE, SPACE, phrase, word

EQUALS = "="


def closing(opening: str) -> str:
    return (
        protocol.CLOSING_TAG_OPEN
        + opening.removeprefix(protocol.TAG_OPEN).removesuffix(protocol.TAG_CLOSE)
        + protocol.TAG_CLOSE
    )


def grant(grant_phrase: str = picks.first(gate.GRANT_PHRASES)) -> str:
    return grant_phrase


def envelope(text: str) -> str:
    attribute = SPACE + peer_message_check.FROM_ATTRIBUTE + EQUALS + QUOTE + word() + QUOTE
    return protocol.PEER_MESSAGE_OPEN + attribute + protocol.TAG_CLOSE + text + closing(protocol.PEER_MESSAGE_OPEN)


def peer(text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: generated.session_id(),
        protocol.IS_META: True,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.PEER},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: envelope(text)},
    }


def task_done() -> Record:
    text = text_lines.LINE_END.join(
        (protocol.NOTIFICATION_OPEN, protocol.NOTIFICATION_COMPLETED, protocol.NOTIFICATION_CLOSE)
    )
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: generated.session_id(),
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.TASK_NOTIFICATION},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def hook_feedback(text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: generated.session_id(),
        protocol.IS_META: True,
        protocol.MESSAGE: {
            protocol.ROLE: protocol.USER,
            protocol.CONTENT: protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + text,
        },
    }


def compact_summary(text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: generated.session_id(),
        protocol.IS_COMPACT_SUMMARY: True,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def peer_rider() -> Record:
    record = tool_result()
    rider = (
        protocol.SYSTEM_REMINDER_OPEN
        + text_lines.LINE_END
        + envelope(word())
        + text_lines.LINE_END
        + closing(protocol.SYSTEM_REMINDER_OPEN)
    )
    record[protocol.MESSAGE][protocol.CONTENT].append({protocol.TYPE: protocol.TEXT, protocol.TEXT: rider})
    return record


def granted(*records: Record) -> bool:
    lines = [json.dumps(record).encode() for record in records]
    facts = gate.facts_from_lines(gate.fresh_facts(), lines, record=list[BaseException]().append)
    return gate.operator_granted_stop(facts[gate.LAST_USER_TEXT])


def test_must_grant_no_stop_from_an_old_operator_grant_behind_a_peer_rider() -> None:
    assert not granted(user(grant()), tool_use(), peer_rider(), assistant(phrase()))


def test_must_grant_no_stop_from_a_peer_wake() -> None:
    assert not granted(user(phrase()), tool_use(), peer(word()), assistant(phrase()))


def test_must_grant_no_stop_from_a_task_notification() -> None:
    assert not granted(user(phrase()), tool_use(), task_done(), assistant(phrase()))


def test_must_grant_no_stop_from_a_peer_saying_the_session_can_stop() -> None:
    assert not granted(user(phrase()), tool_use(), peer(grant()), assistant(phrase()))


def test_must_grant_no_stop_from_another_stop_hook_s_feedback_saying_the_session_can_stop() -> None:
    assert not granted(user(phrase()), tool_use(), hook_feedback(grant()), assistant(phrase()))


def test_must_grant_no_stop_from_a_compaction_summary_quoting_a_grant() -> None:
    assert not granted(user(phrase()), compact_summary(grant()), tool_use(), assistant(phrase()))


def test_control_the_operators_grant_after_a_compaction_summary_grants_the_stop() -> None:
    later = generated.lowercase_token()
    assert granted(compact_summary(phrase()), tool_use(), user(grant(), later), assistant(phrase()))


@pytest.mark.parametrize("grant_phrase", gate.GRANT_PHRASES)
def test_control_the_operators_own_grant_grants_the_stop(grant_phrase: str) -> None:
    later = generated.lowercase_token()
    assert granted(user(phrase()), tool_use(), user(grant(grant_phrase=grant_phrase), later), assistant(phrase()))


def test_control_the_operator_quoting_a_peers_envelope_still_grants_the_stop() -> None:
    later = generated.lowercase_token()
    said = envelope(word()) + SPACE + grant()
    assert granted(user(phrase()), tool_use(), user(said, later), assistant(phrase()))
