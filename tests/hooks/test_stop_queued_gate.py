import copy
import dataclasses
import os
from collections.abc import Callable
from typing import Any

from harness.hooks import landing_claims, landing_words
from harness.hooks import stop_check as check
from harness.hooks import work_product_closure as closure
from harness.shared import claude_code_protocol, plain_words, safe_names, session_home
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, narrowed
from tests.hooks import test_stop_peer_waits as peer_waits
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder, open_item
from tests.words import folder, line, word

PARAGRAPH = os.linesep + os.linesep


@dataclasses.dataclass
class Bench:
    cadence: FakeCadence
    declaration: Recorder
    closure: Recorder
    files: FakeFiles
    errors: list[BaseException]
    statuses: Recorder
    queues: check.Queues


def bench(
    cadence: FakeCadence | None = None,
    declaration: tuple[str, str] | None = None,
    closure: str | None = None,
    turn: str | None = None,
    ahead: bool = False,
    peers: list[dict[str, Any]] | None = None,
    declared: set[str] | None = None,
    unlanded: bool = True,
    held: tuple[tuple[str, str, str], ...] = (),
) -> Bench:
    hook = FakeCadence() if cadence is None else cadence
    declaration_check, closure_check = Recorder(declaration), Recorder(closure)
    files = FakeFiles()
    errors: list[BaseException] = []
    statuses = Recorder()
    queues = check.Queues(
        cadence_module=lambda: hook,
        declaration_problem=declaration_check,
        closure_problem=closure_check,
        queued_behind_a_turn=lambda *args: turn,
        peer_ahead_in_queue=lambda *args: ahead,
        reachable_peers=lambda transcript: list(peers or []),
        declared_repo_names=lambda transcript: set(declared or set()),
        checkout_unlanded=lambda checkout: unlanded,
        main_checkout_held=lambda repo, peer, checkout: (repo, peer, checkout) in held,
        read_peer_statuses=statuses,
        files=files,
        worktrees=folder(word()),
        workspace_root=lambda: folder(word()),
        record=errors.append,
    )
    return Bench(hook, declaration_check, closure_check, files, errors, statuses, queues)


def without_cadence() -> Bench:
    found = bench()
    return copy.replace(found, queues=copy.replace(found.queues, cadence_module=lambda: None))


def raising_declaration() -> Bench:
    found = bench(cadence=FakeCadence(holder=word()))
    return copy.replace(found, queues=copy.replace(found.queues, declaration_problem=Raising()))


def session_id() -> str:
    return word() + word()


def short_id(session: str) -> str:
    return session[: safe_names.SHORT_ID_LENGTH]


def queued_line(*words: str) -> str:
    return check.QUEUED_TOKEN + plain_words.SPACE + line(*words)


def message(*paragraphs: str) -> str:
    return PARAGRAPH.join(paragraphs)


def landing_line() -> str:
    return queued_line(picks.first(landing_claims.LANDING_CONDITIONS), word(), landing_words.COMMIT, word())


def fenced(text: str) -> str:
    return os.linesep.join((plain_words.FENCE, text, plain_words.FENCE))


def peer_entry(session: str, socket: str) -> dict[str, Any]:
    return {claude_code_protocol.REGISTRY_SESSION_ID: session, claude_code_protocol.REGISTRY_SOCKET: socket}


def addressed(socket: str) -> tuple[str, ...]:
    return (claude_code_protocol.UDS_SCHEME + socket,)


@dataclasses.dataclass
class Peer:
    session: str
    socket: str
    repo: str

    @property
    def entry(self) -> dict[str, Any]:
        return peer_entry(self.session, self.socket)

    @property
    def to(self) -> tuple[str, ...]:
        return addressed(self.socket)

    def line(self) -> str:
        return message(line(word()), queued_line(word(), short_id(self.session)))

    def worktree(self, root: str) -> str:
        return os.path.join(root, self.session, self.repo)


def new_peer() -> Peer:
    return Peer(session_id(), word(), word())


