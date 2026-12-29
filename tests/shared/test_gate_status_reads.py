import contextlib
import copy
import dataclasses
import functools
import json
import os
from collections.abc import Iterator
from datetime import timedelta

import pytest

from harness.shared import (
    allowed_paths,
    checkout_status,
    claude_temp,
    env_names,
    exit_codes,
    gate_status,
    gates_checkout,
    git_args,
    plain_words,
    process_liveness,
    session_home,
    text_lines,
    utc_marks,
    workspace_names,
)
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RecordedFiles, dropped, exactly, fake_adapters, narrowed
from tests.shared.gate_status_bench import (
    RUNNING_PROCESS,
    Bench,
    RecordingFiles,
    begun_at,
    printed,
    process_start_ticks,
    round_trip_moment,
    running_since,
)
from tests.words import folder, status_entry, word


def running_record(bench: Bench, pid: int, machine: str | None = None) -> dict[str, object]:
    return {
        gate_status.FIELD_VERDICT: gate_status.VERDICT_RUNNING,
        gate_status.MACHINE: machine or bench.machine,
        gate_status.PID: pid,
        gate_status.STARTEDAT: bench.at(bench.moment),
    }


def state_of(bench: Bench, repo: str, checkout: str) -> object:
    found = gate_status.status(
        repo,
        bench.workspace,
        gate_status.checkout_state_dir(checkout, statuses=bench.statuses),
        statuses=bench.statuses,
    )
    return found[gate_status.STATUS_STATE]


def test_must_read_a_running_record_whose_process_on_this_machine_is_gone_as_stopped() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    bench.record(repo, checkout, running_record(bench, generated.number()))
    assert state_of(bench, repo, checkout) == gate_status.STOPPED


def test_control_a_running_record_whose_process_runs_stays_running() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    pid = generated.number()
    bench.states[pid] = RUNNING_PROCESS
    bench.record(repo, checkout, running_record(bench, pid))
    assert state_of(bench, repo, checkout) == gate_status.VERDICT_RUNNING


def test_control_another_machines_running_record_stays_running() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    bench.record(repo, checkout, running_record(bench, generated.number(), generated.uppercase_token()))
    assert state_of(bench, repo, checkout) == gate_status.VERDICT_RUNNING


def test_control_a_running_record_whose_pid_runs_with_its_recorded_start_stays_running() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    pid = generated.number()
    created = process_start_ticks()
    bench.states[pid] = running_since(created)
    bench.record(
        repo, checkout, running_record(bench, pid) | {gate_status.PROCESS_STARTED_AT: round_trip_moment(created)}
    )
    assert state_of(bench, repo, checkout) == gate_status.VERDICT_RUNNING


def test_must_read_a_running_record_whose_pid_now_runs_with_another_start_as_stopped() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    pid = generated.number()
    created = process_start_ticks()
    bench.states[pid] = running_since(created + gate_status.TICKS_PER_MICROSECOND)
    bench.record(
        repo, checkout, running_record(bench, pid) | {gate_status.PROCESS_STARTED_AT: round_trip_moment(created)}
    )
    assert state_of(bench, repo, checkout) == gate_status.STOPPED


def test_must_read_a_running_record_whose_pid_began_after_it_as_stopped_where_no_creation_time_is_read() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    pid = generated.number()
    created = process_start_ticks()
    began = begun_at(created)
    assert began.began is not None
    later = began.began + process_liveness.START_RESOLUTION_SECONDS + generated.number()
    bench.states[pid] = copy.replace(began, began=later)
    bench.record(
        repo, checkout, running_record(bench, pid) | {gate_status.PROCESS_STARTED_AT: round_trip_moment(created)}
    )
    assert state_of(bench, repo, checkout) == gate_status.STOPPED


def test_control_a_running_record_whose_pid_began_with_it_stays_running_where_no_creation_time_is_read() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    pid = generated.number()
    created = process_start_ticks()
    bench.states[pid] = begun_at(created)
    bench.record(
        repo, checkout, running_record(bench, pid) | {gate_status.PROCESS_STARTED_AT: round_trip_moment(created)}
    )
    assert state_of(bench, repo, checkout) == gate_status.VERDICT_RUNNING


def test_control_a_running_record_without_a_start_time_keeps_the_bare_pid_rule() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    pid = generated.number()
    bench.states[pid] = running_since(generated.number())
    bench.record(repo, checkout, running_record(bench, pid))
    assert state_of(bench, repo, checkout) == gate_status.VERDICT_RUNNING


def test_must_read_a_round_trip_moment_as_microseconds_since_the_filetime_epoch() -> None:
    created = process_start_ticks()
    assert gate_status.started_microseconds(round_trip_moment(created)) == created // gate_status.TICKS_PER_MICROSECOND


def test_must_read_a_round_trip_moment_with_no_fraction_as_its_whole_seconds() -> None:
    since = timedelta(days=generated.number())
    moment = f"{gate_status.FILETIME_EPOCH + since:%Y-%m-%dT%H:%M:%S}" + utc_marks.ZULU
    assert gate_status.started_microseconds(moment) == since // gate_status.ONE_MICROSECOND


def test_control_a_moment_in_another_form_reads_as_no_start_time() -> None:
    assert gate_status.started_microseconds(word()) is None


