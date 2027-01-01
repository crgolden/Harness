import copy
import dataclasses
import functools
import json
import os
import string
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from harness.hooks import stop_check
from harness.shared import claude_code_protocol as protocol
from harness.shared import (
    gate_status,
    gates_checkout,
    hook_marks,
    plain_words,
    session_home,
    text_lines,
    tool_work,
    workspace_names,
)
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import columns, handle, session, store, transcript_file
from tests import picks
from tests.fakes import NOTHING_COUNTED, FakeStores, RecordedFiles, fake_adapters, generated_environ
from tests.transcript_records import (
    Record,
    assistant,
    background_launch,
    compact_lines,
    goal_status,
    last_prompt,
    rejection,
    task_notification,
    tool_result,
    tool_use,
    user,
)
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

TIMES = session.WALK_ROWS + session.WALK_ROWS
RETURNED_ROWS = generated.lowercase_token()
REREAD_BYTES = generated.uppercase_token()
NOTHING_MEASURED = 0
TRAFFIC_PER_TURN = 1
PLANTED_ID = generated.lowercase_token()
EDITED_FILE = folder(generated.lowercase_token(), generated.lowercase_token())
TURN_EDITED = folder(generated.lowercase_token(), generated.lowercase_token())
FEEDBACK_MARK = generated.lowercase_token()
PLANTED_SAID = generated.text()
PLANTED_GOAL = generated.text()
REPEATED_PROMPT = generated.text()
RUNNING_TASK = generated.lowercase_token()
RUNNING_CALL = generated.lowercase_token()
AFTER_GENERATED = chr(ord(string.ascii_lowercase[-1]) + 1)
LATE_WORD = string.ascii_lowercase[-1] * generated.TOKEN_LENGTH
LATE_PHRASE = LATE_WORD + generated.lowercase_token()
CALLED_TOOLS = (
    protocol.READ,
    protocol.SEND_MESSAGE,
    protocol.ARTIFACT_DATA,
    protocol.POWERSHELL,
    protocol.EDIT,
    protocol.PUSH_NOTIFICATION,
)


def blob(text: str, *answers: Record) -> Record:
    results = [block for answer in answers for block in answer[protocol.MESSAGE][protocol.CONTENT]]
    content = [*results, {protocol.TYPE: protocol.TEXT, protocol.TEXT: text}]
    return {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: content},
    }


def failed(tool_id: str) -> Record:
    block: Record = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: tool_id,
        protocol.CONTENT: word(),
        protocol.IS_ERROR: True,
    }
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]}}


def from_peer(text: str) -> Record:
    return {**user(text), protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.PEER}}


def peer_address() -> str:
    return protocol.UDS_SCHEME + generated.lowercase_token()


def delivery(sender: str, body: str | None = None) -> Record:
    said = word() if body is None else body
    tag = f'<{protocol.PEER_MESSAGE_TAG} {protocol.PEER_FROM_ATTRIBUTE}="{sender}">{said}</{protocol.PEER_MESSAGE_TAG}>'
    return from_peer(tag)


def reply(to: str) -> tuple[Record, Record]:
    tool_id = generated.lowercase_token()
    arguments = {protocol.SEND_TO: to, protocol.MESSAGE: word()}
    return tool_use(protocol.SEND_MESSAGE, arguments, tool_id), tool_result(word(), tool_id)


def queue_operation(operation: str, **fields: Any) -> Record:
    return {protocol.TYPE: protocol.QUEUE_OPERATION, protocol.OPERATION: operation, **fields}


def notified() -> Record:
    return queue_operation(
        protocol.ENQUEUE, **{protocol.CONTENT: picks.last(protocol.NOT_OPERATOR_QUEUE_OPENS) + word()}
    )


def absorbed(text: str) -> Record:
    fields = {protocol.OPERATION_REASON: protocol.ABSORBED_MID_TURN, protocol.CONTENT: text}
    return queue_operation(protocol.REMOVE, **fields)


def surfaced_mid_turn(text: str, *answers: Record) -> tuple[Record, Record]:
    return absorbed(text), blob(protocol.MID_TURN_PREFIX + text + protocol.MID_TURN_SUFFIX, *answers)


def answered_call(name: str, arguments: Record) -> tuple[Record, Record]:
    tool_id = generated.lowercase_token()
    return tool_use(name, arguments, tool_id), tool_result(word(), tool_id)


