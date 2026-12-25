import copy
import itertools
import json
import os
from collections.abc import Callable
from typing import Any

import pytest

from harness.hooks import card_owed, session_name_check
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, plain_words, safe_names, session_home
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.test_stop_registry import State
from tests.words import line, word


def queued_line(*words: str) -> str:
    return check.QUEUED_TOKEN + plain_words.SPACE + line(*words)


def allowed() -> str:
    return check.ALLOW_PREFIX + word()


class Bench:
    def __init__(self) -> None:
        self.session = generated.session_id()
        self.peer = generated.session_id()
        self.raises: Exception | None = None
        self.noted: list[tuple[str, list[str]]] = []
        self.errors: list[BaseException] = []

    def peers(self, transcript: handle.Session) -> list[dict[str, Any]]:
        if self.raises is not None:
            raise self.raises
        return [{protocol.REGISTRY_SESSION_ID: self.peer}, {protocol.REGISTRY_SESSION_ID: generated.session_id()}]

    def note(self, waiter: str, peers: list[str]) -> None:
        self.noted.append((waiter, peers))

    def stop(self, signal: str, text: str) -> None:
        waits = check.StopWaits(reachable_peers=self.peers, note=self.note, record=self.errors.append)
        check.note_stop_wait(self.session, signal, {protocol.LAST_ASSISTANT_MESSAGE: text}, handle.EMPTY, waits=waits)


@pytest.mark.parametrize("ending", [check.ALLOW_PREFIX, check.EJECT_PREFIX])
def test_must_note_the_peer_an_ended_queued_stop_names(ending: str) -> None:
    bench = Bench()
    bench.stop(ending + word(), queued_line(word(), bench.peer, word()))
    assert bench.noted == [(bench.session, [bench.peer])]


def test_must_note_a_peer_named_by_the_short_form_of_its_id() -> None:
    bench = Bench()
    bench.stop(allowed(), queued_line(word(), bench.peer[: safe_names.SHORT_ID_LENGTH], word()))
    assert bench.noted == [(bench.session, [bench.peer])]


@pytest.mark.parametrize("words", [queued_line, line])
def test_control_a_refused_stop_leaves_the_noted_wait_alone(words: Callable[..., str]) -> None:
    bench = Bench()
    bench.stop(check.BLOCK_SIGNAL_PREFIX + word(), words(bench.peer))
    assert bench.noted == []


def test_control_a_peer_named_outside_a_queued_line_is_not_noted() -> None:
    bench = Bench()
    bench.stop(allowed(), line(word(), bench.peer))
    assert bench.noted == [(bench.session, [])]


def test_control_a_queued_stop_naming_no_running_peer_notes_nobody() -> None:
    bench = Bench()
    bench.stop(allowed(), queued_line(generated.session_id()))
    assert bench.noted == [(bench.session, [])]


def test_must_record_a_registry_read_that_raises_and_note_nothing() -> None:
    bench = Bench()
    bench.raises = OSError(word())
    bench.stop(allowed(), queued_line(bench.peer))
    assert (bench.errors, bench.noted) == ([bench.raises], [])


def test_must_keep_the_live_wait_where_the_named_session_reads_it() -> None:
    files, waiter, peer = FakeFiles(), generated.session_id(), generated.session_id()
    adapters = fake_adapters(files)
    check.process_stop_waits(adapters).note(waiter, [peer])
    folder = os.path.join(claude_temp.gate_slot_root_of(adapters), card_owed.STOP_WAITS_FOLDER)
    row = json.loads(files.read_text(os.path.join(folder, waiter + session_home.JSON_SUFFIX)))
    assert (row[card_owed.STOP_WAITER], list(row[card_owed.STOP_PEERS])) == (waiter, [peer])


class Registry:
    def __init__(self) -> None:
        self.own, self.domain = generated.session_id(), word()
        self.pids = itertools.count(generated.number())
        self.states: dict[int, State] = {}
        self.adapters = copy.replace(fake_adapters(FakeFiles()), process_status=self.states.__getitem__)
        self.enter(self.own, word())

    def enter(self, session: str, socket: str | None, state: State | None = None) -> None:
        pid = next(self.pids)
        self.states[pid] = state or State()
        entry = {
            protocol.REGISTRY_SESSION_ID: session,
            protocol.PID_DOMAIN: self.domain,
            protocol.REGISTRY_PID: pid,
            protocol.REGISTRY_PROC_START: str(generated.number()),
            protocol.REGISTRY_UPDATED_AT: generated.number(),
            protocol.REGISTRY_SOCKET: socket,
        }
        name = session + session_home.JSON_SUFFIX
        registry = session_name_check.registry_in(self.adapters.environ)
        self.adapters.files.write_text(os.path.join(registry, name), json.dumps(entry))

    def addresses(self) -> dict[str, str]:
        return check.running_addresses(self.own, adapters=self.adapters)


def test_must_address_a_running_peer_at_its_socket() -> None:
    registry, peer, socket = Registry(), generated.session_id(), word()
    registry.enter(peer, socket)
    assert registry.addresses() == {peer: protocol.UDS_SCHEME + socket}


def test_control_a_peer_whose_process_is_gone_has_no_address() -> None:
    registry = Registry()
    registry.enter(generated.session_id(), word(), State(active=False))
    assert registry.addresses() == {}


def test_control_a_running_peer_with_no_socket_has_no_address() -> None:
    registry = Registry()
    registry.enter(generated.session_id(), None)
    assert registry.addresses() == {}


def test_must_hand_the_live_cards_the_running_peers_addresses() -> None:
    registry, peer, socket = Registry(), generated.session_id(), word()
    registry.enter(peer, socket)
    addresses = card_owed.process_cards(registry.adapters).addresses(registry.own)
    assert picks.first(addresses.items()) == (peer, protocol.UDS_SCHEME + socket)
