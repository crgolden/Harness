import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
ARGUMENTS_START = 1
WRITE = "--write"
CHECK = "--check"
USAGE = "usage: plugin_hooks_cli.py --check | --write\n"
USAGE_EXIT = 2


def main(arguments: list[str]) -> int:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io, file_io
    from harness.shared import exit_codes, harness_root, plugin_hooks, text_lines

    path = harness_root.PLUGIN_HOOKS
    if arguments == [WRITE]:
        file_io.write_text(path, plugin_hooks.text())
        return exit_codes.SUCCEEDED
    if arguments == [CHECK]:
        found = plugin_hooks.problems(harness_root.ROOT, path, harness_root.PLUGIN_MANIFEST, file_io)
        lines = found or [plugin_hooks.CURRENT.format(path=path)]
        console_io.write_out(text_lines.LINE_END.join(lines) + text_lines.LINE_END)
        return exit_codes.FAILED if found else exit_codes.SUCCEEDED
    console_io.write_error(USAGE)
    return USAGE_EXIT


if __name__ == RUN_NAME:
    sys.exit(main(sys.argv[ARGUMENTS_START:]))