def surfaced_beside_a_result(text: str) -> tuple[Record, Record, Record, Record]:
    call, answer = answered_call(protocol.READ, {protocol.FILE_PATH: word()})
    return call, answer, *surfaced_mid_turn(text, answer)


def called_tools() -> list[Record]:
    return [
        *answered_call(protocol.ARTIFACT_DATA, {protocol.ACTION: word()}),
        *answered_call(protocol.POWERSHELL, {protocol.COMMAND: word()}),
        *answered_call(protocol.EDIT, {protocol.FILE_PATH: TURN_EDITED}),
        *answered_call(protocol.PUSH_NOTIFICATION, {protocol.MESSAGE: word()}),
    ]


def stamped(record: Record) -> Record:
    return {**record, protocol.TIMESTAMP: datetime.now(UTC).isoformat()}


def text_message(kind: str, text: str, **fields: Any) -> Record:
    content = [{protocol.TYPE: protocol.TEXT, protocol.TEXT: text}]
    return {protocol.TYPE: kind, protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: content}, **fields}


def main_request() -> Record:
    return stamped({protocol.TYPE: protocol.API_REQUEST, protocol.QUERY_SOURCE: protocol.MAIN_THREAD_QUERY})


def stop_feedback() -> Record:
    text = protocol.STOP_FEEDBACK_PREFIX + generated.blank() + FEEDBACK_MARK + generated.blank() + word()
    return stamped(text_message(protocol.USER, text, **{protocol.IS_META: True}))


def stopped_task(task_id: str) -> tuple[Record, Record]:
    return answered_call(protocol.TASK_STOP, {protocol.TASK_ID: task_id})


def gate_command() -> str:
    script = os.path.join(folder(word()), workspace_names.GATE_PS1)
    return plain_words.SPACE.join((tool_work.PWSH, tool_work.FILE_OPTION, script))


def background_turn() -> list[Record]:
    launched, task_id, _ = background_launch(folder(word()), gate_command(), generated.lowercase_token())
    stopping, _, _ = background_launch(folder(word()), word(), generated.lowercase_token())
    stopped = stopping[-1][protocol.TOOL_USE_RESULT][protocol.BACKGROUND_TASK_ID]
    refused = generated.lowercase_token()
    return [
        *launched,
        task_notification(task_id),
        *stopping,
        *stopped_task(stopped),
        tool_use(protocol.POWERSHELL, {protocol.COMMAND: word()}, refused),
        rejection(word(), refused),
    ]


def compaction() -> Record:
    return stamped({protocol.TYPE: protocol.SYSTEM, protocol.SUBTYPE: protocol.COMPACT_BOUNDARY})


def halt() -> Record:
    attachment = {protocol.TYPE: protocol.HALT_ATTACHMENT, protocol.MESSAGE: word()}
    return stamped({protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment})


def goal_clear() -> Record:
    content = "".join(columns.GOAL_CLEAR_PARTS)
    record = {protocol.TYPE: protocol.SYSTEM, protocol.SUBTYPE: protocol.LOCAL_COMMAND, protocol.CONTENT: content}
    return stamped({**record, protocol.UUID: generated.session_id()})


def matrix_request() -> Record:
    stamp = datetime.now(UTC).strftime(stop_check.MATRIX_STAMP_FORMAT)
    matrix = folder(hook_marks.MATRIX_FILE_PREFIX + stamp + session_home.JSON_SUFFIX)
    return text_message(protocol.USER, hook_marks.MATRIX_REQUEST_WORDS + generated.blank() + matrix)


def session_started() -> Record:
    content = protocol.PERSISTED_OPEN + text_lines.LINE_END + protocol.SAVED_TO + folder(word())
    attachment = {
        protocol.TYPE: protocol.HOOK_ADDITIONAL_CONTEXT,
        protocol.HOOK_EVENT: protocol.SESSION_START,
        protocol.CONTENT: content,
    }
    return stamped({protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment})


def silent_rejection() -> list[Record]:
    tool_id = generated.lowercase_token()
    block: Record = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: tool_id,
        protocol.CONTENT: protocol.REJECTION_RESULT,
        protocol.IS_ERROR: True,
    }
    message = {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]}
    refused = {
        protocol.TYPE: protocol.USER,
        protocol.MESSAGE: message,
        protocol.TOOL_USE_RESULT: protocol.REJECTION_RESULT,
    }
    return [tool_use(protocol.EDIT, {protocol.FILE_PATH: TURN_EDITED}, tool_id), refused]


