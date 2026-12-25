from typing import Any

from harness.hooks import declaration_fields, parking_lot_fields
from harness.hooks import stop_check as check
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.stop_bench import Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


def question() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number()) + parking_lot_fields.ID_JOIN + word()


def item(*, done: bool = False) -> dict[str, Any]:
    return {declaration_fields.ITEM: word(), declaration_fields.DONE: done}


def pending(doc_id: str, *, done: bool = False) -> dict[str, Any]:
    return {**item(done=done), declaration_fields.PENDING: doc_id}


def waiting_on_a_peer() -> dict[str, Any]:
    return {**item(), declaration_fields.WAITS_ON: {declaration_fields.PEER: generated.session_id()}}


def declaration(repos: dict[str, list[Any]]) -> dict[str, Any]:
    return {declaration_fields.REPOS: repos}


def always(answer: bool) -> Any:
    return lambda entry: answer


class PathCadence:
    def __init__(self) -> None:
        self.path = folder(word())
        self.asked: list[handle.Session] = []
        self.parsed: Any = None
        self.parsed_paths: list[str] = []

    def work_product_path(self, transcript: handle.Session) -> str:
        self.asked.append(transcript)
        return self.path

    def read_work_product(self, path: str) -> Any:
        self.parsed_paths.append(path)
        return self.parsed

    def operator_sentences(self, text: str | None) -> list[str]:
        return [] if text is None else [text]

    def declare(self, repos: dict[str, list[tuple[str, bool]]]) -> None:
        self.parsed = ({repo: [(text, done, None) for text, done in pairs] for repo, pairs in repos.items()}, {})


class Unloadable:
    def __getattr__(self, name: str) -> Any:
        raise AttributeError(name)


class Refusing:
    def __init__(self, error: type[Exception]) -> None:
        self.error = error

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        raise self.error(word())


class Bench:
    def __init__(self) -> None:
        self.session = generated.session_id()
        self.transcript = transcript_fixtures.placed(folder(word()), self.session)
        self.cadence: Any = PathCadence()
        self.data: Any = declaration({})
        self.reads: list[str] = []
        self.reader: Any = self.declaration_data
        self.answered: Any = Recorder([])
        self.withdrawn: Any = Recorder(set())
        self.page_reads: Any = Recorder((None, {}))
        self.parked: Any = Recorder([])
        self.held = Recorder(False)
        self.peers = Recorder([])
        self.operator: Any = Recorder(None)
        self.peer_waits: Any = Recorder(None)
        self.gating: Any = Recorder(set())
        self.read_only: Any = Recorder(set())
        self.said: Any = Recorder([])
        self.landing: Any = Recorder((word(), None, []))
        self.failed: Any = Recorder(False)
        self.coverage: Any = Recorder(word().__eq__)
        self.closure: Any = object()
        self.peer_declaration = Recorder(folder(word()))
        self.workspace = folder(word())
        self.errors: list[BaseException] = []

    def declaration_data(self, path: str) -> Any:
        self.reads.append(path)
        return self.data

    @property
    def items(self) -> check.Items:
        return check.Items(
            cadence_module=lambda: self.cadence,
            declaration_data=self.reader,
            answered_rows=self.answered,
            own_withdrawn_ids=self.withdrawn,
            page_reads_this_turn=self.page_reads,
            parked_questions=self.parked,
            held_by_a_peer_green=self.held,
            reachable_peers=self.peers,
            last_operator_text=self.operator,
            declared_peer_waits=self.peer_waits,
            own_gating_repos=self.gating,
            read_only_skills=self.read_only,
            said_since=self.said,
            decision_landing_state=self.landing,
            failed_on_this_tree=self.failed,
            gate_coverage=self.coverage,
            closure=self.closure,
            declaration_path=self.peer_declaration,
            workspace_root=lambda: self.workspace,
            record=self.errors.append,
        )

    def known(self, *doc_ids: str) -> None:
        self.parked.answer = [(word(), doc_id) for doc_id in doc_ids]

    def read(self, statuses: dict[str, str]) -> None:
        self.page_reads.answer = (None, statuses)