def test_must_build_the_statuses_from_the_adapters_ports() -> None:
    adapters = fake_adapters()
    statuses = gate_status.process_statuses(adapters)
    assert (statuses.files, statuses.run, statuses.process_status, statuses.environ) == (
        adapters.files,
        adapters.run,
        adapters.process_status,
        adapters.environ,
    )


def test_must_hand_back_one_statuses_for_the_same_ports() -> None:
    adapters = fake_adapters()
    again = copy.replace(adapters, record=dropped)
    assert gate_status.process_statuses(adapters) is gate_status.process_statuses(again)


def test_control_other_ports_get_statuses_of_their_own() -> None:
    adapters = fake_adapters()
    other = copy.replace(adapters, files=FakeFiles())
    assert gate_status.process_statuses(adapters) is not gate_status.process_statuses(other)


def test_must_read_the_workspace_from_the_adapters_environment() -> None:
    workspace = folder(word())
    statuses = gate_status.process_statuses(fake_adapters(environ={session_home.WORKSPACE_VARIABLE: workspace}))
    assert statuses.workspace() == workspace


def test_must_make_a_scratch_folder_under_the_files_temp_folder() -> None:
    files = FakeFiles()
    prefix = word()
    made = gate_status.process_statuses(fake_adapters(files)).make_scratch(prefix)
    assert (os.path.dirname(made), os.path.basename(made).startswith(prefix), files.is_dir(made)) == (
        files.temp_dir(),
        True,
        True,
    )


def test_must_count_a_pid_that_is_no_positive_number_as_alive() -> None:
    bench = Bench()
    pids = (None, True, gate_status.NO_PID, -generated.number(), word())
    assert [gate_status.process_alive(pid, statuses=bench.statuses) for pid in pids] == [True] * len(pids)


def test_must_judge_a_pid_on_another_platform_by_the_same_liveness_rule() -> None:
    bench = Bench()
    pid = generated.number()
    bench.states[pid] = RUNNING_PROCESS
    statuses = copy.replace(bench.statuses, platform=word())
    assert (
        gate_status.process_alive(pid, statuses=statuses),
        gate_status.process_alive(pid + generated.number(), statuses=statuses),
    ) == (True, False)


def test_must_judge_a_windows_pid_by_the_one_liveness_rule() -> None:
    bench = Bench()
    pid = generated.number()
    bench.states[pid] = RUNNING_PROCESS
    assert (
        gate_status.process_alive(pid, statuses=bench.statuses),
        gate_status.process_alive(pid + generated.number(), statuses=bench.statuses),
    ) == (
        True,
        False,
    )


def test_must_parse_an_unchanged_record_once() -> None:
    bench = Bench(files=RecordedFiles())
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    path = bench.record(repo, checkout, running_record(bench, generated.number()))
    state_dir = gate_status.checkout_state_dir(checkout, statuses=bench.statuses)
    gate_status.read_record(repo, state_dir, statuses=bench.statuses)
    gate_status.read_record(repo, state_dir, statuses=bench.statuses)
    assert narrowed(bench.files, RecordedFiles).loads.count(path) == len([path])


def test_control_a_rewritten_record_is_parsed_again() -> None:
    bench = Bench(files=RecordedFiles())
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    path = bench.record(repo, checkout, running_record(bench, generated.number()))
    state_dir = gate_status.checkout_state_dir(checkout, statuses=bench.statuses)
    first = gate_status.read_record(repo, state_dir, statuses=bench.statuses)
    bench.record(repo, checkout, running_record(bench, generated.number() + generated.number()))
    reads = (first, gate_status.read_record(repo, state_dir, statuses=bench.statuses))
    assert narrowed(bench.files, RecordedFiles).loads.count(path) == len(reads)


def test_must_read_a_record_file_holding_no_json_object_as_no_record() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    bench.record(repo, checkout, [word()])
    assert (
        gate_status.read_record(
            repo, gate_status.checkout_state_dir(checkout, statuses=bench.statuses), statuses=bench.statuses
        )
        is None
    )


def test_must_never_read_a_record_whose_name_names_another_machine() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    bench.record(repo, checkout, running_record(bench, generated.number()), generated.uppercase_token())
    assert (
        gate_status.read_record(
            repo, gate_status.checkout_state_dir(checkout, statuses=bench.statuses), statuses=bench.statuses
        )
        is None
    )


def test_must_refuse_to_name_a_record_with_no_machine_name() -> None:
    bench = Bench()
    bench.environ.pop(env_names.COMPUTERNAME)
    with pytest.raises(RuntimeError, match=gate_status.NO_MACHINE):
        gate_status.record_path(word(), folder(word()), statuses=bench.statuses)


def test_must_keep_a_repos_records_in_its_checkouts_folder_under_the_gate_records() -> None:
    bench = Bench()
    checkout = bench.checkout()
    state_dir = gate_status.checkout_state_dir(checkout, statuses=bench.statuses)
    expected = claude_temp.gate_records_under_root(bench.state_root)
    assert os.path.dirname(state_dir) == expected


def test_control_two_checkouts_of_one_repo_keep_different_folders() -> None:
    bench = Bench()
    first, second = bench.checkout(), bench.checkout()
    assert gate_status.checkout_state_dir(first, statuses=bench.statuses) != gate_status.checkout_state_dir(
        second, statuses=bench.statuses
    )


@contextlib.contextmanager
def one_decision() -> Iterator[None]:
    gate_status.begin_decision()
    try:
        yield
    finally:
        gate_status.end_decision()


