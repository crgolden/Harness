from collections.abc import Iterator

import pytest

from harness.adapters import file_io, pipe_io
from harness.shared import env_names
from harness.testing import generated
from integration.pipe_server import PipeServer


def pipe_name() -> str:
    return generated.lowercase_token() + generated.lowercase_token()


@pytest.fixture(autouse=True)
def pipe_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(env_names.TMPDIR, file_io.temp_dir())


@pytest.fixture
def server() -> Iterator[tuple[str, PipeServer]]:
    name = pipe_name()
    serving = PipeServer(pipe_io.pipe_path(name), generated.lowercase_token().encode())
    serving.thread.start()
    yield name, serving
    serving.close()


def test_must_find_a_listening_pipe_and_exchange_bytes_with_it(server: tuple[str, PipeServer]) -> None:
    name, serving = server
    assert pipe_io.has_folder()
    assert pipe_io.wait_for(name, generated.number())
    sent = generated.lowercase_token().encode()
    with pipe_io.open_pipe(name) as pipe:
        pipe.write(sent)
        serving.thread.join()
        assert (bytes(serving.received), pipe.read(len(serving.reply))) == (sent, serving.reply)


def test_control_a_pipe_nobody_listens_on_is_never_found() -> None:
    assert not pipe_io.wait_for(pipe_name(), generated.number())


def test_must_read_a_pipe_this_account_made_as_its_own(server: tuple[str, PipeServer]) -> None:
    name, serving = server
    pipe_io.wait_for(name, generated.number())
    with pipe_io.open_pipe(name) as pipe:
        assert pipe_io.owned_by_this_account(pipe)
        pipe.write(generated.lowercase_token().encode())
        serving.thread.join()
