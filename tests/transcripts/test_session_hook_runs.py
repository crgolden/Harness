from harness.shared import claude_code_protocol
from harness.testing import generated
from harness.transcripts import session
from tests.words import word

SUCCESS = claude_code_protocol.HOOK_ATTACHMENT_PREFIX + generated.lowercase_token()


def test_control_no_hook_attachment_reads_as_no_run() -> None:
    assert session._hook_run_of({claude_code_protocol.TYPE: claude_code_protocol.USER}) is None


def test_control_a_record_that_is_no_attachment_reads_as_no_run() -> None:
    record = {claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT, claude_code_protocol.ATTACHMENT: {}}
    assert session._hook_run_of(record) is None


def test_control_an_attachment_that_is_no_hook_s_reads_as_no_run() -> None:
    assert session._hook_run_of({claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT}) is None


def test_must_read_a_hook_attachment_record() -> None:
    name = word()
    attachment = {claude_code_protocol.TYPE: SUCCESS, claude_code_protocol.HOOK_NAME: name}
    record = {claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT, claude_code_protocol.ATTACHMENT: attachment}
    run = session._hook_run_of(record)
    assert run is not None
    assert (run.cancelled, run.hook) == (False, name)


def test_control_a_timeout_naming_no_number_keeps_no_budget() -> None:
    attachment = {
        claude_code_protocol.TYPE: claude_code_protocol.HOOK_CANCELLED,
        claude_code_protocol.TIMED_OUT: True,
        claude_code_protocol.TIMEOUT_MS: word(),
    }
    record = {claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT, claude_code_protocol.ATTACHMENT: attachment}
    run = session._hook_run_of(record)
    assert run is not None
    assert (run.cancelled, run.timed_out, run.budget_ms) == (True, True, None)
