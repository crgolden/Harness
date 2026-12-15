import functools
import sys

from harness.adapters import console_io, file_io
from harness.entries import live_adapters, live_paths
from harness.hooks import operator_words
from harness.shared import python_args
from harness.skills.memory_audit import check_operator_quotes


def main(arguments: list[str]) -> int:
    command = check_operator_quotes.parser()
    options = command.parse_args(arguments)
    memory_dir = live_paths.argument(command, getattr(options, check_operator_quotes.MEMORY_ARGUMENT))
    projects_dir = live_paths.argument(command, getattr(options, check_operator_quotes.PROJECTS_ARGUMENT))
    said = functools.partial(operator_words.operator_texts, words=live_adapters.live())
    code, lines = check_operator_quotes.run(memory_dir, projects_dir, file_io, said)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
