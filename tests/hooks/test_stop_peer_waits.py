import dataclasses
import json
import os
from typing import Any

from harness.hooks import declaration_fields
from harness.hooks import stop_check as check
from harness.hooks import work_product_closure as closure
from harness.shared import claude_code_protocol, claude_temp, plain_words, safe_names
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, bound, fake_adapters, narrowed
from tests.hooks.stop_bench import Raising, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


class DeclarationCadence:
    def __init__(self) -> None:
        self.declaration = folder(word(), word())
        self.asked: list[handle.Session] = []

    def work_product_path(self, transcript: handle.Session) -> str:
        self.asked.append(transcript)
        return self.declaration


@dataclasses.dataclass(frozen=True)
class PeerCall:
    repo: str
    entry: dict[str, Any]
    live: list[str]
    declaration: Any
    workspace: str
    max_age: Any
    moment: Any


@dataclasses.dataclass(frozen=True)
class HandoffCall:
    named: dict[str, Any]
    live: list[str]
    row: Any
    session: str | None
    max_age: Any
    moment: Any


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.slot = folder(word())
        self.workspace = folder(word())
        self.session = generated.session_id()
        self.transcript = transcript_fixtures.placed(folder(word()), self.session)
        self.cadence: DeclarationCadence | None = DeclarationCadence()
        self.repos: dict[str, list[Any]] = {}
        self.data: Any = {declaration_fields.REPOS: self.repos}
        self.read: list[str] = []
        self.peers = Recorder([])
        self.rows = Recorder({})
        self.closure: Any = Recorder(None)
        self.waited = Recorder()
        self.peer_verdict = Recorder((closure.WAITING, word()))
        self.handoff_verdict = Recorder((closure.WAITING, word()))
        self.peer_declaration = Recorder(folder(word(), word()))
        self.max_age: float | None = float(generated.number())
        self.now = float(generated.number())
        self.board = word()
        self.errors: list[BaseException] = []

    def declaration(self, path: str) -> Any:
        self.read.append(path)
        return self.data

    @property
    def waits(self) -> check.PeerWaits:
        return check.PeerWaits(
            cadence_module=lambda: self.cadence,
            reachable_peers=self.peers,
            handoff_rows_read=self.rows,
            closure_problem=self.closure,
            read_declaration=self.declaration,
            read_waited=self.waited,
            verify_peer_wait=self.peer_verdict,
            verify_handoff_wait=self.handoff_verdict,
            peer_declaration=self.peer_declaration,
            peer_wait_max=lambda: self.max_age,
            board_url=lambda: self.board,
            files=self.files,
            slot_root=lambda: self.slot,
            workspace_root=lambda: self.workspace,
            clock=lambda: self.now,
            record=self.errors.append,
        )

    def item(self, repo: str, **fields: Any) -> str:
        text = generated.text()
        self.repos.setdefault(repo, []).append({declaration_fields.ITEM: text, **fields})
        return text

    def holder(self, owner: str, mark: str | None = None) -> None:
        record = json.dumps({claude_temp.GATE_SLOT_OWNER: owner})
        self.files.write_text(os.path.join(self.slot, check.GATE_SLOT_FILE), record if mark is None else mark + record)

    def found(self) -> Any:
        return check.declared_peer_waits(self.transcript, peer_waits=self.waits)

    def queued(self, text: str, workspace: str | None = None) -> bool:
        return check.queued_on_peer_waits(text, self.transcript, workspace, peer_waits=self.waits)


def peer_wait(peer: str) -> dict[str, Any]:
    return {declaration_fields.WAITS_ON: {declaration_fields.PEER: peer}}


def handoff_wait(peer: str, row: str) -> dict[str, Any]:
    return {declaration_fields.WAITS_ON: {declaration_fields.PEER: peer, declaration_fields.HANDOFF: row}}


def done() -> dict[str, Any]:
    return {declaration_fields.DONE: True}


def peer_call(bench: Bench) -> PeerCall:
    return PeerCall(*bench.peer_verdict.args)


def handoff_call(bench: Bench) -> HandoffCall:
    return HandoffCall(*bench.handoff_verdict.args)


def queued_line(name: str) -> str:
    return check.QUEUED_TOKEN + plain_words.SPACE + name


def owner(session: str) -> str:
    return word() + plain_words.SPACE + check.SLOT_OWNER_SESSION + session


