import sys

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import artifact_call_log


def main(paths: list[str]) -> int:
    code, lines = artifact_call_log.run_backfill(paths, artifact_call_log.process_log(live_adapters.live()))
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