def test_must_derive_a_repos_state_once_within_one_decision() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    bench.settings([])
    bench.record(
        repo, checkout, {gate_status.FIELD_VERDICT: gate_status.VERDICT_PASSED, gate_status.FIELD_TREE: word()}
    )
    with one_decision():
        state_of(bench, repo, checkout)
        asked = len(bench.git_calls())
        state_of(bench, repo, checkout)
        assert len(bench.git_calls()) == asked


def test_control_with_no_decision_open_every_call_derives() -> None:
    bench = Bench()
    checkout = bench.checkout()
    repo = os.path.basename(checkout)
    bench.settings([])
    bench.record(
        repo, checkout, {gate_status.FIELD_VERDICT: gate_status.VERDICT_PASSED, gate_status.FIELD_TREE: word()}
    )
    state_of(bench, repo, checkout)
    asked = len(bench.git_calls())
    state_of(bench, repo, checkout)
    assert len(bench.git_calls()) > asked


def test_must_hold_an_empty_memo_for_a_decision_and_drop_it_when_the_decision_ends() -> None:
    gate_status.begin_decision()
    begun = gate_status.DECISION_STATUSES
    gate_status.end_decision()
    assert (begun, gate_status.DECISION_STATUSES) == ({}, None)


def test_must_turn_a_magic_pathspec_into_its_exclude_form() -> None:
    glob = word()
    spec = gate_status.MAGIC_OPEN + gate_status.GLOB_MAGIC + gate_status.MAGIC_CLOSE + glob
    expected = gate_status.MAGIC_OPEN + gate_status.EXCLUDE_MAGIC + gate_status.MAGIC_SEPARATOR
    assert gate_status.excluding(spec) == expected + gate_status.GLOB_MAGIC + gate_status.MAGIC_CLOSE + glob


def glob_spec(glob: str, *magic: str) -> str:
    words = (gate_status.GLOB_MAGIC, *magic)
    return gate_status.MAGIC_OPEN + gate_status.MAGIC_SEPARATOR.join(words) + gate_status.MAGIC_CLOSE + glob


def test_must_leave_out_a_file_any_folder_deep_a_leading_directories_glob_names() -> None:
    extension = "." + word()
    spec = glob_spec(gate_status.LEADING_DIRECTORIES + gate_status.ANY_IN_SEGMENT + extension)
    names = [word() + extension, "/".join((word(), word(), word() + extension))]
    assert [gate_status.fingerprinted_by(name, [spec]) for name in names] == [False, False]


def test_must_leave_out_any_case_of_a_name_an_icase_glob_names() -> None:
    extension = "." + word()
    spec = glob_spec(gate_status.LEADING_DIRECTORIES + gate_status.ANY_IN_SEGMENT + extension, gate_status.ICASE_MAGIC)
    assert gate_status.fingerprinted_by(word() + extension.upper(), [spec]) is False


def test_control_a_glob_without_icase_keeps_another_case() -> None:
    extension = "." + word()
    spec = glob_spec(gate_status.LEADING_DIRECTORIES + gate_status.ANY_IN_SEGMENT + extension)
    assert gate_status.fingerprinted_by(word() + extension.upper(), [spec]) is True


def test_must_leave_out_everything_under_a_trailing_contents_glob() -> None:
    top = word()
    spec = glob_spec(top + gate_status.TRAILING_CONTENTS)
    assert gate_status.fingerprinted_by("/".join((top, word(), word())), [spec]) is False


def test_control_a_folder_that_only_starts_with_the_globbed_name_is_kept() -> None:
    top = word()
    spec = glob_spec(top + gate_status.TRAILING_CONTENTS)
    assert gate_status.fingerprinted_by("/".join((top + word(), word())), [spec]) is True


def test_must_match_one_segment_character_for_a_question_mark() -> None:
    stem = word()
    spec = glob_spec(stem + gate_status.ONE_IN_SEGMENT)
    assert (
        gate_status.fingerprinted_by(stem + generated.letter(), [spec]),
        gate_status.fingerprinted_by(stem + "/", [spec]),
    ) == (
        False,
        True,
    )


def test_control_a_star_never_crosses_a_folder() -> None:
    extension = "." + word()
    spec = glob_spec(gate_status.ANY_IN_SEGMENT + extension)
    assert gate_status.fingerprinted_by("/".join((word(), word() + extension)), [spec]) is True


def test_must_match_a_pathspec_with_no_glob_magic_literally() -> None:
    name = word() + gate_status.ANY_IN_SEGMENT
    spec = gate_status.MAGIC_OPEN + gate_status.ICASE_MAGIC + gate_status.MAGIC_CLOSE + name
    assert (gate_status.fingerprinted_by(name, [spec]), gate_status.fingerprinted_by(word(), [spec])) == (False, True)


def test_must_fingerprint_by_the_pathspecs_the_gates_settings_list() -> None:
    bench = Bench()
    excluded = word()
    bench.settings([glob_spec(excluded)])
    assert (
        gate_status.fingerprinted(excluded, statuses=bench.statuses),
        gate_status.fingerprinted(word(), statuses=bench.statuses),
    ) == (
        False,
        True,
    )


def test_must_read_the_settings_of_the_gates_checkout_gate_library_names() -> None:
    bench = Bench()
    assert gate_status.gate_settings(statuses=bench.statuses) == os.path.join(
        bench.gates, gate_status.GATE_SETTINGS_JSON
    )


