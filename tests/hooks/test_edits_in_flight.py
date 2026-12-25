from datetime import UTC, datetime

from harness.hooks import gate_cadence_check as check
from harness.shared import workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.cadence_bench import Bench, python_command
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


def audit_command() -> str:
    return python_command(folder(word(), check.SESSION_AUDIT_SCRIPT + workspace_names.PYTHON_SUFFIX), word())


def editing(bench: Bench, repo: str, *items: str) -> handle.Session:
    transcript = bench.transcript()
    bench.editing[bench.sessions[transcript]] = {repo: list(items)}
    return transcript


def a_moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def test_must_block_a_session_audit_while_an_item_is_being_edited() -> None:
    bench = Bench()
    repo, item = generated.repo_name(), word()
    transcript = editing(bench, repo, item)
    assert check.audit_in_flight(
        audit_command(), transcript, cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.AUDIT_IN_FLIGHT_REASON.format(
        items=check.AUDIT_ITEM.format(repo=repo, item=item)
    )


def test_must_name_every_item_being_edited_in_the_order_declared() -> None:
    bench = Bench()
    repo, first, second = generated.repo_name(), word(), word()
    transcript = editing(bench, repo, first, second)
    named = check.PROBLEM_SEPARATOR.join(
        (check.AUDIT_ITEM.format(repo=repo, item=first), check.AUDIT_ITEM.format(repo=repo, item=second))
    )
    assert check.audit_in_flight(
        audit_command(), transcript, cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.AUDIT_IN_FLIGHT_REASON.format(items=named)


def test_must_cut_an_item_to_its_width() -> None:
    bench = Bench()
    repo, item = generated.repo_name(), word() * check.AUDIT_ITEM_WIDTH
    transcript = editing(bench, repo, item)
    assert check.audit_in_flight(
        audit_command(), transcript, cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.AUDIT_IN_FLIGHT_REASON.format(
        items=check.AUDIT_ITEM.format(repo=repo, item=item[: check.AUDIT_ITEM_WIDTH])
    )


def test_control_a_session_audit_of_finished_work_runs() -> None:
    bench = Bench()
    assert check.audit_in_flight(audit_command(), bench.transcript(), cadence=bench.cadence) is None


def test_must_let_the_audit_run_once_the_operator_asked_for_one() -> None:
    bench = Bench()
    transcript = editing(bench, generated.repo_name(), word())
    bench.said.append(line(word(), check.AUDIT_WORD.upper(), word()))
    assert check.audit_in_flight(audit_command(), transcript, cadence=bench.cadence) is None


def test_control_an_operator_message_naming_no_audit_lets_nothing_run() -> None:
    bench = Bench()
    transcript = editing(bench, generated.repo_name(), word())
    bench.said.append(line(word(), word()))
    assert check.audit_in_flight(audit_command(), transcript, cadence=bench.cadence) is not None


def test_must_read_the_operators_words_since_the_declarations_last_change_without_goals() -> None:
    bench = Bench()
    transcript = editing(bench, generated.repo_name(), word())
    session = bench.sessions[transcript]
    earlier = a_moment()
    later = datetime.fromtimestamp(earlier.timestamp() + generated.number(), UTC)
    bench.declare(session, generated.repo_name(), word(), earlier.isoformat())
    bench.declare(session, generated.repo_name(), word(), later.isoformat())
    check.audit_in_flight(audit_command(), transcript, cadence=bench.cadence)
    assert bench.spoken_asks == [(transcript, check.AUDIT_WORD, later.timestamp(), False)]


def test_must_read_every_operator_word_when_the_declaration_never_changed() -> None:
    bench = Bench()
    transcript = editing(bench, generated.repo_name(), word())
    check.audit_in_flight(audit_command(), transcript, cadence=bench.cadence)
    assert bench.spoken_asks == [(transcript, check.AUDIT_WORD, None, False)]


def test_control_a_command_that_is_no_session_audit_is_not_judged() -> None:
    bench = Bench()
    transcript = editing(bench, generated.repo_name(), word())
    command = python_command(folder(word(), generated.file_name(workspace_names.PYTHON_SUFFIX)), word())
    assert check.audit_in_flight(command, transcript, cadence=bench.cadence) is None


def test_control_a_session_audit_named_with_no_subcommand_is_not_judged() -> None:
    bench = Bench()
    transcript = editing(bench, generated.repo_name(), word())
    command = python_command(folder(word(), check.SESSION_AUDIT_SCRIPT + workspace_names.PYTHON_SUFFIX))
    assert check.audit_in_flight(command, transcript, cadence=bench.cadence) is None


def test_control_no_transcript_on_disk_judges_nothing() -> None:
    bench = Bench()
    transcript = editing(bench, generated.repo_name(), word())
    transcript_fixtures.remove(bench.files, transcript)
    assert check.audit_in_flight(audit_command(), transcript, cadence=bench.cadence) is None
