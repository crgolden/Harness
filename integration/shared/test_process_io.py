import os
import subprocess
import sys
from pathlib import Path

import pytest

from harness.adapters import file_io, process_io
from harness.shared import env_names, exit_codes, git_args, python_args, recover_claude_files, text_lines
from harness.testing import generated

PRINT_TEXT = """\
print({text!r})
"""
ECHO_INPUT = """\
import sys
print(sys.stdin.read())
"""
PRINT_FOLDER = """\
import os
print(os.getcwd())
"""
WRITE_MARKER = """\
open({name!r}, {mode!r}).close()
"""
KEEP_INPUT = """\
import sys
with open({name!r}, {mode!r}) as kept:
    kept.write(sys.stdin.read())
"""
WAIT_FOR_INPUT = """\
import sys
sys.stdin.read()
"""
DO_NOTHING = """\
pass
"""


@pytest.fixture
def directory(tmp_path: Path) -> str:
    return str(tmp_path)


def printed(done: process_io.ProcessRun) -> str | None:
    return None if done.stdout is None else done.stdout.rstrip()


def test_must_read_output_outside_the_console_code_page_whole() -> None:
    text = f"✅ {generated.lowercase_token()} ❌"
    environment = {**os.environ, env_names.PYTHONIOENCODING: text_lines.UTF8}
    done = process_io.run([sys.executable, python_args.INLINE_OPTION, PRINT_TEXT.format(text=text)], env=environment)
    assert (done.returncode, printed(done)) == (exit_codes.SUCCEEDED, text)


def test_must_hand_input_text_to_the_process() -> None:
    text = generated.lowercase_token()
    done = process_io.run([sys.executable, python_args.INLINE_OPTION, ECHO_INPUT], input_text=text)
    assert printed(done) == text


def test_must_run_in_the_folder_named(directory: str) -> None:
    done = process_io.run([sys.executable, python_args.INLINE_OPTION, PRINT_FOLDER], cwd=directory)
    assert done.stdout is not None
    assert os.path.normcase(file_io.real_path(done.stdout.rstrip())) == os.path.normcase(file_io.real_path(directory))


def test_must_return_a_program_that_cannot_start_with_no_exit_code(directory: str) -> None:
    done = process_io.run([os.path.join(directory, generated.file_name(generated.extension()))])
    assert (done.returncode, bool(done.stderr)) == (None, True)


def test_must_start_a_detached_process_in_the_folder_named(directory: str) -> None:
    marker = generated.file_name(generated.extension())
    script = WRITE_MARKER.format(name=marker, mode=file_io.WRITE_TEXT)
    started = process_io.start_detached([sys.executable, python_args.INLINE_OPTION, script], cwd=directory)
    assert started is not None
    assert started.wait() == exit_codes.SUCCEEDED
    assert file_io.is_file(os.path.join(directory, marker))


def test_must_hand_input_text_to_a_detached_process(directory: str) -> None:
    marker, text = generated.file_name(generated.extension()), generated.lowercase_token()
    script = KEEP_INPUT.format(name=marker, mode=file_io.WRITE_TEXT)
    command = [sys.executable, python_args.INLINE_OPTION, script]
    started = process_io.start_detached(command, cwd=directory, input_text=text)
    assert started is not None
    assert started.wait() == exit_codes.SUCCEEDED
    assert file_io.read_text(os.path.join(directory, marker)) == text


def test_must_end_a_running_process(directory: str) -> None:
    command = [sys.executable, python_args.INLINE_OPTION, WAIT_FOR_INPUT]
    with subprocess.Popen(command, cwd=directory, stdin=subprocess.PIPE) as started:
        failure = process_io.end_tree(started.pid)
        started.wait()
    assert (failure, process_io.process_status(started.pid).active) == (None, False)


def test_control_ending_a_process_that_is_gone_says_so(directory: str) -> None:
    started = process_io.start_detached([sys.executable, python_args.INLINE_OPTION, DO_NOTHING], cwd=directory)
    assert started is not None
    started.wait()
    assert process_io.end_tree(started.pid)


def test_must_return_a_detached_program_that_cannot_start_with_no_process(directory: str) -> None:
    assert (
        process_io.start_detached([os.path.join(directory, generated.file_name(generated.extension()))], cwd=directory)
        is None
    )


def test_must_read_a_running_process_as_opened_and_active_with_its_start() -> None:
    status = process_io.process_status(os.getpid())
    assert (status.opened, status.active, (status.created, status.began) == (None, None)) == (True, True, False)


def test_must_name_this_machine_in_the_environment() -> None:
    assert process_io.environment().get(env_names.COMPUTERNAME)


def test_control_a_process_that_exited_reads_as_not_active(directory: str) -> None:
    started = process_io.start_detached([sys.executable, python_args.INLINE_OPTION, DO_NOTHING], cwd=directory)
    assert started is not None
    started.wait()
    assert process_io.process_status(started.pid).active is False


def test_must_run_git_with_its_prompt_off(directory: str) -> None:
    done = process_io.git(directory, git_args.INIT, git_args.QUIET)
    environment = process_io.git_environment()
    assert (done.returncode, environment.get(process_io.GIT_TERMINAL_PROMPT)) == (
        exit_codes.SUCCEEDED,
        process_io.PROMPT_OFF,
    )


def test_must_read_the_same_repository_directly_as_through_the_git_on_the_path(directory: str) -> None:
    process_io.git(directory, git_args.INIT, git_args.QUIET)
    asked = (git_args.CHECKOUT_OPTION, directory, git_args.CONFIG, recover_claude_files.LIST_OPTION)
    arguments = [git_args.GIT, *asked]
    through_path = subprocess.run(arguments, capture_output=True, text=True, encoding=text_lines.UTF8, check=True)
    done = process_io.run(arguments)
    assert (bool(done.stdout), done.stdout) == (True, through_path.stdout)


def test_must_return_a_byte_call_unchanged(directory: str) -> None:
    process_io.git(directory, git_args.INIT, git_args.QUIET)
    data = generated.lowercase_token().encode()
    done = process_io.git_bytes(directory, [git_args.HASH_OBJECT, git_args.FROM_STDIN], data)
    again = process_io.git_bytes(directory, [git_args.HASH_OBJECT, git_args.FROM_STDIN], data)
    assert (done.returncode, bool(done.stdout), done.stdout) == (exit_codes.SUCCEEDED, True, again.stdout)
