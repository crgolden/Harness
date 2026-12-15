import sys

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import artifact_call_log
from harness.shared import python_args


def main(paths: list[str]) -> int:
    code, lines = artifact_call_log.run_backfill(paths, artifact_call_log.process_log(live_adapters.live()))
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
