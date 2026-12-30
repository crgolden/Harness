import os
from datetime import datetime
from typing import Any

import pytest

from harness.hooks import parking_lot_commits as commits
from harness.shared import session_home
from harness.testing import generated
from tests import picks
from tests.fakes import exactly
from tests.hooks.commits_bench import Bench, later, moment


def stamped(bench: Bench, checkout: str, at: datetime, session: str | None = None) -> dict[str, object]:
    return bench.record(checkout, session=session, **{commits.COMPLETEDAT: at.isoformat()})


def test_must_take_this_sessions_newest_record_among_the_repos_checkouts() -> None:
    bench = Bench()
    own, older = bench.own_worktree(), moment()
    stamped(bench, bench.main, older)
    record = stamped(bench, own, later(older))
    assert commits.session_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) == (
        own,
        record,
    )


def test_control_a_peers_newer_record_never_stands_for_this_sessions_work() -> None:
    bench = Bench()
    older = moment()
    record = stamped(bench, bench.main, older)
    stamped(bench, bench.worktree(), later(older), generated.session_id())
    found = commits.session_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits())
    assert found == (bench.main, record)


def test_must_skip_a_checkout_whose_record_cannot_be_read() -> None:
    bench = Bench()
    own, older = bench.own_worktree(), moment()
    record = stamped(bench, bench.main, older)
    stamped(bench, own, later(older))
    bench.gates.unreadable.add(own)
    found = commits.session_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits())
    assert found == (bench.main, record)


def test_must_read_no_record_when_the_checkouts_cannot_be_listed() -> None:
    bench = Bench()
    bench.record(bench.main)
    bench.gates.unlisted = True
    assert commits.session_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) == (None, None)


def test_control_a_repo_this_session_never_gated_has_no_record_of_its() -> None:
    bench = Bench()
    assert commits.session_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) == (None, None)


def test_must_read_the_state_of_this_sessions_newest_record() -> None:
    bench = Bench()
    state = generated.uppercase_token()
    bench.record(bench.main, state)
    assert commits.session_gate_state(bench.repo, bench.workspace, bench.session, commits=bench.commits()) == state


def test_control_a_repo_with_no_record_of_this_sessions_is_unknown() -> None:
    bench = Bench()
    assert (
        commits.session_gate_state(bench.repo, bench.workspace, bench.session, commits=bench.commits())
        == commits.UNKNOWN
    )


def test_control_a_record_the_records_give_no_state_is_unknown() -> None:
    bench = Bench()
    bench.record(bench.main, None)
    assert (
        commits.session_gate_state(bench.repo, bench.workspace, bench.session, commits=bench.commits())
        == commits.UNKNOWN
    )


def test_must_judge_one_record_once_however_many_checks_ask_its_state() -> None:
    bench = Bench()
    bench.record(bench.main)
    commits.session_gate_state(bench.repo, bench.workspace, bench.session, commits=bench.commits())
    commits.session_gate_state(bench.repo, bench.workspace, bench.session, commits=bench.commits())
    assert bench.gates.asked == [bench.main]


def test_control_a_newer_record_is_judged_again() -> None:
    bench = Bench()
    first = moment()
    stamped(bench, bench.main, first)
    commits.session_gate_state(bench.repo, bench.workspace, bench.session, commits=bench.commits())
    stamped(bench, bench.main, later(first))
    commits.session_gate_state(bench.repo, bench.workspace, bench.session, commits=bench.commits())
    assert bench.gates.asked == [bench.main, bench.main]


def test_must_read_unknown_and_record_the_error_when_a_state_cannot_be_judged() -> None:
    bench = Bench()
    bench.record(bench.main)
    bench.gates.unjudged.add(bench.main)
    found = commits.session_gate_state(bench.repo, bench.workspace, bench.session, commits=bench.commits())
    assert (found, bench.errors) == (commits.UNKNOWN, [picks.first(bench.errors)])


def test_must_judge_a_checkout_by_this_sessions_record_there() -> None:
    bench = Bench()
    own = bench.own_worktree()
    state = generated.uppercase_token()
    record = bench.record(own, state)
    assert commits.checkout_gate(bench.repo, bench.workspace, bench.session, own, commits=bench.commits()) == (
        state,
        record,
    )


def test_control_this_sessions_record_with_no_state_is_unknown() -> None:
    bench = Bench()
    record = bench.record(bench.main, None)
    found = commits.checkout_gate(bench.repo, bench.workspace, bench.session, bench.main, commits=bench.commits())
    assert found == (commits.UNKNOWN, record)


