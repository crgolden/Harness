import types

from harness.hooks import stop_check as gate
from harness.hooks import stop_tokens
from harness.shared import claude_code_protocol
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.stop_bench import quiet
from tests.words import folder, phrase

RAGGED = " \n\t "


def payload(text: object) -> dict[str, object]:
    return {claude_code_protocol.LAST_ASSISTANT_MESSAGE: text}


def test_must_judge_the_payload_s_last_message_trimmed() -> None:
    text = phrase()
    assert gate.supplied_text(payload(RAGGED + text + RAGGED)) == text


def test_control_a_blank_payload_message_supplies_nothing() -> None:
    assert gate.supplied_text(payload(RAGGED)) is None


def test_control_an_absent_payload_message_supplies_nothing() -> None:
    assert gate.supplied_text({}) is None


def test_control_a_payload_message_that_is_no_text_supplies_nothing() -> None:
    assert gate.supplied_text(payload([phrase()])) is None


def checkout(files: FakeFiles, workspace: str) -> types.SimpleNamespace:
    return types.SimpleNamespace(decision=types.SimpleNamespace(files=files), adapters=None, workspace=workspace)


def test_must_read_a_workspace_that_is_no_folder_as_missing() -> None:
    assert gate.workspace_missing(checkout(FakeFiles(), folder()), False) is True


def test_control_a_workspace_that_is_a_folder_is_not_missing() -> None:
    files, workspace = FakeFiles(), folder()
    files.make_dirs(workspace)
    assert gate.workspace_missing(checkout(files, workspace), False) is False


def test_control_a_carved_out_stop_reads_no_workspace() -> None:
    assert gate.workspace_missing(types.SimpleNamespace(), True) is False


def test_must_refuse_a_missing_workspace_naming_its_path() -> None:
    workspace = folder()
    reason, tag = picks.first(gate.every_refusal(quiet(workspace_missing=True, workspace=workspace)))
    assert (tag, workspace in reason) == (gate.WORKSPACE_MISSING_TAG, True)


def test_must_advise_the_refusal_that_earns_the_stop_for_a_missing_workspace() -> None:
    assert stop_tokens.REFUSING + stop_tokens.TOKEN_COLON in gate.refused(gate.WORKSPACE_MISSING_REASON, path=folder())


def test_must_earn_nothing_for_a_stop_that_echoes_the_gate_s_reason() -> None:
    assert gate.stop_kind(gate.refused(gate.GATE_REASON)) is None
