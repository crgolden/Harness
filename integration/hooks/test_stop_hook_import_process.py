import argparse
import concurrent.futures
import os
import subprocess
import sys
import traceback

from harness.hooks import (
    declared_items,
    hook_source_lint,
    invoke_hook_dispatcher,
    merged_branches,
    parking_lot_commits,
    stop_bugged,
    work_product_closure,
)
from harness.shared import env_names, gate_status, harness_root
from harness.testing import import_times

FIRST_USE_MODULES = (
    invoke_hook_dispatcher.INVOKE_GATE_CADENCE_CHECK,
    gate_status.__name__,
    work_product_closure.__name__,
    parking_lot_commits.__name__,
    declared_items.__name__,
    merged_branches.__name__,
    invoke_hook_dispatcher.INVOKE_GOAL_CHECK,
    invoke_hook_dispatcher.GOAL_CLEAR,
    argparse.__name__,
    traceback.__name__,
    concurrent.futures.__name__,
    stop_bugged.__name__,
)


def measured(program: str) -> import_times.Spent:
    unmeasured = {name: value for name, value in os.environ.items() if name != env_names.COVERAGE_PROCESS_CONFIG}
    run = subprocess.run(
        [sys.executable, *import_times.arguments(program)],
        cwd=harness_root.ROOT,
        env=unmeasured,
        capture_output=True,
        text=True,
        check=True,
    )
    return import_times.parsed(run.stderr)


def added_imports(module: str) -> import_times.Spent:
    return import_times.added(measured(import_times.EMPTY_PROGRAM), measured(import_times.importing(module)))


def test_must_not_load_importing_the_stop_hook_loads_no_first_use_module() -> None:
    added = added_imports(hook_source_lint.STOP_CHECK_MODULE)
    assert hook_source_lint.STOP_CHECK_MODULE in added
    assert not set(FIRST_USE_MODULES) & set(added)


def test_control_a_first_use_module_imported_directly_is_seen_by_the_measurement() -> None:
    module = invoke_hook_dispatcher.INVOKE_GATE_CADENCE_CHECK
    assert module in added_imports(module)