def test_must_read_nothing_when_the_cadence_hook_did_not_load() -> None:
    bench = Bench()
    bench.cadence = None
    assert (bench.found(), bench.read) == (None, [])


def test_must_read_nothing_with_no_transcript() -> None:
    bench = Bench()
    assert (check.declared_peer_waits(handle.EMPTY, peer_waits=bench.waits), bench.read) == (None, [])


def test_must_read_the_declaration_the_cadence_hook_names_for_the_transcript() -> None:
    bench = Bench()
    cadence = narrowed(bench.cadence, DeclarationCadence)
    bench.found()
    assert (cadence.asked, bench.read) == ([bench.transcript], [cadence.declaration])


def test_must_read_nothing_from_a_declaration_with_no_repos() -> None:
    bench = Bench()
    bench.data = {}
    assert bench.found() is None


def test_must_read_nothing_from_no_declaration() -> None:
    bench = Bench()
    bench.data = None
    assert bench.found() is None


def running(bench: Bench) -> str:
    peer = generated.session_id()
    bench.peers.answer = [*bench.peers.answer, {claude_code_protocol.REGISTRY_SESSION_ID: peer}]
    return peer


def waited_repos(bench: Bench) -> list[str]:
    asked, peer_declaration, workspace = bench.waited.args
    assert (peer_declaration, workspace) == (bench.peer_declaration, bench.workspace)
    return [repo for repo, _ in asked]


def test_must_read_every_waited_checkout_in_one_ask() -> None:
    bench, first, second = Bench(), generated.repo_name(), generated.repo_name()
    bench.item(first, **peer_wait(running(bench)))
    bench.item(second, **peer_wait(running(bench)))
    bench.found()
    assert (waited_repos(bench), bench.waited.calls) == ([first, second], [bench.waited.last_call])


def test_control_a_wait_on_a_peer_not_running_reads_no_checkout() -> None:
    bench = Bench()
    running(bench)
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    bench.found()
    assert waited_repos(bench) == []


def test_control_a_wait_with_no_age_allowed_reads_no_checkout() -> None:
    bench = Bench()
    bench.max_age = None
    bench.item(generated.repo_name(), **peer_wait(running(bench)))
    bench.found()
    assert waited_repos(bench) == []


def test_control_a_done_wait_and_an_item_with_none_ask_for_no_checkout() -> None:
    bench = Bench()
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()), **done())
    bench.item(generated.repo_name())
    bench.found()
    assert waited_repos(bench) == []


def test_must_list_an_open_item_with_no_wait_as_unwaited() -> None:
    bench = Bench()
    text = bench.item(generated.repo_name())
    assert bench.found() == ([], [text])


def test_control_a_done_item_is_neither_waited_nor_unwaited() -> None:
    bench = Bench()
    bench.item(generated.repo_name(), **done(), **peer_wait(generated.session_id()))
    assert (bench.found(), bench.peer_verdict.asked) == (([], []), False)


def test_must_skip_an_item_with_no_text() -> None:
    bench = Bench()
    bench.repos[generated.repo_name()] = [{declaration_fields.ITEM: generated.number()}]
    assert bench.found() == ([], [])


def test_must_judge_a_peer_wait_by_the_peer_verdict() -> None:
    bench = Bench()
    repo, peer = generated.repo_name(), generated.session_id()
    text = bench.item(repo, **peer_wait(peer))
    state, detail = bench.peer_verdict.answer
    assert bench.found() == ([(repo, text, state, detail, peer)], [])


def test_must_hand_the_peer_wait_the_workspace_holding_the_main_checkouts() -> None:
    bench = Bench()
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    bench.found()
    assert peer_call(bench).workspace == bench.workspace


def test_must_hand_the_peer_wait_the_peer_declaration() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.found()
    assert (bench.peer_declaration.args, peer_call(bench).declaration) == ((peer,), bench.peer_declaration.answer)


def test_must_hand_the_peer_wait_the_budget_and_the_moment() -> None:
    bench = Bench()
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    bench.found()
    call = peer_call(bench)
    assert (call.max_age, call.moment) == (bench.max_age, bench.now)


def test_must_read_the_waited_peer_trimmed_and_in_lowercase() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.item(generated.repo_name(), **peer_wait(plain_words.SPACE + peer.upper() + plain_words.SPACE))
    [measured], _ = bench.found()
    *_, waited = measured
    assert waited == peer


