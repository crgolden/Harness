import contextlib
import hashlib
import os
from collections.abc import Callable, Iterator
from typing import Any, BinaryIO

from harness import ports
from harness.shared import text_lines

type Select = Callable[[bytes, int], Any]

CHECK_BYTES = 4096
CHUNK_BYTES = 8 * 1024 * 1024
LF = b"\n"
LF_LENGTH = len(LF)
DATA_START = 0
NO_BYTES = 0


def kept_end(data: bytes) -> int:
    return data.rfind(LF) + LF_LENGTH


def transcript_identity(path: str, files: ports.RealPaths) -> str:
    return os.path.normcase(os.path.abspath(files.real_path(path)))


def size_now(handle: BinaryIO) -> int:
    resume = handle.tell()
    end = handle.seek(text_lines.FILE_START, os.SEEK_END)
    handle.seek(resume)
    return end


def fingerprint(handle: BinaryIO, start: int, length: int) -> str | None:
    if start < text_lines.FILE_START or length <= NO_BYTES:
        return None
    handle.seek(start)
    return hashlib.sha256(handle.read(length)).hexdigest()


def head_print(handle: BinaryIO, reached: int) -> str | None:
    return fingerprint(handle, text_lines.FILE_START, min(CHECK_BYTES, reached))


def tail_print(handle: BinaryIO, reached: int) -> str | None:
    tail_start = max(text_lines.FILE_START, reached - CHECK_BYTES)
    return fingerprint(handle, tail_start, reached - tail_start)


def still_holds(reached: int, head: str | None, tail: str | None, handle: BinaryIO, size: int) -> bool:
    return reached <= size and head == head_print(handle, reached) and tail == tail_print(handle, reached)


def no_progress(_position: int) -> None:
    return None


def scan(
    handle: BinaryIO,
    start: int,
    select: Select,
    chunk_bytes: int = CHUNK_BYTES,
    progress: Callable[[int], None] = no_progress,
) -> tuple[list[Any], int]:
    handle.seek(start)
    entries: list[Any] = []
    position = start
    carry: bytes | None = None
    while chunk := handle.read(chunk_bytes):
        data = chunk if carry is None else carry + chunk
        end = kept_end(data)
        cursor = DATA_START
        while cursor < end:
            line_end = data.index(LF, cursor) + LF_LENGTH
            entry = select(data[cursor:line_end], position + cursor)
            if entry is not None:
                entries.append(entry)
            cursor = line_end
        position += end
        carry = data[end:]
        progress(position)
    return entries, position


@contextlib.contextmanager
def opened_file(path: str, files: ports.OpenedFiles) -> Iterator[tuple[BinaryIO, int, int]]:
    with files.opened(path) as opened:
        yield opened


def byte_range(path: str, begin: int, end: int, files: ports.OpenedFiles) -> bytes:
    with opened_file(path, files) as (handle, _, _):
        handle.seek(begin)
        return handle.read(end - begin)