def peer_bench(peer: Peer, unlanded: bool = True, declared: set[str] | None = None, root: str | None = None) -> Bench:
    found = bench(peers=[peer.entry], declared={peer.repo} if declared is None else declared, unlanded=unlanded)
    found.files.make_dirs(os.path.join(peer.worktree(root or found.queues.worktrees), session_home.DOT_GIT))
    return found


def queued(text: str, found: Bench, messaged: bool = False, messaged_to: tuple[str, ...] = (), **options: Any) -> bool:
    return check.queued_for_a_gate(
        text, messaged, handle.named(folder(word())), messaged_to=messaged_to, queues=found.queues, **options
    )


def test_must_earn_a_queued_stop_behind_a_live_peer_gate_in_a_turn_that_messaged() -> None:
    assert queued(queued_line(word()), bench(cadence=FakeCadence(live=word())), messaged=True) is True


def test_control_a_live_peer_gate_with_no_message_this_turn_earns_nothing() -> None:
    assert queued(queued_line(word()), bench(cadence=FakeCadence(live=word()))) is False


def test_must_earn_a_queued_stop_behind_a_held_slot_with_no_message() -> None:
    assert queued(queued_line(word()), bench(cadence=FakeCadence(holder=word()))) is True


def test_must_search_no_peer_for_a_gate_behind_a_held_slot() -> None:
    found = bench(cadence=FakeCadence(holder=word()))
    queued(queued_line(word()), found, messaged=True)
    assert found.cadence.gate_searches == []


def test_must_search_no_peer_for_a_gate_behind_a_turn_the_queue_handed_one() -> None:
    found = bench(turn=word())
    queued(queued_line(word()), found, messaged=True)
    assert found.cadence.gate_searches == []


def test_control_a_free_slot_searches_the_peers_for_a_gate() -> None:
    found = bench()
    queued(queued_line(word()), found, messaged=True)
    assert found.cadence.gate_searches != []


def test_must_earn_a_queued_stop_behind_a_turn_the_queue_handed_a_peer() -> None:
    assert queued(queued_line(word()), bench(turn=word())) is True


def test_must_refuse_a_queued_stop_while_the_declaration_is_open() -> None:
    assert queued(queued_line(word()), bench(cadence=FakeCadence(holder=word()), declaration=open_item())) is False


def test_must_ask_the_declaration_check_to_look_past_a_pending_approval() -> None:
    found = bench(cadence=FakeCadence(holder=word()))
    queued(queued_line(word()), found)
    assert found.declaration.kwargs == {check.ALLOW_PENDING_APPROVAL: True}


def test_must_refuse_a_queued_stop_behind_a_held_slot_with_a_closure_problem() -> None:
    assert queued(queued_line(word()), bench(cadence=FakeCadence(holder=word()), closure=word())) is False


def test_must_judge_a_held_slot_wait_as_a_gate_wait_with_no_blocked_check() -> None:
    found = bench(cadence=FakeCadence(holder=word()))
    queued(queued_line(word()), found)
    assert found.closure.handed == (True,)


def test_must_judge_a_named_peer_wait_as_no_gate_wait() -> None:
    peer = new_peer()
    found = peer_bench(peer)
    queued(peer.line(), found, messaged=True, messaged_to=peer.to)
    assert picks.first(found.closure.handed) is False


def test_must_hand_the_closure_the_peer_s_change_check() -> None:
    peer = new_peer()
    found = peer_bench(peer)
    queued(peer.line(), found, messaged=True, messaged_to=peer.to)
    assert picks.last(found.closure.handed)(peer.repo, folder(word(), peer.repo)) is True


def test_control_a_queued_line_naming_no_gate_no_landing_and_no_peer_earns_nothing() -> None:
    assert queued(queued_line(word()), bench()) is False


def test_must_read_the_slot_folder_the_caller_names() -> None:
    found, slot = bench(cadence=FakeCadence(holder=word())), folder(word())
    queued(queued_line(word()), found, slot_directory=slot)
    assert found.cadence.slot_reads == [slot]


