import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from harness import ports
from harness.shared import artifact_db_calls, env_names, messages, tool_work
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters
from harness.shared.safe_names import safe_name
from harness.transcripts import handle, session

SESSIONID = "sessionId"

OWN_ROW_ACTIONS = (protocol.ARTIFACT_SET, protocol.ARTIFACT_UPDATE)
READ_ACTIONS = (protocol.ARTIFACT_GET, protocol.ARTIFACT_LIST, protocol.ARTIFACT_QUERY)
DATA_READ_ACTIONS = (*READ_ACTIONS, protocol.ARTIFACT_PROFILES)
ARTIFACT_READ_ACTIONS = (
    protocol.READ_ACTION,
    protocol.ARTIFACT_LIST,
    protocol.OPEN_ACTION,
    protocol.QUICKSTART_ACTION,
)
REGISTERED_SUFFIX = ".registered"
CONSENTED_SUFFIX = ".consented"
UNKNOWN_MACHINE = "unknown"
UNREGISTERED = messages.Message(
    "coordination.UNREGISTERED",
    "this session is not registered on the coordination board. Write your row now: db_write, slug {url}, op set, "
    "path {collection}/{session}, inline data with sessionId {session} (required; never a session "
    "name, which is neither unique nor stable), plus machine {machine}, goal (the goal in force verbatim, or none "
    "pinned yet) and lastSeen (from a bare Get-Date -AsUTC -Format o). It counts in any turn; the coordination "
    "skill has the rest.",
)
UNCONSENTED = messages.Message(
    "coordination.UNCONSENTED",
    "the operator has not yet allowed this session's artifact writes. Update your row now (db_write, slug {url}, "
    "op update, path {collection}/{session}, inline data with lastSeen from a bare Get-Date -AsUTC "
    "-Format o, pinned with ifVersion), so the operator approves artifact writes at session start rather than the "
    "first time an unattended turn writes one. The write counts in any turn once its result records it accepted; "
    "reads (Read, Grep, Glob) run meanwhile.",
)


class BoardFiles(ports.FileChecks, Protocol):
    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


@dataclass(frozen=True)
class Board:
    files: BoardFiles
    row_writes: Callable[[handle.Session, session.DocKey], list[session.ToolCall]]
    calls: Callable[[handle.Session, Sequence[str], session.CallWindow], list[session.ToolCall]]
    unprompted: Callable[[handle.Session, session.TranscriptOrder], bool]
    machine: str
    url: str | None


def config(board: Board) -> tuple[str | None, str]:
    return board.url, protocol.SESSIONS_FOLDER


def in_force(board: Board) -> bool:
    return bool(board.url)


def identifies_session(data: object, session_id: str | None) -> bool:
    return isinstance(data, dict) and data.get(SESSIONID) == session_id


def own_row_writes(
    call: object, board_url: str | None, collection: str | None, session_id: str | None, require_identity: bool = False
) -> bool:
    if not isinstance(call, dict) or call.get(protocol.ARTIFACT_URL) != board_url or not session_id:
        return False
    writes = call.get(protocol.WRITES) if call.get(protocol.ACTION) == protocol.ARTIFACT_BATCH else [call]
    if not isinstance(writes, list) or not writes:
        return False
    for write in writes:
        if not isinstance(write, dict):
            return False
        action = write.get(protocol.WRITE_OP) or write.get(protocol.ACTION)
        if (
            action not in OWN_ROW_ACTIONS
            or write.get(protocol.COLLECTION) != collection
            or write.get(protocol.DOC_ID) != session_id
            or (require_identity and not identifies_session(write.get(protocol.DOCUMENT_DATA), session_id))
        ):
            return False
    return True


def latch_path(state_root: str, session_id: str, suffix: str = REGISTERED_SUFFIX) -> str:
    return os.path.join(state_root, safe_name(session_id) + suffix)


def registered_latched(transcript: handle.Session, session_id: str | None, state_root: str, board: Board) -> bool:
    return latched(
        transcript,
        session_id,
        state_root,
        REGISTERED_SUFFIX,
        lambda paths: registered(paths, session_id, board),
        board,
    )


