import dataclasses
import os
from typing import Any

from harness.hooks import coordination
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, safe_names, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures

type Record = dict[str, Any]


class RefusingWrites(FakeFiles):
    refused: str | None = None

    def write_text(self, path: str, text: str) -> None:
        if self.refused is not None and path.startswith(self.refused):
            raise OSError(path)
        super().write_text(path, text)


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.url = generated.lowercase_token()
        self.collection = protocol.SESSIONS_FOLDER
        self.session = generated.session_id()
        self.machine = generated.lowercase_token()
        self.state = os.path.join(self.files.temp, generated.lowercase_token())
        self.handled = coordination.process_board(fake_adapters(self.files))

    def board(self) -> coordination.Board:
        return dataclasses.replace(self.handled, machine=self.machine, url=self.url)

    def unconfigured(self) -> coordination.Board:
        return dataclasses.replace(self.handled, machine=self.machine, url=None)

    def transcript(self, records: list[Record]) -> handle.Session:
        transcript = transcript_fixtures.placed(self.files.temp)
        return transcript_fixtures.write_bytes(self.files, transcript, compact_lines(*records))

    def registered(self, records: list[Record]) -> bool:
        return coordination.registered([self.transcript(records)], self.session, self.board())

    def consented(self, records: list[Record]) -> bool:
        return self.consented_without_row([typed(), *data_call(self.row()), *records])

    def consented_without_row(self, records: list[Record]) -> bool:
        return coordination.consented([self.transcript(records)], self.session, self.board())

    def row(self, **changes: Any) -> Record:
        write = {
            protocol.ACTION: protocol.ARTIFACT_SET,
            protocol.ARTIFACT_URL: self.url,
            protocol.COLLECTION: self.collection,
            protocol.DOC_ID: self.session,
            protocol.DOCUMENT_DATA: {coordination.SESSIONID: self.session},
        }
        return {**write, **changes}

    def batch(self, *writes: Record) -> Record:
        return {
            protocol.ACTION: protocol.ARTIFACT_BATCH,
            protocol.ARTIFACT_URL: self.url,
            protocol.WRITES: list(writes),
        }

    def batched_row(self) -> Record:
        return {
            protocol.WRITE_OP: protocol.ARTIFACT_SET,
            protocol.COLLECTION: self.collection,
            protocol.DOC_ID: self.session,
            protocol.DOCUMENT_DATA: {coordination.SESSIONID: self.session},
        }


def user(content: object, **marks: Any) -> Record:
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: content}, **marks}


def typed() -> Record:
    return user(generated.text(), **{protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}})


def stop_hook_feedback() -> Record:
    return user(protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + generated.text(), **{protocol.IS_META: True})


def peer() -> Record:
    return user(generated.text(), **{protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.PEER}})


def queued(kind: str) -> Record:
    attachment = {
        protocol.TYPE: protocol.QUEUED_COMMAND,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: kind},
        protocol.PROMPT: generated.text(),
    }
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def call(tool: str, arguments: Record, error: bool = False, decision: Record | None = None) -> list[Record]:
    tool_id = generated.lowercase_token()
    result: Record = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: tool_id,
        protocol.CONTENT: generated.text(),
        protocol.IS_ERROR: error,
    }
    record = user([result])
    if decision is not None:
        record[protocol.PERMISSION_DECISION] = decision
    use = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: tool_id,
        protocol.TOOL_NAME_FIELD: tool,
        protocol.TOOL_INPUT_FIELD: arguments,
    }
    return [{protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [use]}}, record]


def data_call(arguments: Record, error: bool = False, decision: Record | None = None) -> list[Record]:
    return call(protocol.ARTIFACT_DATA, arguments, error, decision)


def page_write() -> Record:
    return {
        protocol.ACTION: protocol.ARTIFACT_SET,
        protocol.ARTIFACT_URL: generated.lowercase_token(),
        protocol.COLLECTION: generated.lowercase_token(),
        protocol.DOC_ID: generated.lowercase_token(),
        protocol.DOCUMENT_DATA: {generated.lowercase_token(): generated.text()},
    }


def page_read(action: str) -> Record:
    return {protocol.ACTION: action, protocol.ARTIFACT_URL: generated.lowercase_token()}


def accepted() -> Record:
    return {protocol.DECISION: protocol.DECISION_ACCEPT, protocol.SOURCE: generated.lowercase_token()}


