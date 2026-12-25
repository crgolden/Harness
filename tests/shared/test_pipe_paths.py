from harness.shared import env_names, os_names, pipe_paths
from harness.testing import generated


def test_must_name_a_windows_pipe_under_the_pipe_namespace() -> None:
    name = generated.lowercase_token()
    assert pipe_paths.pipe_path(name, os_names.WINDOWS, {}) == pipe_paths.WINDOWS_PIPE_PREFIX + name


def test_must_name_a_unix_pipe_as_dotnet_does_under_tmpdir() -> None:
    name, folder = generated.lowercase_token(), pipe_paths.POSIX_SEPARATOR + generated.lowercase_token()
    expected = folder + pipe_paths.POSIX_SEPARATOR + pipe_paths.DOTNET_SOCKET_PREFIX + name
    assert pipe_paths.pipe_path(name, generated.lowercase_token(), {env_names.TMPDIR: folder}) == expected


def test_control_a_tmpdir_ending_in_a_separator_gains_no_second_one() -> None:
    name = generated.lowercase_token()
    folder = pipe_paths.POSIX_SEPARATOR + generated.lowercase_token() + pipe_paths.POSIX_SEPARATOR
    expected = folder + pipe_paths.DOTNET_SOCKET_PREFIX + name
    assert pipe_paths.pipe_path(name, generated.lowercase_token(), {env_names.TMPDIR: folder}) == expected


def test_must_have_no_unix_pipe_folder_with_no_tmpdir() -> None:
    assert not pipe_paths.has_folder(generated.lowercase_token(), {})


def test_control_a_named_tmpdir_is_a_unix_pipe_folder() -> None:
    environ = {env_names.TMPDIR: generated.lowercase_token()}
    assert pipe_paths.has_folder(generated.lowercase_token(), environ)


def test_control_a_windows_pipe_needs_no_tmpdir() -> None:
    assert pipe_paths.has_folder(os_names.WINDOWS, {})


def test_must_take_a_rooted_unix_pipe_name_as_its_path() -> None:
    name = pipe_paths.POSIX_SEPARATOR + generated.lowercase_token()
    assert (
        pipe_paths.pipe_path(name, generated.lowercase_token(), {env_names.TMPDIR: generated.lowercase_token()}) == name
    )


def test_must_read_the_user_id_from_peer_credentials() -> None:
    pid, uid, gid = generated.number(), generated.number(), generated.number()
    assert pipe_paths.peer_uid(pipe_paths.PEER_CREDENTIALS.pack(pid, uid, gid)) == uid