def test_must_refuse_settings_with_no_gates_checkout_named() -> None:
    bench = Bench()
    bench.environ.pop(gates_checkout.GATE_LIBRARY)
    with pytest.raises(FileNotFoundError, match=gates_checkout.GATE_LIBRARY):
        gate_status.gate_settings(statuses=bench.statuses)


def test_must_read_the_excluded_pathspecs_the_settings_list() -> None:
    bench = Bench()
    specs = [glob_spec(word()), glob_spec(word())]
    bench.settings(specs)
    assert gate_status.tree_excluded_pathspecs(statuses=bench.statuses) == specs


def test_must_read_settings_opening_with_a_byte_order_mark() -> None:
    bench = Bench()
    specs = [glob_spec(word())]
    path = os.path.join(bench.gates, gate_status.GATE_SETTINGS_JSON)
    text = json.dumps({gate_status.TREE_EXCLUDED_PATHSPECS: specs})
    bench.files.write_text(path, plain_words.BYTE_ORDER_MARK + text)
    assert gate_status.tree_excluded_pathspecs(statuses=bench.statuses) == specs


def test_must_refuse_settings_holding_no_list() -> None:
    bench = Bench()
    bench.settings(word())
    with pytest.raises(ValueError, match=gate_status.TREE_EXCLUDED_PATHSPECS):
        gate_status.tree_excluded_pathspecs(statuses=bench.statuses)


def test_must_refuse_settings_listing_a_pathspec_with_no_magic() -> None:
    bench = Bench()
    bench.settings([word()])
    with pytest.raises(ValueError, match=gate_status.TREE_EXCLUDED_PATHSPECS):
        gate_status.tree_excluded_pathspecs(statuses=bench.statuses)


def test_must_refuse_missing_settings() -> None:
    bench = Bench()
    with pytest.raises(FileNotFoundError):
        gate_status.tree_excluded_pathspecs(statuses=bench.statuses)


@dataclasses.dataclass(frozen=True)
class TreeBench:
    bench: Bench
    checkout: str
    specs: list[str]
    tree: str


def tree_bench(index: str | None = None) -> TreeBench:
    bench = Bench()
    checkout = bench.checkout()
    specs = [glob_spec(word()), glob_spec(word())]
    bench.settings(specs)
    found = index or os.path.join(checkout, word())
    bench.route(checkout, gate_status.INDEX_PATH, (exit_codes.SUCCEEDED, found))
    tree = generated.hex_token()
    bench.route(checkout, gate_status.WRITE_TREE, (exit_codes.SUCCEEDED, tree))
    return TreeBench(bench, checkout, specs, tree)


def test_must_take_the_tree_git_writes_from_a_copy_of_the_index() -> None:
    case = tree_bench()
    assert gate_status.tree_id(case.checkout, statuses=case.bench.statuses) == case.tree


def test_must_add_everything_but_the_excluded_then_uncache_the_excluded_then_write() -> None:
    case = tree_bench()
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    expected = [
        gate_status.git_command(case.checkout, checkout_status.ARGUMENTS),
        gate_status.git_command(case.checkout, gate_status.INDEX_PATH),
        gate_status.git_command(
            case.checkout, [*gate_status.ADD_ALL, *(gate_status.excluding(spec) for spec in case.specs)]
        ),
        gate_status.git_command(case.checkout, [*gate_status.UNCACHE, *case.specs]),
        gate_status.git_command(case.checkout, gate_status.WRITE_TREE),
    ]
    assert case.bench.git_calls() == expected


def test_must_force_the_excluded_paths_out_of_an_index_copy_staging_content_unlike_file_and_head() -> None:
    case = tree_bench()
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    uncache = gate_status.git_command(case.checkout, [*gate_status.UNCACHE, *case.specs])
    assert gate_status.FORCE_OPTION in picks.first([call for call in case.bench.git_calls() if call == uncache])


def index_files(bench: Bench) -> set[str | None]:
    _, _, *tree_steps = bench.processes.calls
    return {env.get(gate_status.GIT_INDEX_FILE) for _, env in tree_steps}


def test_must_point_every_tree_step_at_the_copied_index() -> None:
    case = tree_bench()
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    assert index_files(case.bench) == {os.path.join(picks.first(case.bench.scratches), git_args.INDEX)}


def test_must_copy_the_index_into_the_scratch_folder() -> None:
    index = folder(word())
    case = tree_bench(index)
    text = word()
    case.bench.files.write_text(index, text)
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    assert narrowed(case.bench.files, RecordingFiles).copies == [
        (index, os.path.join(picks.first(case.bench.scratches), git_args.INDEX))
    ]


def test_control_a_missing_index_is_never_copied() -> None:
    case = tree_bench()
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    assert narrowed(case.bench.files, RecordingFiles).copies == []


def test_must_join_a_relative_index_path_to_the_checkout() -> None:
    relative = word()
    case = tree_bench(relative)
    case.bench.files.write_text(os.path.join(case.checkout, relative), word())
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    assert picks.first(picks.first(narrowed(case.bench.files, RecordingFiles).copies)) == os.path.join(
        case.checkout, relative
    )


def test_must_remove_the_scratch_folder_after_a_written_tree() -> None:
    case = tree_bench()
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    assert narrowed(case.bench.files, RecordingFiles).removed == case.bench.scratches


def test_must_remove_the_scratch_folder_after_a_failed_step() -> None:
    case = tree_bench()
    case.bench.route(case.checkout, gate_status.WRITE_TREE, (exit_codes.FAILED, word(), word()))
    with pytest.raises(gate_status.GitFailed):
        gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    assert narrowed(case.bench.files, RecordingFiles).removed == case.bench.scratches