def rejected() -> Record:
    return {protocol.DECISION: generated.lowercase_token(), protocol.SOURCE: generated.lowercase_token()}


def operator_text(words: str) -> Record:
    return user([{protocol.TYPE: protocol.TEXT, protocol.TEXT: words}])


def test_must_register_a_set_of_its_own_row() -> None:
    bench = Bench()
    assert bench.registered([typed(), *data_call(bench.row())]) is True


def test_must_register_an_update_of_its_own_row() -> None:
    bench = Bench()
    assert bench.registered([typed(), *data_call(bench.row(**{protocol.ACTION: protocol.ARTIFACT_UPDATE}))]) is True


def test_must_register_a_batch_of_only_its_own_row() -> None:
    bench = Bench()
    assert bench.registered([typed(), *data_call(bench.batch(bench.batched_row()))]) is True


def test_must_register_a_write_in_an_earlier_transcript_of_the_chain() -> None:
    bench = Bench()
    earlier = bench.transcript([typed(), *data_call(bench.row())])
    later = bench.transcript([typed()])
    assert coordination.registered([earlier, later], bench.session, bench.board()) is True


def test_control_no_write_registers_nothing() -> None:
    assert Bench().registered([typed()]) is False


def test_control_a_write_of_another_sessions_row_registers_nothing() -> None:
    bench = Bench()
    assert bench.registered([typed(), *data_call(bench.row(**{protocol.DOC_ID: generated.session_id()}))]) is False


def test_control_a_row_carrying_no_session_id_registers_nothing() -> None:
    bench = Bench()
    row = bench.row(**{protocol.DOCUMENT_DATA: {generated.lowercase_token(): generated.text()}})
    assert bench.registered([typed(), *data_call(row)]) is False


def test_control_a_refused_write_registers_nothing() -> None:
    bench = Bench()
    assert bench.registered([typed(), *data_call(bench.row(), error=True)]) is False


def test_control_a_write_to_another_artifact_registers_nothing() -> None:
    bench = Bench()
    row = bench.row(**{protocol.ARTIFACT_URL: generated.lowercase_token()})
    assert bench.registered([typed(), *data_call(row)]) is False


def test_control_a_write_to_another_collection_registers_nothing() -> None:
    bench = Bench()
    row = bench.row(**{protocol.COLLECTION: generated.lowercase_token()})
    assert bench.registered([typed(), *data_call(row)]) is False


def test_control_a_read_of_its_own_row_registers_nothing() -> None:
    bench = Bench()
    row = bench.row(**{protocol.ACTION: protocol.ARTIFACT_GET})
    assert bench.registered([typed(), *data_call(row)]) is False


def test_control_a_batch_writing_more_than_its_row_registers_nothing() -> None:
    bench = Bench()
    other = {**bench.batched_row(), protocol.COLLECTION: generated.lowercase_token()}
    assert bench.registered([typed(), *data_call(bench.batch(bench.batched_row(), other))]) is False


def test_control_an_empty_batch_registers_nothing() -> None:
    bench = Bench()
    assert bench.registered([typed(), *data_call(bench.batch())]) is False


def test_control_another_tool_writing_its_row_registers_nothing() -> None:
    bench = Bench()
    assert bench.registered([typed(), *call(protocol.ARTIFACT, bench.row())]) is False


def test_control_with_no_board_configured_nothing_registers() -> None:
    bench = Bench()
    path = bench.transcript([typed(), *data_call(bench.row())])
    assert coordination.registered([path], bench.session, bench.unconfigured()) is False


def test_control_no_session_id_registers_nothing() -> None:
    bench = Bench()
    path = bench.transcript([typed(), *data_call(bench.row())])
    assert coordination.registered([path], None, bench.board()) is False


def test_control_a_transcript_the_reader_cannot_read_holds_nothing() -> None:
    bench = Bench()
    readable = bench.transcript([typed(), *data_call(bench.row())])
    unreadable = transcript_fixtures.placed(bench.files.temp)
    assert coordination.registered([unreadable, readable], bench.session, bench.board()) is True


def test_must_consent_on_a_data_write_after_stop_hook_feedback() -> None:
    assert Bench().consented([typed(), stop_hook_feedback(), *data_call(page_write())]) is True


