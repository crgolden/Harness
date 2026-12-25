import struct
from collections.abc import Mapping

from harness.shared import env_names, os_names

WINDOWS_PIPE_PREFIX = "\\\\.\\pipe\\"
DOTNET_SOCKET_PREFIX = "CoreFxPipe_"
POSIX_SEPARATOR = "/"
PEER_CREDENTIALS = struct.Struct("3i")
PEER_UID_FIELD = 1


def has_folder(platform: str, environ: Mapping[str, str]) -> bool:
    return platform == os_names.WINDOWS or bool(environ.get(env_names.TMPDIR))


def temp_folder(environ: Mapping[str, str]) -> str:
    named = environ[env_names.TMPDIR]
    return named if named.endswith(POSIX_SEPARATOR) else named + POSIX_SEPARATOR


def pipe_path(name: str, platform: str, environ: Mapping[str, str]) -> str:
    if platform == os_names.WINDOWS:
        return WINDOWS_PIPE_PREFIX + name
    if name.startswith(POSIX_SEPARATOR):
        return name
    return temp_folder(environ) + DOTNET_SOCKET_PREFIX + name


def peer_uid(credentials: bytes) -> int:
    return int(PEER_CREDENTIALS.unpack(credentials)[PEER_UID_FIELD])
