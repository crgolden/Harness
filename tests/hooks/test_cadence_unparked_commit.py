import os
from datetime import UTC, datetime
from typing import NamedTuple

from harness.hooks import gate_cadence_check as check
from harness.hooks import parking_lot_commits
from harness.shared import workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.cadence_bench import Bench, CountingFiles, LinkedFiles
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


def moment() -> str:
    return datetime.fromtimestamp(generated.number(), UTC).isoformat()


def owed(key: str) -> str:
    return parking_lot_commits.MISSING_MESSAGE_PROBLEM.format(repo=key, why=word())


def worktree_key(repo: str) -> str:
    return repo + check.WORKTREE_KEY_MARK + word()


class EditedGate(NamedTuple):
    command: str
    repo: str
    checkout: str
    transcript: handle.Session


def edited_gate(bench: Bench) -> EditedGate:
    repo = generated.repo_name()
    command, checkout = bench.workspace_gate(repo)
    transcript = bench.transcript()
    bench.wrote(
        transcript, os.path.join(checkout, word(), generated.file_name(workspace_names.PYTHON_SUFFIX)), moment()
    )
    return EditedGate(command, repo, checkout, transcript)


def test_must_block_a_checkout_owed_a_message_naming_the_checkout_and_problem() -> None:
    bench = Bench()
    command, repo, checkout, transcript = edited_gate(bench)
    problem = owed(repo)
    bench.problems.append(problem)
    assert check.unparked_commit_message(
        command, bench.workspace, transcript, cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.UNPARKED_COMMIT_REASON.format(checkout=checkout, problems=problem)


def test_must_count_a_worktree_problem_of_the_repo() -> None:
    bench = Bench()
    command, repo, checkout, transcript = edited_gate(bench)
    problem = owed(worktree_key(repo))
    bench.problems.append(problem)
    assert check.unparked_commit_message(
        command, bench.workspace, transcript, cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.UNPARKED_COMMIT_REASON.format(checkout=checkout, problems=problem)


def test_must_join_every_problem_of_the_repo_leaving_another_repos_out() -> None:
    bench = Bench()
    command, repo, checkout, transcript = edited_gate(bench)
    first, second = owed(repo), owed(worktree_key(repo))
    bench.problems.extend((first, owed(generated.repo_name()), second))
    assert check.unparked_commit_message(
        command, bench.workspace, transcript, cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.UNPARKED_COMMIT_REASON.format(
        checkout=checkout, problems=check.PROBLEM_SEPARATOR.join((first, second))
    )


def test_control_a_current_message_owes_nothing() -> None:
    bench = Bench()
    found = edited_gate(bench)
    command, transcript = found.command, found.transcript
    assert check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence) is None


def test_control_another_repos_problem_is_not_this_gates() -> None:
    bench = Bench()
    found = edited_gate(bench)
    command, transcript = found.command, found.transcript
    bench.problems.append(owed(generated.repo_name()))
    assert check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence) is None


def test_must_ask_the_parking_lot_about_this_checkout_of_this_session_alone() -> None:
    bench = Bench()
    command, repo, checkout, transcript = edited_gate(bench)
    check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence)
    assert bench.problem_asks == [(bench.workspace, bench.sessions[transcript], repo, checkout)]


def test_must_block_naming_the_error_when_the_check_cannot_run() -> None:
    bench = Bench()
    command, repo, checkout, transcript = edited_gate(bench)
    error = word()
    bench.problem_error = RuntimeError(error)
    assert check.unparked_commit_message(
        command, bench.workspace, transcript, cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.UNPARKED_COMMIT_REASON.format(
        checkout=checkout, problems=check.UNRUN_PARKING_CHECK.format(repo=repo, error=error)
    )


def test_control_a_checkout_the_session_never_edited_owes_nothing() -> None:
    bench, repo = Bench(), generated.repo_name()
    command = bench.workspace_gate(repo).command
    transcript = bench.transcript()
    bench.wrote(transcript, folder(word(), word()), moment())
    bench.problems.append(owed(repo))
    assert check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence) is None


