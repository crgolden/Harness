import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args
from harness.skills.memory_audit import reverse_pass


def main(arguments: list[str]) -> int:
    command = reverse_pass.parser()
    options = command.parse_args(arguments)
    docs_dir = live_paths.argument(command, getattr(options, reverse_pass.DOCS_ARGUMENT))
    indexes = [live_paths.argument(command, index) for index in getattr(options, reverse_pass.INDEX_ARGUMENT)]
    code, lines = reverse_pass.run(docs_dir, indexes, file_io)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