def turn_end() -> list[Record]:
    shown_id = generated.lowercase_token()
    shown = tool_use(protocol.READ, {protocol.FILE_PATH: word()}, shown_id)
    shown[protocol.MESSAGE][protocol.CONTENT].append({protocol.TYPE: protocol.TEXT, protocol.TEXT: word()})
    held_id = generated.lowercase_token()
    held = tool_use(protocol.POWERSHELL, {protocol.COMMAND: word()}, held_id)
    copied = {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: protocol.ASSISTANT, **held[protocol.MESSAGE]},
    }
    return [
        stamped(shown),
        tool_result(word(), shown_id),
        stamped(goal_status(word())),
        main_request(),
        copied,
        tool_result(word(), held_id),
    ]


def last_sorting() -> str:
    return AFTER_GENERATED + generated.lowercase_token()


def index_ends() -> list[Record]:
    read_id, address = last_sorting(), protocol.UDS_SCHEME + last_sorting()
    launched, task_id, _ = background_launch(folder(word()), word(), last_sorting(), last_sorting())
    return [
        tool_use(protocol.READ, {protocol.FILE_PATH: folder(last_sorting())}, read_id),
        tool_result(word(), read_id),
        delivery(address),
        *reply(address),
        *launched,
        task_notification(task_id),
        goal_status(last_sorting()),
        user(last_sorting()),
        user(LATE_WORD + LATE_WORD),
    ]


def running_work() -> list[Record]:
    launched, _, _ = background_launch(folder(word()), word(), RUNNING_CALL, RUNNING_TASK)
    agent_call = generated.lowercase_token()
    started = {protocol.IS_ASYNC: True, protocol.RESULT_AGENT_ID: generated.lowercase_token()}
    return [
        *launched,
        tool_use(protocol.AGENT, {protocol.PROMPT: word(), protocol.RUN_IN_BACKGROUND: True}, agent_call),
        tool_result(word(), agent_call, **{protocol.TOOL_USE_RESULT: started}),
    ]


def planted() -> list[Record]:
    return [
        *index_ends(),
        *running_work(),
        goal_status(PLANTED_GOAL),
        session_started(),
        compaction(),
        queue_operation(protocol.POP_ALL),
        halt(),
        goal_clear(),
        matrix_request(),
        tool_use(protocol.READ, {protocol.FILE_PATH: folder(word())}, PLANTED_ID),
        tool_result(word(), PLANTED_ID),
        *answered_call(protocol.EDIT, {protocol.FILE_PATH: EDITED_FILE}),
        user(PLANTED_SAID),
    ]


def traffic(times: int) -> list[Record]:
    return traffic_unanswered_by(times, peer_address())


def traffic_unanswered_by(times: int, silent: str) -> list[Record]:
    records: list[Record] = []
    for _ in range(times):
        tool_id, failing, peer = generated.lowercase_token(), generated.lowercase_token(), peer_address()
        read = tool_use(protocol.READ, {protocol.FILE_PATH: word()}, tool_id)
        missed = tool_use(protocol.READ, {protocol.FILE_PATH: word()}, failing)
        records.extend((assistant(word()), read, tool_result(word(), tool_id), blob(word())))
        records.extend((missed, failed(failing), from_peer(word())))
        records.extend((delivery(peer), *reply(peer), delivery(silent)))
        records.extend((notified(), queue_operation(protocol.DEQUEUE), *surfaced_mid_turn(word()), blob(word())))
        records.extend((*surfaced_beside_a_result(word()), goal_status(word())))
        records.extend(called_tools())
    return records


def turns(times: int, silent: str) -> list[Record]:
    return [
        record
        for _ in range(times)
        for record in (
            stamped(user(word())),
            last_prompt(REPEATED_PROMPT),
            main_request(),
            *traffic_unanswered_by(TRAFFIC_PER_TURN, silent),
            *background_turn(),
            *silent_rejection(),
            stop_feedback(),
            *turn_end(),
        )
    ]


@dataclasses.dataclass(frozen=True)
class Mark:
    offset: int
    at: datetime


type Question = Callable[[handle.Session, Adapters, Mark], object]
type EditsAfter = Callable[[Mapping[str, session.EditMark]], session.EditsPast | session.Unavailable]


