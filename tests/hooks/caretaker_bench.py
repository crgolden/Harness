import json
from collections.abc import Callable, Mapping, Sequence
from typing import NamedTuple

from harness.hooks import (
    caretaker_hooks,
    caretaker_instructions,
    caretaker_run,
    caretaker_state,
    declaration_fields,
    parking_lot_fields,
    recorded_questions,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, exit_codes, git_args, session_home, text_lines
from harness.testing import generated
from tests import operator_signer, picks
from tests.hooks.record_post import Post, Row
from tests.words import folder, line, word

type Script = Callable[[], object]


class Ran(NamedTuple):
    returncode: int | None
    stdout: str | None
    stderr: str | None


class Start(NamedTuple):
    arguments: Sequence[str]
    prompt: str | None
    cwd: str | None
    env: Mapping[str, str]


def nothing() -> None:
    return None


def printed(stop_reason: str = caretaker_run.END_TURN, said: str | None = None, failed: bool = False) -> Ran:
    result = {
        protocol.IS_ERROR: failed,
        caretaker_run.STOP_REASON: stop_reason,
        caretaker_run.RESULT: said or generated.text(),
    }
    return Ran(exit_codes.SUCCEEDED, json.dumps(result), generated.text())


class Bench(Post):
    def __init__(self) -> None:
        super().__init__()
        self.starts: list[Start] = []
        self.during: Script = nothing
        self.ran = printed()
        self.instructions = Ran(exit_codes.SUCCEEDED, generated.text(), None)
        self.adapters = self.adapters._replace(run=self.run_program)
        self.start()

    def run_program(
        self,
        arguments: Sequence[str],
        *,
        input_text: str | None = None,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> Ran:
        if picks.first(arguments) == git_args.GIT:
            return self.instructions
        self.starts.append(Start(arguments, input_text, cwd, env or {}))
        self.during()
        return self.ran

    @property
    def place(self) -> caretaker_run.Place:
        return caretaker_run.Place(self.adapters, folder(word()), folder(word()), folder(word()), nothing, {})

    def request(self, **more: object) -> Row:
        return {
            caretaker_run.EVENT_ID: generated.number(),
            caretaker_run.SESSION_ID: self.session,
            caretaker_run.SOURCE: picks.first(caretaker_run.TRUSTED_SOURCES),
            caretaker_run.BODY: generated.text(),
            caretaker_run.FAILURE: None,
            caretaker_run.ANSWERED_QUESTION: None,
            **more,
        }

    def outcome(self, **more: object) -> Row:
        return caretaker_run.outcome(self.request(**more), self.place)

    @property
    def started_run(self) -> Start:
        return picks.last(self.starts)

    @property
    def declaration_path(self) -> str:
        return session_home.declaration_path(self.session, adapters=self.adapters)

    def declared(self) -> Row:
        return dict(json.loads(self.files.read_text(self.declaration_path)))

    def items(self) -> dict[str, Row]:
        return dict(self.declared()[declaration_fields.ITEMS])

    def mark_items(self, field: str, value: object) -> None:
        doc = self.declared()
        for found in doc[declaration_fields.ITEMS].values():
            found[field] = value
        self.files.write_text(self.declaration_path, json.dumps(doc))

    def finish_items(self) -> None:
        self.mark_items(declaration_fields.DONE, True)

    def finish_items_expecting(self, printed_text: str) -> str:
        self.finish_items()
        check = word()
        entry = {
            declaration_fields.CHECK: check,
            declaration_fields.EVENT_COMMAND: [word()],
            declaration_fields.EXPECT: printed_text,
            declaration_fields.APPROVAL: {declaration_fields.WORDS: generated.text()},
        }
        doc = {**self.declared(), declaration_fields.ACCEPTANCE: [entry]}
        self.files.write_text(self.declaration_path, json.dumps(doc))
        return check

    def declare(self) -> str:
        caretaker_run.declare(self.session, generated.number(), self.adapters)
        return picks.last(list(self.items()))

    def park(self) -> str:
        name = parking_lot_fields.QUESTION_LETTER + str(generated.number()) + parking_lot_fields.ID_JOIN + word()
        row = {
            parking_lot_fields.ROW_ID: name,
            parking_lot_fields.QUESTION: generated.text(),
            parking_lot_fields.CONTEXT: generated.text(),
            parking_lot_fields.RECOMMENDATION: generated.text(),
            parking_lot_fields.OPTIONS: [generated.text()],
            recorded_questions.WITHDRAWN_AT: None,
        }
        path = recorded_questions.record_path(self.folder, self.session)
        self.files.write_text(path, json.dumps({**self.record(), parking_lot_fields.QUESTIONS: [row]}))
        return name

    def park_blocking(self) -> str:
        name = self.park()
        self.mark_items(declaration_fields.PENDING, name)
        return name

    def answer(self) -> str:
        given = generated.text()
        row = {
            **picks.last(self.record()[parking_lot_fields.QUESTIONS]),
            parking_lot_fields.ANSWER: given,
            parking_lot_fields.ANSWERED_AT: generated.text(),
        }
        path = recorded_questions.operator_path(self.folder, self.session)
        answered = {parking_lot_fields.ANSWERED: [operator_signer.answered(self.session, row)]}
        self.files.write_text(path, json.dumps(answered))
        return given

    def hook(self, name: str, **payload: object) -> Row | None:
        return caretaker_hooks.respond(name, {protocol.SESSION_ID: self.session, **payload}, self.adapters, {})

    def ask(self, *asked: str) -> Row:
        questions = [{parking_lot_fields.QUESTION: text} for text in asked]
        found = self.hook(caretaker_hooks.ASK, **{protocol.TOOL_INPUT: {caretaker_hooks.QUESTIONS: questions}})
        return dict((found or {})[protocol.HOOK_SPECIFIC_OUTPUT])

    def defer(self) -> str:
        name = self.park_blocking()
        self.ask(line(name, word()))
        self.ran = printed(caretaker_run.TOOL_DEFERRED)
        return name

    def state(self) -> Row:
        return caretaker_state.read(self.session, self.adapters)


def instructed(section: str) -> Bench:
    bench = Bench()
    written = text_lines.LINE_END.join((line(caretaker_instructions.HEADING_MARK, section), generated.text()))
    bench.instructions = Ran(exit_codes.SUCCEEDED, written, None)
    named = {env_names.HARNESS_CARETAKER_INSTRUCTIONS: word()}
    bench.adapters = bench.adapters._replace(environ={**bench.adapters.environ, **named})
    return bench


def recordless() -> Bench:
    bench = Bench()
    bench.files.remove(recorded_questions.record_path(bench.folder, bench.session))
    return bench