def test_must_read_a_peers_green_record_on_the_main_checkout_as_green() -> None:
    bench = Bench()
    bench.record(bench.main, session=generated.session_id())
    found = commits.checkout_gate(bench.repo, bench.workspace, bench.session, bench.main, commits=bench.commits())
    assert found == (commits.GREEN_CURRENT, None)


def test_must_read_a_peers_green_record_on_this_sessions_worktree_as_green() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.record(own, session=generated.session_id())
    found = commits.checkout_gate(bench.repo, bench.workspace, bench.session, own, commits=bench.commits())
    assert found == (commits.GREEN_CURRENT, None)


def test_control_a_peers_green_record_on_its_own_worktree_is_unknown_here() -> None:
    bench = Bench()
    peer = bench.worktree()
    bench.record(peer, session=generated.session_id())
    found = commits.checkout_gate(bench.repo, bench.workspace, bench.session, peer, commits=bench.commits())
    assert found == (commits.UNKNOWN, None)


def test_must_show_the_state_of_a_peers_record_on_the_main_checkout_whatever_it_is() -> None:
    bench = Bench()
    state = generated.uppercase_token()
    bench.record(bench.main, state, generated.session_id())
    found = commits.checkout_gate(bench.repo, bench.workspace, bench.session, bench.main, commits=bench.commits())
    assert found == (state, None)


def test_control_a_peers_record_with_no_state_on_the_main_checkout_is_unknown() -> None:
    bench = Bench()
    bench.record(bench.main, None, generated.session_id())
    found = commits.checkout_gate(bench.repo, bench.workspace, bench.session, bench.main, commits=bench.commits())
    assert found == (commits.UNKNOWN, None)


def test_must_read_a_checkout_whose_record_cannot_be_read_as_unknown() -> None:
    bench = Bench()
    bench.record(bench.main)
    bench.gates.unreadable.add(bench.main)
    found = commits.checkout_gate(bench.repo, bench.workspace, bench.session, bench.main, commits=bench.commits())
    assert found == (commits.UNKNOWN, None)


def test_control_no_checkout_named_is_the_repos_default() -> None:
    bench = Bench()
    assert commits.other_checkout(bench.repo, bench.workspace, bench.session, None, commits=bench.commits()) is False


def test_control_the_main_checkout_is_the_default_when_this_session_gated_none() -> None:
    bench = Bench()
    assert (
        commits.other_checkout(bench.repo, bench.workspace, bench.session, bench.main, commits=bench.commits()) is False
    )


def test_must_read_a_worktree_this_session_never_gated_as_another_checkout() -> None:
    bench = Bench()
    own = bench.own_worktree()
    assert commits.other_checkout(bench.repo, bench.workspace, bench.session, own, commits=bench.commits()) is True


def test_control_the_checkout_this_session_gated_is_the_default() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.record(own)
    assert commits.other_checkout(bench.repo, bench.workspace, bench.session, own, commits=bench.commits()) is False


def test_must_judge_a_message_for_another_checkout_by_that_checkouts_record_alone() -> None:
    bench = Bench()
    bench.record(bench.main)
    found = commits.gate_state(bench.repo, bench.workspace, bench.session, bench.worktree(), commits=bench.commits())
    assert found == (commits.UNKNOWN, None)


def test_must_judge_the_default_checkout_by_this_sessions_state_and_record() -> None:
    bench = Bench()
    state = generated.uppercase_token()
    record = bench.record(bench.main, state)
    assert commits.gate_state(bench.repo, bench.workspace, bench.session, None, commits=bench.commits()) == (
        state,
        record,
    )