def test_must_name_the_failed_git_step_and_its_error() -> None:
    case = tree_bench()
    error = word()
    case.bench.route(case.checkout, gate_status.WRITE_TREE, (exit_codes.FAILED, word(), error))
    with pytest.raises(gate_status.GitFailed) as raised:
        gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    assert str(raised.value) == gate_status.GIT_FAILED.format(
        arguments=plain_words.SPACE.join(gate_status.WRITE_TREE),
        code=exit_codes.FAILED,
        checkout=case.checkout,
        error=error,
    )


def state_entries(*entries: str) -> str:
    return checkout_status.SEPARATOR.join((checkout_status.COMMIT_HEADER + generated.hex_token(), *entries))


def show_state(case: TreeBench, printed_state: str) -> None:
    case.bench.route(case.checkout, checkout_status.ARGUMENTS, (exit_codes.SUCCEEDED, printed_state))


def tree_again(case: TreeBench) -> tuple[str, str]:
    later = generated.hex_token()
    case.bench.route(case.checkout, gate_status.WRITE_TREE, (exit_codes.SUCCEEDED, later))
    return gate_status.tree_id(case.checkout, statuses=case.bench.statuses), later


def test_must_answer_an_unchanged_checkout_from_the_kept_tree_with_one_git_call() -> None:
    case = tree_bench()
    show_state(case, state_entries())
    first = gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    asked = len(case.bench.git_calls())
    again, _ = tree_again(case)
    assert (first, again, case.bench.git_calls()[asked:]) == (
        case.tree,
        case.tree,
        [gate_status.git_command(case.checkout, checkout_status.ARGUMENTS)],
    )


def test_must_write_the_tree_again_once_a_listed_file_is_rewritten() -> None:
    case = tree_bench()
    name = word()
    path = os.path.join(case.checkout, name)
    case.bench.files.write_text(path, word())
    show_state(case, state_entries(status_entry(name)))
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    case.bench.files.write_text(path, word() + word())
    again, later = tree_again(case)
    assert again == later


def test_must_write_the_tree_again_once_the_commit_moves() -> None:
    case = tree_bench()
    show_state(case, state_entries())
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    show_state(case, state_entries())
    again, later = tree_again(case)
    assert again == later


def test_must_write_the_tree_again_once_the_excluded_paths_change() -> None:
    case = tree_bench()
    show_state(case, state_entries())
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    case.bench.settings([glob_spec(word())])
    again, later = tree_again(case)
    assert again == later


def test_must_keep_no_tree_over_an_untracked_folder_whose_contents_git_does_not_list() -> None:
    case = tree_bench()
    show_state(case, state_entries(status_entry(word() + checkout_status.FOLDER_END)))
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    again, later = tree_again(case)
    assert again == later


def test_control_a_tree_over_an_unchanged_untracked_file_is_kept() -> None:
    case = tree_bench()
    show_state(case, state_entries(status_entry(word())))
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    again, _ = tree_again(case)
    assert again == case.tree


def test_must_keep_no_tree_for_an_entry_of_a_kind_it_does_not_know() -> None:
    case = tree_bench()
    show_state(case, state_entries(word()))
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    again, later = tree_again(case)
    assert again == later


def test_must_write_the_tree_when_the_kept_one_is_unreadable() -> None:
    case = tree_bench()
    show_state(case, state_entries())
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    kept = gate_status.kept_path(case.checkout, gate_status.KEPT_TREE, case.bench.statuses)
    case.bench.files.write_text(kept, word())
    again, later = tree_again(case)
    assert again == later


class UnwritableFiles(RecordingFiles):
    def write_temp_bytes(self, folder: str, suffix: str, data: bytes) -> str:
        raise PermissionError(folder)


def test_must_answer_with_the_written_tree_when_it_cannot_be_kept() -> None:
    bench = Bench(files=UnwritableFiles())
    checkout = bench.checkout()
    bench.settings([glob_spec(word())])
    tree = generated.hex_token()
    bench.route(checkout, checkout_status.ARGUMENTS, (exit_codes.SUCCEEDED, state_entries()))
    bench.route(checkout, gate_status.WRITE_TREE, (exit_codes.SUCCEEDED, tree))
    assert gate_status.tree_id(checkout, statuses=bench.statuses) == tree


def test_must_compare_the_same_two_trees_only_once() -> None:
    bench = Bench()
    checkout = bench.checkout()
    recorded, current, name = generated.hex_token(), generated.hex_token(), word()
    compared = (*gate_status.DIFF_NAMES, recorded, current)
    bench.route(checkout, compared, (exit_codes.SUCCEEDED, printed(name)))
    answers = [gate_status.tree_changes(checkout, recorded, current, statuses=bench.statuses) for _ in (name, name)]
    assert (answers, bench.git_calls()) == ([[name], [name]], [gate_status.git_command(checkout, compared)])


def test_must_list_the_files_two_trees_differ_by_sorted() -> None:
    bench = Bench()
    checkout = bench.checkout()
    recorded, current = generated.hex_token(), generated.hex_token()
    names = sorted((word(), word(), word()))
    bench.route(
        checkout, (*gate_status.DIFF_NAMES, recorded, current), (exit_codes.SUCCEEDED, printed(*reversed(names)))
    )
    assert gate_status.tree_changes(checkout, recorded, current, statuses=bench.statuses) == names


