import json
from collections.abc import Callable
from typing import Any

from harness.shared import gate_status

REPOSITORY = "repository"
CHECKOUT = "checkout"
SESSION_ID = "sessionId"
CURRENT = "current"
OUTDATED_BY = "outdatedBy"
DETAIL = "detail"
SECONDS = "seconds"

STOPPED = "stopped"
VERDICTS = {
    gate_status.VERDICT_RUNNING: "running",
    gate_status.VERDICT_PASSED: "passed",
    gate_status.VERDICT_FAILED: "failed",
    gate_status.VERDICT_DRIFTED: "drifted",
    gate_status.VERDICT_SUPERSEDED: "superseded",
    gate_status.VERDICT_LANDED: "landed",
}
STEP_VERDICTS = {
    gate_status.STEP_PASS: "passed",
    "FAIL": "failed",
    gate_status.STEP_CARRIED: "carried",
    "NOT RUN": "not-run",
    "NOT REACHED": "not-reached",
}
TOO_OLD = "{} ran too long ago"


def verdict(record: dict[str, Any], statuses: gate_status.Statuses) -> str:
    recorded = record[gate_status.FIELD_VERDICT]
    if recorded == gate_status.VERDICT_RUNNING and gate_status.run_is_gone(record, statuses=statuses):
        return STOPPED
    return VERDICTS[recorded]


def step(row: dict[str, Any]) -> dict[str, Any]:
    return {
        gate_status.STEP_NAME: row[gate_status.STEP_NAME],
        gate_status.FIELD_VERDICT: STEP_VERDICTS[row[gate_status.FIELD_VERDICT]],
        DETAIL: row.get(DETAIL) or None,
        SECONDS: row.get(SECONDS),
    }


def outdated_by(found: dict[str, Any]) -> list[str]:
    if gate_status.is_green(found):
        return []
    aged = found[gate_status.FIELD_VOLATILE] if found.get(gate_status.VOLATILE_AGE_HOURS) is not None else []
    return [*(found.get(gate_status.STATUS_CHANGED) or []), *(TOO_OLD.format(name) for name in aged)]


def result(repo: str, workspace: str, checkout: str, statuses: gate_status.Statuses) -> dict[str, Any] | None:
    folder = gate_status.checkout_state_dir(checkout, statuses=statuses)
    record = gate_status.read_record(repo, folder, statuses=statuses)
    if record is None:
        return None
    found = gate_status.status_of_checkout(repo, workspace, checkout, statuses=statuses)
    return {
        REPOSITORY: repo,
        CHECKOUT: checkout,
        SESSION_ID: record.get(gate_status.SESSION),
        gate_status.STARTEDAT: record[gate_status.STARTEDAT],
        gate_status.COMPLETEDAT: record.get(gate_status.COMPLETEDAT),
        gate_status.FIELD_VERDICT: verdict(record, statuses),
        CURRENT: gate_status.is_green(found),
        OUTDATED_BY: outdated_by(found),
        gate_status.FIELD_STEPS: [step(row) for row in record.get(gate_status.FIELD_STEPS) or []],
    }


def report(statuses: gate_status.Statuses, clean: Callable[[object], object]) -> str:
    workspace = statuses.workspace()
    found = [
        result(repo, workspace, checkout, statuses)
        for repo in gate_status.gated_repos(workspace, statuses=statuses)
        for checkout in gate_status.checkouts(repo, workspace, statuses=statuses)
    ]
    return json.dumps(clean([each for each in found if each is not None]))
