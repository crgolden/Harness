from typing import NamedTuple

from harness.hooks import gate_cadence_check as check
from harness.shared import exit_codes, git_args, plain_words
from harness.testing import generated
from tests.hooks.cadence_bench import Bench
from tests.words import folder, line, word


def status_line(path: str) -> str:
    return generated.uppercase_token(git_args.STATUS_PATH_START - len(plain_words.SPACE)) + plain_words.SPACE + path


def lists(bench: Bench, *paths: str) -> None:
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, check.READING_SEPARATOR.join(map(status_line, paths)))


class GatedCheckout(NamedTuple):
    command: str
    repo: str
    checkout: str


def gated(bench: Bench) -> GatedCheckout:
    repo = generated.repo_name()
    command, checkout = bench.workspace_gate(repo)
    return GatedCheckout(command, repo, checkout)


def green_entry(repo: str) -> dict[str, object]:
    return {check.RECORD_REPO: repo, check.RECORD_COMPLETED_AT: word(), check.MACHINE: generated.host()}


def test_must_block_a_clean_checkout_that_is_not_pushed_naming_it_and_the_reader() -> None:
    bench = Bench()
    found = gated(bench)
    command, checkout = found.command, found.checkout
    lists(bench)
    assert check.checkout_state_refusal(command, bench.workspace, cadence=bench.cadence) == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD + check.CLEAN_REASON.format(checkout=checkout, cli=bench.reader),
    )


def test_control_a_clean_checkout_at_origins_head_may_be_gated() -> None:
    bench = Bench()
    found = gated(bench)
    command, checkout = found.command, found.checkout
    lists(bench)
    bench.pushed.add(checkout)
    assert check.checkout_state_refusal(command, bench.workspace, cadence=bench.cadence) is None


def test_control_a_dirty_checkout_is_no_clean_checkout() -> None:
    bench = Bench()
    command = gated(bench).command
    lists(bench, word())
    assert check.checkout_state_refusal(command, bench.workspace, cadence=bench.cadence) is None


def test_must_read_a_checkout_holding_only_a_gate_builds_leftovers_as_clean() -> None:
    bench = Bench()
    found = gated(bench)
    command, checkout = found.command, found.checkout
    leftover = word()
    bench.leftovers.add(leftover)
    lists(bench, leftover)
    assert check.unpushed_clean_checkout(command, bench.workspace, cadence=bench.cadence) == checkout


def test_must_read_a_leftover_beside_a_changed_file_as_a_dirty_checkout() -> None:
    bench = Bench()
    command, leftover = gated(bench).command, line(word(), word())
    bench.leftovers.add(leftover)
    lists(bench, leftover, word())
    assert check.clean_checkout(command, bench.workspace, cadence=bench.cadence) is None


def test_must_ask_git_status_of_every_changed_and_untracked_file_in_the_checkout() -> None:
    bench = Bench()
    found = gated(bench)
    command, checkout = found.command, found.checkout
    check.clean_checkout(command, bench.workspace, cadence=bench.cadence)
    assert bench.git.calls == [(checkout, check.STATUS_ARGUMENTS)]


def test_must_judge_a_clean_checkout_by_the_status_the_decision_already_read() -> None:
    bench = Bench()
    found = gated(bench)
    command, checkout = found.command, found.checkout
    check.begin_decision(cadence=bench.cadence)
    check.uncommitted_paths(checkout, cadence=bench.cadence)
    clean = check.clean_checkout(command, bench.workspace, cadence=bench.cadence)
    assert (clean, bench.git_calls()) == (checkout, len([checkout]))


def test_control_a_status_that_cannot_be_read_is_no_clean_checkout() -> None:
    bench = Bench()
    command = gated(bench).command
    bench.replies[git_args.STATUS] = (exit_codes.FAILED, word())
    assert check.clean_checkout(command, bench.workspace, cadence=bench.cadence) is None


def test_must_block_a_gate_whose_record_is_green_current_naming_the_record() -> None:
    bench = Bench()
    command, repo, checkout = gated(bench)
    lists(bench, word())
    entry = green_entry(repo)
    bench.greens[checkout] = entry
    assert check.checkout_state_refusal(command, bench.workspace, cadence=bench.cadence) == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD
        + check.GREEN_REASON.format(
            repo=repo, at=entry[check.RECORD_COMPLETED_AT], machine=entry[check.MACHINE], cli=bench.reader
        ),
    )


def test_must_ask_for_the_green_entry_of_this_repo_workspace_and_checkout() -> None:
    bench = Bench()
    command, repo, checkout = gated(bench)
    lists(bench, word())
    check.green_record(command, bench.workspace, cadence=bench.cadence)
    assert bench.green_asks == [(repo, bench.workspace, checkout)]


def test_control_a_record_another_checkout_wrote_never_stands_for_this_one() -> None:
    bench = Bench()
    command, repo, checkout = gated(bench)
    bench.gate_records[(repo, checkout)] = {check.REPOPATH: folder(word(), repo)}
    bench.greens[checkout] = green_entry(repo)
    assert check.green_record(command, bench.workspace, cadence=bench.cadence) is None
    assert bench.green_asks == []


def test_must_read_a_record_naming_this_checkout_in_another_case_as_this_checkouts() -> None:
    bench = Bench()
    command, repo, checkout = gated(bench)
    bench.gate_records[(repo, checkout)] = {check.REPOPATH: checkout.upper()}
    entry = green_entry(repo)
    bench.greens[checkout] = entry
    assert check.green_record(command, bench.workspace, cadence=bench.cadence) == entry


def test_control_a_record_naming_no_checkout_leaves_the_green_entry_standing() -> None:
    bench = Bench()
    command, repo, checkout = gated(bench)
    bench.gate_records[(repo, checkout)] = {check.REPOPATH: generated.number()}
    entry = green_entry(repo)
    bench.greens[checkout] = entry
    assert check.green_record(command, bench.workspace, cadence=bench.cadence) == entry


def test_control_a_record_that_is_no_mapping_leaves_the_green_entry_standing() -> None:
    bench = Bench()
    command, repo, checkout = gated(bench)
    bench.gate_records[(repo, checkout)] = word()
    entry = green_entry(repo)
    bench.greens[checkout] = entry
    assert check.green_record(command, bench.workspace, cadence=bench.cadence) == entry


def test_control_a_gate_outside_the_workspace_reads_no_checkout_state() -> None:
    bench = Bench()
    command = bench.gate_command()
    assert check.checkout_state_refusal(command, bench.workspace, cadence=bench.cadence) is None
    assert bench.git.calls == []
    assert bench.green_asks == []
