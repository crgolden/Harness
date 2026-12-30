import os
from collections.abc import Sequence
from typing import Any

from harness.hooks import declaration_fields
from harness.hooks import parking_lot_commits as commits
from harness.shared import checkout_status, plain_words
from harness.testing import generated
from tests.hooks.commits_bench import Bench, later, moment, naming, repo_file


def problems(bench: Bench, **options: Any) -> Sequence[str]:
    return commits.problems(bench.workspace, bench.session, commits=bench.commits(), **options)


def launching(bench: Bench, checkout: str) -> Sequence[str]:
    return commits.launch_problems(bench.workspace, bench.session, bench.repo, checkout, commits=bench.commits())


def mine(bench: Bench, checkout: str) -> str:
    name = repo_file()
    bench.dirty(checkout, name)
    bench.wrote(name)
    return name


def missing(bench: Bench, why: str, checkout: str | None = None) -> str:
    problem = commits.MISSING_MESSAGE_PROBLEM.format(repo=bench.repo, why=why)
    return problem + commits.CHECKOUT_FLAG.format(checkout=checkout) if checkout else problem


def stale_main(bench: Bench, stale: str) -> str:
    problem = commits.STALE_PROBLEM.format(key=bench.repo, stale=stale, repo=bench.repo)
    return problem + commits.STALE_PUBLISH.format(key=bench.repo)


def green_why(by: str) -> str:
    return commits.GREEN_WHY.format(by=by)


def current_card(bench: Bench, record: dict[str, Any], key: str | None = None, **fields: Any) -> None:
    state = {commits.GATESTATE: commits.GREEN_CURRENT, commits.GATECOMPLETEDAT: record[commits.COMPLETEDAT]}
    bench.card(key, **{**state, **fields})


def test_must_owe_a_message_for_a_repo_green_in_this_session_and_dirty_with_its_file() -> None:
    bench = Bench()
    bench.record(bench.main)
    mine(bench, bench.main)
    assert problems(bench, worked={}) == [missing(bench, green_why(commits.GREEN_BY_SESSION))]


def test_control_the_same_repo_with_its_current_message_parked_owes_nothing() -> None:
    bench = Bench()
    current_card(bench, bench.record(bench.main))
    mine(bench, bench.main)
    assert problems(bench, worked={}) == []


def test_must_name_a_repo_whose_uncommitted_files_cannot_be_read() -> None:
    bench = Bench()
    bench.record(bench.main)
    stderr = generated.lowercase_token()
    bench.failing[bench.main] = stderr
    command = plain_words.SPACE.join(checkout_status.ARGUMENTS)
    error = commits.GIT_FAILED.format(command=command, path=bench.main, stderr=stderr)
    assert problems(bench, worked={}) == [commits.UNREADABLE_PROBLEM.format(key=bench.repo, error=error)]


def test_control_a_repo_green_in_another_session_owes_this_one_nothing() -> None:
    bench = Bench()
    bench.record(bench.main, session=generated.session_id())
    mine(bench, bench.main)
    assert problems(bench, worked={}) == []


def test_control_a_red_gate_owes_no_message_and_its_checkout_is_never_read() -> None:
    bench = Bench()
    bench.record(bench.main, generated.uppercase_token(), verdict=generated.uppercase_token())
    bench.failing[bench.main] = generated.text()
    assert problems(bench, worked={}) == []


def test_control_a_green_stale_record_of_this_sessions_owes_no_message() -> None:
    bench = Bench()
    bench.record(bench.main, commits.GREEN_STALE)
    mine(bench, bench.main)
    assert problems(bench, worked={}) == []


def test_must_name_a_card_whose_gate_state_changed_since_it_was_written() -> None:
    bench = Bench()
    state = generated.uppercase_token()
    bench.record(bench.main, state, verdict=generated.uppercase_token())
    bench.card(**{commits.GATESTATE: commits.GREEN_CURRENT})
    mine(bench, bench.main)
    stale = commits.STATE_CHANGED.format(state=state, shown=commits.GREEN_CURRENT)
    assert problems(bench, worked={}) == [stale_main(bench, stale)]


def test_must_name_a_card_written_before_the_newest_gate() -> None:
    bench = Bench()
    record = bench.record(bench.main)
    shown = moment().isoformat()
    bench.card(**{commits.GATESTATE: commits.GREEN_CURRENT, commits.GATECOMPLETEDAT: shown})
    mine(bench, bench.main)
    stale = commits.COMPLETED_CHANGED.format(completed=record[commits.COMPLETEDAT], shown=shown)
    assert problems(bench, worked={}) == [stale_main(bench, stale)]


