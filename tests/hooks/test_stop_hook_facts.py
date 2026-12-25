from typing import Any

from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import Recorder
from tests.transcript_records import Record, assistant, compact_line, compact_lines, tool_result, tool_use, user
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, phrase, word

LATER_PROMPT = generated.session_id()


def done() -> str:
    claimed = line(stop_tokens.DONE + stop_tokens.TOKEN_COLON, phrase())
    return text_lines.LINE_END.join((claimed, line(stop_tokens.VERIFIED + stop_tokens.TOKEN_COLON, phrase())))


def stored(data: bytes) -> tuple[FakeFiles, handle.Session]:
    files = FakeFiles()
    transcript = transcript_fixtures.placed(files.temp, word())
    return files, transcript_fixtures.write_bytes(files, transcript, data)


def read(data: bytes, **seams: Any) -> dict[str, Any]:
    files, path = stored(data)
    adapters = fake_adapters(files)
    given: dict[str, Any] = dict(lines=adapters, held=adapters) | seams
    return check.read_facts(path, files=files, record=list[BaseException]().append, **given)


def facts(*records: Record) -> dict[str, Any]:
    return read(compact_lines(*records))


def call(name: str = protocol.POWERSHELL, arguments: Record | None = None) -> Record:
    return tool_use(name, arguments, generated.hex_token())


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
    return meta(protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + check.refused(check.UNEARNED_REASON))


def test_must_end_the_scan_at_the_operator_s_newest_message() -> None:
    request, since = phrase(), [call()]
    got = facts(user(phrase()), call(), call(), user(request, LATER_PROMPT), *since, assistant(done()))
    assert (got[check.LAST_USER_TEXT], got[check.TOOL_CALLS], got[check.TOOL_USES]) == (request, len(since), len(since))


def test_must_count_tool_calls_up_to_their_cap_and_every_tool_use() -> None:
    uses = [call() for _ in range(check.TOOL_CALLS_COUNTED + generated.count())]
    got = facts(user(phrase()), *uses, assistant(done()))
    assert (got[check.TOOL_CALLS], got[check.TOOL_USES]) == (check.TOOL_CALLS_COUNTED, len(uses))


def test_must_read_text_riding_a_tool_result_without_stranding_the_calls_before_it() -> None:
    said, calls = phrase(), [call()]
    got = facts(user(phrase()), *calls, riding(said), assistant(done()))
    assert (got[check.LAST_USER_TEXT], got[check.TOOL_CALLS]) == (said, len(calls))


def test_must_read_a_system_reminder_without_stranding_the_calls_before_it() -> None:
    said, calls = protocol.SYSTEM_REMINDER_OPEN + phrase(), [call()]
    got = facts(user(phrase()), *calls, user(said), assistant(done()))
    assert (got[check.LAST_USER_TEXT], got[check.TOOL_CALLS]) == (said, len(calls))


def test_control_a_fresh_prompt_after_the_work_ends_the_scan_with_no_tool_calls() -> None:
    request = phrase()
    used = call()
    result = tool_result(tool_id=used[protocol.MESSAGE][protocol.CONTENT][0][protocol.BLOCK_ID])
    got = facts(user(phrase()), used, result, assistant(phrase()), user(request, LATER_PROMPT))
    assert (got[check.LAST_USER_TEXT], got[check.TOOL_CALLS]) == (request, check.NO_COUNT)


def test_must_latch_the_counts_at_the_hook_s_own_last_refusal() -> None:
    request = phrase()
    edit = call(protocol.EDIT, {protocol.FILE_PATH: folder(word())})
    work, looked = call(), call(protocol.READ)
    got = facts(user(request), work, looked, feedback(), edit, assistant(done()))
    counts = (
        got[check.TOOL_USES],
        got[check.TOOL_USES_SINCE_BLOCK],
        got[check.WORK_USES],
        got[check.WORK_USES_SINCE_BLOCK],
    )
    assert (got[check.LAST_USER_TEXT], counts) == (
        request,
        (len((work, looked, edit)), len([edit]), len((work, edit)), len([edit])),
    )


