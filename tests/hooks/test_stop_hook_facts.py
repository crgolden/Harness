import json
from typing import Any

from harness.hooks import stop_check as gate
from harness.hooks import stop_tokens, tool_work
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, text_lines
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import Recorder
from tests.transcript_records import Record, assistant, tool_result, tool_use, user
from tests.words import folder, line, phrase, word

LATER_PROMPT = generated.session_id()


def done() -> str:
    claimed = line(stop_tokens.DONE + stop_tokens.TOKEN_COLON, phrase())
    return text_lines.LINE_END.join((claimed, line(stop_tokens.VERIFIED + stop_tokens.TOKEN_COLON, phrase())))


def encoded(record: Record) -> bytes:
    return json.dumps(record, separators=json_fields.COMPACT_SEPARATORS).encode()


def facts(*records: Record) -> dict[str, Any]:
    return gate.facts_from_lines(
        gate.fresh_facts(), [encoded(record) for record in records], record=list[BaseException]().append
    )


def riding(text: str) -> Record:
    record = tool_result()
    record[protocol.MESSAGE][protocol.CONTENT].append({protocol.TYPE: protocol.TEXT, protocol.TEXT: text})
    return record


def meta(text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.IS_META: True,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def feedback() -> Record:
    return meta(protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + gate.refused(gate.GATE_REASON))


def test_must_end_the_scan_at_the_operator_s_newest_message() -> None:
    request, since = phrase(), [tool_use()]
    got = facts(user(phrase()), tool_use(), tool_use(), user(request, LATER_PROMPT), *since, assistant(done()))
    assert (got[gate.LAST_USER_TEXT], got[gate.TOOL_CALLS], got[gate.TOOL_USES]) == (request, len(since), len(since))


def test_must_end_the_operator_turn_at_a_typed_message() -> None:
    assert gate.ends_the_operator_turn(user(phrase())) is True


def test_control_a_system_reminder_ends_no_operator_turn() -> None:
    assert gate.ends_the_operator_turn(user(protocol.SYSTEM_REMINDER_OPEN + phrase())) is False


def test_must_count_tool_calls_up_to_their_cap_and_every_tool_use() -> None:
    uses = [tool_use() for _ in range(gate.TOOL_CALLS_COUNTED + generated.count())]
    got = facts(user(phrase()), *uses, assistant(done()))
    assert (got[gate.TOOL_CALLS], got[gate.TOOL_USES]) == (gate.TOOL_CALLS_COUNTED, len(uses))


def test_must_read_text_riding_a_tool_result_without_stranding_the_calls_before_it() -> None:
    said, calls = phrase(), [tool_use()]
    got = facts(user(phrase()), *calls, riding(said), assistant(done()))
    assert (got[gate.LAST_USER_TEXT], got[gate.TOOL_CALLS]) == (said, len(calls))


def test_must_read_a_system_reminder_without_stranding_the_calls_before_it() -> None:
    said, calls = protocol.SYSTEM_REMINDER_OPEN + phrase(), [tool_use()]
    got = facts(user(phrase()), *calls, user(said), assistant(done()))
    assert (got[gate.LAST_USER_TEXT], got[gate.TOOL_CALLS]) == (said, len(calls))


def test_control_a_fresh_prompt_after_the_work_ends_the_scan_with_no_tool_calls() -> None:
    request = phrase()
    got = facts(user(phrase()), tool_use(), tool_result(), assistant(phrase()), user(request, LATER_PROMPT))
    assert (got[gate.LAST_USER_TEXT], got[gate.TOOL_CALLS]) == (request, gate.NO_COUNT)


def test_must_latch_the_counts_at_the_gate_s_own_last_refusal() -> None:
    request = phrase()
    edit = tool_use(protocol.EDIT, {protocol.FILE_PATH: folder(word())})
    work, read = tool_use(), tool_use(protocol.READ)
    got = facts(user(request), work, read, feedback(), edit, assistant(done()))
    counts = (
        got[gate.TOOL_USES],
        got[gate.TOOL_USES_SINCE_BLOCK],
        got[gate.WORK_USES],
        got[gate.WORK_USES_SINCE_BLOCK],
    )
    assert (got[gate.LAST_USER_TEXT], counts) == (
        request,
        (len((work, read, edit)), len([edit]), len((work, edit)), len([edit])),
    )


def test_control_another_meta_record_neither_speaks_nor_latches() -> None:
    request = phrase()
    got = facts(user(request), tool_use(), meta(phrase()), assistant(done()))
    assert (got[gate.LAST_USER_TEXT], got[gate.TOOL_USES_SINCE_BLOCK]) == (request, None)


def woken(text: str) -> Record:
    record = user(text, LATER_PROMPT)
    record[protocol.ORIGIN] = {protocol.ORIGIN_KIND: protocol.PEER}
    return record


def test_must_read_a_newest_turn_a_peer_started_as_a_machine_wake_with_no_operator_text() -> None:
    got = facts(user(phrase()), tool_use(), woken(phrase()), assistant(done()))
    assert (got[gate.MACHINE_WOKE], got[gate.LAST_USER_TEXT]) == (True, None)


def test_control_a_newest_turn_the_operator_wrote_is_no_machine_wake() -> None:
    request = phrase()
    got = facts(woken(phrase()), user(request), assistant(done()))
    assert (got[gate.MACHINE_WOKE], got[gate.LAST_USER_TEXT]) == (False, request)


def test_must_judge_the_newest_assistant_text() -> None:
    text = done()
    assert facts(user(phrase()), assistant(phrase()), tool_use(), assistant(text))[gate.ASSISTANT_TEXT] == text


def test_must_collect_a_written_file() -> None:
    target = folder(word())
    got = facts(user(phrase()), tool_use(protocol.WRITE, {protocol.FILE_PATH: target}), assistant(done()))
    assert got[gate.EDITED] == {target}


def test_control_a_read_file_is_no_write() -> None:
    got = facts(user(phrase()), tool_use(protocol.READ, {protocol.FILE_PATH: folder(word())}), assistant(done()))
    assert got[gate.EDITED] == set()


def test_must_collect_a_shell_command() -> None:
    command = phrase()
    got = facts(user(phrase()), tool_use(protocol.POWERSHELL, {protocol.COMMAND: command}), assistant(done()))
    assert got[gate.COMMANDS] == [command]


def test_must_collect_a_message_sent_and_its_recipient() -> None:
    to, body = word(), phrase()
    sent = tool_use(protocol.SEND_MESSAGE, {protocol.SEND_TO: to, protocol.MESSAGE: body})
    got = facts(user(phrase()), sent, assistant(done()))
    assert (got[gate.MESSAGED], got[gate.MESSAGED_TO], got[gate.MESSAGES]) == (True, {to}, [body])


def test_must_count_and_skip_a_record_still_being_written() -> None:
    text = done()
    *writing, _ = encoded(assistant(phrase()))
    unparsed = [bytes(writing)]
    lines = [encoded(user(phrase())), encoded(assistant(text)), *unparsed]
    got = gate.facts_from_lines(gate.fresh_facts(), lines, record=list[BaseException]().append)
    assert (got[gate.BAD_JSON], got[gate.ASSISTANT_TEXT]) == (len(unparsed), text)


def stored(data: bytes) -> tuple[FakeFiles, str]:
    files, path = FakeFiles(), folder(word())
    files.write_bytes(path, data)
    return files, path


def nothing(*_: object) -> list[Any]:
    return []


def test_must_read_a_transcript_ending_mid_line_as_not_ending_on_a_line() -> None:
    data = encoded(user(phrase()))
    files, path = stored(data)
    got = gate.read_facts(path, files=files, lines=nothing, held=nothing, record=list[BaseException]().append)
    assert (got[gate.FACT_SIZE], got[gate.ENDS_ON_LINE]) == (len(data), False)


def test_must_read_a_transcript_ending_on_a_line_feed_as_ending_on_a_line() -> None:
    files, path = stored(encoded(user(phrase())) + text_lines.LINE_END.encode())
    assert (
        gate.read_facts(path, files=files, lines=nothing, held=nothing, record=list[BaseException]().append)[
            gate.ENDS_ON_LINE
        ]
        is True
    )


def test_must_ask_the_scan_for_its_path_and_byte_limit() -> None:
    files, path = stored(encoded(user(phrase())) + text_lines.LINE_END.encode())
    scan = Recorder([])
    gate.read_facts(path, files=files, lines=scan, held=nothing, record=list[BaseException]().append)
    assert scan.args == (path, gate.FACT_SCAN_BYTES)


def test_must_count_a_held_call_as_a_call_of_the_turn() -> None:
    files, path = stored(encoded(user(phrase())) + text_lines.LINE_END.encode())
    held = [{protocol.TOOL_NAME_FIELD: protocol.POWERSHELL, tool_work.WORK_FLAG: True}]
    got = gate.read_facts(path, files=files, lines=nothing, held=Recorder(held), record=list[BaseException]().append)
    assert (got[gate.HELD_CALLS], got[gate.TOOL_CALLS], got[gate.WORK_USES]) == (len(held), len(held), len(held))


def test_control_a_missing_transcript_reads_as_no_facts() -> None:
    assert (
        gate.read_facts(
            folder(word()),
            files=FakeFiles(),
            lines=fake_adapters(),
            held=fake_adapters(),
            record=list[BaseException]().append,
        )
        == gate.fresh_facts()
    )
