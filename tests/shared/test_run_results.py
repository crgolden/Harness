import json
import os
from typing import Any

import pytest

from harness.shared import exit_codes, gate_status, run_results, workspace_names
from harness.testing import generated
from tests import picks
from tests.shared.gate_status_bench import Bench
from tests.words import word


def gated(bench: Bench) -> str:
    checkout = bench.checkout()
    bench.files.write_text(os.path.join(checkout, workspace_names.GATE_PS1), word())
    bench.settings([])
    return checkout


def record_of(bench: Bench, checkout: str, verdict: str, **fields: Any) -> dict[str, Any]:
    record = {
        gate_status.FIELD_VERDICT: verdict,
        gate_status.STARTEDAT: bench.at(bench.moment),
        gate_status.REPOPATH: checkout,
        gate_status.MACHINE: bench.machine,
        **fields,
    }
    bench.record(os.path.basename(checkout), checkout, record)
    return record


def reported(bench: Bench) -> list[dict[str, Any]]:
    return list(json.loads(run_results.report(bench.statuses, lambda found: found)))


def tree_now(bench: Bench, checkout: str, tree: str) -> None:
    bench.route(checkout, gate_status.WRITE_TREE, (exit_codes.SUCCEEDED, tree))
    bench.route(checkout, (gate_status.REV_PARSE, gate_status.HEAD), (exit_codes.SUCCEEDED, generated.hex_token()))


def test_must_report_a_green_whose_tree_is_unchanged_as_current() -> None:
    bench = Bench()
    checkout, tree, session = gated(bench), generated.hex_token(), generated.session_id()
    tree_now(bench, checkout, tree)
    fields = {gate_status.FIELD_TREE: tree, gate_status.SESSION: session}
    record = record_of(bench, checkout, gate_status.VERDICT_PASSED, **fields)
    assert reported(bench) == [
        {
            run_results.REPOSITORY: os.path.basename(checkout),
            run_results.CHECKOUT: checkout,
            run_results.SESSION_ID: session,
            gate_status.STARTEDAT: record[gate_status.STARTEDAT],
            gate_status.COMPLETEDAT: None,
            gate_status.FIELD_VERDICT: run_results.VERDICTS[gate_status.VERDICT_PASSED],
            run_results.CURRENT: True,
            run_results.OUTDATED_BY: [],
            gate_status.FIELD_STEPS: [],
        }
    ]


def test_must_name_what_changed_since_a_green() -> None:
    bench = Bench()
    checkout, gated_tree, tree, changed = gated(bench), generated.hex_token(), generated.hex_token(), word()
    tree_now(bench, checkout, tree)
    bench.route(checkout, (*gate_status.DIFF_NAMES, gated_tree, tree), (exit_codes.SUCCEEDED, changed))
    record_of(bench, checkout, gate_status.VERDICT_PASSED, **{gate_status.FIELD_TREE: gated_tree})
    found = picks.first(reported(bench))
    assert (found[run_results.CURRENT], found[run_results.OUTDATED_BY]) == (False, [changed])


def test_must_name_the_steps_whose_result_went_stale_with_time() -> None:
    bench = Bench()
    checkout, tree, aged = gated(bench), generated.hex_token(), word()
    tree_now(bench, checkout, tree)
    fields = {
        gate_status.FIELD_TREE: tree,
        gate_status.COMPLETEDAT: bench.at(bench.moment - gate_status.VOLATILE_MAX_AGE - gate_status.VOLATILE_MAX_AGE),
        gate_status.FIELD_VOLATILE: [aged],
    }
    record_of(bench, checkout, gate_status.VERDICT_PASSED, **fields)
    assert picks.first(reported(bench))[run_results.OUTDATED_BY] == [run_results.TOO_OLD.format(aged)]


def test_must_report_a_run_whose_process_ended_as_stopped() -> None:
    bench = Bench()
    checkout = gated(bench)
    record_of(bench, checkout, gate_status.VERDICT_RUNNING, **{gate_status.PID: generated.number()})
    assert picks.first(reported(bench))[gate_status.FIELD_VERDICT] == run_results.STOPPED


@pytest.mark.parametrize("recorded", list(run_results.STEP_VERDICTS))
def test_must_carry_each_steps_verdict_detail_and_seconds(recorded: str) -> None:
    name, detail, seconds = word(), word(), generated.number()
    row = {
        gate_status.STEP_NAME: name,
        gate_status.FIELD_VERDICT: recorded,
        run_results.DETAIL: detail,
        run_results.SECONDS: seconds,
    }
    assert run_results.step(row) == {**row, gate_status.FIELD_VERDICT: run_results.STEP_VERDICTS[recorded]}


def test_must_print_only_what_was_cleaned() -> None:
    bench, cleaned = Bench(), word()
    gated(bench)
    assert json.loads(run_results.report(bench.statuses, lambda _: cleaned)) == cleaned


def test_control_a_checkout_with_no_record_is_not_reported() -> None:
    bench = Bench()
    gated(bench)
    assert reported(bench) == []
