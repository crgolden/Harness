import json
import types
from typing import Any

from harness.hooks import stop_check as check
from harness.transcripts import handle
from tests.words import folder, word

REFUSAL_NAMES = [name for name, _ in check.REFUSALS]


def written(output: str | None) -> Any:
    assert output is not None
    return json.loads(output)


def quiet(**fired: object) -> types.SimpleNamespace:
    values: dict[str, object] = dict.fromkeys(REFUSAL_NAMES)
    values.update(fired)
    return types.SimpleNamespace(**values)


class Recorder:
    def __init__(self, answer: Any = None) -> None:
        self.answer = answer
        self.args: tuple[Any, ...] = ()
        self.kwargs: dict[str, Any] = {}
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.args, self.kwargs = args, kwargs
        self.calls.append((args, kwargs))
        return self.answer

    @property
    def last_call(self) -> tuple[tuple[Any, ...], dict[str, Any]]:
        return self.args, self.kwargs

    def asked_with(self, value: object) -> bool:
        return any(given is value for given in self.kwargs.values())

    @property
    def handed(self) -> tuple[Any, ...]:
        return tuple(self.kwargs.values())

    @property
    def asked(self) -> bool:
        return self.calls != []


class Raising:
    def __init__(self) -> None:
        self.message = word()

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(self.message)


class FakeCadence:
    def __init__(self, live: object = None, holder: object = None) -> None:
        self.state_root = folder(word())
        self.live = live
        self.holder = holder
        self.slot_reads: list[str | None] = []
        self.gate_searches: list[handle.Session] = []
        self.declaration = folder(word(), word())

    def hook_state_root(self) -> str:
        return self.state_root

    def work_product_path(self, transcript: handle.Session) -> str:
        return self.declaration

    def live_peer_gate(self, transcript: handle.Session, temp_root: str | None = None) -> object:
        self.gate_searches.append(transcript)
        return self.live

    def gate_slot_holder(self, directory: str | None = None) -> object:
        self.slot_reads.append(directory)
        return self.holder


def open_item() -> tuple[str, str]:
    return word(), word()