def test_must_earn_a_queued_stop_on_a_messaged_peer_running_here_with_unlanded_work() -> None:
    peer = new_peer()
    assert queued(peer.line(), peer_bench(peer), messaged=True, messaged_to=peer.to) is True


def test_must_read_the_peer_worktrees_under_the_folder_the_caller_names() -> None:
    peer, root = new_peer(), folder(word())
    found = peer_bench(peer, root=root)
    assert queued(peer.line(), found, messaged=True, messaged_to=peer.to, worktrees=root) is True


def test_control_the_peer_worktrees_under_another_folder_are_not_read() -> None:
    peer = new_peer()
    found = peer_bench(peer, root=folder(word()))
    assert queued(peer.line(), found, messaged=True, messaged_to=peer.to) is False


def test_control_the_same_peer_with_nothing_unlanded_earns_nothing() -> None:
    peer = new_peer()
    assert queued(peer.line(), peer_bench(peer, unlanded=False), messaged=True, messaged_to=peer.to) is False


def test_control_a_peer_not_running_here_earns_nothing() -> None:
    peer = new_peer()
    assert queued(peer.line(), bench(declared={peer.repo}), messaged=True, messaged_to=peer.to) is False


def test_control_a_queued_token_mid_line_earns_nothing() -> None:
    text = line(word(), check.QUEUED_TOKEN, word())
    assert queued(text, bench(cadence=FakeCadence(holder=word()))) is False


def test_control_a_fenced_queued_line_earns_nothing() -> None:
    assert queued(fenced(queued_line(word())), bench(cadence=FakeCadence(holder=word()))) is False


def test_control_a_cadence_hook_that_cannot_load_earns_nothing() -> None:
    assert queued(queued_line(word()), without_cadence(), messaged=True) is False


def test_must_record_a_read_that_raised_and_earn_nothing() -> None:
    found = raising_declaration()
    assert (queued(queued_line(word()), found), found.errors) == (False, [picks.first(found.errors)])


def test_must_earn_a_queued_stop_on_the_operator_s_landing_with_the_work_closed() -> None:
    assert queued(landing_line(), bench()) is True


def test_control_a_landing_wait_with_an_open_declaration_earns_nothing() -> None:
    assert queued(landing_line(), bench(declaration=open_item())) is False


def test_control_a_landing_wait_with_a_closure_problem_earns_nothing() -> None:
    assert queued(landing_line(), bench(closure=word())) is False


def test_must_disclose_the_gate_on_a_landing_while_a_peer_is_ahead_in_the_queue() -> None:
    found = bench(ahead=True)
    queued(landing_line(), found)
    assert found.closure.asked_with(check.landing_discloses_the_gate)


def test_control_a_landing_with_no_peer_ahead_owes_the_gate_now() -> None:
    found = bench()
    queued(landing_line(), found)
    assert found.closure.asked_with(check.gate_can_start_now)


def test_must_read_a_queued_wait_on_the_operator_s_landing() -> None:
    assert check.queued_on_operator_landing(message(line(word()), landing_line())) is True


def test_control_a_queued_wait_on_a_peer_s_gate_is_no_landing() -> None:
    assert check.queued_on_operator_landing(message(line(word()), queued_line(word()))) is False


def test_control_a_landing_in_prose_with_no_token_is_no_landing_wait() -> None:
    text = line(word(), picks.first(landing_claims.LANDING_CONDITIONS), word(), landing_words.COMMIT, word())
    assert check.queued_on_operator_landing(text) is False


def test_control_a_landing_in_prose_beside_another_queued_line_is_no_landing_wait() -> None:
    prose = line(word(), picks.first(landing_claims.LANDING_CONDITIONS), word(), landing_words.COMMIT, word())
    assert check.queued_on_operator_landing(message(prose, queued_line(word()))) is False


def named(text: str, messaged_to: tuple[str, ...], peer: Peer) -> str | None:
    queues = bench(peers=[peer.entry]).queues
    return check.queued_on_a_messaged_peer(text, messaged_to, handle.named(folder(word())), queues=queues)


