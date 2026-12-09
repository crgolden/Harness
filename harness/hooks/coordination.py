import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import goal_pin, stop_feedback
from harness.shared import artifact_db_calls, env_names, json_fields, messages
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters
from harness.shared.safe_names import safe_name

SESSIONID = "sessionId"

PEER_MESSAGE_TAG = "<cross-session-message"
TASK_NOTIFICATION_TAG = "<" + protocol.TASK_NOTIFICATION
RE_GOAL_COMMAND = re.compile(r"\A\s*" + re.escape(protocol.GOAL_COMMAND) + r"\b")
RE_PEER_OR_TASK = re.compile(
    re.escape(PEER_MESSAGE_TAG) + r"\b|" + re.escape(TASK_NOTIFICATION_TAG) + r"\b", re.IGNORECASE
)
OWN_ROW_ACTIONS = (protocol.ARTIFACT_SET, protocol.ARTIFACT_UPDATE)
READ_ACTIONS = (protocol.ARTIFACT_GET, protocol.ARTIFACT_LIST, protocol.ARTIFACT_QUERY)
DATA_READ_ACTIONS = (*READ_ACTIONS, protocol.ARTIFACT_PROFILES)
ARTIFACT_READ_ACTIONS = (
    protocol.READ_ACTION,
    protocol.ARTIFACT_LIST,
    protocol.OPEN_ACTION,
    protocol.QUICKSTART_ACTION,
)
UNPROMPTED_ORIGINS = (protocol.PEER, protocol.TASK_NOTIFICATION)
SHELL_INPUT_OPEN = protocol.opening(protocol.BASH_INPUT_TAG)
INTERRUPT_MARK = "[Request interrupted by user"
OPERATOR_ACTION_PREFIXES = (SHELL_INPUT_OPEN, INTERRUPT_MARK)
REGISTERED_SUFFIX = ".registered"
CONSENTED_SUFFIX = ".consented"
COUNTS_ANY = "any"
COUNTS_ACCEPTED = "accepted"
PENDING = "pending"
UNPROMPTED = "unprompted"
FOUND = "found"
REGISTERED_KIND = "coordination registered"
CONSENTED_KIND = "coordination consented"
KIND_JOIN = " "
UNKNOWN_MACHINE = "unknown"
QUOTE = '"'
NEEDLES = (
    *(
        word.encode()
        for word in (
            QUOTE + protocol.USER + QUOTE,
            QUOTE + protocol.ATTACHMENT + QUOTE,
            QUOTE + protocol.ARTIFACT,
            QUOTE + protocol.TOOL_RESULT + QUOTE,
        )
    ),
    protocol.ARTIFACTS_SERVER_NEEDLE,
)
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

type Record = dict[str, Any]
type Step = Callable[[Record, Record], Record]
type Fold = Callable[[str, str, Sequence[bytes], Callable[[], Record], Step], Record]
type Wanted = Callable[[object, object, bool], bool]
type Accepted = Callable[[object, object], bool]


class BoardFiles(ports.FileChecks, Protocol):
    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


@dataclass(frozen=True)
class Board:
    files: BoardFiles
    fold: Fold
    machine: str
    url: str | None


def config(board: Board) -> tuple[str | None, str]:
    return board.url, protocol.SESSIONS_FOLDER


def in_force(board: Board) -> bool:
    return bool(board.url)


def is_goal_prompt(prompt: object) -> bool:
    if not isinstance(prompt, str) or RE_PEER_OR_TASK.search(prompt):
        return False
    return bool(RE_GOAL_COMMAND.match(prompt)) or goal_pin.goal_pin(prompt) is not None


def starts_unprompted_turn(record: object) -> bool:
    if not isinstance(record, dict):
        return False
    if record.get(protocol.TYPE) == protocol.ATTACHMENT:
        return stop_feedback.feedback_text(record) is not None
    if record.get(protocol.TYPE) != protocol.USER:
        return False
    if json_fields.mapping(record, protocol.ORIGIN).get(protocol.ORIGIN_KIND) in UNPROMPTED_ORIGINS:
        return True
    return bool(record.get(protocol.IS_META)) and stop_feedback.feedback_text(record) is not None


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


def is_operator_action(content: object) -> bool:
    texts: list[object]
    if isinstance(content, str):
        texts = [content]
    elif isinstance(content, list):
        texts = [p.get(protocol.TEXT) for p in content if isinstance(p, dict) and p.get(protocol.TYPE) == protocol.TEXT]
    else:
        texts = []
    return any(isinstance(text, str) and text.lstrip().startswith(OPERATOR_ACTION_PREFIXES) for text in texts)


def starts_typed_turn(record: object) -> bool:
    if not isinstance(record, dict) or record.get(protocol.TYPE) != protocol.USER or record.get(protocol.IS_META):
        return False
    origin = json_fields.mapping(record, protocol.ORIGIN)
    content = json_fields.mapping(record, protocol.MESSAGE).get(protocol.CONTENT)
    rides = isinstance(content, list) and any(
        isinstance(p, dict) and p.get(protocol.TYPE) == protocol.TOOL_RESULT for p in content
    )
    return not rides and (origin.get(protocol.ORIGIN_KIND) == protocol.HUMAN or is_operator_action(content))


def latch_path(state_root: str, session_id: str, suffix: str = REGISTERED_SUFFIX) -> str:
    return os.path.join(state_root, safe_name(session_id) + suffix)


