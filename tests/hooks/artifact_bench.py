import json
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from harness.hooks import (
    artifact_call_log,
    declaration_fields,
    hook_timings,
    landing_words,
    parking_lot_fields,
    question_authority,
    stop_tokens,
)
from harness.hooks import artifact_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from tests import picks
from tests.artifact_results import as_text, listed
from tests.fakes import FakeFiles, narrowed

type Record = dict[str, Any]


def words(count: int) -> str:
    return gate.SPACE.join(generated.lowercase_token() for _ in range(count))


def instant() -> str:
    return datetime.fromtimestamp(generated.number(), UTC).isoformat()


def question_id() -> str:
    return (
        parking_lot_fields.QUESTION_LETTER + str(generated.number()) + gate.ID_SEPARATOR + generated.lowercase_token()
    )


def chat_ask_id() -> str:
    return gate.CHAT_ASK_LETTER + str(generated.number()) + gate.ID_SEPARATOR + generated.lowercase_token()


def log_id() -> str:
    return str(generated.number()).zfill(gate.LOG_ID_DIGITS) + gate.ID_SEPARATOR + generated.lowercase_token()


def short_url(key: str | None) -> str:
    return protocol.ARTIFACT_PAGE_URL + narrowed(key, str)


def uuid_url(identifier: str) -> str:
    return protocol.ARTIFACT_HOST + gate.CODE_SEGMENT + protocol.ARTIFACT_SEGMENT + identifier


def page_url() -> str:
    return short_url(generated.lowercase_token())


def landing_verb(landing_verb_member: str = picks.first(landing_words.LANDING_VERBS)) -> str:
    return landing_verb_member


def defect_word(plain_defect_word: str = picks.first(question_authority.PLAIN_DEFECT_WORDS)) -> str:
    return plain_defect_word


def not_settled(document: str) -> str:
    return gate.NOT_SETTLED + gate.SPACE + gate.short_id(document) + stop_tokens.TOKEN_COLON


def question_data(**changes: Any) -> Record:
    data: Record = {
        parking_lot_fields.QUESTION: words(gate.REPEAT_RUN_WORDS) + stop_tokens.QUESTION_MARK,
        parking_lot_fields.CONTEXT: generated.text(),
        gate.RECOMMENDATION: generated.text(),
        gate.OPTIONS: [generated.text()],
        gate.ASKEDBY: generated.lowercase_token(),
        gate.ASKEDAT: instant(),
        parking_lot_fields.STATUS: parking_lot_fields.OPEN,
        parking_lot_fields.AUTHORITY: picks.first(question_authority.AUTHORITIES),
    }
    return {**data, **changes}


def reply_data(**changes: Any) -> Record:
    data: Record = {
        gate.REPLY: generated.text(),
        gate.REPLIEDAT: instant(),
        parking_lot_fields.STATUS: parking_lot_fields.REPLIED,
    }
    return {**data, **changes}


def chat_ask_data(**changes: Any) -> Record:
    data = reply_data(
        **{gate.SOURCE: gate.CHAT_SOURCE, parking_lot_fields.QUESTION: generated.text(), gate.ASKEDAT: instant()}
    )
    return {**data, **changes}


def log_data(**changes: Any) -> Record:
    data: Record = {gate.SUMMARY: generated.text(), gate.EVIDENCE: generated.text(), gate.LOG_AT: instant()}
    return {**data, **changes}


def goal_data(**changes: Any) -> Record:
    data: Record = {
        gate.GOAL_DOC: generated.text(),
        gate.SESSION_COLLECTION: generated.text(),
        parking_lot_fields.STATUS: generated.text(),
        gate.SET_AT: instant(),
    }
    return {**data, **changes}


def entry(op: str, collection: str, doc_id: str, data: Any = None, **fields: Any) -> Record:
    return {
        protocol.WRITE_OP: op,
        protocol.COLLECTION: collection,
        protocol.DOC_ID: doc_id,
        protocol.DOCUMENT_DATA: data,
        **fields,
    }


