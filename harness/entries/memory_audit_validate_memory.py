import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args
from harness.skills.memory_audit import validate_memory


def main(arguments: list[str]) -> int:
    command = validate_memory.parser()
    options = command.parse_args(arguments)
    memory_dir = live_paths.argument(command, getattr(options, validate_memory.MEMORY_ARGUMENT))
    code, lines = validate_memory.run(memory_dir, file_io)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
