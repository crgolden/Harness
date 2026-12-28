import os
from typing import Final

from harness.shared import os_names

APPEND_TEXT: Final = "a"
FILE_APPEND_DATA = 4
SHARE_EVERY_ACCESS = 7
NO_SECURITY_ATTRIBUTES = 0
OPEN_ALWAYS = 4
NO_FLAGS = 0
NO_TEMPLATE = 0
READ_WRITE_EVERYONE = 0o666


def append_only(path: str, flags: int) -> int:
    if not os_names.ON_WINDOWS:
        return os.open(path, flags, READ_WRITE_EVERYONE)
    import _winapi
    import msvcrt

    handle = _winapi.CreateFile(
        path,
        FILE_APPEND_DATA,
        SHARE_EVERY_ACCESS,
        NO_SECURITY_ATTRIBUTES,
        OPEN_ALWAYS,
        NO_FLAGS,
        NO_TEMPLATE,
    )
    return msvcrt.open_osfhandle(handle, flags)


def append_text(path: str, text: str, encoding: str, newline: str | None = None) -> None:
    with open(path, APPEND_TEXT, encoding=encoding, newline=newline, opener=append_only) as handle:
        handle.write(text)