def test_must_name_the_recorded_tree_when_git_cannot_compare() -> None:
    bench = Bench()
    checkout = bench.checkout()
    recorded, current = generated.hex_token(), generated.hex_token()
    bench.route(checkout, (*gate_status.DIFF_NAMES, recorded, current), (exit_codes.FAILED, word()))
    assert gate_status.tree_changes(checkout, recorded, current, statuses=bench.statuses) == [recorded]


def test_must_hold_no_gated_tree_for_a_record_naming_none() -> None:
    bench = Bench()
    assert gate_status.holds_gated_tree(bench.checkout(), {}, statuses=bench.statuses) is False


def test_must_hold_the_gated_tree_while_the_checkout_writes_the_same_tree() -> None:
    case = tree_bench()
    assert (
        gate_status.holds_gated_tree(case.checkout, {gate_status.FIELD_TREE: case.tree}, statuses=case.bench.statuses)
        is True
    )


def test_must_list_only_workspace_folders_holding_a_gate_script() -> None:
    bench = Bench()
    gated, plain = bench.checkout(), bench.checkout()
    bench.files.write_text(os.path.join(gated, workspace_names.GATE_PS1), word())
    assert (gate_status.gated_repos(statuses=bench.statuses), os.path.isabs(plain)) == ([os.path.basename(gated)], True)


def test_must_name_the_gates_landing_entry_in_the_folder_gate_library_names() -> None:
    gates, repo = folder(word()), folder(word())
    command = gate_status.landing_command(repo, {gates_checkout.GATE_LIBRARY: os.path.join(gates, word())})
    entry = os.path.join(gates, gate_status.LANDING_ENTRY)
    assert command == gate_status.LANDING_COMMAND.format(main=repo, entry=entry)


def test_control_must_say_which_variable_names_the_entry_when_gate_library_is_unset() -> None:
    command = gate_status.landing_command(folder(word()), {})
    assert gate_status.UNNAMED_GATES in command


def test_must_keep_a_repo_folder_of_the_workspace() -> None:
    bench = Bench()
    checkout = bench.checkout()
    assert gate_status.workspace_repo(os.path.basename(checkout), statuses=bench.statuses) == os.path.basename(checkout)


def refuses(bench: Bench, name: str, refusal: str) -> None:
    with pytest.raises(ValueError, match=exactly(refusal)):
        gate_status.workspace_repo(name, statuses=bench.statuses)


def test_must_refuse_the_workspaces_parent() -> None:
    bench = Bench()
    outside = os.path.join(bench.workspace, os.pardir)
    refuses(bench, os.pardir, allowed_paths.OUTSIDE.format(path=outside))


def test_must_refuse_a_sibling_sharing_the_workspaces_name_prefix() -> None:
    bench = Bench()
    name = os.path.join(os.pardir, os.path.basename(bench.workspace) + word())
    outside = os.path.join(bench.workspace, name)
    refuses(bench, name, allowed_paths.OUTSIDE.format(path=outside))


def test_must_refuse_a_folder_inside_a_repo() -> None:
    bench = Bench()
    name = os.path.join(os.path.basename(bench.checkout()), word())
    refuses(bench, name, gate_status.NOT_A_REPO.format(name=name))


def test_must_fall_back_from_a_recorded_path_that_is_no_checkout_of_the_repo() -> None:
    bench = Bench()
    checkout, other = bench.checkout(), bench.checkout(folder(word()))
    record = {gate_status.REPOPATH: other}
    assert (
        gate_status.recorded_path(record, gate_status.REPOPATH, [checkout], checkout, statuses=bench.statuses)
        == checkout
    )


def test_control_a_recorded_checkout_of_the_repo_is_kept_wherever_it_lives() -> None:
    bench = Bench()
    checkout, worktree = bench.checkout(), bench.checkout(folder(word()))
    record = {gate_status.REPOPATH: worktree}
    found = gate_status.recorded_path(
        record, gate_status.REPOPATH, [checkout, worktree], checkout, statuses=bench.statuses
    )
    assert found == worktree


def test_must_fall_back_from_a_recorded_checkout_that_is_gone() -> None:
    bench = Bench()
    checkout, gone = bench.checkout(), folder(word())
    record = {gate_status.REPOPATH: gone}
    assert (
        gate_status.recorded_path(record, gate_status.REPOPATH, [checkout, gone], checkout, statuses=bench.statuses)
        == checkout
    )


def test_must_fall_back_when_the_record_names_no_path() -> None:
    bench = Bench()
    checkout = bench.checkout()
    assert (
        gate_status.recorded_path({}, gate_status.REPOPATH, [checkout], checkout, statuses=bench.statuses) == checkout
    )


def test_must_refuse_a_report_naming_no_repo_folder_before_reading_anything() -> None:
    bench = Bench()
    code, lines = gate_status.run([os.pardir], bench.statuses)
    outside = os.path.join(bench.workspace, os.pardir)
    refusal = allowed_paths.OUTSIDE.format(path=outside)
    assert (code, lines, bench.git_calls()) == (
        gate_status.REFUSED_EXIT,
        [gate_status.REFUSED.format(refusal=refusal)],
        [],
    )


def committed_checkout(bench: Bench) -> tuple[str, str]:
    checkout, sha = bench.checkout(), generated.commit_sha()
    bench.files.write_text(os.path.join(checkout, session_home.DOT_GIT, git_args.HEAD), sha + text_lines.LINE_END)
    return checkout, sha