def test_must_name_a_peer_named_by_its_short_id_and_addressed_this_turn() -> None:
    peer = new_peer()
    assert named(peer.line(), peer.to, peer) == peer.session


def test_must_name_a_peer_named_by_its_full_session_id() -> None:
    peer = new_peer()
    assert named(message(line(word()), queued_line(word(), peer.session)), peer.to, peer) == peer.session


def test_control_a_peer_named_but_not_addressed_this_turn_is_none() -> None:
    peer = new_peer()
    assert named(peer.line(), addressed(word()), peer) is None


def test_control_a_peer_addressed_but_not_named_on_the_line_is_none() -> None:
    peer = new_peer()
    assert named(queued_line(word()), peer.to, peer) is None


def test_control_no_message_this_turn_names_no_peer() -> None:
    peer = new_peer()
    assert named(peer.line(), (), peer) is None


def unlanded_checkouts(peer: Peer, found: Bench) -> list[str]:
    return check.peer_unlanded_checkouts(peer.session, handle.named(folder(word())), queues=found.queues)


def test_must_wait_on_a_peer_worktree_of_a_declared_repo_holding_unlanded_work() -> None:
    peer = new_peer()
    found = peer_bench(peer)
    assert unlanded_checkouts(peer, found) == [peer.worktree(found.queues.worktrees)]


def test_control_a_peer_worktree_of_a_repo_this_session_does_not_declare_is_not_waited_on() -> None:
    peer = new_peer()
    assert unlanded_checkouts(peer, peer_bench(peer, declared={word()})) == []


def test_control_a_landed_peer_worktree_is_not_waited_on() -> None:
    peer = new_peer()
    assert unlanded_checkouts(peer, peer_bench(peer, unlanded=False)) == []


def blocks(peer: Peer, found: Bench, waited: str, checkout: str | None = None) -> bool:
    blocked = check.peer_change_blocks(waited, handle.named(folder(word())), queues=found.queues)
    return blocked(peer.repo, checkout or folder(word(), peer.repo))


def test_must_excuse_a_checkout_while_the_peer_worktree_holds_a_change_origin_lacks() -> None:
    peer = new_peer()
    assert blocks(peer, peer_bench(peer), peer.session) is True


def test_control_a_peer_worktree_landed_on_origin_excuses_nothing() -> None:
    peer = new_peer()
    assert blocks(peer, peer_bench(peer, unlanded=False), peer.session) is False


def test_control_a_peer_no_reachable_session_names_excuses_nothing() -> None:
    peer = new_peer()
    assert blocks(peer, peer_bench(peer), session_id()) is False


def test_control_the_peer_checkout_itself_is_never_its_own_excuse() -> None:
    peer = new_peer()
    found = peer_bench(peer)
    assert blocks(peer, found, peer.session, peer.worktree(found.queues.worktrees)) is False


@dataclasses.dataclass
class Shared:
    peer: Peer
    workspace: str
    bench: Bench

    @property
    def checkout(self) -> str:
        return os.path.join(self.workspace, self.peer.repo)

    def unlanded(self) -> list[str]:
        own = handle.named(folder(word()))
        return check.peer_unlanded_checkouts(self.peer.session, own, workspace=self.workspace, queues=self.bench.queues)

    def blocks(self, checkout: str) -> bool:
        own = handle.named(folder(word()))
        blocked = check.peer_change_blocks(self.peer.session, own, workspace=self.workspace, queues=self.bench.queues)
        return blocked(self.peer.repo, checkout)


def shared_checkout(writer: str | None = None, declared: set[str] | None = None) -> Shared:
    peer, workspace = new_peer(), folder(word())
    checkout = os.path.join(workspace, peer.repo)
    found = bench(
        peers=[peer.entry],
        declared={peer.repo} if declared is None else declared,
        held=((peer.repo, writer or peer.session, checkout),),
    )
    found.files.make_dirs(checkout)
    return Shared(peer, workspace, found)


def test_must_wait_on_a_main_checkout_the_peer_changes_with_no_worktree_of_it() -> None:
    shared = shared_checkout()
    assert shared.unlanded() == [shared.checkout]


