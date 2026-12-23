import sys

from harness.adapters import console_io, file_io
from harness.entries import live_adapters, live_paths
from harness.hooks import artifact_check
from harness.shared import python_args
from harness.skills.artifact_usage import artifact_usage
from harness.transcripts import handle


def refusal(tool: str, tool_input: object) -> str | None:
    decision, reason = artifact_check.evaluate(tool, tool_input, transcript=handle.EMPTY, page=live_adapters.live())
    return reason if decision == artifact_check.DENY else None


def main(arguments: list[str]) -> int:
    command = artifact_usage.parser()
    options = command.parse_args(arguments)
    check = artifact_usage.Check(live_paths.argument(command, options.input), options.tool)
    code, lines = artifact_usage.run(check, file_io, refusal)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