def test_must_read_a_peers_green_on_the_main_checkout_when_this_session_has_no_record() -> None:
    bench = Bench()
    bench.record(bench.main, session=generated.session_id())
    found = commits.gate_state(bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == (commits.GREEN_CURRENT, None)


def test_must_leave_nothing_unproven_on_a_green_current_tree() -> None:
    bench = Bench()
    bench.record(bench.main)
    found = commits.landing_state(bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == (commits.GREEN_CURRENT, None, [])


def test_must_read_a_peers_green_on_a_checkout_this_session_owns_as_a_green_landing() -> None:
    bench = Bench()
    bench.record(bench.main, session=generated.session_id())
    found = commits.landing_state(bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == (commits.GREEN_CURRENT, None, [])


def test_must_land_another_checkout_green_on_its_own_green_record() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.record(own, session=generated.session_id())
    found = commits.landing_state(bench.repo, bench.workspace, bench.session, own, commits=bench.commits())
    assert found == (commits.GREEN_CURRENT, None, [])


def test_control_a_tree_with_no_record_is_unknown_and_says_so() -> None:
    bench = Bench()
    found = commits.landing_state(bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == (commits.UNKNOWN, commits.STATE_DETAILS[commits.UNKNOWN], [])


def test_must_name_every_failed_then_every_unreached_step_of_a_red_tree() -> None:
    bench = Bench()
    failed, unreached, unrun = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    steps = [
        {commits.STEP_NAME: failed, commits.VERDICT: commits.STEP_FAIL},
        {commits.STEP_NAME: generated.lowercase_token(), commits.VERDICT: generated.uppercase_token()},
        {commits.STEP_NAME: unreached, commits.VERDICT: commits.NOT_REACHED},
        {commits.STEP_NAME: unrun, commits.VERDICT: commits.NOT_RUN},
    ]
    state = generated.uppercase_token()
    fields: dict[str, Any] = {commits.STEPS: steps}
    bench.record(bench.main, state, **fields)
    detail = (
        commits.FAILED_LABEL
        + failed
        + commits.PART_JOIN
        + commits.UNREACHED_LABEL
        + unreached
        + commits.NAME_JOIN
        + unrun
    )
    found = commits.landing_state(bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == (state, detail, [failed, unreached, unrun])


def test_must_skip_a_step_with_no_name_or_no_shape() -> None:
    bench = Bench()
    steps: dict[str, Any] = {commits.STEPS: [generated.text(), {commits.VERDICT: commits.STEP_FAIL}]}
    bench.record(bench.main, commits.RUNNING, **steps)
    found = commits.landing_state(bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == (commits.RUNNING, commits.STATE_DETAILS[commits.RUNNING], [])


def test_must_say_a_record_of_a_state_it_cannot_name_is_no_pass_on_these_inputs() -> None:
    state = generated.uppercase_token()
    assert commits.unproven(state, {}) == (state, commits.NOT_A_PASS, [])


def test_must_name_a_changed_gate_state_and_what_the_card_shows() -> None:
    bench = Bench()
    shown, state = generated.uppercase_token(), generated.uppercase_token()
    bench.record(bench.main, state)
    entry = {commits.GATESTATE: shown}
    found = commits.readiness_change(entry, bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == commits.STATE_CHANGED.format(state=state, shown=shown)


def test_must_say_a_card_showing_no_state_shows_none() -> None:
    bench = Bench()
    state = generated.uppercase_token()
    bench.record(bench.main, state)
    found = commits.readiness_change({}, bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == commits.STATE_CHANGED.format(state=state, shown=commits.NOTHING_SHOWN)


def test_must_name_a_gate_completed_since_the_card_was_written() -> None:
    bench = Bench()
    record = bench.record(bench.main)
    shown = moment().isoformat()
    entry = {commits.GATESTATE: commits.GREEN_CURRENT, commits.GATECOMPLETEDAT: shown}
    found = commits.readiness_change(entry, bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == commits.COMPLETED_CHANGED.format(completed=record[commits.COMPLETEDAT], shown=shown)


def test_control_a_card_showing_the_records_state_and_completion_is_current() -> None:
    bench = Bench()
    record = bench.record(bench.main)
    entry = {commits.GATESTATE: commits.GREEN_CURRENT, commits.GATECOMPLETEDAT: record[commits.COMPLETEDAT]}
    found = commits.readiness_change(entry, bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found is None


def test_must_find_a_green_current_main_checkout_whoever_gated_it() -> None:
    bench = Bench()
    bench.record(bench.main, session=generated.session_id())
    assert (
        commits.green_owned_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) == bench.main
    )


def test_must_find_this_sessions_green_current_worktree() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.gates.states[bench.main] = commits.GREEN_STALE
    bench.gates.states[own] = commits.GREEN_CURRENT
    assert commits.green_owned_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) == own


def test_control_a_peers_green_worktree_is_no_green_checkout_of_this_sessions() -> None:
    bench = Bench()
    bench.gates.states[bench.worktree()] = commits.GREEN_CURRENT
    assert commits.green_owned_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) is None


def test_must_find_no_green_checkout_when_the_checkouts_cannot_be_listed() -> None:
    bench = Bench()
    bench.gates.states[bench.main] = commits.GREEN_CURRENT
    bench.gates.unlisted = True
    assert commits.green_owned_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) is None


def test_must_resolve_an_explicit_registered_checkout_to_its_registered_spelling() -> None:
    bench = Bench()
    peer = bench.worktree()
    explicit = os.path.join(peer, os.pardir, os.path.basename(peer))
    found = commits.resolve_checkout(
        bench.repo, bench.workspace, bench.session, explicit, None, commits=bench.commits()
    )
    assert found == peer


def test_must_refuse_an_explicit_checkout_that_is_no_checkout_of_the_repo() -> None:
    bench = Bench()
    explicit = os.path.join(bench.root, generated.lowercase_token())
    given = bench.commits()
    with pytest.raises(ValueError, match=exactly(commits.NOT_A_CHECKOUT.format(explicit=explicit, repo=bench.repo))):
        commits.resolve_checkout(bench.repo, bench.workspace, bench.session, explicit, None, commits=given)


def test_must_resolve_to_the_checkout_this_session_gated_before_any_it_wrote_in() -> None:
    bench = Bench()
    peer = bench.worktree()
    bench.record(peer)
    bench.worked({bench.repo: [bench.own_worktree()]})
    assert commits.resolve_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) == peer


def test_must_resolve_to_a_checkout_this_session_wrote_in_its_own_worktree_first() -> None:
    bench = Bench()
    own = os.path.join(bench.root, bench.session, generated.lowercase_token())
    peer = os.path.join(bench.root, generated.lowercase_token())
    bench.files.make_dirs(own)
    bench.files.make_dirs(peer)
    bench.worked({bench.repo: [peer, own]})
    found = commits.resolve_checkout(
        bench.repo, bench.workspace, bench.session, None, bench.state_root, commits=bench.commits()
    )
    assert found == own


def test_control_a_written_checkout_since_removed_is_passed_over() -> None:
    bench = Bench()
    bench.worked({bench.repo: [os.path.join(bench.root, generated.lowercase_token())]})
    found = commits.resolve_checkout(
        bench.repo, bench.workspace, bench.session, None, bench.state_root, commits=bench.commits()
    )
    assert found == bench.main


def test_must_resolve_to_a_registered_worktree_named_for_the_session() -> None:
    bench = Bench()
    own = bench.own_worktree()
    assert commits.resolve_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) == own


def test_control_with_nothing_else_the_main_checkout_is_resolved() -> None:
    bench = Bench()
    bench.worktree()
    assert commits.resolve_checkout(bench.repo, bench.workspace, bench.session, commits=bench.commits()) == bench.main


def test_must_cover_the_checkout_a_message_was_written_for() -> None:
    bench = Bench()
    peer = bench.worktree()
    bench.record(bench.own_worktree())
    entry = {commits.CHECKOUT: peer}
    found = commits.message_checkout(entry, bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == peer


def test_must_cover_the_gated_checkout_when_the_message_names_none() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.record(own)
    found = commits.message_checkout(
        {}, bench.repo, bench.workspace, bench.session, bench.worktree(), commits=bench.commits()
    )
    assert found == own


def test_must_cover_the_green_checkout_when_this_session_gated_none() -> None:
    bench = Bench()
    green = bench.own_worktree()
    found = commits.message_checkout(None, bench.repo, bench.workspace, bench.session, green, commits=bench.commits())
    assert found == green


def test_control_with_nothing_else_a_message_covers_the_main_checkout() -> None:
    bench = Bench()
    found = commits.message_checkout(None, bench.repo, bench.workspace, bench.session, None, commits=bench.commits())
    assert found == bench.main


def test_must_key_a_message_with_no_checkout_by_its_repo() -> None:
    bench = Bench()
    assert commits.commit_key(bench.repo, None, bench.workspace, commits=bench.commits()) == bench.repo


def test_must_key_the_main_checkouts_message_by_its_repo() -> None:
    bench = Bench()
    assert commits.commit_key(bench.repo, bench.main, bench.workspace, commits=bench.commits()) == bench.repo


def test_must_key_a_worktree_named_for_its_repo_by_the_folder_above_it() -> None:
    bench = Bench()
    owner = generated.lowercase_token()
    checkout = os.path.join(bench.root, owner, bench.repo.lower())
    assert commits.commit_key(bench.repo, checkout, bench.workspace, commits=bench.commits()) == (
        bench.repo + commits.KEY_SEPARATOR + owner
    )


def test_must_key_a_worktree_by_its_own_name_with_every_unsafe_character_replaced() -> None:
    bench = Bench()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    checkout = os.path.join(bench.root, first + picks.first(generated.blank()) + second)
    assert commits.commit_key(bench.repo, checkout, bench.workspace, commits=bench.commits()) == (
        bench.repo + commits.KEY_SEPARATOR + first + commits.KEY_REPLACEMENT + second
    )


def test_must_place_a_file_in_the_main_checkout_of_its_repo() -> None:
    bench = Bench()
    path = os.path.join(bench.main, generated.lowercase_token())
    assert commits.checkout_of(path, bench.workspace, commits=bench.commits()) == (bench.repo, bench.main)


def test_must_place_a_file_in_a_worktree_outside_the_workspace_in_that_worktree() -> None:
    bench = Bench()
    own = bench.own_worktree()
    path = os.path.join(own, generated.lowercase_token())
    assert commits.checkout_of(path, bench.workspace, commits=bench.commits()) == (bench.repo, own)


def test_must_place_a_file_in_the_deepest_checkout_holding_it() -> None:
    bench = Bench()
    nested = os.path.join(bench.main, generated.lowercase_token())
    bench.gates.trees[bench.repo].append(nested)
    path = os.path.join(nested, generated.lowercase_token())
    assert commits.checkout_of(path, bench.workspace, commits=bench.commits()) == (bench.repo, nested)


def test_control_a_file_in_no_checkout_has_no_repo() -> None:
    bench = Bench()
    path = os.path.join(bench.root, generated.lowercase_token())
    assert commits.checkout_of(path, bench.workspace, commits=bench.commits()) is None


def test_control_a_folder_holding_no_git_folder_is_no_repo() -> None:
    bench = Bench()
    folder = os.path.join(bench.workspace, generated.repo_name())
    bench.files.make_dirs(folder)
    bench.gates.trees[os.path.basename(folder)] = [folder]
    path = os.path.join(folder, generated.lowercase_token())
    assert commits.checkout_of(path, bench.workspace, commits=bench.commits()) is None


def test_control_a_folder_whose_name_is_no_repo_name_is_no_repo() -> None:
    bench = Bench()
    name = generated.blank() + generated.lowercase_token()
    folder = os.path.join(bench.workspace, name)
    bench.files.make_dirs(os.path.join(folder, session_home.DOT_GIT))
    bench.gates.trees[name] = [folder]
    path = os.path.join(folder, generated.lowercase_token())
    assert commits.checkout_of(path, bench.workspace, commits=bench.commits()) is None


def test_must_place_nothing_when_the_workspace_cannot_be_listed() -> None:
    bench = Bench()
    path = os.path.join(bench.main, generated.lowercase_token())
    workspace = os.path.join(bench.root, generated.lowercase_token())
    assert commits.checkout_of(path, workspace, commits=bench.commits()) is None


def test_must_judge_a_message_written_on_this_machine_here_whatever_the_case() -> None:
    bench = Bench()
    entry = {commits.MACHINE: bench.machine.lower()}
    assert commits.judged_elsewhere(entry, commits=bench.commits()) is False


def test_must_judge_a_message_written_on_another_machine_only_there() -> None:
    bench = Bench()
    entry = {commits.MACHINE: generated.uppercase_token()}
    assert commits.judged_elsewhere(entry, commits=bench.commits()) is True


def test_must_read_a_machine_less_message_for_an_absent_checkout_outside_this_profile_as_another_machines() -> None:
    bench = Bench()
    entry = {commits.CHECKOUT: os.path.join(bench.root, generated.lowercase_token())}
    assert commits.judged_elsewhere(entry, commits=bench.commits()) is True


def test_control_a_machine_less_message_for_an_absent_checkout_in_this_profile_is_a_removed_worktree() -> None:
    bench = Bench()
    entry = {commits.CHECKOUT: os.path.join(bench.home, generated.lowercase_token())}
    assert commits.judged_elsewhere(entry, commits=bench.commits()) is False


def test_control_a_machine_less_message_for_a_checkout_that_exists_here_is_judged_here() -> None:
    bench = Bench()
    entry = {commits.CHECKOUT: bench.worktree()}
    assert commits.judged_elsewhere(entry, commits=bench.commits()) is False


def test_control_a_message_naming_neither_machine_nor_checkout_is_judged_here() -> None:
    bench = Bench()
    assert commits.judged_elsewhere(None, commits=bench.commits()) is False


def test_must_name_the_machine_it_is_handed() -> None:
    bench = Bench()
    assert commits.this_machine(commits=bench.commits()) == bench.machine
