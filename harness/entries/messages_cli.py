import functools
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io, file_io, module_io
from harness.entries import live_paths
from harness.shared import harness_root, messages, session_home, text_lines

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
    return 0


def current(path: str) -> int:
    confined = in_clone(path)
    shipped = file_io.read_text(confined) if file_io.is_file(confined) else None
    found = messages.export_problems(shipped, exported(), path)
    console_io.write_out("".join(problem + text_lines.LINE_END for problem in found))
    console_io.write_out(VERDICT.format(FAILED if found else PASSED))
    return 1 if found else 0


def check(named: str | None) -> int:
    path = named or messages.override_path(os.environ, functools.partial(session_home.workspace_root, os.environ))
    text = file_io.read_text(live_paths.confined(path)) if path else None
    found = messages.check(text, hook_modules())
    console_io.write_out("".join(problem + text_lines.LINE_END for problem in found))
    console_io.write_out(VERDICT.format(FAILED if found else PASSED))
    return 1 if found else 0


def main(arguments: list[str]) -> int:
    try:
        if len(arguments) == 2 and arguments[0] == EXPORT:
            return export(arguments[1])
        if len(arguments) == 2 and arguments[0] == CURRENT:
            return current(arguments[1])
        if arguments[:1] == [CHECK] and len(arguments) <= 2:
            return check(arguments[1] if len(arguments) == 2 else None)
    except ValueError as refusal:
        console_io.write_error(str(refusal) + text_lines.LINE_END)
        return USAGE_EXIT
    console_io.write_error(USAGE)
    return USAGE_EXIT


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