def test_must_hand_both_waits_the_live_peers() -> None:
    bench = Bench()
    live = generated.session_id()
    bench.peers.answer = [{claude_code_protocol.REGISTRY_SESSION_ID: live}]
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    bench.found()
    assert (bench.peers.args, peer_call(bench).live) == ((bench.transcript,), [live])


def test_must_read_the_live_peers_once_for_every_wait() -> None:
    bench = Bench()
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    bench.found()
    assert bench.peers.calls == [bench.peers.last_call]


def test_must_tell_the_peer_wait_the_peer_gates_when_its_session_holds_the_slot() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.holder(owner(peer))
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.found()
    assert bench.peer_verdict.handed == (True,)


def test_must_read_a_slot_owner_in_capitals() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.holder(owner(peer.upper()))
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.found()
    assert bench.peer_verdict.handed == (True,)


def test_must_read_a_slot_holder_behind_a_byte_order_mark() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.holder(owner(peer), plain_words.BYTE_ORDER_MARK)
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.found()
    assert bench.peer_verdict.handed == (True,)


def test_control_a_slot_another_session_holds_is_no_peer_gate() -> None:
    bench = Bench()
    bench.holder(owner(generated.session_id()))
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    bench.found()
    assert bench.peer_verdict.handed == (False,)


def test_control_an_owner_naming_no_session_is_no_peer_gate() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.holder(word() + plain_words.SPACE + peer)
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.found()
    assert bench.peer_verdict.handed == (False,)


def test_control_no_slot_record_is_no_peer_gate() -> None:
    bench = Bench()
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    bench.found()
    assert bench.peer_verdict.handed == (False,)


def test_control_an_unparsable_slot_record_is_no_peer_gate() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.files.write_text(os.path.join(bench.slot, check.GATE_SLOT_FILE), word())
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.found()
    assert bench.peer_verdict.handed == (False,)


def test_control_a_slot_record_that_is_no_mapping_is_no_peer_gate() -> None:
    bench = Bench()
    bench.files.write_text(os.path.join(bench.slot, check.GATE_SLOT_FILE), json.dumps([word()]))
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    bench.found()
    assert bench.peer_verdict.handed == (False,)


def test_must_judge_a_wait_that_is_no_mapping_as_a_peer_wait_naming_no_peer() -> None:
    bench = Bench()
    repo = generated.repo_name()
    text = bench.item(repo, **{declaration_fields.WAITS_ON: word()})
    state, detail = bench.peer_verdict.answer
    assert (bench.found(), bench.peer_verdict.handed) == (([(repo, text, state, detail, None)], []), (False,))


def test_must_judge_a_handoff_wait_by_the_handoff_verdict() -> None:
    bench = Bench()
    repo, peer = generated.repo_name(), generated.session_id()
    text = bench.item(repo, **handoff_wait(peer, word()))
    state, detail = bench.handoff_verdict.answer
    assert (bench.found(), bench.peer_verdict.asked) == (([(repo, text, state, detail, peer)], []), False)


def test_must_read_the_board_rows_the_board_names() -> None:
    bench = Bench()
    bench.item(generated.repo_name(), **handoff_wait(generated.session_id(), word()))
    bench.found()
    assert bench.rows.args == (bench.transcript, bench.board)


def test_must_hand_the_handoff_wait_the_row_it_names_trimmed_and_in_lowercase() -> None:
    bench = Bench()
    row, data = word(), {word(): word()}
    bench.rows.answer = {row: data}
    bench.item(
        generated.repo_name(),
        **handoff_wait(generated.session_id(), plain_words.SPACE + row.upper() + plain_words.SPACE),
    )
    bench.found()
    assert handoff_call(bench).row == data


def test_must_hand_the_handoff_wait_this_session_and_the_live_peers() -> None:
    bench = Bench()
    live = generated.session_id()
    bench.peers.answer = [{claude_code_protocol.REGISTRY_SESSION_ID: live}]
    bench.item(generated.repo_name(), **handoff_wait(generated.session_id(), word()))
    bench.found()
    call = handoff_call(bench)
    assert (call.live, call.session) == ([live], bench.session)


