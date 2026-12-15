import functools
import os
import sys
import time

from harness.adapters import console_io, cosmic_ray_io, file_io, process_io
from harness.entries import live_adapters
from harness.shared import claude_temp, harness_root, mutation_run, python_args


def scratch(prefix: str) -> str:
    return file_io.make_temp_dir(prefix, claude_temp.scratch_dir_of(live_adapters.live()))


def main(arguments: list[str]) -> int:
    bench = mutation_run.Bench(
        harness_root.ROOT,
        sys.executable,
        os.environ,
        file_io,
        process_io,
        cosmic_ray_io,
        time.perf_counter,
        scratch,
        functools.partial(claude_temp.remove_fixture_tree_with, files=file_io),
    )
    code, lines = mutation_run.run(arguments, bench)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
