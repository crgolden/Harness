import contextlib
import dataclasses
import hashlib
import os
from collections.abc import Callable, Iterator
from typing import BinaryIO, Protocol

from harness import ports
from harness.shared import claude_code_protocol, text_lines

type Select = Callable[[bytes, int], None]

CHECK_BYTES = 4096
CHUNK_BYTES = 8 * 1024 * 1024
LF = b"\n"
LF_LENGTH = len(LF)
DATA_START = 0
NO_BYTES = 0


@dataclasses.dataclass(frozen=True)
class PlacedLine:
    start: int
    end: int
    raw: bytes

    @property
    def complete(self) -> bool:
        return self.raw.endswith(LF)


def placed_lines(path: str, start: int, files: ports.ByteLines) -> Iterator[PlacedLine]:
    offset = start
    for raw in files.byte_lines_from(path, start):
        yield PlacedLine(offset, offset + len(raw), raw)
        offset += len(raw)


def kept_end(data: bytes) -> int:
    return data.rfind(LF) + LF_LENGTH


def transcript_identity(path: str, files: ports.RealPaths) -> str:
    return os.path.normcase(os.path.abspath(files.real_path(path)))


def session_transcript(path: str) -> str | None:
    folder = os.path.dirname(os.path.abspath(path))
    if os.path.basename(folder).lower() != claude_code_protocol.SUBAGENTS:
        return None
    return os.path.dirname(folder) + os.path.splitext(path)[1]


def fingerprint(handle: BinaryIO, start: int, length: int) -> str | None:
    if start < text_lines.FILE_START or length <= NO_BYTES:
        return None
    handle.seek(start)
    return hashlib.sha256(handle.read(length)).hexdigest()


def head_print(handle: BinaryIO, reached: int) -> str | None:
    return fingerprint(handle, text_lines.FILE_START, min(CHECK_BYTES, reached))


def window_start(end: int, window: int) -> int:
    return max(text_lines.FILE_START, end - window)


class RangeReads(Protocol):
    def read_byte_range(self, path: str, begin: int, end: int) -> bytes: ...


def window_before(path: str, end: int, window: int, files: RangeReads) -> tuple[int, bytes]:
    start = window_start(end, window)
    return start, files.read_byte_range(path, start, end)


def tail_print(handle: BinaryIO, reached: int) -> str | None:
    start = window_start(reached, CHECK_BYTES)
    return fingerprint(handle, start, reached - start)


def still_holds(reached: int, head: str | None, tail: str | None, handle: BinaryIO) -> bool:
    return head == head_print(handle, reached) and tail == tail_print(handle, reached)


def no_progress(_position: int) -> None:
    return None


def scan(
    handle: BinaryIO,
    start: int,
    select: Select,
    chunk_bytes: int = CHUNK_BYTES,
    progress: Callable[[int], None] = no_progress,
) -> bytes | None:
    handle.seek(start)
    position = start
    carry: bytes | None = None
    while chunk := handle.read(chunk_bytes):
        data = chunk if carry is None else carry + chunk
        end = kept_end(data)
        cursor = DATA_START
        while cursor < end:
            line_end = data.index(LF, cursor) + LF_LENGTH
            select(data[cursor:line_end], position + cursor)
            cursor = line_end
        position += end
        carry = data[end:]
        progress(position)
    return carry


@contextlib.contextmanager
def opened_file(path: str, files: ports.OpenedFiles) -> Iterator[BinaryIO]:
    with files.opened(path) as opened:
        yield opened