def test_control_a_gate_about_to_run_owes_no_refreshed_card() -> None:
    bench = Bench()
    bench.record(bench.main)
    bench.card(**{commits.GATESTATE: commits.GREEN_CURRENT, commits.GATECOMPLETEDAT: moment().isoformat()})
    mine(bench, bench.main)
    assert launching(bench, bench.main) == []


def test_must_owe_a_missing_message_even_before_a_gate() -> None:
    bench = Bench()
    bench.record(bench.main)
    mine(bench, bench.main)
    assert launching(bench, bench.main) == [missing(bench, commits.WORKED_WHY.format(checkout=bench.main))]


def test_must_ask_no_gate_state_of_any_checkout_before_a_gate() -> None:
    bench = Bench()
    bench.record(bench.main)
    bench.record(bench.own_worktree())
    bench.items({declaration_fields.NAMED: naming(mine(bench, bench.main)), declaration_fields.DONE: True})
    launching(bench, bench.main)
    assert bench.gates.asked == []


def test_must_name_a_message_still_held_for_a_committed_tree_before_a_gate() -> None:
    bench = Bench()
    bench.card()
    bench.dirty(bench.main)
    assert launching(bench, bench.main) == [commits.COMMITTED_PROBLEM.format(key=bench.repo, repo=bench.repo)]


def test_control_a_repo_still_being_edited_owes_no_message_before_a_gate() -> None:
    bench = Bench()
    mine(bench, bench.main)
    bench.items({declaration_fields.ITEM: generated.text(), declaration_fields.DONE: False})
    assert launching(bench, bench.main) == []


def test_control_another_repos_held_message_is_not_judged_before_a_gate() -> None:
    bench = Bench()
    other = generated.repo_name()
    bench.card(other, **{commits.CARD_REPO: other})
    mine(bench, bench.main)
    bench.card()
    assert launching(bench, bench.main) == []


def test_control_a_card_showing_a_red_records_state_owes_nothing() -> None:
    bench = Bench()
    state = generated.uppercase_token()
    record = bench.record(bench.main, state, verdict=generated.uppercase_token())
    bench.card(**{commits.GATESTATE: state, commits.GATECOMPLETEDAT: record[commits.COMPLETEDAT]})
    mine(bench, bench.main)
    assert problems(bench, worked={}) == []


def test_must_name_a_message_still_held_for_a_committed_tree() -> None:
    bench = Bench()
    current_card(bench, bench.record(bench.main))
    bench.dirty(bench.main)
    expected = commits.COMMITTED_PROBLEM.format(key=bench.repo, repo=bench.repo)
    assert problems(bench, worked={}) == [expected]


def test_must_name_a_held_message_whose_checkout_cannot_be_read_by_its_key() -> None:
    bench = Bench()
    bench.card()
    stderr = generated.lowercase_token()
    bench.failing[bench.main] = stderr
    command = plain_words.SPACE.join(checkout_status.ARGUMENTS)
    error = commits.GIT_FAILED.format(command=command, path=bench.main, stderr=stderr)
    assert problems(bench, worked={}) == [commits.UNREADABLE_PROBLEM.format(key=bench.repo, error=error)]


def test_must_owe_a_message_for_an_ungated_repo_this_session_wrote_in() -> None:
    bench = Bench()
    mine(bench, bench.main)
    expected = missing(bench, commits.WORKED_WHY.format(checkout=bench.main))
    assert problems(bench, worked={bench.repo: []}) == [expected]


def test_must_read_the_checkouts_written_in_from_the_stop_hooks_state_when_none_are_handed_in() -> None:
    bench = Bench()
    mine(bench, bench.main)
    assert problems(bench) == [missing(bench, commits.WORKED_WHY.format(checkout=bench.main))]


def test_control_a_dirty_repo_this_session_never_wrote_in_owes_nothing() -> None:
    bench = Bench()
    bench.dirty(bench.main, repo_file())
    assert problems(bench, worked={generated.repo_name(): []}) == []


def test_must_name_a_worktree_this_session_wrote_in_with_its_checkout() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.dirty(own, repo_file())
    expected = missing(bench, commits.WORKED_WHY.format(checkout=own), own)
    assert problems(bench, worked={bench.repo: [own]}) == [expected]


