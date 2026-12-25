import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
ARGUMENTS_START = 1


def main(argv: list[str]) -> int:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    import time

    from harness.adapters import console_io, file_io, pipe_io, process_io
    from harness.shared import probe_client, text_lines

    created = process_io.process_status(os.getpid()).created
    runtime = probe_client.Runtime(
        environment=dict(os.environ),
        directory=file_io.cwd(),
        temp_folder=file_io.temp_dir(),
        age=lambda: probe_client.age_of(created, time.time()),
        clock=time.monotonic,
        pause=time.sleep,
        is_file=file_io.is_file,
        read_bytes=file_io.read_bytes,
        has_pipe_folder=pipe_io.has_folder(),
        wait_for=pipe_io.wait_for,
        open_pipe=pipe_io.open_pipe,
        owned=pipe_io.owned_by_this_account,
        start=lambda arguments, folder: process_io.start_detached(arguments, cwd=folder),
        run_attached=lambda arguments, folder: process_io.run_attached(arguments, cwd=folder),
        write=lambda line: console_io.write_out_now(line + text_lines.LINE_END),
    )
    console_io.use_utf8_output()
    return probe_client.probed(argv, runtime)


if __name__ == RUN_NAME:
    sys.exit(main(sys.argv[ARGUMENTS_START:]))
