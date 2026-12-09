import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.hooks import triage_settings_template

USAGE = "Usage: python harness/entries/triage_settings_template_cli.py <settings.template.json>\n"


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        console_io.write_error(USAGE)
        return 2
    template = live_paths.cli_path(argv[0])
    problems = triage_settings_template.template_problems(json.loads(file_io.read_text(template)))
    console_io.write_out(triage_settings_template.report(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
