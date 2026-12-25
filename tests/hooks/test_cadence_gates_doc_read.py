import os

from harness.hooks import gate_cadence_check as check
from harness.shared import env_names, session_home
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.cadence_bench import Bench
from tests.words import folder, word


def named_doc(bench: Bench) -> str:
    relative = generated.lowercase_token()
    bench.environ[env_names.HARNESS_GATE_PROTOCOL_DOC] = relative
    return str(session_home.workspace_path(relative, bench.workspace))


def workspace_gates_doc(bench: Bench) -> str:
    path = named_doc(bench)
    bench.files.write_text(path, word())
    return path


def test_must_name_the_workspace_gates_doc() -> None:
    bench = Bench()
    doc = workspace_gates_doc(bench)
    assert check.gates_doc_paths(bench.workspace, cadence=bench.cadence) == [doc]


def test_control_a_workspace_with_no_gates_doc_names_none() -> None:
    bench = Bench()
    named_doc(bench)
    assert check.gates_doc_paths(bench.workspace, cadence=bench.cadence) == []


def test_control_a_folder_where_the_gates_doc_belongs_names_none() -> None:
    bench = Bench()
    bench.files.make_dirs(named_doc(bench))
    assert check.gates_doc_paths(bench.workspace, cadence=bench.cadence) == []


def test_control_no_configured_gates_doc_names_none() -> None:
    bench = Bench()
    unnamed = session_home.workspace_path(generated.lowercase_token(), bench.workspace)
    bench.files.write_text(str(unnamed), word())
    assert check.gates_doc_paths(bench.workspace, cadence=bench.cadence) == []


def test_control_a_configured_doc_climbing_out_of_the_workspace_names_none() -> None:
    bench = Bench()
    bench.environ[env_names.HARNESS_GATE_PROTOCOL_DOC] = session_home.SLASH.join((os.pardir, word()))
    bench.files.write_text(folder(word(), word()), word())
    assert check.gates_doc_paths(bench.workspace, cadence=bench.cadence) == []


def test_must_block_a_gate_with_no_full_read_of_the_doc_naming_the_doc() -> None:
    bench = Bench()
    doc = workspace_gates_doc(bench)
    assert check.gates_doc_unread(
        bench.transcript(), [doc], cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.GATES_DOC_UNREAD_REASON.format(doc=doc)


def test_control_a_full_read_lets_the_gate_through() -> None:
    bench = Bench()
    doc = workspace_gates_doc(bench)
    transcript = bench.transcript()
    bench.full_reads.add((transcript, doc))
    assert check.gates_doc_unread(transcript, [doc], cadence=bench.cadence) is None


def test_control_a_full_read_of_either_copy_lets_the_gate_through() -> None:
    bench = Bench()
    doc = workspace_gates_doc(bench)
    other = folder(word(), word())
    transcript = bench.transcript()
    bench.full_reads.add((transcript, other))
    assert check.gates_doc_unread(transcript, [doc, other], cadence=bench.cadence) is None


def test_must_name_the_first_doc_when_neither_copy_was_read() -> None:
    bench = Bench()
    doc = workspace_gates_doc(bench)
    refusal = check.gates_doc_unread(bench.transcript(), [doc, folder(word(), word())], cadence=bench.cadence)
    assert refusal == check.GATE_PROTOCOL_HEAD + check.GATES_DOC_UNREAD_REASON.format(doc=doc)


def test_must_ask_for_a_full_read_of_the_doc_in_this_transcript() -> None:
    bench = Bench()
    doc = workspace_gates_doc(bench)
    transcript = bench.transcript()
    check.gates_doc_unread(transcript, [doc], cadence=bench.cadence)
    assert bench.read_asks == [(transcript, doc)]


def test_control_no_transcript_on_disk_refuses_nothing() -> None:
    bench = Bench()
    absent = handle.named(folder(word(), word()))
    assert check.gates_doc_unread(absent, [workspace_gates_doc(bench)], cadence=bench.cadence) is None


def test_control_no_transcript_named_refuses_nothing() -> None:
    bench = Bench()
    assert check.gates_doc_unread(handle.EMPTY, [workspace_gates_doc(bench)], cadence=bench.cadence) is None


def test_control_no_doc_refuses_nothing() -> None:
    bench = Bench()
    assert check.gates_doc_unread(bench.transcript(), [], cadence=bench.cadence) is None
