import os
from collections.abc import Mapping
from typing import Any, Protocol

from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import handle, session, store
from tests import words
from tests.fakes import FakeFiles

READS_UNTIL_KEPT = store.PREVIOUS + store.NEWEST


def transcript_name(stem: str | None = None) -> str:
    return (stem or generated.session_id()) + session._TRANSCRIPT_SUFFIX


def project_folder() -> str:
    return words.folder(words.word(), protocol.PROJECTS_FOLDER, words.word())


def placed(folder: str, session_id: str | None = None) -> handle.Session:
    return handle.named(os.path.join(folder, transcript_name(session_id)))


def misnamed(folder: str, suffix: str) -> handle.Session:
    return handle.named(os.path.join(folder, generated.file_name(suffix)))


def written(files: FakeFiles, folder: str, text: str, session_id: str | None = None) -> handle.Session:
    transcript = placed(folder, session_id)
    files.write_text(session._file_of(transcript), text)
    return transcript


def subagent(transcript: handle.Session, stem: str | None = None) -> handle.Session:
    return placed(session._subagents_folder(transcript), stem)


def write_beside_subagents(files: FakeFiles, transcript: handle.Session, name: str, text: str) -> None:
    files.write_text(os.path.join(session._subagents_folder(transcript), name), text)


class ByteWrites(Protocol):
    def write_bytes(self, path: str, data: bytes) -> None: ...


def write_bytes(files: ByteWrites, transcript: handle.Session, data: bytes) -> handle.Session:
    files.write_bytes(session._file_of(transcript), data)
    return transcript


def write_text(files: FakeFiles, transcript: handle.Session, text: str) -> handle.Session:
    files.write_text(session._file_of(transcript), text)
    return transcript


def append_text(files: FakeFiles, transcript: handle.Session, text: str) -> handle.Session:
    files.append_text(session._file_of(transcript), text)
    return transcript


def read_bytes(files: FakeFiles, transcript: handle.Session) -> bytes:
    return files.read_bytes(session._file_of(transcript))


def size(files: FakeFiles, transcript: handle.Session) -> int:
    return files.size(session._file_of(transcript))


def remove(files: FakeFiles, transcript: handle.Session) -> None:
    files.remove(session._file_of(transcript))


def stamp(files: FakeFiles, transcript: handle.Session, modified: float) -> handle.Session:
    files.stamps[session._file_of(transcript)] = modified
    return transcript


def present(files: FakeFiles, transcript: handle.Session) -> bool:
    path = session._path_of(transcript)
    return path is not None and files.is_file(path)


def carrying(transcript: handle.Session, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return {**(payload or {}), handle._TRANSCRIPT_PATH: session._path_of(transcript)}


def without(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key != handle._TRANSCRIPT_PATH}


def cli_path(transcript: handle.Session) -> str:
    return session._file_of(transcript)


def store_of(adapters: Adapters, transcript: handle.Session) -> str:
    return store.store_file(store.process_transcripts(adapters).root, cli_path(transcript), adapters.files)
