import json
import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
ARGUMENTS_START = 1
TEMPLATE_ARGUMENTS = 1
TEMPLATE_USAGE_EXIT = 2

USAGE = "Usage: python harness/entries/triage_settings_template_cli.py <settings.template.json>\n"


def main(argv: list[str]) -> int:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io, file_io
    from harness.entries import live_paths
    from harness.hooks import triage_settings_template
    from harness.shared import exit_codes

    if len(argv) != TEMPLATE_ARGUMENTS:
        console_io.write_error(USAGE)
        return TEMPLATE_USAGE_EXIT
    (named,) = argv
    template = live_paths.cli_path(named)
    problems = triage_settings_template.template_problems(json.loads(file_io.read_text(template)))
    console_io.write_out(triage_settings_template.report(problems))
    return exit_codes.FAILED if problems else exit_codes.SUCCEEDED


if __name__ == RUN_NAME:
    sys.exit(main(sys.argv[ARGUMENTS_START:]))