def test_must_copy_the_index_git_s_own_folder_holds_with_no_git_asked_for_it() -> None:
    case = tree_bench()
    index = os.path.join(case.checkout, session_home.DOT_GIT, git_args.INDEX)
    case.bench.files.write_text(index, word())
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    asked = gate_status.git_command(case.checkout, gate_status.INDEX_PATH)
    copied = picks.first(picks.first(narrowed(case.bench.files, RecordingFiles).copies))
    assert (copied, asked in case.bench.git_calls()) == (index, False)


def test_must_read_a_checkout_s_head_from_git_s_files_with_no_git() -> None:
    bench = Bench()
    checkout, sha = committed_checkout(bench)
    assert (gate_status.checkout_head(checkout, statuses=bench.statuses), bench.git_calls()) == (sha, [])


def test_must_ask_git_one_time_for_when_a_commit_was_made() -> None:
    bench = Bench()
    checkout, sha = committed_checkout(bench)
    asked = (*gate_status.COMMIT_TIME, sha)
    bench.route(checkout, asked, (exit_codes.SUCCEEDED, bench.at(bench.moment)))
    found = [gate_status.head_committed_at(checkout, statuses=bench.statuses) for _ in (checkout, sha)]
    assert (found, bench.git_calls()) == ([bench.moment, bench.moment], [gate_status.git_command(checkout, asked)])


def test_must_ask_git_again_once_head_moves() -> None:
    bench = Bench()
    checkout, sha = committed_checkout(bench)
    bench.route(checkout, (*gate_status.COMMIT_TIME, sha), (exit_codes.SUCCEEDED, bench.at(bench.moment)))
    gate_status.commit_moment(checkout, git_args.HEAD, statuses=bench.statuses)
    moved, at = generated.commit_sha(), bench.at(bench.moment + timedelta(seconds=generated.number()))
    bench.files.write_text(os.path.join(checkout, session_home.DOT_GIT, git_args.HEAD), moved)
    bench.route(checkout, (*gate_status.COMMIT_TIME, moved), (exit_codes.SUCCEEDED, at))
    assert gate_status.commit_moment(checkout, git_args.HEAD, statuses=bench.statuses) == (moved, at)


def test_must_keep_no_commit_time_git_could_not_give() -> None:
    bench = Bench()
    checkout, sha = committed_checkout(bench)
    asked = (*gate_status.COMMIT_TIME, sha)
    bench.route(checkout, asked, (exit_codes.FAILED, word()))
    failed = gate_status.commit_moment(checkout, git_args.HEAD, statuses=bench.statuses)
    bench.route(checkout, asked, (exit_codes.SUCCEEDED, bench.at(bench.moment)))
    again = gate_status.commit_moment(checkout, git_args.HEAD, statuses=bench.statuses)
    assert (failed, again) == (None, (sha, bench.at(bench.moment)))


def test_control_a_commit_git_s_files_do_not_name_has_no_kept_time() -> None:
    bench = Bench()
    assert gate_status.commit_moment(bench.checkout(), git_args.HEAD, statuses=bench.statuses) is None


class SinceReads:
    def __init__(self, bench: Bench, checkout: str) -> None:
        self.bench, self.checkout, self.name = bench, checkout, word()
        self.first, self.second = word(), word()
        self.reads = iter((self.first, self.second))

    def ask(self, since: int) -> str:
        found: str = gate_status.kept_since(
            self.checkout, self.name, since, lambda _: next(self.reads), statuses=self.bench.statuses
        )
        return found


def committed_reads() -> SinceReads:
    bench = Bench()
    return SinceReads(bench, picks.first(committed_checkout(bench)))


def test_must_answer_a_later_start_from_what_an_earlier_one_kept_at_this_head() -> None:
    world, since = committed_reads(), generated.number()
    asked = (since, since, since + generated.number())
    assert [world.ask(each) for each in asked] == [world.first, world.first, world.first]


def test_must_read_an_earlier_start_once_and_answer_the_later_one_from_it() -> None:
    world, since = committed_reads(), generated.number()
    later = since + generated.number()
    assert [world.ask(each) for each in (later, since, later)] == [world.first, world.second, world.second]


def test_must_read_a_fact_of_the_commit_it_is_kept_under() -> None:
    bench = Bench()
    checkout, sha = committed_checkout(bench)
    assert gate_status.kept_since(checkout, word(), generated.number(), str, statuses=bench.statuses) == sha


def test_must_keep_nothing_a_read_could_not_answer() -> None:
    world, since = committed_reads(), generated.number()
    gate_status.kept_since(world.checkout, world.name, since, lambda _: None, statuses=world.bench.statuses)
    assert world.ask(since) == world.first


def test_control_a_moved_head_starts_a_fact_over() -> None:
    world, since = committed_reads(), generated.number()
    before = world.ask(since)
    head = os.path.join(world.checkout, session_home.DOT_GIT, git_args.HEAD)
    world.bench.files.write_text(head, generated.commit_sha())
    assert (before, world.ask(since)) == (world.first, world.second)


def test_control_a_checkout_whose_head_no_file_names_reads_its_fact_every_time() -> None:
    bench = Bench()
    world, since = SinceReads(bench, bench.checkout()), generated.number()
    assert [world.ask(each) for each in (since, since)] == [world.first, world.second]