def test_must_consent_on_a_publish_after_stop_hook_feedback() -> None:
    publish = {protocol.FILE_PATH: generated.file_name(generated.lowercase_token())}
    assert Bench().consented([typed(), stop_hook_feedback(), *call(protocol.ARTIFACT, publish)]) is True


def test_must_consent_on_a_write_in_a_peers_turn() -> None:
    assert Bench().consented([typed(), peer(), *data_call(page_write())]) is True


def test_must_consent_on_a_write_in_a_task_notification_turn() -> None:
    notification = user(generated.text(), **{protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.TASK_NOTIFICATION}})
    assert Bench().consented([typed(), notification, *data_call(page_write())]) is True


def test_must_leave_the_turn_unprompted_after_a_message_the_operator_queued() -> None:
    records = [typed(), stop_hook_feedback(), queued(protocol.HUMAN), *data_call(page_write())]
    assert Bench().consented(records) is True


def test_must_consent_on_a_write_whose_result_records_it_accepted_in_a_typed_turn() -> None:
    assert Bench().consented([typed(), *data_call(page_write(), decision=accepted())]) is True


def test_must_consent_on_a_publish_whose_result_records_it_accepted_in_a_typed_turn() -> None:
    publish = {protocol.FILE_PATH: generated.file_name(generated.lowercase_token())}
    assert Bench().consented([typed(), *call(protocol.ARTIFACT, publish, decision=accepted())]) is True


def test_must_consent_on_its_own_row_write_whose_result_records_it_accepted() -> None:
    bench = Bench()
    assert bench.consented_without_row([typed(), *data_call(bench.row(), decision=accepted())]) is True


def test_control_a_consenting_write_before_the_sessions_first_row_write_gives_no_consent() -> None:
    bench = Bench()
    records = [typed(), *data_call(page_write(), decision=accepted()), typed(), *data_call(bench.row())]
    assert bench.consented_without_row(records) is False


def test_control_a_session_that_never_wrote_its_row_gives_no_consent() -> None:
    bench = Bench()
    assert bench.consented_without_row([typed(), *data_call(page_write(), decision=accepted())]) is False


def test_control_a_write_in_a_typed_turn_recording_no_decision_gives_no_consent() -> None:
    assert Bench().consented([typed(), *data_call(page_write())]) is False


def test_control_a_data_read_after_stop_hook_feedback_gives_no_consent() -> None:
    records = [typed(), stop_hook_feedback(), *data_call(page_read(protocol.ARTIFACT_QUERY))]
    assert Bench().consented(records) is False


def test_control_an_artifact_read_after_stop_hook_feedback_gives_no_consent() -> None:
    records = [typed(), stop_hook_feedback(), *call(protocol.ARTIFACT, page_read(protocol.READ_ACTION))]
    assert Bench().consented(records) is False


def test_control_a_refused_write_after_stop_hook_feedback_gives_no_consent() -> None:
    records = [typed(), stop_hook_feedback(), *data_call(page_write(), error=True)]
    assert Bench().consented(records) is False


def test_control_a_write_in_a_later_typed_turn_gives_no_consent() -> None:
    assert Bench().consented([typed(), stop_hook_feedback(), typed(), *data_call(page_write())]) is False


def test_control_a_peer_message_queued_in_a_typed_turn_gives_no_consent() -> None:
    assert Bench().consented([typed(), queued(protocol.PEER), *data_call(page_write())]) is False


def test_control_an_accepted_decision_on_a_refused_write_gives_no_consent() -> None:
    assert Bench().consented([typed(), *data_call(page_write(), error=True, decision=accepted())]) is False


def test_control_an_accepted_decision_on_a_read_gives_no_consent() -> None:
    records = [typed(), *data_call(page_read(protocol.ARTIFACT_QUERY), decision=accepted())]
    assert Bench().consented(records) is False


def test_control_a_recorded_rejection_gives_no_consent() -> None:
    assert Bench().consented([typed(), *data_call(page_write(), decision=rejected())]) is False


def test_control_an_operator_interrupt_ends_the_unprompted_turn() -> None:
    interrupt = operator_text(protocol.INTERRUPT_MARK + generated.text())
    assert Bench().consented([typed(), stop_hook_feedback(), interrupt, *data_call(page_write())]) is False


def test_control_operator_shell_input_ends_the_unprompted_turn() -> None:
    shell = user(protocol.SHELL_INPUT_OPEN + generated.text())
    assert Bench().consented([typed(), stop_hook_feedback(), shell, *data_call(page_write())]) is False