def test_must_read_a_peer_s_shared_checkouts_and_worktrees_in_one_ask() -> None:
    peer, apart, workspace = new_peer(), word(), folder(word())
    found = peer_bench(peer, declared={peer.repo, apart})
    checkout = os.path.join(workspace, apart)
    found.files.make_dirs(checkout)
    found.files.make_dirs(os.path.join(workspace, peer.repo))
    own = handle.named(folder(word()))
    check.peer_unlanded_checkouts(peer.session, own, workspace=workspace, queues=found.queues)
    asked = ([(apart, peer.session, checkout)], [peer.worktree(found.queues.worktrees)])
    assert found.statuses.calls == [(asked, {})]


def test_control_a_main_checkout_another_session_changes_is_not_waited_on() -> None:
    assert shared_checkout(writer=session_id()).unlanded() == []


def test_control_a_main_checkout_of_an_undeclared_repo_is_not_waited_on() -> None:
    assert shared_checkout(declared={word()}).unlanded() == []


def test_control_a_landed_worktree_of_the_repo_keeps_its_main_checkout_out_of_the_wait() -> None:
    shared = shared_checkout()
    shared.bench.files.make_dirs(shared.peer.worktree(shared.bench.queues.worktrees))
    assert shared.unlanded() == []


def test_must_excuse_the_main_checkout_the_peer_changes() -> None:
    shared = shared_checkout()
    assert shared.blocks(shared.checkout) is True


def test_control_a_checkout_apart_from_the_one_the_peer_changes_is_not_excused() -> None:
    shared = shared_checkout()
    assert shared.blocks(folder(word(), shared.peer.repo)) is False


def test_must_earn_a_queued_stop_on_a_messaged_peer_changing_the_main_checkout() -> None:
    shared = shared_checkout()
    peer = shared.peer
    assert queued(peer.line(), shared.bench, messaged=True, messaged_to=peer.to, workspace=shared.workspace) is True


def waits_of(found: Bench) -> check.Waits:
    reads = found.queues
    return check.Waits(
        cadence_module=reads.cadence_module,
        own_work_running=Recorder(False),
        own_gate_holds_slot=Recorder(False),
        own_gate_running=Recorder(False),
        own_gate_covers_open_items=Recorder(False),
        declaration_problem=reads.declaration_problem,
        closure_problem=reads.closure_problem,
        pending_items=Recorder(None),
        files=FakeFiles(),
        workspace_root=reads.workspace_root,
        record=reads.record,
    )


def rejected(
    text: str,
    found: Bench,
    messaged: bool = False,
    messaged_to: tuple[str, ...] = (),
    measured: peer_waits.Bench | None = None,
) -> Any:
    waiting = peer_waits.Bench() if measured is None else measured
    return check.unaccepted_wait_claim(
        text,
        messaged,
        waiting.transcript,
        messaged_to=messaged_to,
        queues=found.queues,
        waits=waits_of(found),
        peer_waits=waiting.waits,
    )


class Ungated:
    def __init__(self, *repos: str) -> None:
        self.repos = repos

    def __call__(self, *args: Any, blocked: Callable[[str, str], bool] | None = None, **kwargs: Any) -> str | None:
        return next((repo for repo in self.repos if blocked is None or not blocked(repo, folder(word(), repo))), None)


class Waiting:
    def __init__(self) -> None:
        self.waited, self.other = generated.repo_name(), generated.repo_name()
        self.peer = generated.session_id()
        ungated = Ungated(self.waited, self.other)
        self.measured = peer_waits.Bench()
        self.measured.closure = ungated
        self.measured.item(self.waited, **peer_waits.peer_wait(self.peer))
        found = bench(cadence=FakeCadence(holder=word()))
        self.found = copy.replace(found, queues=copy.replace(found.queues, closure_problem=ungated))

    def refusal(self, peer: str) -> Any:
        return rejected(queued_line(peer), self.found, measured=self.measured)


