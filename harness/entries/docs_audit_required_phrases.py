import os
import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import gates_checkout, python_args
from harness.skills.docs_audit import required_phrases


def main(arguments: list[str]) -> int:
    command = required_phrases.parser()
    options = command.parse_args(arguments)
    config = live_paths.argument(command, options.config)
    code, lines = required_phrases.run(config, file_io, gates_checkout.root(os.environ))
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
