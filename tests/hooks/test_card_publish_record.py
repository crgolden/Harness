import json
import os
from typing import Any, NamedTuple

from harness.hooks import card_owed, gate_cadence_check, gate_handover, parking_lot_commits, parking_lot_fields
from harness.hooks import invoke_card_publish_record as recorder
from harness.shared import claude_code_protocol as protocol
from harness.shared import gate_status, pwsh_args, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests.artifact_results import as_text, written
from tests.hooks.card_bench import Bench


def page_write(bench: Bench, written: str, response: str, **tool_input: Any) -> dict[str, Any]:
    return {
        protocol.TOOL_NAME: protocol.ARTIFACT_DATA,
        protocol.SESSION_ID: bench.session,
        protocol.TOOL_INPUT: {
            protocol.ACTION: protocol.ARTIFACT_SET,
            protocol.COLLECTION: parking_lot_fields.COMMITS,
            protocol.DOC_ID: bench.repo,
            protocol.DOCUMENT_DATA: {parking_lot_commits.WRITTEN_AT: written},
            **tool_input,
        },
        protocol.TOOL_RESPONSE: response,
    }


def committed() -> str:
    return as_text(written())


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


def test_must_stamp_a_card_whose_page_write_committed() -> None:
    bench, written = Bench(), generated.lowercase_token()
    recorder.record(page_write(bench, written, committed()), handle.EMPTY, cards=bench.cards())
    assert bench.files.read_text(bench.card_path() + card_owed.PUBLISHED_SUFFIX) == written


def test_must_stamp_a_card_a_committed_update_wrote() -> None:
    bench, written = Bench(), generated.lowercase_token()
    payload = page_write(bench, written, committed(), **{protocol.ACTION: protocol.ARTIFACT_UPDATE})
    recorder.record(payload, handle.EMPTY, cards=bench.cards())
    assert bench.files.read_text(bench.card_path() + card_owed.PUBLISHED_SUFFIX) == written


def test_must_stamp_each_card_of_a_committed_batch() -> None:
    bench, written = Bench(), generated.lowercase_token()
    entry = {
        protocol.WRITE_OP: protocol.ARTIFACT_SET,
        protocol.COLLECTION: parking_lot_fields.COMMITS,
        protocol.DOC_ID: bench.repo,
        protocol.DOCUMENT_DATA: {parking_lot_commits.WRITTEN_AT: written},
    }
    batch = {protocol.ACTION: protocol.ARTIFACT_BATCH, protocol.WRITES: [entry, generated.text()]}
    write = page_write(bench, generated.lowercase_token(), committed(), **batch)
    recorder.record(write, handle.EMPTY, cards=bench.cards())
    assert bench.files.read_text(bench.card_path() + card_owed.PUBLISHED_SUFFIX) == written


def test_control_a_refused_page_write_stamps_nothing() -> None:
    bench = Bench()
    recorder.record(page_write(bench, generated.lowercase_token(), generated.text()), handle.EMPTY, cards=bench.cards())
    assert not bench.files.exists(bench.card_path() + card_owed.PUBLISHED_SUFFIX)


def test_control_a_committed_write_of_another_collection_stamps_nothing() -> None:
    bench = Bench()
    payload = page_write(
        bench, generated.lowercase_token(), committed(), **{protocol.COLLECTION: parking_lot_fields.QUESTIONS}
    )
    recorder.record(payload, handle.EMPTY, cards=bench.cards())
    assert not bench.files.exists(bench.card_path() + card_owed.PUBLISHED_SUFFIX)


def test_control_a_committed_delete_stamps_nothing() -> None:
    bench = Bench()
    payload = page_write(bench, generated.lowercase_token(), committed(), **{protocol.ACTION: protocol.ARTIFACT_DELETE})
    recorder.record(payload, handle.EMPTY, cards=bench.cards())
    assert not bench.files.exists(bench.card_path() + card_owed.PUBLISHED_SUFFIX)


def test_control_a_write_with_no_session_stamps_nothing() -> None:
    bench = Bench()
    payload = {**page_write(bench, generated.lowercase_token(), committed()), protocol.SESSION_ID: None}
    recorder.record(payload, handle.EMPTY, cards=bench.cards())
    assert not bench.files.exists(bench.card_path() + card_owed.PUBLISHED_SUFFIX)


def test_control_another_tool_records_nothing() -> None:
    bench = Bench()
    payload = {**page_write(bench, generated.lowercase_token(), committed()), protocol.TOOL_NAME: protocol.READ}
    recorder.record(payload, handle.EMPTY, cards=bench.cards())
    assert bench.files.texts == {}


def test_must_record_the_launch_a_shell_call_backgrounded() -> None:
    bench, output = Bench(), generated.lowercase_token()
    command = pwsh_args.FILE_COMMAND.format(os.path.join(bench.checkout, workspace_names.GATE_PS1))
    payload = {
        protocol.TOOL_NAME: protocol.POWERSHELL,
        protocol.SESSION_ID: bench.session,
        protocol.TOOL_INPUT: {protocol.COMMAND: command},
        protocol.TOOL_RESPONSE: {protocol.BACKGROUND_OUTPUT_PATH: output},
    }
    recorder.record(payload, handle.EMPTY, cards=bench.cards())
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