def registered_latched(transcript_path: str | None, session_id: str | None, state_root: str, board: Board) -> bool:
    return latched(
        transcript_path,
        session_id,
        state_root,
        REGISTERED_SUFFIX,
        lambda paths: registered(paths, session_id, board),
        board,
    )


def consented_latched(transcript_path: str | None, session_id: str | None, state_root: str, board: Board) -> bool:
    return latched(
        transcript_path, session_id, state_root, CONSENTED_SUFFIX, lambda paths: consented(paths, board), board
    )


def latched(
    transcript_path: str | None,
    session_id: str | None,
    state_root: str,
    suffix: str,
    check: Callable[[list[str]], bool],
    board: Board,
) -> bool:
    if not session_id:
        return False
    latch = latch_path(state_root, session_id, suffix)
    if board.files.is_file(latch):
        return True
    if not check([transcript_path] if transcript_path else []):
        return False
    try:
        board.files.make_dirs(state_root)
        board.files.write_text(latch, str(transcript_path))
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


def recorded_decision(record: object) -> object:
    decision = record.get(protocol.PERMISSION_DECISION) if isinstance(record, dict) else None
    return decision.get(protocol.DECISION) if isinstance(decision, dict) else None


def successful_calls(
    transcript_paths: Iterable[str], wanted: Wanted, board: Board, kind: str, accepted: Accepted | None = None
) -> bool:
    step = call_step(wanted, accepted)
    for path in transcript_paths:
        try:
            state = board.fold(path, kind, NEEDLES, unfound, step)
        except OSError:
            continue
        if state.get(FOUND) is True:
            return True
    return False


def unfound() -> Record:
    return {PENDING: {}, UNPROMPTED: False, FOUND: False}


def call_step(wanted: Wanted, accepted: Accepted | None = None) -> Step:
    def step(state: Record, record: Record) -> Record:
        if state[FOUND]:
            return state
        unprompted = state[UNPROMPTED]
        if starts_typed_turn(record):
            unprompted = False
        elif starts_unprompted_turn(record):
            unprompted = True
        pending: dict[str, str] = state[PENDING]
        for part in record_parts(record):
            kind = call_kind(part, wanted, accepted, unprompted)
            if kind:
                pending = {**pending, str(part.get(protocol.BLOCK_ID)): kind}
            elif counts_as_success(part, pending, record):
                return {PENDING: {}, UNPROMPTED: unprompted, FOUND: True}
        return {PENDING: pending, UNPROMPTED: unprompted, FOUND: False}

    return step


def record_parts(record: object) -> list[Record]:
    message = record.get(protocol.MESSAGE) if isinstance(record, dict) else None
    content = message.get(protocol.CONTENT) if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    return [artifact_db_calls.translated_part(part) for part in content if isinstance(part, dict)]


def call_kind(part: Record, wanted: Wanted, accepted: Accepted | None, unprompted: bool) -> str | None:
    if part.get(protocol.TYPE) != protocol.TOOL_USE:
        return None
    name, tool_input = part.get(protocol.TOOL_NAME_FIELD), part.get(protocol.TOOL_INPUT_FIELD)
    if wanted(name, tool_input, unprompted):
        return COUNTS_ANY
    return COUNTS_ACCEPTED if accepted and accepted(name, tool_input) else None


def counts_as_success(part: Record, pending: Mapping[str, str], record: object) -> bool:
    if part.get(protocol.TYPE) != protocol.TOOL_RESULT or part.get(protocol.IS_ERROR):
        return False
    kind = pending.get(str(part.get(protocol.TOOL_USE_ID)))
    return kind == COUNTS_ANY or (kind == COUNTS_ACCEPTED and recorded_decision(record) == protocol.DECISION_ACCEPT)


def registered(transcript_paths: Iterable[str], session_id: str | None, board: Board) -> bool:
    board_url, collection = config(board)
    if not board_url or not session_id:
        return False
    return successful_calls(
        transcript_paths,
        lambda name, call, unprompted: (
            name == protocol.ARTIFACT_DATA
            and own_row_writes(call, board_url, collection, session_id, require_identity=True)
        ),
        board,
        registered_kind(board_url, collection, session_id),
    )


def registered_kind(board_url: str, collection: str, session_id: str) -> str:
    return KIND_JOIN.join((REGISTERED_KIND, board_url, collection, session_id))


def consented(transcript_paths: Iterable[str], board: Board) -> bool:
    return successful_calls(
        transcript_paths,
        lambda name, call, unprompted: unprompted and is_artifact_write(name, call),
        board,
        CONSENTED_KIND,
        accepted=is_artifact_write,
    )


def board_url_in(environ: Mapping[str, str]) -> str | None:
    url = environ.get(env_names.HARNESS_BOARD_URL)
    return url if url is not None and url.strip() else None


def process_board(adapters: Adapters) -> Board:
    from harness.hooks import transcript_fold

    def fold(path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], Record], step: Step) -> Record:
        digest = transcript_fold.reader_digest(
            registered,
            consented,
            successful_calls,
            call_step,
            call_kind,
            counts_as_success,
            record_parts,
            starts_typed_turn,
            starts_unprompted_turn,
            own_row_writes,
            is_artifact_write,
            recorded_decision,
        )
        folded: Record = transcript_fold.fold(path, kind, tuple(needles), initial, step, digest, folds=adapters)
        return folded

    return Board(
        files=adapters.files,
        fold=fold,
        machine=adapters.environ.get(env_names.COMPUTERNAME, UNKNOWN_MACHINE),
        url=board_url_in(adapters.environ),
    )