def test_control_a_written_worktree_whose_message_is_parked_owes_nothing() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.dirty(own, repo_file())
    key = commits.commit_key(bench.repo, own, bench.workspace, commits=bench.commits())
    bench.card(key, **{commits.CHECKOUT: own, commits.GATESTATE: commits.UNKNOWN})
    assert problems(bench, worked={bench.repo: [own]}) == []


def test_must_owe_a_second_written_checkout_of_the_repo_its_own_message() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.dirty(own, repo_file())
    mine(bench, bench.main)
    key = commits.commit_key(bench.repo, own, bench.workspace, commits=bench.commits())
    bench.card(key, **{commits.CHECKOUT: own, commits.GATESTATE: commits.UNKNOWN})
    expected = missing(bench, commits.WORKED_WHY.format(checkout=bench.main))
    assert problems(bench, worked={bench.repo: [own, bench.main]}) == [expected]


def test_control_a_session_whose_only_written_worktree_was_removed_owes_nothing() -> None:
    bench = Bench()
    mine(bench, bench.main)
    removed = os.path.join(bench.root, bench.session, generated.lowercase_token())
    assert problems(bench, worked={bench.repo: [removed]}) == []


def test_must_owe_a_message_for_a_peers_green_checkout_holding_a_file_this_session_declared_and_wrote() -> None:
    bench = Bench()
    bench.record(bench.main, session=generated.session_id())
    name = mine(bench, bench.main)
    bench.items({declaration_fields.NAMED: naming(name), declaration_fields.DONE: True})
    assert problems(bench, worked={}) == [missing(bench, green_why(commits.GREEN_BY_PEER))]


def test_control_a_peers_green_checkout_this_session_declared_but_never_wrote_in_owes_nothing() -> None:
    bench = Bench()
    bench.record(bench.main, session=generated.session_id())
    name = repo_file()
    bench.dirty(bench.main, name)
    bench.items({declaration_fields.NAMED: naming(name), declaration_fields.DONE: True})
    assert problems(bench, worked={}) == []


def test_must_ask_no_gate_state_of_a_declared_checkout_holding_no_file_this_session_wrote() -> None:
    bench = Bench()
    bench.record(bench.main, session=generated.session_id())
    bench.dirty(bench.main, repo_file())
    bench.items({declaration_fields.NAMED: generated.text(), declaration_fields.DONE: True})
    problems(bench, worked={})
    assert bench.gates.asked == []


def test_control_a_declared_checkout_holding_a_file_this_session_wrote_has_its_gate_state_asked() -> None:
    bench = Bench()
    bench.record(bench.main, session=generated.session_id())
    mine(bench, bench.main)
    bench.items({declaration_fields.NAMED: generated.text(), declaration_fields.DONE: True})
    problems(bench, worked={})
    assert bench.gates.asked == [bench.main]


def test_control_a_message_written_on_another_machine_is_never_judged_here() -> None:
    bench = Bench()
    bench.card(**{commits.MACHINE: generated.uppercase_token()})
    bench.dirty(bench.main)
    assert problems(bench, worked={}) == []


def test_control_a_repo_still_being_edited_owes_no_message_yet() -> None:
    bench = Bench()
    mine(bench, bench.main)
    bench.items({declaration_fields.ITEM: generated.text(), declaration_fields.DONE: False})
    assert problems(bench, worked={bench.repo: []}) == []


def test_control_a_stale_card_of_a_repo_still_being_edited_is_not_judged_yet() -> None:
    bench = Bench()
    bench.record(bench.main)
    bench.card(**{commits.GATESTATE: generated.uppercase_token()})
    mine(bench, bench.main)
    bench.items({declaration_fields.ITEM: generated.text(), declaration_fields.DONE: False})
    assert problems(bench, worked={}) == []


def test_must_name_a_message_held_for_a_committed_tree_while_the_repo_is_still_edited() -> None:
    bench = Bench()
    bench.card()
    bench.dirty(bench.main)
    bench.items({declaration_fields.ITEM: generated.text(), declaration_fields.DONE: False})
    expected = commits.COMMITTED_PROBLEM.format(key=bench.repo, repo=bench.repo)
    assert problems(bench, worked={}) == [expected]


def test_control_a_landed_edit_a_peer_changed_since_owes_this_session_nothing() -> None:
    bench = Bench()
    name, committed = mine(bench, bench.main), moment()
    bench.digests({name: generated.hex_token()})
    bench.landed = {name}
    bench.committed[name] = later(committed).isoformat()
    assert problems(bench, worked={bench.repo: []}) == []
