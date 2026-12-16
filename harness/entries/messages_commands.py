import functools
import os
import types

from harness.adapters import console_io, file_io, module_io
from harness.entries import live_paths
from harness.shared import exit_codes, harness_root, messages, session_home, text_lines

FIRST_VALUE = 1
ONE_VALUE = 1

EXPORT = "export"
CHECK = "check"
CURRENT = "current"
USAGE = "usage: messages_cli.py export <file> | current <file> | check [<file>]\n"
USAGE_EXIT = 2
VERDICT = "MESSAGES: {}\n"
PASSED = "PASSED"
FAILED = "FAILED"


def hook_modules() -> list[types.ModuleType]:
    names = messages.module_names(messages.HOOKS_PACKAGE, file_io.list_dir(harness_root.HOOKS))
    return [module_io.imported(name) for name in names]


def exported() -> str:
    return messages.template(messages.registered(hook_modules()), messages.SCHEMA_FILE)


def in_clone(path: str) -> str:
    return live_paths.confined(os.path.join(harness_root.ROOT, path), [harness_root.ROOT])


def export(path: str) -> int:
    file_io.write_text(in_clone(path), exported())
    return exit_codes.SUCCEEDED


def verdict(found: list[str]) -> int:
    for problem in found:
        console_io.write_out(problem + text_lines.LINE_END)
    console_io.write_out(VERDICT.format(FAILED if found else PASSED))
    return exit_codes.FAILED if found else exit_codes.SUCCEEDED


def current(path: str) -> int:
    confined = in_clone(path)
    shipped = file_io.read_text(confined) if file_io.is_file(confined) else None
    return verdict(messages.export_problems(shipped, exported(), path))


def check(named: str | None) -> int:
    path = named or messages.override_path(os.environ, functools.partial(session_home.workspace_root, os.environ))
    text = file_io.read_text(live_paths.confined(path)) if path else None
    return verdict(messages.check(text, hook_modules()))


def run(arguments: list[str]) -> int:
    try:
        command = next(iter(arguments), None)
        values = arguments[FIRST_VALUE:]
        if command == EXPORT and len(values) == ONE_VALUE:
            return export(*values)
        if command == CURRENT and len(values) == ONE_VALUE:
            return current(*values)
        if command == CHECK and len(values) <= ONE_VALUE:
            return check(next(iter(values), None))
    except ValueError as refusal:
        console_io.write_error(str(refusal) + text_lines.LINE_END)
        return USAGE_EXIT
    console_io.write_error(USAGE)
    return USAGE_EXIT