def consented_latched(transcript: handle.Session, session_id: str | None, state_root: str, board: Board) -> bool:
    return latched(
        transcript,
        session_id,
        state_root,
        CONSENTED_SUFFIX,
        lambda paths: consented(paths, session_id, board),
        board,
    )


def latched(
    transcript: handle.Session,
    session_id: str | None,
    state_root: str,
    suffix: str,
    check: Callable[[list[handle.Session]], bool],
    board: Board,
) -> bool:
    if not session_id:
        return False
    latch = latch_path(state_root, session_id, suffix)
    if board.files.is_file(latch):
        return True
    if not check([transcript] if transcript else []):
        return False
    try:
        board.files.make_dirs(state_root)
        board.files.write_text(latch, session_id)
    except OSError:
        pass
    return True


def unregistered_reason(session_id: str | None, board: Board) -> messages.Text:
    board_url, collection = config(board)
    return messages.text(UNREGISTERED, url=board_url, collection=collection, session=session_id, machine=board.machine)


def unconsented_reason(session_id: str | None, board: Board) -> messages.Text:
    board_url, collection = config(board)
    return messages.text(UNCONSENTED, url=board_url, collection=collection, session=session_id)


def is_artifact_write(name: object, call: object) -> bool:
    if not isinstance(call, dict):
        return False
    if name == protocol.ARTIFACT_DATA:
        return call.get(protocol.ACTION) not in DATA_READ_ACTIONS
    if name == protocol.ARTIFACT:
        return (call.get(protocol.ACTION) or protocol.PUBLISH_ACTION) not in ARTIFACT_READ_ACTIONS
    return False


def landed(call: session.ToolCall) -> bool:
    return call.result is not None and not call.result.is_error


def own_row(board: Board, session_id: str) -> session.DocKey:
    board_url, collection = config(board)
    return session.DocKey(collection, session_id, artifact_db_calls.page_key(board_url))


def registered(transcripts: Iterable[handle.Session], session_id: str | None, board: Board) -> bool:
    board_url, collection = config(board)
    if not board_url or not session_id:
        return False
    for transcript in transcripts:
        try:
            calls = board.row_writes(transcript, own_row(board, session_id))
        except OSError:
            continue
        if any(
            landed(call) and own_row_writes(dict(call.input), board_url, collection, session_id, require_identity=True)
            for call in calls
        ):
            return True
    return False


def consented(transcripts: Iterable[handle.Session], session_id: str | None, board: Board) -> bool:
    if not board.url or not session_id:
        return False
    for transcript in transcripts:
        try:
            first_row = next(iter(board.row_writes(transcript, own_row(board, session_id))), None)
            if first_row is None:
                continue
            window = session.CallsFrom(first_row.position)
            writes = [
                call
                for call in board.calls(transcript, tool_work.ARTIFACT_TOOLS, window)
                if landed(call) and is_artifact_write(call.name, dict(call.input))
            ]
            if any(call.result is not None and call.result.decision == protocol.DECISION_ACCEPT for call in writes):
                return True
            if any(board.unprompted(transcript, call.position) for call in writes):
                return True
        except OSError:
            continue
    return False


def board_url_in(environ: Mapping[str, str]) -> str | None:
    url = environ.get(env_names.HARNESS_BOARD_URL)
    return url if url is not None and url.strip() else None


BOARD_WRITE_TOOLS = (protocol.ARTIFACT_DATA,)


def process_board(adapters: Adapters) -> Board:
    def row_writes(transcript: handle.Session, key: session.DocKey) -> list[session.ToolCall]:
        return session.known(session.doc_write_calls(transcript, key, BOARD_WRITE_TOOLS, transcripts=adapters))

    def calls(transcript: handle.Session, names: Sequence[str], window: session.CallWindow) -> list[session.ToolCall]:
        return session.known(session.tool_calls(transcript, names, window, transcripts=adapters))

    def unprompted(transcript: handle.Session, position: session.TranscriptOrder) -> bool:
        return session.known(session.opened_unprompted(transcript, position, transcripts=adapters))

    return Board(
        files=adapters.files,
        row_writes=row_writes,
        calls=calls,
        unprompted=unprompted,
        machine=adapters.environ.get(env_names.COMPUTERNAME, UNKNOWN_MACHINE),
        url=board_url_in(adapters.environ),
    )
