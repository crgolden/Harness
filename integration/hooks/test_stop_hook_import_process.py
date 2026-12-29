import argparse
import concurrent.futures
import ctypes
import dataclasses
import inspect
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import traceback
import zipfile
from pathlib import Path

import pytest

from harness.adapters import file_io
from harness.entries import hook_dispatcher, stop_hook
from harness.hooks import (
    declared_items,
    hook_source_lint,
    invoke_hook_dispatcher,
    merged_branches,
    parking_lot_commits,
    session_start,
    stop_bugged,
    work_product_closure,
)
from harness.shared import env_names, gate_status, harness_root, python_args
from harness.testing import generated, import_times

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
FIRST_USE_LIBRARIES = tuple(
    library.__name__ for library in (ctypes, shutil, socket, tempfile, zipfile, concurrent.futures)
)
RECORD_LIBRARIES = (dataclasses.__name__, inspect.__name__)
ORDINARY_USE = """import sys
from harness.adapters import file_io
folder = file_io.long_name(sys.argv[{folder}])
with file_io.exclusive(sys.argv[{locked}]):
    file_io.write_temp_bytes(folder, file_io.LOCK_SUFFIX, sys.argv[{locked}].encode())
""".format(folder=python_args.ARGUMENTS_START, locked=python_args.ARGUMENTS_START + 1)


def measured(program: str, *arguments: str) -> import_times.Spent:
    unmeasured = {name: value for name, value in os.environ.items() if name != env_names.COVERAGE_PROCESS_CONFIG}
    run = subprocess.run(
        [sys.executable, *import_times.arguments(program), *arguments],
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


@pytest.mark.parametrize("entry", [hook_dispatcher.__name__, stop_hook.__name__])
def test_must_not_load_a_library_most_calls_never_use_with_a_hook_entry(entry: str) -> None:
    added = added_imports(entry)
    assert entry in added
    assert not set(FIRST_USE_LIBRARIES) & set(added)


@pytest.mark.parametrize(
    "module",
    [
        hook_dispatcher.__name__,
        stop_hook.__name__,
        invoke_hook_dispatcher.INVOKE_GATE_CADENCE_CHECK,
        gate_status.__name__,
        work_product_closure.__name__,
        parking_lot_commits.__name__,
        session_start.__name__,
    ],
)
def test_must_not_load_a_library_that_builds_records_with_any_hook_module(module: str) -> None:
    added = added_imports(module)
    assert module in added
    assert not set(RECORD_LIBRARIES) & set(added)


def test_must_not_load_a_library_to_name_a_folder_take_a_free_lock_or_write_a_file(tmp_path: Path) -> None:
    folder, locked = str(tmp_path), str(tmp_path / generated.lowercase_token())
    used = measured(ORDINARY_USE, folder, locked)
    assert file_io.__name__ in used
    assert not set(FIRST_USE_LIBRARIES) & set(used)


def test_control_a_first_use_module_imported_directly_is_seen_by_the_measurement() -> None:
    module = invoke_hook_dispatcher.INVOKE_GATE_CADENCE_CHECK
    assert module in added_imports(module)
