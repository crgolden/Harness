import json
import os
from typing import Any, NamedTuple

from harness.hooks import card_owed, gate_cadence_check, gate_handover
from harness.hooks import invoke_gate_record as recorder
from harness.shared import claude_code_protocol as protocol
from harness.shared import gate_status, pwsh_args, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.card_bench import Bench


def gate_launched(bench: Bench, output: str) -> dict[str, Any]:
    command = pwsh_args.FILE_COMMAND.format(os.path.join(bench.checkout, workspace_names.GATE_PS1))
    return {
        protocol.TOOL_NAME: protocol.POWERSHELL,
        protocol.SESSION_ID: bench.session,
        protocol.TOOL_INPUT: {protocol.COMMAND: command},
        protocol.TOOL_RESPONSE: {protocol.BACKGROUND_OUTPUT_PATH: output},
    }


def sent(bench: Bench, transcript: handle.Session, to: str, response: object) -> tuple[dict[str, Any], handle.Session]:
    payload = {
        protocol.TOOL_NAME: protocol.SEND_MESSAGE,
        protocol.SESSION_ID: bench.session,
        protocol.TOOL_INPUT: {recorder.RECIPIENT: to, protocol.MESSAGE: generated.text()},
        protocol.TOOL_RESPONSE: response,
    }
    return payload, transcript


def delivery(where: str, delivered: bool = True) -> dict[str, Any]:
    return {recorder.DELIVERED: delivered, protocol.MESSAGE: where}


def handover(bench: Bench) -> str:
    head = generated.session_id()
    record = {gate_handover.TO: head, gate_handover.DELIVERED: False}
    bench.files.write_text(os.path.join(bench.slot_root, gate_handover.HANDOVER_FILE), json.dumps(record))
    return head


def handed_over(bench: Bench) -> bool:
    return bool((gate_handover.read(bench.slot_root, bench.files) or {}).get(gate_handover.DELIVERED))


class ToldWaiter(NamedTuple):
    waiter: str
    socket: str
    transcript: handle.Session


def told_waiter(bench: Bench) -> ToldWaiter:
    completed, socket, transcript = generated.lowercase_token(), generated.lowercase_token(), bench.transcript()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed)
    waiter = bench.waiter()
    bench.registry(transcript, waiter, socket)
    return ToldWaiter(waiter, socket, transcript)


def test_control_another_tool_records_nothing() -> None:
    bench, output = Bench(), generated.lowercase_token()
    payload = {**gate_launched(bench, output), protocol.TOOL_NAME: protocol.READ}
    recorder.record(payload, handle.EMPTY, cards=bench.cards())
    assert bench.files.texts == {}


def test_must_record_the_launch_a_shell_call_backgrounded() -> None:
    bench, output = Bench(), generated.lowercase_token()
    recorder.record(gate_launched(bench, output), handle.EMPTY, cards=bench.cards())
    marker = json.loads(bench.files.read_text(card_owed.launches_path(bench.session, bench.account_root)))
    assert [row.get(gate_cadence_check.OUTPUT_FILE) for row in marker.values()] == [output]


def test_must_mark_the_handover_delivered_when_a_send_reaches_the_head_at_its_registered_socket() -> None:
    bench, socket = Bench(), generated.lowercase_token()
    transcript = bench.transcript()
    bench.registry(transcript, handover(bench), socket)
    recorder.record(*sent(bench, transcript, generated.lowercase_token(), delivery(socket)), cards=bench.cards())
    assert handed_over(bench)


def test_must_mark_the_handover_delivered_when_a_send_names_the_head() -> None:
    bench = Bench()
    head = handover(bench)
    recorder.record(*sent(bench, bench.transcript(), head, delivery(generated.text())), cards=bench.cards())
    assert handed_over(bench)


def test_control_a_send_to_a_socket_another_session_registered_leaves_the_handover_owed() -> None:
    bench, socket = Bench(), generated.lowercase_token()
    transcript = bench.transcript()
    handover(bench)
    bench.registry(transcript, generated.session_id(), socket)
    recorder.record(*sent(bench, transcript, generated.lowercase_token(), delivery(socket)), cards=bench.cards())
    assert not handed_over(bench)


def test_control_an_undelivered_send_to_the_head_leaves_the_handover_owed() -> None:
    bench = Bench()
    head = handover(bench)
    recorder.record(*sent(bench, bench.transcript(), head, delivery(head, delivered=False)), cards=bench.cards())
    assert not handed_over(bench)


def test_must_record_a_waiter_told_by_name_whose_result_is_an_object() -> None:
    bench = Bench()
    waiter, socket, transcript = told_waiter(bench)
    recorder.record(*sent(bench, transcript, generated.lowercase_token(), delivery(socket)), cards=bench.cards())
    assert list(bench.told_rows()) == [waiter]


def test_must_record_a_waiter_told_by_its_address() -> None:
    bench = Bench()
    waiter, socket, transcript = told_waiter(bench)
    recorder.record(*sent(bench, transcript, socket, delivery(generated.text())), cards=bench.cards())
    assert list(bench.told_rows()) == [waiter]


def test_must_record_a_waiter_told_by_a_result_given_as_json_text() -> None:
    bench = Bench()
    waiter, socket, transcript = told_waiter(bench)
    response = json.dumps(delivery(socket))
    recorder.record(*sent(bench, transcript, generated.lowercase_token(), response), cards=bench.cards())
    assert list(bench.told_rows()) == [waiter]


def test_control_a_message_that_was_not_delivered_tells_nobody() -> None:
    bench = Bench()
    found = told_waiter(bench)
    socket, transcript = found.socket, found.transcript
    recorder.record(*sent(bench, transcript, socket, delivery(socket, delivered=False)), cards=bench.cards())
    assert not bench.files.exists(os.path.join(bench.commits, card_owed.TOLD_FILE))


def test_control_a_result_that_is_no_json_tells_nobody() -> None:
    bench = Bench()
    found = told_waiter(bench)
    socket, transcript = found.socket, found.transcript
    recorder.record(*sent(bench, transcript, socket, generated.text()), cards=bench.cards())
    assert not bench.files.exists(os.path.join(bench.commits, card_owed.TOLD_FILE))


def test_must_read_the_delivery_and_its_address_from_an_object() -> None:
    where = generated.text()
    assert recorder.delivery(delivery(where)) == (True, where)


def test_control_a_result_that_is_neither_text_nor_an_object_delivered_nothing() -> None:
    assert recorder.delivery(generated.number()) == (False, None)


def test_control_a_result_that_is_no_json_delivered_nothing() -> None:
    assert recorder.delivery(generated.text()) == (False, None)


def test_control_a_send_naming_no_recipient_and_no_address_names_no_target() -> None:
    payload = {protocol.TOOL_RESPONSE: {recorder.DELIVERED: True}}
    assert recorder.sent_to(payload) == (True, None)