class HeadReads:
    def __init__(self) -> None:
        self.asked: list[tuple[str, list[str]]] = []

    def __call__(self, commit: str, unread: list[str]) -> dict[str, str]:
        self.asked.append((commit, unread))
        return {each: each for each in unread}


def test_must_read_only_the_questions_no_earlier_ask_kept_at_this_head() -> None:
    bench, read = Bench(), HeadReads()
    checkout, sha = committed_checkout(bench)
    name, first, second = word(), word(), word()
    gate_status.kept_answers(checkout, name, [first], read, statuses=bench.statuses)
    found = gate_status.kept_answers(checkout, name, [first, second], read, statuses=bench.statuses)
    assert (found, read.asked) == ({first: first, second: second}, [(sha, [first]), (sha, [second])])


def test_must_leave_out_a_question_its_read_could_not_answer() -> None:
    bench = Bench()
    checkout, _ = committed_checkout(bench)
    found = gate_status.kept_answers(checkout, word(), [word()], lambda *_: {}, statuses=bench.statuses)
    assert found == {}


def test_control_a_checkout_whose_head_no_file_names_reads_every_question_again() -> None:
    bench, read = Bench(), HeadReads()
    checkout, name, asked = bench.checkout(), word(), word()
    gate_status.kept_answers(checkout, name, [asked], read, statuses=bench.statuses)
    gate_status.kept_answers(checkout, name, [asked], read, statuses=bench.statuses)
    assert read.asked == [(git_args.HEAD, [asked]), (git_args.HEAD, [asked])]


def test_must_keep_no_tree_written_after_the_checkout_changed_from_the_status_its_decision_read() -> None:
    case = tree_bench()
    before = state_entries()
    show_state(case, before)
    gate_status.begin_decision()
    gate_status.uncommitted(case.checkout, statuses=case.bench.statuses)
    show_state(case, state_entries(status_entry(word())))
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    gate_status.end_decision()
    show_state(case, before)
    again, later = tree_again(case)
    assert again == later


def gated_bench(verdict: str) -> TreeBench:
    case = tree_bench()
    show_state(case, state_entries())
    case.bench.record(os.path.basename(case.checkout), case.checkout, {gate_status.FIELD_VERDICT: verdict})
    return case


def start_tree(case: TreeBench) -> None:
    ask = functools.partial(gate_status.asked_status, statuses=case.bench.statuses)
    gate_status.end_decision()
    checkout_status.start_early([case.checkout], ask, lambda _: word())
    gate_status.start_trees([case.checkout], statuses=case.bench.statuses)


def test_must_answer_a_tree_started_before_the_decision_with_no_other_git_call() -> None:
    case = gated_bench(gate_status.VERDICT_PASSED)
    start_tree(case)
    gate_status.finish_trees()
    asked = len(case.bench.git_calls())
    gate_status.begin_decision()
    tree = gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    gate_status.end_decision()
    assert (tree, case.bench.git_calls()[asked:]) == (case.tree, [])


@pytest.mark.parametrize("verdict", [gate_status.VERDICT_FAILED, gate_status.VERDICT_RUNNING])
def test_control_a_checkout_whose_last_gate_did_not_pass_starts_no_tree(verdict: str) -> None:
    case = gated_bench(verdict)
    start_tree(case)
    gate_status.end_decision()
    assert case.bench.git_calls() == [gate_status.git_command(case.checkout, checkout_status.ARGUMENTS)]


def test_control_a_checkout_with_no_status_ahead_starts_no_tree() -> None:
    case = gated_bench(gate_status.VERDICT_PASSED)
    gate_status.end_decision()
    gate_status.start_trees([case.checkout], statuses=case.bench.statuses)
    assert gate_status.TREES_AHEAD == {}


def test_must_leave_a_failed_tree_ahead_to_the_check_that_asks_for_it() -> None:
    case = gated_bench(gate_status.VERDICT_PASSED)
    case.bench.route(case.checkout, gate_status.WRITE_TREE, (exit_codes.FAILED, word(), word()))
    start_tree(case)
    gate_status.finish_trees()
    with pytest.raises(gate_status.GitFailed):
        gate_status.tree_id(case.checkout, statuses=case.bench.statuses)


def awaited(checkout: str) -> list[str]:
    waited: list[str] = []
    gate_status.TREES_AHEAD[checkout_status.checkout_key(checkout)] = functools.partial(waited.append, checkout)
    return waited


def test_must_wait_for_the_started_tree_of_the_checkout_it_reads() -> None:
    case = tree_bench()
    waited = awaited(case.checkout)
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    assert (waited, gate_status.TREES_AHEAD) == ([case.checkout], {})


def test_must_wait_at_the_end_of_the_decision_for_a_started_tree_no_check_asked_for() -> None:
    checkout = folder(word())
    waited = awaited(checkout)
    gate_status.end_decision()
    assert (waited, gate_status.TREES_AHEAD) == ([checkout], {})


def test_must_read_one_status_for_the_tree_and_the_uncommitted_files_of_a_decision() -> None:
    case = tree_bench()
    show_state(case, state_entries())
    gate_status.begin_decision()
    gate_status.tree_id(case.checkout, statuses=case.bench.statuses)
    asked = len(case.bench.git_calls())
    found = gate_status.uncommitted(case.checkout, statuses=case.bench.statuses)
    gate_status.end_decision()
    assert (found, case.bench.git_calls()[asked:]) == ([], [])
