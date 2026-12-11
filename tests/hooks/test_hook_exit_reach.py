import os
from typing import NamedTuple

from harness.hooks import hook_exit_reach
from harness.shared import workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import quoted, word


class Package(NamedTuple):
    root: str
    name: str
    start: str


def package() -> Package:
    root, name = os.path.join(generated.lowercase_token(), generated.lowercase_token()), generated.lowercase_token()
    return Package(root, name, f"{name}.{generated.lowercase_token()}")


def source(root: str, module: str) -> str:
    return os.path.join(root, *module.split(".")) + workspace_names.PYTHON_SUFFIX


def exiting() -> tuple[str, int]:
    text = f"""import sys


def {generated.lowercase_token()}():
    sys.exit()
"""
    return text, len(text.splitlines())


def test_must_find_an_exit_planted_in_a_module_the_start_imports() -> None:
    root, name, start = package()
    module = generated.lowercase_token()
    helper, (text, line) = f"{name}.{module}", exiting()
    importing = f"""from {name} import {module}
"""
    files = FakeFiles({source(root, start): importing, source(root, helper): text})
    reached = hook_exit_reach.reached_modules(start, root, files)
    helper_file = os.path.relpath(source(root, helper), root).replace(os.sep, "/")
    expected = hook_exit_reach.EXIT_AT.format(file=helper_file, line=line)
    assert hook_exit_reach.in_process_exits(reached, root, files) == [expected]


def test_must_reach_a_module_named_by_a_dotted_string_of_the_package() -> None:
    root, name, start = package()
    named = f"{name}.{generated.lowercase_token()}"
    naming = f"""{generated.uppercase_token()} = {quoted(named)}
"""
    exiting_text, _ = exiting()
    files = FakeFiles({source(root, start): naming, source(root, named): exiting_text})
    assert sorted(hook_exit_reach.reached_modules(start, root, files)) == sorted([start, named])


def test_control_an_exit_under_a_main_guard_is_not_in_process() -> None:
    found = package()
    root, start = found.root, found.start
    guarded = f"""import sys

if __name__ == {quoted(word())}:
    sys.exit()
"""
    files = FakeFiles({source(root, start): guarded})
    reached = hook_exit_reach.reached_modules(start, root, files)
    assert hook_exit_reach.in_process_exits(reached, root, files) == []


def test_control_a_module_outside_the_root_is_never_reached() -> None:
    found = package()
    root, start = found.root, found.start
    outside = f"""import {generated.lowercase_token()}
"""
    files = FakeFiles({source(root, start): outside})
    assert list(hook_exit_reach.reached_modules(start, root, files)) == [start]