def test_must_look_for_no_edit_while_the_parking_lot_owes_no_message() -> None:
    files = CountingFiles()
    bench = Bench(files=files)
    command = bench.workspace_gate(generated.repo_name()).command
    transcript, elsewhere = bench.transcript(), folder(word(), word())
    bench.wrote(transcript, elsewhere, moment())
    check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence)
    assert os.path.normcase(elsewhere) not in map(os.path.normcase, files.resolutions)


def test_must_count_an_edit_through_a_link_that_resolves_into_the_checkout() -> None:
    link = folder(word())
    files = LinkedFiles(link, folder(word()))
    bench = Bench(files=files)
    repo = generated.repo_name()
    command, checkout = bench.workspace_gate(repo)
    files.target = checkout
    transcript = bench.transcript()
    bench.wrote(transcript, os.path.join(link, generated.file_name(workspace_names.PYTHON_SUFFIX)), moment())
    problem = owed(repo)
    bench.problems.append(problem)
    assert check.unparked_commit_message(
        command, bench.workspace, transcript, cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.UNPARKED_COMMIT_REASON.format(checkout=checkout, problems=problem)


def test_must_settle_on_an_edit_spelled_in_the_checkout_without_resolving_the_others() -> None:
    files = CountingFiles()
    bench = Bench(files=files)
    command, repo, checkout, transcript = edited_gate(bench)
    elsewhere = folder(word(), word())
    bench.wrote(transcript, elsewhere, moment())
    problem = owed(repo)
    bench.problems.append(problem)
    assert check.unparked_commit_message(
        command, bench.workspace, transcript, cadence=bench.cadence
    ) == check.GATE_PROTOCOL_HEAD + check.UNPARKED_COMMIT_REASON.format(checkout=checkout, problems=problem)
    assert os.path.normcase(elsewhere) not in map(os.path.normcase, files.resolutions)


def test_control_an_edit_in_a_sibling_whose_name_the_checkout_prefixes_is_not_in_it() -> None:
    bench = Bench()
    repo = generated.repo_name()
    command, checkout = bench.workspace_gate(repo)
    transcript = bench.transcript()
    bench.wrote(transcript, os.path.join(checkout + word(), word()), moment())
    bench.problems.append(owed(repo))
    assert check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence) is None


def test_control_a_refused_edit_is_no_edit_in_the_checkout() -> None:
    bench = Bench()
    repo = generated.repo_name()
    command, checkout = bench.workspace_gate(repo)
    transcript = bench.transcript()
    call = bench.wrote(transcript, os.path.join(checkout, word()), moment())
    bench.refused(transcript, call, moment())
    bench.problems.append(owed(repo))
    assert check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence) is None


def test_control_a_gate_outside_the_workspace_owes_nothing() -> None:
    bench = Bench()
    command = bench.gate_command()
    transcript = bench.transcript()
    bench.problems.append(owed(word()))
    assert check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence) is None


def test_control_a_command_naming_no_gate_owes_nothing() -> None:
    bench = Bench()
    transcript = edited_gate(bench).transcript
    bench.problems.append(owed(word()))
    command = line(check.PWSH, check.FILE_OPTION)
    assert check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence) is None


def test_control_no_transcript_on_disk_owes_nothing() -> None:
    bench = Bench()
    found = edited_gate(bench)
    command, repo, transcript = found.command, found.repo, found.transcript
    bench.problems.append(owed(repo))
    del bench.lines[transcript]
    transcript_fixtures.remove(bench.files, transcript)
    assert check.unparked_commit_message(command, bench.workspace, transcript, cadence=bench.cadence) is None


def test_control_no_transcript_named_owes_nothing() -> None:
    bench = Bench()
    found = edited_gate(bench)
    command, repo = found.command, found.repo
    bench.problems.append(owed(repo))
    assert check.unparked_commit_message(command, bench.workspace, handle.EMPTY, cadence=bench.cadence) is None