def test_control_another_meta_record_neither_speaks_nor_latches() -> None:
    request = phrase()
    got = facts(user(request), call(), meta(phrase()), assistant(done()))
    assert (got[check.LAST_USER_TEXT], got[check.TOOL_USES_SINCE_BLOCK]) == (request, None)


def woken(text: str) -> Record:
    record = user(text, LATER_PROMPT)
    record[protocol.ORIGIN] = {protocol.ORIGIN_KIND: protocol.PEER}
    return record


def test_must_read_a_newest_turn_a_peer_started_as_a_machine_wake_with_no_operator_text() -> None:
    got = facts(user(phrase()), call(), woken(phrase()), assistant(done()))
    assert (got[check.MACHINE_WOKE], got[check.LAST_USER_TEXT]) == (True, None)


def test_control_a_newest_turn_the_operator_wrote_is_no_machine_wake() -> None:
    request = phrase()
    got = facts(woken(phrase()), user(request), assistant(done()))
    assert (got[check.MACHINE_WOKE], got[check.LAST_USER_TEXT]) == (False, request)


def test_must_judge_the_newest_assistant_text() -> None:
    text = done()
    assert facts(user(phrase()), assistant(phrase()), call(), assistant(text))[check.ASSISTANT_TEXT] == text


def test_must_collect_a_written_file() -> None:
    target = folder(word())
    got = facts(user(phrase()), call(protocol.WRITE, {protocol.FILE_PATH: target}), assistant(done()))
    assert got[check.EDITED] == {target}


def test_control_a_read_file_is_no_write() -> None:
    got = facts(user(phrase()), call(protocol.READ, {protocol.FILE_PATH: folder(word())}), assistant(done()))
    assert got[check.EDITED] == set()


def test_must_collect_a_shell_command() -> None:
    command = phrase()
    got = facts(user(phrase()), call(protocol.POWERSHELL, {protocol.COMMAND: command}), assistant(done()))
    assert got[check.COMMANDS] == [command]


def test_must_collect_a_message_sent_and_its_recipient() -> None:
    to, body = word(), phrase()
    sent = call(protocol.SEND_MESSAGE, {protocol.SEND_TO: to, protocol.MESSAGE: body})
    got = facts(user(phrase()), sent, assistant(done()))
    assert (got[check.MESSAGED], got[check.MESSAGED_TO], got[check.MESSAGES]) == (True, {to}, [body])


def test_must_count_and_skip_a_record_still_being_written() -> None:
    text = done()
    whole = compact_line(assistant(phrase())).rstrip()
    writing = whole[: generated.positive_below(len(whole))]
    got = read(compact_line(user(phrase())) + compact_line(assistant(text)) + writing)
    assert (got[check.BAD_JSON], got[check.ASSISTANT_TEXT]) == (len([writing]), text)


def test_must_record_the_transcript_s_size() -> None:
    data = compact_line(user(phrase()))
    assert read(data)[check.FACT_SIZE] == len(data)


def test_must_read_the_turn_of_the_transcript_it_was_handed() -> None:
    files, path = stored(compact_line(user(phrase())))
    turn = Recorder(check.turn_facts_of(fake_adapters(files))(path))
    check.read_facts(path, files=files, lines=turn, held=fake_adapters(files), record=list[BaseException]().append)
    assert turn.args == (path,)


def test_must_count_a_held_call_as_a_call_of_the_turn() -> None:
    used = session.Used(protocol.POWERSHELL, phrase(), None, None, None, is_work=True)
    held = [session.HeldCall(generated.hex_token(), used)]
    got = read(compact_line(user(phrase())), held=Recorder(held))
    assert (got[check.HELD_CALLS], got[check.TOOL_CALLS], got[check.WORK_USES]) == (len(held), len(held), len(held))


def test_control_a_missing_transcript_reads_as_no_facts() -> None:
    assert (
        check.read_facts(
            handle.named(folder(word())),
            files=FakeFiles(),
            lines=fake_adapters(),
            held=fake_adapters(),
            record=list[BaseException]().append,
        )
        == check.fresh_facts()
    )
