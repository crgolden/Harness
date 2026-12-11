import json
import os
from datetime import timedelta
from typing import Any, NamedTuple

import pytest

from harness.shared import (
    claude_code_protocol,
    exit_codes,
    gate_status,
    git_args,
    session_home,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from tests import picks
from tests.shared.gate_status_bench import Bench, printed
from tests.words import folder, word

SLASH = "/"


def dirty_mark() -> str:
    return generated.uppercase_token(git_args.STATUS_PATH_START)


def repo_of(checkout: str) -> str:
    return os.path.basename(checkout)


def completed(bench: Bench, age: timedelta) -> dict[str, str]:
    return {gate_status.COMPLETEDAT: bench.at(bench.moment - age)}


def hours() -> timedelta:
    return timedelta(hours=generated.count())


RECENT = hours()
EARLIER = RECENT + hours()
EARLIEST = EARLIER + hours()


def test_must_list_the_main_checkout_then_each_registered_worktree_that_exists() -> None:
    bench = Bench()
    main = bench.checkout()
    branch = bench.worktree(main)
    gone = os.path.join(main, session_home.DOT_GIT, session_home.WORKTREES, word(), gate_status.GITDIR)
    bench.files.write_text(gone, os.path.join(folder(word()), session_home.DOT_GIT))
    assert gate_status.checkouts(repo_of(main), statuses=bench.statuses) == [main, branch]


def test_control_a_repo_with_no_worktrees_is_its_main_checkout_alone() -> None:
    bench = Bench()
    main = bench.checkout()
    assert gate_status.checkouts(repo_of(main), statuses=bench.statuses) == [main]


def test_control_a_repo_missing_from_the_workspace_has_no_checkouts() -> None:
    bench = Bench()
    assert gate_status.checkouts(generated.repo_name(), statuses=bench.statuses) == []


def test_must_read_a_worktree_record_newer_than_the_main_ones() -> None:
    bench = Bench()
    main = bench.checkout()
    branch = bench.worktree(main)
    bench.record(repo_of(main), main, completed(bench, EARLIER))
    newer = completed(bench, RECENT)
    bench.record(repo_of(main), branch, newer)
    assert gate_status.latest_checkout(repo_of(main), statuses=bench.statuses) == (branch, newer)


def test_control_an_older_worktree_record_leaves_the_main_one_in_force() -> None:
    bench = Bench()
    main = bench.checkout()
    branch = bench.worktree(main)
    newer = completed(bench, RECENT)
    bench.record(repo_of(main), main, newer)
    bench.record(repo_of(main), branch, completed(bench, EARLIER))
    assert gate_status.latest_checkout(repo_of(main), statuses=bench.statuses) == (main, newer)


def test_must_date_a_running_record_by_its_start() -> None:
    bench = Bench()
    main = bench.checkout()
    branch = bench.worktree(main)
    bench.record(repo_of(main), main, completed(bench, EARLIER))
    bench.record(repo_of(main), branch, {gate_status.STARTEDAT: bench.at(bench.moment)})
    assert picks.first(gate_status.latest_checkout(repo_of(main), statuses=bench.statuses)) == branch


def test_must_read_an_unreadable_record_as_no_record() -> None:
    bench = Bench()
    main = bench.checkout()
    branch = bench.worktree(main)
    kept = completed(bench, EARLIER)
    bench.record(repo_of(main), main, kept)
    path = bench.record(repo_of(main), branch, completed(bench, RECENT))
    bench.files.write_text(path, word())
    assert gate_status.latest_checkout(repo_of(main), statuses=bench.statuses) == (main, kept)


def test_must_read_a_record_carrying_no_time_as_the_repos_record() -> None:
    bench = Bench()
    main = bench.checkout()
    record = {gate_status.FIELD_VERDICT: gate_status.VERDICT_FAILED}
    bench.record(repo_of(main), main, record)
    assert gate_status.latest_checkout(repo_of(main), statuses=bench.statuses) == (main, record)


def test_must_read_a_running_records_progress_from_its_steps() -> None:
    finished, last, verdict, current, since, pid = word(), word(), word(), word(), word(), generated.number()
    rows = (
        {gate_status.STEP_NAME: finished, gate_status.FIELD_VERDICT: word()},
        {gate_status.STEP_NAME: last, gate_status.FIELD_VERDICT: verdict},
    )
    steps = [picks.first(rows), word(), picks.last(rows)]
    record = {
        gate_status.FIELD_STEPS: steps,
        gate_status.CURRENTSTEP: current,
        gate_status.CURRENTSTEPSTARTEDAT: since,
        gate_status.PID: pid,
    }
    assert gate_status.progress(record) == {
        gate_status.FINISHED: len(rows),
        gate_status.LAST: gate_status.LAST_ROW.format(last, verdict),
        gate_status.CURRENT: current,
        gate_status.CURRENT_SINCE: since,
        gate_status.PID: pid,
    }


def test_control_a_record_with_no_steps_has_no_last_step() -> None:
    assert gate_status.progress({})[gate_status.LAST] is None


def test_must_name_the_main_checkout_with_no_record_anywhere() -> None:
    bench = Bench()
    main = bench.checkout()
    bench.worktree(main)
    assert gate_status.latest_checkout(repo_of(main), statuses=bench.statuses) == (main, None)


class SessionBench(NamedTuple):
    bench: Bench
    main: str
    own: str
    other: str
    session: str


def session_bench() -> SessionBench:
    bench = Bench()
    main = bench.checkout()
    session, peer = generated.session_id(), generated.session_id()
    own = bench.worktree(main, folder(session_home.WORKTREES, session, repo_of(main)))
    other = bench.worktree(main, folder(session_home.WORKTREES, peer, repo_of(main)))
    return SessionBench(bench, main, own, other, session)


def test_must_never_read_a_peer_worktrees_newer_record_for_this_session() -> None:
    found = session_bench()
    bench, main, other, session = found.bench, found.main, found.other, found.session
    bench.record(repo_of(main), main, completed(bench, EARLIER))
    bench.record(repo_of(main), other, completed(bench, RECENT))
    assert picks.first(gate_status.latest_checkout(repo_of(main), session_id=session, statuses=bench.statuses)) == main


def test_must_read_this_sessions_own_worktree_over_a_peers_newer_one() -> None:
    bench, main, own, other, session = session_bench()
    bench.record(repo_of(main), main, completed(bench, EARLIEST))
    bench.record(repo_of(main), own, completed(bench, EARLIER))
    bench.record(repo_of(main), other, completed(bench, RECENT))
    assert picks.first(gate_status.latest_checkout(repo_of(main), session_id=session, statuses=bench.statuses)) == own


def test_control_with_no_session_the_newest_record_of_any_checkout_is_read() -> None:
    found = session_bench()
    bench, main, other = found.bench, found.main, found.other
    bench.record(repo_of(main), main, completed(bench, EARLIER))
    bench.record(repo_of(main), other, completed(bench, RECENT))
    assert picks.first(gate_status.latest_checkout(repo_of(main), statuses=bench.statuses)) == other


def test_control_the_shared_main_checkout_stays_a_sessions_checkout() -> None:
    found = session_bench()
    bench, main, own, session = found.bench, found.main, found.own, found.session
    assert gate_status.session_checkouts(repo_of(main), session, statuses=bench.statuses) == [main, own]


def landed_state(bench: Bench, proof: Any, moved_to: str | None) -> object:
    main = bench.checkout()
    landed = generated.hex_token()
    bench.route(
        main,
        (gate_status.REV_PARSE, gate_status.HEAD),
        (exit_codes.SUCCEEDED, landed if moved_to is None else moved_to),
    )
    record = {gate_status.HEAD_FIELD: landed, gate_status.GATED_GREEN: proof, gate_status.REPOPATH: main}
    found = gate_status.landed_status(repo_of(main), bench.workspace, record, {}, bench.statuses)
    return found[gate_status.STATUS_STATE]


def volatile_proof(bench: Bench, age: timedelta) -> dict[str, Any]:
    return {gate_status.COMPLETEDAT: bench.at(bench.moment - age), gate_status.FIELD_VOLATILE: [word()]}


def test_must_read_a_landing_whose_proof_has_stale_volatile_steps_as_unproven() -> None:
    bench = Bench()
    proof = volatile_proof(bench, gate_status.VOLATILE_MAX_AGE + gate_status.VOLATILE_MAX_AGE)
    assert landed_state(bench, proof, None) == gate_status.NEVER_GATED


def test_control_a_landing_whose_proof_has_fresh_volatile_steps_is_green_current() -> None:
    bench = Bench()
    age = timedelta(seconds=generated.positive_below(int(gate_status.VOLATILE_MAX_AGE.total_seconds())))
    proof = volatile_proof(bench, age)
    assert landed_state(bench, proof, None) == gate_status.GREEN_CURRENT


def test_must_read_a_landing_a_proof_with_an_unreadable_time_covers_as_unproven() -> None:
    bench = Bench()
    proof = {gate_status.COMPLETEDAT: word(), gate_status.FIELD_VOLATILE: [word()]}
    assert landed_state(bench, proof, None) == gate_status.NEVER_GATED


def test_control_a_landing_no_green_gate_covered_is_never_gated() -> None:
    bench = Bench()
    assert landed_state(bench, None, None) == gate_status.NEVER_GATED


def test_control_a_gated_landing_the_checkout_moved_past_is_not_green_current() -> None:
    bench = Bench()
    assert landed_state(bench, completed(bench, RECENT), generated.hex_token()) == gate_status.NEVER_GATED


def test_control_a_gated_landing_with_uncommitted_files_is_not_green_current() -> None:
    bench = Bench()
    main = bench.checkout()
    landed = generated.hex_token()
    bench.route(main, (gate_status.REV_PARSE, gate_status.HEAD), (exit_codes.SUCCEEDED, landed))
    bench.route(main, gate_status.STATUS_ARGUMENTS, (exit_codes.SUCCEEDED, dirty_mark() + word()))
    proof = completed(bench, RECENT)
    record = {gate_status.HEAD_FIELD: landed, gate_status.GATED_GREEN: proof, gate_status.REPOPATH: main}
    found = gate_status.landed_status(repo_of(main), bench.workspace, record, {}, bench.statuses)
    assert found[gate_status.STATUS_STATE] == gate_status.NEVER_GATED


def implicit_state(bench: Bench, checkout: str, entry: dict[str, Any]) -> object:
    return gate_status.with_implicit(entry, checkout, statuses=bench.statuses)[gate_status.STATUS_STATE]


def stale() -> dict[str, Any]:
    return {gate_status.STATUS_STATE: gate_status.GREEN_STALE}


def test_must_keep_a_green_current_state() -> None:
    bench = Bench()
    entry = {gate_status.STATUS_STATE: gate_status.GREEN_CURRENT}
    assert implicit_state(bench, bench.checkout(), entry) == gate_status.GREEN_CURRENT


def test_must_read_a_pushed_clean_checkout_as_current_implicit() -> None:
    bench = Bench()
    checkout = bench.checkout()
    bench.clean_at_origin(checkout, generated.hex_token())
    assert implicit_state(bench, checkout, stale()) == gate_status.CURRENT_IMPLICIT


def test_control_a_dirty_checkout_keeps_its_state() -> None:
    bench = Bench()
    checkout = bench.checkout()
    bench.clean_at_origin(checkout, generated.hex_token())
    bench.route(checkout, gate_status.STATUS_ARGUMENTS, (exit_codes.SUCCEEDED, dirty_mark() + word()))
    assert implicit_state(bench, checkout, stale()) == gate_status.GREEN_STALE


def test_control_a_checkout_behind_origin_keeps_its_state() -> None:
    bench = Bench()
    checkout = bench.checkout()
    bench.clean_at_origin(checkout, generated.hex_token())
    origin = (gate_status.REV_PARSE, git_args.ORIGIN_HEAD)
    bench.route(checkout, origin, (exit_codes.SUCCEEDED, generated.hex_token()))
    assert implicit_state(bench, checkout, stale()) == gate_status.GREEN_STALE


def test_control_a_checkout_with_no_origin_keeps_its_state() -> None:
    bench = Bench()
    checkout = bench.checkout()
    bench.clean_at_origin(checkout, generated.hex_token())
    bench.route(checkout, (gate_status.REV_PARSE, git_args.ORIGIN_HEAD), (exit_codes.FAILED, word()))
    assert implicit_state(bench, checkout, stale()) == gate_status.GREEN_STALE


def test_control_a_missing_checkout_keeps_its_state() -> None:
    bench = Bench()
    assert implicit_state(bench, folder(word()), {gate_status.STATUS_STATE: gate_status.RED}) == gate_status.RED


def test_must_keep_a_superseded_runs_start_and_session() -> None:
    bench = Bench()
    checkout = bench.checkout()
    bench.clean_at_origin(checkout, generated.hex_token())
    started, session = bench.at(bench.moment), generated.session_id()
    entry = {
        gate_status.STATUS_STATE: gate_status.VERDICT_RUNNING,
        gate_status.STARTED_AT: started,
        gate_status.SESSION: session,
    }
    found = gate_status.with_implicit(entry, checkout, statuses=bench.statuses)
    assert found[gate_status.SUPERSEDED_RUN] == {gate_status.STARTED_AT: started, gate_status.SESSION: session}


def head_bench(committed: timedelta) -> tuple[Bench, str]:
    bench = Bench()
    checkout = bench.checkout()
    bench.clean_at_origin(checkout, generated.hex_token())
    bench.route(checkout, gate_status.HEAD_COMMIT_TIME, (exit_codes.SUCCEEDED, bench.at(bench.moment - committed)))
    return bench, checkout


@pytest.mark.parametrize(
    "state", [gate_status.VERDICT_RUNNING, gate_status.STOPPED, gate_status.RED, gate_status.VERDICT_DRIFTED]
)
def test_must_keep_the_state_of_a_run_on_the_pushed_head(state: str) -> None:
    bench, checkout = head_bench(EARLIER)
    entry = {gate_status.STATUS_STATE: state, gate_status.STARTED_AT: bench.at(bench.moment - RECENT)}
    assert implicit_state(bench, checkout, entry) == state


def test_control_a_run_started_before_head_was_committed_reads_implicit() -> None:
    bench, checkout = head_bench(RECENT)
    entry = {gate_status.STATUS_STATE: gate_status.RED, gate_status.STARTED_AT: bench.at(bench.moment - EARLIER)}
    assert implicit_state(bench, checkout, entry) == gate_status.CURRENT_IMPLICIT


def test_control_a_run_with_an_unreadable_start_reads_implicit() -> None:
    bench, checkout = head_bench(RECENT)
    entry = {gate_status.STATUS_STATE: gate_status.RED, gate_status.STARTED_AT: word()}
    assert implicit_state(bench, checkout, entry) == gate_status.CURRENT_IMPLICIT


def test_control_a_never_gated_pushed_head_reads_implicit() -> None:
    bench, checkout = head_bench(RECENT)
    entry = {gate_status.STATUS_STATE: gate_status.NEVER_GATED}
    assert implicit_state(bench, checkout, entry) == gate_status.CURRENT_IMPLICIT


def test_must_read_no_commit_time_that_does_not_parse() -> None:
    bench = Bench()
    checkout = bench.checkout()
    bench.route(checkout, gate_status.HEAD_COMMIT_TIME, (exit_codes.SUCCEEDED, word()))
    assert gate_status.head_committed_at(checkout, statuses=bench.statuses) is None


def test_must_read_no_commit_time_git_could_not_give() -> None:
    bench = Bench()
    checkout = bench.checkout()
    bench.route(checkout, gate_status.HEAD_COMMIT_TIME, (exit_codes.FAILED, bench.at(bench.moment)))
    assert gate_status.head_committed_at(checkout, statuses=bench.statuses) is None


def test_must_read_origins_head_when_the_checkout_is_at_it() -> None:
    bench = Bench()
    checkout, head = bench.checkout(), generated.hex_token()
    bench.clean_at_origin(checkout, head)
    assert gate_status.origin_head(checkout, statuses=bench.statuses) == head


def test_must_list_uncommitted_paths_and_leave_out_a_gates_own_leftovers() -> None:
    bench = Bench()
    checkout = bench.checkout()
    plain, spaced = word(), word() + " " + word()
    lines = [
        dirty_mark() + plain,
        dirty_mark() + gate_status.PATH_QUOTE + spaced + gate_status.PATH_QUOTE,
        dirty_mark() + picks.first(gate_status.LEFTOVER_FOLDERS) + SLASH + word(),
        dirty_mark() + picks.last(gate_status.LEFTOVER_FOLDERS) + SLASH + word(),
    ]
    bench.route(checkout, gate_status.STATUS_ARGUMENTS, (exit_codes.SUCCEEDED, printed(*lines)))
    assert gate_status.uncommitted(checkout, statuses=bench.statuses) == [plain, spaced]


def test_control_uncommitted_is_none_when_git_cannot_say() -> None:
    bench = Bench()
    checkout = bench.checkout()
    bench.route(checkout, gate_status.STATUS_ARGUMENTS, (exit_codes.FAILED, word()))
    assert gate_status.uncommitted(checkout, statuses=bench.statuses) is None


@pytest.mark.parametrize(
    ("entry", "green"),
    [
        ({gate_status.STATUS_STATE: gate_status.GREEN_CURRENT}, True),
        ({gate_status.STATUS_STATE: gate_status.CURRENT_IMPLICIT}, True),
        ({gate_status.STATUS_STATE: gate_status.GREEN_STALE}, False),
        (None, False),
    ],
    ids=["green current", "current implicit", "stale", "no entry"],
)
def test_must_read_only_the_green_states_as_green(entry: dict[str, str] | None, green: bool) -> None:
    assert gate_status.is_green(entry) is green


def checkout_status(bench: Bench, checkout: str) -> dict[str, Any]:
    state_dir = gate_status.checkout_state_dir(checkout, statuses=bench.statuses)
    return gate_status.status(repo_of(checkout), state_dir=state_dir, statuses=bench.statuses)


def verdict_state(verdict: str) -> object:
    bench = Bench()
    checkout = bench.checkout()
    bench.record(repo_of(checkout), checkout, {gate_status.FIELD_VERDICT: verdict})
    return checkout_status(bench, checkout)[gate_status.STATUS_STATE]


@pytest.mark.parametrize(
    ("verdict", "state"),
    [
        (gate_status.VERDICT_SUPERSEDED, gate_status.VERDICT_SUPERSEDED),
        (gate_status.VERDICT_DRIFTED, gate_status.VERDICT_DRIFTED),
        (gate_status.VERDICT_FAILED, gate_status.RED),
    ],
    ids=["a superseded run", "a drifted run", "a failed run"],
)
def test_must_read_each_completed_verdict_as_its_state(verdict: str, state: str) -> None:
    assert verdict_state(verdict) == state


def test_must_read_a_checkout_with_no_record_as_never_gated() -> None:
    bench = Bench()
    checkout = bench.checkout()
    found = checkout_status(bench, checkout)
    assert found == {gate_status.REPO: repo_of(checkout), gate_status.STATUS_STATE: gate_status.NEVER_GATED}


class PassedBench(NamedTuple):
    bench: Bench
    checkout: str
    tree: str


def passed_bench(record: dict[str, Any]) -> PassedBench:
    bench = Bench()
    checkout = bench.checkout()
    bench.settings([])
    tree = generated.hex_token()
    bench.route(checkout, gate_status.WRITE_TREE, (exit_codes.SUCCEEDED, tree))
    bench.record(repo_of(checkout), checkout, {gate_status.FIELD_VERDICT: gate_status.VERDICT_PASSED, **record})
    return PassedBench(bench, checkout, tree)


def test_must_read_a_pass_on_the_current_tree_as_green_current() -> None:
    bench, checkout, tree = passed_bench({})
    record = {gate_status.FIELD_VERDICT: gate_status.VERDICT_PASSED, gate_status.FIELD_TREE: tree}
    bench.record(repo_of(checkout), checkout, record)
    found = checkout_status(bench, checkout)
    assert (found[gate_status.STATUS_STATE], found[gate_status.FIELD_TREE]) == (gate_status.GREEN_CURRENT, tree)


def test_must_read_a_pass_naming_no_tree_as_stale() -> None:
    made = passed_bench({})
    bench, checkout = made.bench, made.checkout
    found = checkout_status(bench, checkout)
    expected = (gate_status.GREEN_STALE, [gate_status.NO_TREE])
    actual = (found[gate_status.STATUS_STATE], found[gate_status.STATUS_CHANGED])
    assert actual == expected


def test_must_name_the_files_a_changed_tree_differs_by() -> None:
    recorded = generated.hex_token()
    bench, checkout, tree = passed_bench({gate_status.FIELD_TREE: recorded})
    changed = word()
    bench.route(checkout, (*gate_status.DIFF_NAMES, recorded, tree), (exit_codes.SUCCEEDED, changed))
    found = checkout_status(bench, checkout)
    assert (found[gate_status.STATUS_STATE], found[gate_status.STATUS_CHANGED]) == (gate_status.GREEN_STALE, [changed])


def volatile_pass(age: timedelta) -> dict[str, Any]:
    bench = Bench()
    checkout = bench.checkout()
    bench.settings([])
    tree, steps = generated.hex_token(), [word()]
    bench.route(checkout, gate_status.WRITE_TREE, (exit_codes.SUCCEEDED, tree))
    record = {
        gate_status.FIELD_VERDICT: gate_status.VERDICT_PASSED,
        gate_status.FIELD_TREE: tree,
        gate_status.FIELD_VOLATILE: steps,
        gate_status.COMPLETEDAT: bench.at(bench.moment - age),
    }
    bench.record(repo_of(checkout), checkout, record)
    return checkout_status(bench, checkout)


def test_must_read_a_pass_whose_volatile_steps_are_past_their_age_as_audit_stale() -> None:
    age = gate_status.VOLATILE_MAX_AGE + gate_status.VOLATILE_MAX_AGE
    found = volatile_pass(age)
    shown = round(age.total_seconds() / gate_status.SECONDS_PER_HOUR, gate_status.HOURS_SHOWN)
    expected = (gate_status.GREEN_STALE_AUDIT, shown)
    actual = (found[gate_status.STATUS_STATE], found[gate_status.VOLATILE_AGE_HOURS])
    assert actual == expected


def test_control_a_pass_whose_volatile_steps_are_at_their_age_is_green_current() -> None:
    assert volatile_pass(gate_status.VOLATILE_MAX_AGE)[gate_status.STATUS_STATE] == gate_status.GREEN_CURRENT


def failed_at(bench: Bench, age: timedelta) -> dict[str, str]:
    return {gate_status.FIELD_VERDICT: gate_status.VERDICT_FAILED, **completed(bench, age)}


def test_must_list_every_checkouts_record_newest_first() -> None:
    bench = Bench()
    main = bench.checkout()
    branch = bench.worktree(main)
    bench.record(repo_of(main), main, failed_at(bench, EARLIER))
    bench.record(repo_of(main), branch, failed_at(bench, RECENT))
    found = gate_status.checkout_statuses(repo_of(main), statuses=bench.statuses)
    assert [entry[gate_status.CHECKOUT] for entry in found] == [branch, main]


def test_must_list_a_checkout_whose_tree_cannot_be_taken_as_unreadable() -> None:
    bench = Bench()
    main = bench.checkout()
    record = {gate_status.FIELD_VERDICT: gate_status.VERDICT_PASSED, gate_status.FIELD_TREE: word()}
    bench.record(repo_of(main), main, record)
    found = gate_status.checkout_statuses(repo_of(main), statuses=bench.statuses)
    assert [entry[gate_status.STATUS_STATE] for entry in found] == [gate_status.UNREADABLE]


def entry_of(**fields: Any) -> dict[str, Any]:
    return {gate_status.REPO: generated.repo_name(), gate_status.STATUS_STATE: gate_status.GREEN_STALE, **fields}


def rendered(bench: Bench, entry: dict[str, Any]) -> str:
    return gate_status.render(entry, statuses=bench.statuses)


def test_must_render_the_worktree_a_record_came_from() -> None:
    bench = Bench()
    checkout = folder(word())
    entry = entry_of(**{gate_status.CHECKOUT: checkout})
    assert gate_status.WORKTREE_LINE.format(checkout) in rendered(bench, entry)


def test_control_must_render_no_worktree_line_for_the_main_checkout() -> None:
    bench = Bench()
    entry = entry_of()
    entry[gate_status.CHECKOUT] = os.path.join(bench.workspace, entry[gate_status.REPO])
    assert text_lines.LINE_END not in rendered(bench, entry)


def test_must_render_the_verdict_moment_and_machine_beside_the_state() -> None:
    bench = Bench()
    moment, machine = bench.at(bench.moment), generated.uppercase_token()
    fields = {gate_status.FIELD_VERDICT: gate_status.VERDICT_PASSED, gate_status.COMPLETED_AT: moment}
    entry = entry_of(**fields, **{gate_status.MACHINE: machine})
    detail = gate_status.HEADER_DETAIL.format(verdict=gate_status.VERDICT_PASSED, moment=moment, machine=machine)
    assert rendered(bench, entry).endswith(detail)


def progress_of(finished: int, last: str | None, current: str | None, pid: int | None = None) -> dict[str, Any]:
    since = word() if current else None
    fields = {gate_status.FINISHED: finished, gate_status.LAST: last, gate_status.CURRENT: current}
    return {**fields, gate_status.CURRENT_SINCE: since, gate_status.PID: pid}


def test_must_render_the_last_finished_step_of_a_run() -> None:
    bench = Bench()
    last = word()
    entry = entry_of(**{gate_status.PROGRESS: progress_of(generated.number(), last, None)})
    assert gate_status.LAST_STEP_SUFFIX.format(last) in rendered(bench, entry)


def test_must_render_the_step_in_flight() -> None:
    bench = Bench()
    progress = progress_of(generated.number(), None, word())
    text = rendered(bench, entry_of(**{gate_status.PROGRESS: progress}))
    step = gate_status.RUNNING_STEP_SUFFIX.format(progress[gate_status.CURRENT], progress[gate_status.CURRENT_SINCE])
    assert text.endswith(step)


def test_control_must_render_no_step_line_for_a_run_with_none_in_flight() -> None:
    bench = Bench()
    finished = generated.number()
    text = rendered(bench, entry_of(**{gate_status.PROGRESS: progress_of(finished, None, None)}))
    assert text.endswith(gate_status.FINISHED_LINE.format(finished))


def test_must_render_a_stopped_runs_gone_process_in_place_of_its_step() -> None:
    bench = Bench()
    pid = generated.number()
    entry = entry_of(**{gate_status.PROGRESS: progress_of(generated.number(), None, word(), pid)})
    entry[gate_status.STATUS_STATE] = gate_status.STOPPED
    assert rendered(bench, entry).endswith(gate_status.GONE_SUFFIX.format(pid))


def test_must_render_each_step_that_did_not_pass() -> None:
    bench = Bench()
    row = word()
    entry = entry_of(**{gate_status.NOT_PASSED: [row]})
    assert rendered(bench, entry).endswith(gate_status.NOT_PASSED_LINE.format(row))


def test_must_render_each_changed_file() -> None:
    bench = Bench()
    name = word()
    entry = entry_of(**{gate_status.STATUS_CHANGED: [name]})
    assert rendered(bench, entry).endswith(gate_status.CHANGED_LINE.format(name))


def test_must_render_volatile_steps_past_their_age() -> None:
    bench = Bench()
    steps, age = [word(), word()], float(generated.number())
    entry = entry_of(**{gate_status.VOLATILE_AGE_HOURS: age, gate_status.FIELD_VOLATILE: steps})
    expected = gate_status.VOLATILE_LINE.format(gate_status.LIST_JOIN.join(steps), age)
    assert rendered(bench, entry).endswith(expected)


def test_control_must_render_no_detail_lines_for_a_bare_entry() -> None:
    bench = Bench()
    assert text_lines.LINE_END not in rendered(bench, entry_of())


def gated_bench() -> tuple[Bench, str]:
    bench = Bench()
    checkout = bench.checkout()
    bench.files.write_text(os.path.join(checkout, workspace_names.GATE_PS1), word())
    bench.record(repo_of(checkout), checkout, {gate_status.FIELD_VERDICT: gate_status.VERDICT_FAILED})
    bench.route(checkout, gate_status.STATUS_ARGUMENTS, (exit_codes.SUCCEEDED, dirty_mark() + word()))
    return bench, checkout


def test_must_report_every_gated_repos_status_as_json() -> None:
    bench, checkout = gated_bench()
    code, lines = gate_status.run([gate_status.JSON], bench.statuses)
    found = [(entry[gate_status.REPO], entry[gate_status.STATUS_STATE]) for entry in json.loads(picks.first(lines))]
    assert (code, found) == (gate_status.REPORTED_EXIT, [(repo_of(checkout), gate_status.RED)])


def test_must_report_every_checkouts_status_as_text() -> None:
    bench, checkout = gated_bench()
    code, lines = gate_status.run([gate_status.ALL_CHECKOUTS, repo_of(checkout)], bench.statuses)
    expected = gate_status.HEADER.format(repo=repo_of(checkout), state=gate_status.RED)
    assert (code, lines) == (gate_status.REPORTED_EXIT, [expected])


def test_must_read_this_sessions_checkout_from_the_environment() -> None:
    bench, checkout = gated_bench()
    session = generated.session_id()
    own = bench.worktree(checkout, folder(session_home.WORKTREES, session, repo_of(checkout)))
    bench.record(repo_of(checkout), own, failed_at(bench, RECENT))
    bench.route(own, gate_status.STATUS_ARGUMENTS, (exit_codes.SUCCEEDED, dirty_mark() + word()))
    bench.environ[claude_code_protocol.SESSION_ENV] = session
    _, lines = gate_status.run([gate_status.JSON], bench.statuses)
    assert [entry[gate_status.CHECKOUT] for entry in json.loads(picks.first(lines))] == [own]
