import functools
import os
from collections.abc import Sequence
from typing import Any

from harness.hooks import gate_cadence_check, gate_turn, parking_lot_commits, session_name_check
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    commit_page,
    gate_status,
    json_fields,
    process_liveness,
    session_home,
    utc_marks,
    workspace_names,
)
from harness.shared.adapter_set import Adapters

NONE_COVERED = 0

type Record = dict[str, Any]


def running(entry: Record, adapters: Adapters) -> bool:
    pid = entry.get(claude_code_protocol.REGISTRY_PID)
    return isinstance(pid, int) and process_liveness.runs(
        adapters.process_status(pid),
        entry.get(claude_code_protocol.REGISTRY_PROC_START),
        process_liveness.written_at(entry.get(claude_code_protocol.REGISTRY_UPDATED_AT)),
    )


def running_sessions(adapters: Adapters) -> list[str]:
    registry = session_name_check.registry_in(adapters.environ)
    return [
        session
        for entry in session_name_check.registry_entries(registry, adapters.files)
        if (session := json_fields.text(entry, claude_code_protocol.REGISTRY_SESSION_ID)) is not None
        and adapters.files.is_file(session_home.declaration_path(session, adapters=adapters))
        and running(entry, adapters)
    ]


def works_in(session: str, checkouts: Sequence[str]) -> str | None:
    return next(
        (checkout for checkout in checkouts if session_home.own_worktree(checkout, session)),
        next(iter(checkouts), None),
    )


def edited_checkouts(workspace: str, adapters: Adapters) -> set[str]:
    commits = parking_lot_commits.process_commits(adapters)
    return {
        os.path.normcase(checkout)
        for session in running_sessions(adapters)
        for repo in parking_lot_commits.items_in_flight(session, commits=commits)
        if (checkout := works_in(session, gate_status.checkouts(repo, workspace, statuses=adapters))) is not None
    }


def newest_message(checkout: str, adapters: Adapters) -> str | None:
    commits = parking_lot_commits.process_commits(adapters)
    newest: Record = {}
    for folder in session_home.all_parking_dirs(adapters=adapters):
        for _, entry in parking_lot_commits.held_messages(os.path.basename(folder), commits=commits):
            held = json_fields.text(entry, parking_lot_commits.CHECKOUT)
            written = json_fields.text(entry, parking_lot_commits.WRITTEN_AT)
            if held is None or written is None or not parking_lot_commits.same_path(held, checkout, commits=commits):
                continue
            if not newest or utc_marks.later(written, json_fields.text(newest, parking_lot_commits.WRITTEN_AT)):
                newest = entry
    if parking_lot_commits.landed_since(checkout, newest.get(parking_lot_commits.WRITTEN_AT), commits=commits):
        return None
    return json_fields.text(newest, claude_code_protocol.MESSAGE)


def covered(checkout: str, files: Sequence[str], adapters: Adapters) -> int:
    if not adapters.files.is_file(os.path.join(checkout, workspace_names.GATE_PS1)):
        return NONE_COVERED
    specs = gate_status.tree_excluded_pathspecs(statuses=adapters)
    return len(
        [name for name in files if name != workspace_names.GATE_PS1 and gate_status.fingerprinted_by(name, specs)]
    )


def queue_entries(adapters: Adapters) -> list[Record]:
    path = os.path.join(claude_temp.gate_slot_root_of(adapters), claude_temp.GATE_QUEUE_RECORD)
    found = gate_turn.read_record(path, adapters.files)
    entries = found if isinstance(found, list) else [found]
    return [entry for entry in entries if isinstance(entry, dict)]


def process_reads(adapters: Adapters) -> commit_page.Reads:
    workspace = session_home.workspace_root(adapters.environ)
    edited = functools.cache(functools.partial(edited_checkouts, workspace, adapters))
    return commit_page.Reads(
        repos=lambda: parking_lot_commits.repos_in(workspace, parking_lot_commits.process_commits(adapters)),
        checkouts=lambda repo: gate_status.checkouts(repo, workspace, statuses=adapters),
        changed=lambda checkout: gate_status.uncommitted(checkout, statuses=adapters),
        git=adapters.git.git,
        status=lambda repo, checkout: gate_status.status_of_checkout(repo, workspace, checkout, statuses=adapters),
        covered=lambda checkout, files: covered(checkout, files, adapters),
        message=lambda checkout: newest_message(checkout, adapters),
        editing=lambda checkout: os.path.normcase(checkout) in edited(),
        slot=lambda: gate_cadence_check.gate_slot_holder(cadence=gate_cadence_check.process_cadence(adapters)),
        queue=lambda: queue_entries(adapters),
        queued_checkout=lambda repo, session: works_in(
            session, gate_status.checkouts(repo, workspace, statuses=adapters)
        ),
    )