def test_must_answer_from_the_latch_without_reading_the_transcript() -> None:
    bench = Bench()
    bench.files.write_text(coordination.latch_path(bench.state, bench.session), generated.text())
    assert coordination.registered_latched(handle.EMPTY, bench.session, bench.state, bench.board()) is True


def test_must_write_the_latch_naming_the_session_once_registered() -> None:
    bench = Bench()
    transcript = bench.transcript([typed(), *data_call(bench.row())])
    coordination.registered_latched(transcript, bench.session, bench.state, bench.board())
    assert bench.files.read_text(coordination.latch_path(bench.state, bench.session)) == bench.session


def test_control_an_unregistered_session_writes_no_latch() -> None:
    bench = Bench()
    transcript = bench.transcript([typed()])
    coordination.registered_latched(transcript, bench.session, bench.state, bench.board())
    assert not bench.files.is_file(coordination.latch_path(bench.state, bench.session))


def test_must_answer_registered_when_the_latch_cannot_be_written() -> None:
    files = RefusingWrites()
    bench = Bench(files)
    transcript = bench.transcript([typed(), *data_call(bench.row())])
    files.refused = bench.state
    assert coordination.registered_latched(transcript, bench.session, bench.state, bench.board()) is True


def test_control_no_session_id_is_never_latched() -> None:
    bench = Bench()
    assert coordination.consented_latched(handle.EMPTY, None, bench.state, bench.board()) is False


def test_must_latch_consent_under_its_own_suffix() -> None:
    bench = Bench()
    transcript = bench.transcript([typed(), *data_call(bench.row(), decision=accepted())])
    coordination.consented_latched(transcript, bench.session, bench.state, bench.board())
    latch = coordination.latch_path(bench.state, bench.session, coordination.CONSENTED_SUFFIX)
    assert bench.files.read_text(latch) == bench.session


def test_must_spell_an_unsafe_session_name_safely_in_its_latch() -> None:
    root, word = generated.lowercase_token(), generated.lowercase_token()
    unsafe = word + os.sep + word
    expected = os.path.join(root, word + safe_names.SAFE_REPLACEMENT + word + coordination.REGISTERED_SUFFIX)
    assert coordination.latch_path(root, unsafe) == expected


def test_must_read_the_board_url_and_the_sessions_collection() -> None:
    bench = Bench()
    assert coordination.config(bench.board()) == (bench.url, protocol.SESSIONS_FOLDER)


def test_must_hold_the_registration_rule_in_force_while_a_board_is_configured() -> None:
    assert coordination.in_force(Bench().board()) is True


def test_control_no_board_configured_puts_no_registration_rule_in_force() -> None:
    assert coordination.in_force(Bench().unconfigured()) is False


def test_must_read_the_board_url_from_its_setting() -> None:
    url = generated.lowercase_token()
    assert coordination.board_url_in({env_names.HARNESS_BOARD_URL: url}) == url


def test_control_a_blank_board_setting_names_no_board() -> None:
    assert coordination.board_url_in({env_names.HARNESS_BOARD_URL: generated.blank()}) is None


def test_control_no_board_setting_names_no_board() -> None:
    assert coordination.board_url_in({generated.uppercase_token(): generated.lowercase_token()}) is None


def test_must_name_the_rows_values_in_the_unregistered_reason() -> None:
    bench = Bench()
    expected = coordination.UNREGISTERED.format(
        url=bench.url, collection=bench.collection, session=bench.session, machine=bench.machine
    )
    assert coordination.unregistered_reason(bench.session, bench.board()) == expected


def test_must_name_the_rows_values_in_the_unconsented_reason() -> None:
    bench = Bench()
    expected = coordination.UNCONSENTED.format(url=bench.url, collection=bench.collection, session=bench.session)
    assert coordination.unconsented_reason(bench.session, bench.board()) == expected


def test_must_count_a_publish_with_no_action_as_an_artifact_write() -> None:
    assert coordination.is_artifact_write(protocol.ARTIFACT, {})


def test_control_an_artifact_data_profiles_read_is_no_artifact_write() -> None:
    assert not coordination.is_artifact_write(protocol.ARTIFACT_DATA, {protocol.ACTION: protocol.ARTIFACT_PROFILES})