def write(url: str, collection: str, doc_id: str | None, data: Any, action: str = protocol.ARTIFACT_SET) -> Record:
    return {
        protocol.ACTION: action,
        protocol.ARTIFACT_URL: url,
        protocol.COLLECTION: collection,
        protocol.DOC_ID: doc_id,
        protocol.DOCUMENT_DATA: data,
    }


def read(
    url: str | None,
    collection: str = parking_lot_fields.QUESTIONS,
    read_action: str = picks.first(gate.READ_ACTIONS),
    **fields: Any,
) -> Record:
    return {
        protocol.ACTION: read_action,
        protocol.ARTIFACT_URL: url,
        protocol.COLLECTION: collection,
        **fields,
    }


def store_rows(*rows: tuple[str, Record]) -> str:
    return as_text(listed(list(rows)))


def answered(answer: str | None = None, **changes: Any) -> Record:
    data: Record = {
        parking_lot_fields.QUESTION: generated.text(),
        parking_lot_fields.STATUS: parking_lot_fields.ANSWERED,
        parking_lot_fields.ANSWER: answer or generated.text(),
        parking_lot_fields.ANSWERED_AT: instant(),
    }
    return {**data, **changes}


def use_id() -> str:
    return generated.lowercase_token()


def call(identifier: str, name: str, tool_input: Record) -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.TOOL_NAME_FIELD: name,
        protocol.BLOCK_ID: identifier,
        protocol.TOOL_INPUT_FIELD: tool_input,
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def result(identifier: str, body: str, is_error: bool = False) -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: identifier,
        protocol.CONTENT: body,
        protocol.IS_ERROR: is_error,
    }
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def exchange(name: str, tool_input: Record, body: str, is_error: bool = False) -> list[Record]:
    identifier = use_id()
    return [call(identifier, name, tool_input), result(identifier, body, is_error)]


def data_call(tool_input: Record, body: str | None = None, is_error: bool = False) -> list[Record]:
    return exchange(protocol.ARTIFACT_DATA, tool_input, generated.text() if body is None else body, is_error)


