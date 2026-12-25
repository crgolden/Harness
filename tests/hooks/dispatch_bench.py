from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any
from unittest import mock

from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.shared import claude_code_protocol, messages, utc_marks
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.transcripts import transcript_fixtures

READ_OPENED = generated.lowercase_token()
READ_CLOSED = generated.lowercase_token()


class SteppingClock:
    def __init__(self) -> None:
        self.step = float(generated.number())
        self.ticks = float(generated.number())
        self.added: list[tuple[str, float, str | None]] = []
        self.spans: list[str] = []
        self.spent = float(generated.number())
        self.heaviest: tuple[str, float] | None = None

    def now(self) -> float:
        self.ticks += self.step
        return self.ticks

    def add(self, name: str, milliseconds: float, note: str | None = None) -> None:
        self.added.append((name, milliseconds, note))

    @contextmanager
    def span(self, name: str) -> Iterator[None]:
        self.spans.append(name)
        yield

    def elapsed(self) -> float:
        return self.step * utc_marks.MILLISECONDS_PER_SECOND

    def total(self) -> float:
        return self.spent

    def slowest(self) -> tuple[str, float] | None:
        return self.heaviest


class Bench:
    def __init__(self, modules: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None) -> None:
        self.modules = dict(modules or {})
        self.errors: list[BaseException] = []
        self.environ = dict(environ or {})
        self.clock = SteppingClock()
        self.root = generated.lowercase_token()
        self.checkout = generated.lowercase_token()
        self.files = FakeFiles()
        self.adapters = fake_adapters(self.files)
        self.catalog: dict[str, object] = {}
        self.events: list[str] = []

    @contextmanager
    def reading(self) -> Iterator[None]:
        self.events.append(READ_OPENED)
        yield
        self.events.append(READ_CLOSED)

    def imported(self, name: str) -> Any:
        found = self.modules[name]
        if isinstance(found, BaseException):
            raise found
        return found

    def dispatch(self) -> dispatcher.Dispatch:
        return dispatcher.Dispatch(
            self.imported,
            self.errors.append,
            self.environ,
            self.clock,
            self.root,
            self.checkout,
            self.files,
            self.adapters,
            self.catalog_read,
            self.reading,
        )

    def catalog_read(self) -> Mapping[str, object]:
        return self.catalog

    def error_types(self) -> list[type[BaseException]]:
        return [type(error) for error in self.errors]


def call_payload(
    tool: str, event: str = claude_code_protocol.PRE_TOOL_USE, tool_input: object = None
) -> dict[str, Any]:
    return transcript_fixtures.carrying(
        handle.named(transcript_fixtures.transcript_name()),
        {
            claude_code_protocol.HOOK_EVENT_NAME: event,
            claude_code_protocol.TOOL_NAME: tool,
            claude_code_protocol.TOOL_INPUT: (
                {generated.lowercase_token(): generated.text()} if tool_input is None else tool_input
            ),
            claude_code_protocol.SESSION_ID: generated.session_id(),
            claude_code_protocol.TOOL_USE_ID: generated.hex_token(),
            dispatcher.CWD: generated.lowercase_token(),
        },
    )


def transcript() -> handle.Session:
    return handle.named(transcript_fixtures.transcript_name())


def call_of(payload: dict[str, Any], environ: Mapping[str, str] | None = None) -> dispatcher.Call:
    files = FakeFiles()
    transcript, stripped = handle.split(payload)
    return dispatcher.Call(stripped, transcript, dict(environ or {}), files, fake_adapters(files))


def judged(module: Any, call: dispatcher.Call) -> Any:
    return module.judge(call)


def checks(*names: str) -> dispatcher.Checks:
    return tuple((name, dispatcher.ALL_TOOLS, judged) for name in names)


def judging(outcome: object) -> mock.Mock:
    module = mock.Mock()
    module.judge.side_effect = outcome if isinstance(outcome, BaseException) else None
    module.judge.return_value = outcome
    return module


def answering(outcome: object) -> mock.Mock:
    module = mock.Mock()
    module.decide.return_value = outcome
    module.evaluate.return_value = outcome
    module.after_tool.return_value = outcome
    module.reminder.return_value = outcome
    return module


def modules_for(check_table: dispatcher.Checks, tool: str, outcome: object) -> dict[str, Any]:
    return {name: answering(outcome) for name, _ in dispatcher.applicable(check_table, tool)}


def routed(check_table: dispatcher.Checks, tool: str) -> list[str]:
    return [name for name, _ in dispatcher.applicable(check_table, tool)]


def said() -> messages.Text:
    return messages.Text(generated.text())


def verdict(decision: str) -> tuple[str, messages.Text]:
    return decision, said()


def quiet_stages() -> dict[str, Any]:
    quarantine = mock.Mock()
    quarantine.halt_envelope.return_value = None
    checkout = mock.Mock()
    checkout.hook_change.return_value = None
    return {
        dispatcher.SESSION_QUARANTINE: quarantine,
        dispatcher.INVOKE_MAIN_CHECKOUT_CHECK: checkout,
        dispatcher.GOAL_CLEAR: mock.Mock(),
        dispatcher.CACHE_SWEEP: mock.Mock(),
    }