def test_must_hand_the_handoff_wait_the_budget_and_the_moment() -> None:
    bench = Bench()
    bench.item(generated.repo_name(), **handoff_wait(generated.session_id(), word()))
    bench.found()
    call = handoff_call(bench)
    assert (call.max_age, call.moment) == (bench.max_age, bench.now)


def test_must_earn_a_queued_line_naming_every_waited_peer() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.item(generated.repo_name(), **peer_wait(peer))
    assert bench.queued(queued_line(peer)) is True


def test_must_earn_a_queued_line_naming_the_peer_by_its_short_id() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.item(generated.repo_name(), **peer_wait(peer))
    assert bench.queued(queued_line(peer[: safe_names.SHORT_ID_LENGTH])) is True


def test_control_a_queued_line_naming_another_peer_earns_nothing() -> None:
    bench = Bench()
    bench.item(generated.repo_name(), **peer_wait(generated.session_id()))
    assert bench.queued(queued_line(generated.session_id())) is False


def test_must_refuse_while_an_open_item_waits_on_nothing() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.item(generated.repo_name())
    assert bench.queued(queued_line(peer)) is False


def test_must_refuse_while_a_wait_has_expired() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.peer_verdict.answer = (closure.EXPIRED, word())
    bench.item(generated.repo_name(), **peer_wait(peer))
    assert bench.queued(queued_line(peer)) is False


def test_must_refuse_with_no_waited_item() -> None:
    bench = Bench()
    assert bench.queued(queued_line(generated.session_id())) is False


def test_must_refuse_while_the_work_product_is_otherwise_open() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.closure.answer = word()
    bench.item(generated.repo_name(), **peer_wait(peer))
    assert bench.queued(queued_line(peer)) is False


def test_must_read_nothing_for_a_stop_with_no_queued_line() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.item(generated.repo_name(), **peer_wait(peer))
    assert (bench.queued(check.WAITING_TOKEN + plain_words.SPACE + peer), bench.read) == (False, [])


def test_must_read_nothing_for_a_queued_line_with_no_transcript() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.item(generated.repo_name(), **peer_wait(peer))
    queued = check.queued_on_peer_waits(queued_line(peer), handle.EMPTY, peer_waits=bench.waits)
    assert (queued, bench.read) == (False, [])


def test_must_refuse_when_the_cadence_hook_did_not_load() -> None:
    bench = Bench()
    bench.cadence = None
    assert bench.queued(queued_line(generated.session_id())) is False


def test_must_hand_the_closure_check_the_workspace_named() -> None:
    bench = Bench()
    peer, workspace = generated.session_id(), folder(word())
    line = queued_line(peer)
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.queued(line, workspace)
    assert bench.closure.args == (bench.cadence, bench.transcript, workspace, line)


def test_must_hand_the_closure_check_the_bundles_workspace_when_none_is_named() -> None:
    bench = Bench()
    peer = generated.session_id()
    line = queued_line(peer)
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.queued(line)
    assert bench.closure.args == (bench.cadence, bench.transcript, bench.workspace, line)


def test_must_excuse_the_waited_repo_from_the_closure_in_any_case() -> None:
    bench = Bench()
    repo, peer = generated.repo_name(), generated.session_id()
    bench.item(repo, **peer_wait(peer))
    bench.queued(queued_line(peer))
    assert picks.last(bench.closure.handed)(repo.upper(), word()) is True


def test_control_another_repo_is_not_excused_from_the_closure() -> None:
    bench = Bench()
    peer = generated.session_id()
    bench.item(generated.repo_name(), **peer_wait(peer))
    bench.queued(queued_line(peer))
    assert picks.last(bench.closure.handed)(generated.repo_name(), word()) is False


def test_must_record_a_check_that_raised_and_refuse() -> None:
    bench = Bench()
    peer = generated.session_id()
    raising = Raising()
    bench.closure = raising
    bench.item(generated.repo_name(), **peer_wait(peer))
    assert (bench.queued(queued_line(peer)), str(picks.last(bench.errors))) == (False, raising.message)


def test_must_build_the_live_bundle_from_the_module_checks() -> None:
    adapters = fake_adapters()
    waits = check.process_peer_waits(adapters)
    closure, rows = waits.closure_problem, waits.handoff_rows_read
    assert (*bound(closure), *bound(rows), waits.files) == (
        check.closure_problem,
        dict(items=adapters),
        check.handoff_rows_read,
        dict(results=adapters),
        adapters.files,
    )