class Cadence:
    def __init__(self, repos: Mapping[str, list[Record]] | None = None, failure: Exception | None = None) -> None:
        self.path = generated.file_name(protocol.TRANSCRIPT_SUFFIX)
        self.repos = dict(repos or {})
        self.failure = failure
        self.edit_times = {generated.file_name(protocol.TRANSCRIPT_SUFFIX): float(generated.number())}
        self.changes = [generated.lowercase_token()]
        self.seen = float(generated.number())
        self.asked: list[tuple[str, str]] = []

    def work_product_path(self, transcript_path: str) -> str:
        if self.failure is not None:
            raise self.failure
        return self.path

    def declaration_view(self, path: str) -> dict[str, Any]:
        return {declaration_fields.REPOS: self.repos} if path == self.path else {}

    def session_file_edit_times(self, transcript_path: str) -> dict[str, float]:
        return self.edit_times

    def declaration_changes(self, path: str) -> list[Any]:
        return self.changes if path == self.path else []

    def item_first_seen(self, repo: str, item: str, changes: Any) -> float | None:
        self.asked.append((repo, item))
        return self.seen if changes == self.changes else None


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.session = generated.session_id()
        self.lots: list[str] = []
        self.template = os.path.join(self.files.temp, generated.lowercase_token(), parking_lot_fields.PAGE_FILE)
        self.transcript = os.path.join(self.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.messages: dict[str, list[str]] = {}
        self.cadence = Cadence()
        self.made: set[str] = set()
        self.environ: dict[str, str] = {}
        self.holds = False
        self.logged: list[Record] = []
        self.complete = False
        self.folded: list[tuple[str, tuple[bytes, ...]]] = []
        self.fold_steps: list[tuple[str, Callable[[], Any], gate.Step]] = []
        self.errors: list[BaseException] = []
        self.timed: list[tuple[str, dict[str, float], list[tuple[str, object]]]] = []

    def timings(self, hook: str, clock: hook_timings.Clock, fields: Iterable[tuple[str, object]]) -> None:
        self.timed.append((hook, dict(clock.spans), list(fields)))

    def page(self) -> gate.Page:
        return gate.Page(
            files=self.files,
            parking_dirs=lambda: list(self.lots),
            session_dir=self.session_dir,
            parking_root=self.root,
            template=self.template,
            written_messages=lambda key: list(self.messages.get(key, [])),
            cadence=lambda: self.cadence,
            made_work_item=lambda named, edit_times, since: named in self.made and since == self.cadence.seen,
            environ=self.environ,
            holds_writes=lambda path: self.holds and path == self.transcript,
            fold=self.fold,
            line_fold=self.line_fold,
            log_complete=lambda session: self.complete and session == self.session,
            logged_calls=lambda session: self.logged if session == self.session else [],
            session_of=lambda path: self.session if path == self.transcript else None,
            record=self.errors.append,
            timings=self.timings,
        )

    def session_dir(self, session: str) -> str:
        return os.path.join(self.root, session)

    def record_page(self, session: str, url: str) -> str:
        folder = self.session_dir(session)
        self.lots.append(folder)
        self.files.write_text(
            os.path.join(folder, parking_lot_fields.STATE_FILE), json.dumps({parking_lot_fields.STATE_URL: url})
        )
        return url

    def own(self) -> str:
        return self.record_page(self.session, page_url())

    def peer(self) -> str:
        return self.record_page(generated.session_id(), page_url())

    def write_template(self) -> str:
        body = text_lines.LINE_END.join(
            (words(gate.MADE_WORK_WORDS), gate.SESSION, words(gate.MADE_WORK_WORDS), gate.SESSION_ID)
        )
        self.files.write_text(self.template, body + text_lines.LINE_END)
        return body + text_lines.LINE_END

    def rendered(self, template: str) -> str:
        return template.replace(gate.SESSION, generated.lowercase_token()).replace(
            gate.SESSION_ID, generated.session_id()
        )

    def write(self, records: list[Record]) -> None:
        self.files.write_text(
            self.transcript, text_lines.LINE_END.join(json.dumps(record) for record in records) + text_lines.LINE_END
        )

    def message(self, key: str, data: Record) -> None:
        path = os.path.join(self.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.files.write_text(path, json.dumps(data))
        self.messages.setdefault(key, []).append(path)

    def lines(self, needles: Sequence[bytes]) -> list[tuple[int, str]]:
        found, offset = [], text_lines.FILE_START
        for raw in self.files.read_lines(self.transcript) if self.files.is_file(self.transcript) else []:
            if any(needle.decode() in raw for needle in needles):
                found.append((offset, raw))
            offset += len(raw.encode())
        return found

    def fold(
        self,
        path: str,
        kind: str,
        needles: Sequence[bytes],
        initial: Callable[[], Any],
        step: gate.Step,
    ) -> Any:
        self.folded.append((kind, tuple(needles)))
        self.fold_steps.append((kind, initial, step))
        state = initial()
        for _, raw in self.lines(needles) if path == self.transcript else []:
            state = step(state, json.loads(raw))
        return state

    def line_fold(
        self,
        path: str,
        kind: str,
        needles: Sequence[bytes],
        initial: Callable[[], Any],
        step: gate.LineStep,
    ) -> Any:
        self.folded.append((kind, tuple(needles)))
        state = initial()
        for offset, raw in self.lines(needles) if path == self.transcript else []:
            state = step(state, raw.encode(), offset)
        return state

    def log(self, name: str, tool_input: Record, body: str, is_error: bool = False) -> None:
        self.logged.append(
            {
                protocol.TOOL_NAME_FIELD: name,
                protocol.TOOL_INPUT_FIELD: tool_input,
                artifact_call_log.RESPONSE: body,
                artifact_call_log.IS_ERROR: is_error,
            }
        )

    def published(self, url: str) -> list[Record]:
        path = os.path.join(self.files.temp, parking_lot_fields.PAGE_FILE)
        return exchange(protocol.ARTIFACT, {protocol.FILE_PATH: path}, generated.text() + gate.SPACE + url)