@dataclasses.dataclass(frozen=True)
class EditMarks:
    kept: dict[str, Mapping[str, session.EditMark]] = dataclasses.field(default_factory=dict)

    def past(self, transcript: handle.Session, ask: EditsAfter) -> session.EditsPast:
        name = session.session_id(transcript)
        found = session.known(ask(self.kept.get(name, {})))
        self.kept[name] = found.marks
        return found


EDIT_MARKS = EditMarks()


@dataclasses.dataclass(frozen=True)
class Cost:
    steps: Mapping[str, int]
    returned: int
    reread: int

    def measures(self) -> dict[str, int]:
        return {**self.steps, RETURNED_ROWS: self.returned, REREAD_BYTES: self.reread}

    def grown_from(self, smaller: Cost) -> dict[str, tuple[int, int]]:
        held, grown = smaller.measures(), self.measures()
        return {
            measure: (held.get(measure, NOTHING_MEASURED), grown.get(measure, NOTHING_MEASURED))
            for measure in held.keys() | grown.keys()
            if held.get(measure) != grown.get(measure)
        }


@dataclasses.dataclass(frozen=True)
class Warm:
    files: RecordedFiles
    stores: FakeStores
    path: str
    silent: str
    first_turn: Mark
    adapters: Adapters
    images: Mapping[str, bytes] = dataclasses.field(default_factory=dict)

    def transcript(self) -> handle.Session:
        return handle.named(self.path)

    def asked(self, question: Question) -> object:
        return question(self.transcript(), self.adapters, self.first_turn)

    def asked_again(self, question: Question) -> Cost:
        return self.asked_after(question, question)

    def asked_after(self, first: Question, question: Question) -> Cost:
        transcript = handle.named(self.path)
        mark = Mark(len(self.files.read_bytes(self.path)), datetime.now(UTC))
        first(transcript, self.adapters, mark)
        held = self.files.read_bytes(self.path)
        self.files.write_bytes(self.path, held + compact_lines(*turns(store.NEWEST, self.silent)))
        self.stores.statement_steps.clear()
        self.stores.returned, self.stores.counting = NOTHING_COUNTED, True
        spans_before = len(self.files.spans)
        question(transcript, self.adapters, mark)
        self.stores.counting = False
        reread = self.files.bytes_read_before(self.path, len(held), spans_before)
        return Cost(dict(self.stores.statement_steps), self.stores.returned, reread)

    def kept(self) -> Warm:
        return copy.replace(self, images=self.stores.images())

    def copied(self, errors: list[BaseException] | None = None) -> Warm:
        files, stores = RecordedFiles(transcript_file.CHUNK_BYTES), FakeStores()
        files.texts.update(self.files.texts)
        files.folders.update(self.files.folders)
        files.temp, files.working = self.files.temp, self.files.working
        stores.restore(self.images)
        adapters = fake_adapters(files, errors, dict(self.adapters.environ), stores)
        return copy.replace(self, files=files, stores=stores, adapters=adapters)


def warm(times: int, errors: list[BaseException] | None = None, settings: Mapping[str, str] | None = None) -> Warm:
    files, stores = RecordedFiles(transcript_file.CHUNK_BYTES), FakeStores()
    path, silent = os.path.join(transcript_fixtures.project_folder(), word()), peer_address()
    opening = compact_lines(*planted(), *turns(store.NEWEST, silent))
    first_turn = Mark(len(opening), datetime.now(UTC))
    files.write_bytes(path, opening + compact_lines(*turns(times, silent)))
    gates = folder(word())
    files.write_text(
        os.path.join(gates, gate_status.GATE_SETTINGS_JSON), json.dumps({gate_status.TREE_EXCLUDED_PATHSPECS: []})
    )
    library = os.path.join(gates, word())
    environ = {**generated_environ(files), gates_checkout.GATE_LIBRARY: library, **(settings or {})}
    return Warm(files, stores, path, silent, first_turn, fake_adapters(files, errors, environ, stores))


@functools.cache
def built(times: int, settings: tuple[tuple[str, str], ...]) -> Warm:
    warmed = warm(times, settings=dict(settings))
    session.newest_result(handle.named(warmed.path), transcripts=warmed.adapters)
    return warmed.kept()


def sized(times: int, errors: list[BaseException] | None = None, settings: Mapping[str, str] | None = None) -> Warm:
    return built(times, tuple(sorted((settings or {}).items()))).copied(errors)