def test_must_name_the_repo_that_failed_beside_one_whose_wait_was_measured() -> None:
    waiting = Waiting()
    assert waiting.refusal(waiting.peer) == (check.QUEUED_TOKEN, waiting.other)


def test_control_a_wait_whose_peer_the_line_leaves_out_excuses_no_repo_from_the_refusal() -> None:
    waiting = Waiting()
    assert waiting.refusal(generated.session_id()) == (check.QUEUED_TOKEN, waiting.waited)


def test_control_an_expired_wait_excuses_no_repo_from_the_refusal() -> None:
    waiting = Waiting()
    waiting.measured.peer_verdict.answer = (closure.EXPIRED, word())
    assert waiting.refusal(waiting.peer) == (check.QUEUED_TOKEN, waiting.waited)


def test_must_owe_a_message_for_a_refused_queued_line_with_no_held_slot() -> None:
    assert rejected(queued_line(word()), bench()) == (check.QUEUED_TOKEN, check.said(check.NO_SLOT_NO_MESSAGE_REASON))


def test_must_judge_a_refused_queued_line_behind_a_held_slot_by_the_declaration() -> None:
    problem = open_item()
    found = bench(cadence=FakeCadence(holder=word()), declaration=problem)
    reason = check.said(check.OPEN_DECLARATION_REASON, file=picks.first(problem), problem=picks.second(problem))
    assert rejected(queued_line(word()), found) == (check.QUEUED_TOKEN, reason)


def test_must_judge_a_refused_queued_line_behind_a_woken_head_by_the_declaration_with_no_message() -> None:
    problem = open_item()
    found = bench(turn=word(), declaration=problem)
    reason = check.said(check.OPEN_DECLARATION_REASON, file=picks.first(problem), problem=picks.second(problem))
    assert rejected(queued_line(word()), found) == (check.QUEUED_TOKEN, reason)


def test_must_judge_a_refused_queued_line_behind_a_messaged_live_peer_gate_by_the_closure() -> None:
    reason = word()
    found = bench(cadence=FakeCadence(live=word()), closure=reason)
    assert rejected(queued_line(word()), found, messaged=True) == (check.QUEUED_TOKEN, reason)


def test_must_say_nothing_is_ahead_of_a_messaged_queued_line_naming_no_peer() -> None:
    assert rejected(queued_line(word()), bench(), messaged=True) == (
        check.QUEUED_TOKEN,
        check.said(check.NOTHING_AHEAD_REASON),
    )


def test_must_say_the_named_peer_holds_nothing_in_the_way() -> None:
    peer = new_peer()
    found = peer_bench(peer, unlanded=False)
    reason = check.said(check.PEER_HOLDS_NOTHING_REASON, peer=peer.session)
    assert rejected(peer.line(), found, messaged=True, messaged_to=peer.to) == (check.QUEUED_TOKEN, reason)


def test_control_a_named_peer_with_unlanded_work_and_the_work_closed_names_nothing() -> None:
    peer = new_peer()
    assert rejected(peer.line(), peer_bench(peer), messaged=True, messaged_to=peer.to) is None


def test_must_judge_a_message_with_both_wait_lines_as_its_queued_line() -> None:
    text = message(check.WAITING_TOKEN + plain_words.SPACE + word(), queued_line(word()))
    assert rejected(text, bench()) == (check.QUEUED_TOKEN, check.said(check.NO_SLOT_NO_MESSAGE_REASON))


def test_control_a_fenced_queued_line_names_nothing() -> None:
    assert rejected(fenced(queued_line(word())), bench()) is None


def test_must_call_a_refused_queued_line_unreadable_when_a_check_raised() -> None:
    found = raising_declaration()
    raising = found.queues.declaration_problem
    reason = check.UNREADABLE_WAIT_ERROR.format(
        reason=check.said(check.UNREADABLE_WAIT_REASON),
        kind=RuntimeError.__name__,
        error=narrowed(raising, Raising).message,
    )
    assert rejected(queued_line(word()), found) == (check.QUEUED_TOKEN, reason)
