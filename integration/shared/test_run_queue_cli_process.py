import json
import subprocess
import sys
from pathlib import Path

from harness.adapters import file_io, pipe_io
from harness.entries import run_queue_cli
from harness.shared import env_names, exit_codes, run_queue, text_lines
from harness.testing import generated
from integration.entry_runs import entry_environment
from integration.pipe_server import PipeServer


def test_must_carry_an_action_to_the_named_pipe_and_print_its_answer(tmp_path: Path) -> None:
    name = generated.lowercase_token() + generated.lowercase_token()
    answer = json.dumps(generated.text())
    environ = {
        **entry_environment(str(tmp_path)),
        env_names.TMPDIR: file_io.temp_dir(),
        env_names.HARNESS_RUN_QUEUE_PIPE: name,
    }
    server = PipeServer(pipe_io.pipe_path(name), (answer + text_lines.LINE_END).encode())
    server.thread.start()
    run = subprocess.run(
        [sys.executable, str(run_queue_cli.__file__), run_queue.LIST],
        capture_output=True,
        encoding=text_lines.UTF8,
        env=environ,
        check=False,
    )
    server.thread.join()
    server.close()
    assert (run.returncode, run.stdout.strip()) == (exit_codes.SUCCEEDED, answer), run.stderr
    assert json.loads(server.received)[run_queue.KIND_FIELD] == run_queue.KINDS[run_queue.LIST]
