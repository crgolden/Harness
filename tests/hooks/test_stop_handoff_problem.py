import dataclasses
import os
from typing import Any

from harness.hooks import landing_words
from harness.hooks import stop_check as check
from harness.shared import pwsh_args, stop_tokens, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.hooks.stop_bench import Raising, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import DRIVE_MARK, folder, line, word

FORWARD_SLASH = "/"


class Peers:
    def __init__(self, *found: str) -> None:
        self.found = list(found)
        self.asked: list[tuple[str, str]] = []

    def peer_green_unlanded(self, command: str, workspace: str) -> list[str]:
        self.asked.append((command, workspace))
        return self.found


class RaisingPeers:
    def __init__(self) -> None:
        self.message = word()

    def peer_green_unlanded(self, command: str, workspace: str) -> list[str]:
        raise RuntimeError(self.message)


class Bench:
    def __init__(self) -> None:
        self.session = generated.session_id()
        self.transcript = transcript_fixtures.placed(folder(word()), self.session)
        self.workspace = folder(word())
        self.repo = generated.repo_name()
        self.main = os.path.join(self.workspace, self.repo)
        self.worktree = folder(word(), self.repo)
        self.cadence: Any = Peers()
        self.closure: Any = Recorder(None)
        self.waiting = Recorder(set())
        self.merging = Recorder(False)
        self.held = Recorder(False)
        self.root = Recorder(folder(word()))
        self.errors: list[BaseException] = []

    @property
    def handoffs(self) -> check.Handoffs:
        return check.Handoffs(
            cadence_module=lambda: self.cadence,
            closure_problem=self.closure,
            repos_waiting_on_answers=self.waiting,
            merge_pending=self.merging,
            held_by_a_peer_green=self.held,
            workspace_root=self.root,
            record=self.errors.append,
        )

    def problem(self, text: str, workspace: str | None = None, settled: Any = None) -> str | None:
        return check.handoff_problem(text, self.transcript, workspace, settled, handoffs=self.handoffs)

    def blocked(self, text: str, repo: str, checkout: str) -> bool:
        judge = check.gate_blocked(self.cadence, self.transcript, self.workspace, text, handoffs=self.handoffs)
        return judge(repo, checkout)


def landing_ask(*words: str) -> str:
    return line(stop_tokens.NEEDED + stop_tokens.TOKEN_COLON, word(), landing_words.COMMIT, word(), *words)


def plain_ask(*words: str) -> str:
    return line(stop_tokens.NEEDED + stop_tokens.TOKEN_COLON, word(), *words)


def test_must_read_nothing_with_no_transcript() -> None:
    bench = Bench()
    found = check.handoff_problem(plain_ask(), handle.EMPTY, handoffs=bench.handoffs)
    assert (found, bench.closure.asked) == (None, False)


def test_control_no_cadence_hook_is_no_problem() -> None:
    bench = Bench()
    bench.cadence = None
    assert (bench.problem(plain_ask()), bench.closure.asked) == (None, False)


def test_must_record_a_cadence_load_that_raised_and_find_no_problem() -> None:
    bench, loader = Bench(), Raising()
    handoffs = dataclasses.replace(bench.handoffs, cadence_module=loader)
    found = check.handoff_problem(plain_ask(), bench.transcript, handoffs=handoffs)
    assert (found, str(picks.first(bench.errors))) == (None, loader.message)


def test_must_answer_the_closure_problem() -> None:
    bench = Bench()
    bench.closure.answer = word()
    assert bench.problem(plain_ask()) == bench.closure.answer


def test_must_hand_the_closure_the_cadence_transcript_workspace_and_text_with_no_gate_wait() -> None:
    bench, text, workspace = Bench(), plain_ask(), folder(word())
    bench.problem(text, workspace)
    assert bench.closure.args == (bench.cadence, bench.transcript, workspace, text, False)


def test_must_judge_the_workspace_root_when_none_is_named() -> None:
    bench, text = Bench(), plain_ask()
    bench.problem(text)
    assert bench.closure.args == (bench.cadence, bench.transcript, bench.root.answer, text, False)


def test_must_record_a_closure_that_raised_and_find_no_problem() -> None:
    bench, closure = Bench(), Raising()
    bench.closure = closure
    assert (bench.problem(plain_ask()), str(picks.first(bench.errors))) == (None, closure.message)


def test_must_hand_the_closure_a_judge_blocking_a_repo_waiting_on_an_answer() -> None:
    bench = Bench()
    bench.waiting.answer = {bench.repo}
    bench.problem(plain_ask(), bench.workspace)
    assert picks.first(bench.closure.handed)(bench.repo, bench.main) is True


def test_must_ask_which_repos_wait_on_an_answer_with_the_transcript_and_the_settled_ids() -> None:
    bench, settled = Bench(), {word()}
    bench.problem(plain_ask(), settled=settled)
    assert bench.waiting.args == (bench.transcript, settled)


def test_must_block_a_repo_waiting_on_an_answer_with_no_landing_ask() -> None:
    bench = Bench()
    bench.waiting.answer = {bench.repo}
    assert bench.blocked(plain_ask(), bench.repo, bench.main) is True


def test_control_another_repo_is_not_blocked_by_one_waiting_on_an_answer() -> None:
    bench, other = Bench(), generated.repo_name()
    bench.waiting.answer = {bench.repo}
    assert bench.blocked(plain_ask(), other, os.path.join(bench.workspace, other)) is False


def test_control_a_stop_asking_no_landing_asks_nothing_else() -> None:
    bench = Bench()
    found = bench.blocked(plain_ask(bench.main), bench.repo, bench.main)
    assert (found, bench.merging.asked, bench.held.asked, bench.cadence.asked) == (False, False, False, [])


def test_must_block_a_landing_ask_naming_a_checkout_mid_merge() -> None:
    bench = Bench()
    bench.merging.answer = True
    assert bench.blocked(landing_ask(bench.main), bench.repo, bench.main) is True


def test_must_ask_the_merge_read_about_the_named_checkout() -> None:
    bench = Bench()
    bench.blocked(landing_ask(bench.worktree), bench.repo, bench.worktree)
    assert bench.merging.args == (bench.worktree,)


def test_control_a_landing_ask_naming_no_checkout_never_reads_a_merge() -> None:
    bench = Bench()
    bench.merging.answer = True
    assert (bench.blocked(landing_ask(), bench.repo, bench.main), bench.merging.asked) == (False, False)


def test_control_a_named_checkout_with_no_merge_is_not_blocked() -> None:
    bench = Bench()
    assert bench.blocked(landing_ask(bench.main), bench.repo, bench.main) is False


def test_must_block_a_main_checkout_a_peer_green_holds() -> None:
    bench = Bench()
    bench.held.answer = True
    assert bench.blocked(landing_ask(), bench.repo, bench.main) is True


def test_must_hand_the_peer_green_read_the_cadence_repo_workspace_session_and_text() -> None:
    bench, text = Bench(), landing_ask()
    bench.blocked(text, bench.repo, bench.main)
    assert bench.held.args == (bench.cadence, bench.repo, bench.workspace, bench.session, text)


def test_control_a_worktree_never_asks_whether_a_peer_green_holds_it() -> None:
    bench = Bench()
    bench.held.answer = True
    assert (bench.blocked(landing_ask(), bench.repo, bench.worktree), bench.held.asked) == (False, False)


def test_must_block_a_landing_ask_naming_a_peer_green_worktree() -> None:
    bench, peer_tree = Bench(), folder(word(), word())
    bench.cadence = Peers(peer_tree)
    assert bench.blocked(landing_ask(peer_tree), bench.repo, bench.worktree) is True


def test_control_a_landing_ask_not_naming_the_peer_green_worktree_is_not_blocked() -> None:
    bench = Bench()
    bench.cadence = Peers(folder(word(), word()))
    assert bench.blocked(landing_ask(), bench.repo, bench.worktree) is False


def test_control_no_peer_green_worktree_is_not_blocked() -> None:
    bench = Bench()
    assert bench.blocked(landing_ask(bench.worktree), bench.repo, bench.worktree) is False


def test_must_ask_the_peer_green_read_with_the_checkout_gate_command_and_the_workspace() -> None:
    bench = Bench()
    bench.blocked(landing_ask(), bench.repo, bench.worktree)
    command = pwsh_args.FILE_COMMAND.format(os.path.join(bench.worktree, workspace_names.GATE_PS1))
    assert bench.cadence.asked == [(command, bench.workspace)]


def test_must_record_a_peer_green_read_that_raised_and_leave_the_checkout_unblocked() -> None:
    bench, peers = Bench(), RaisingPeers()
    bench.cadence = peers
    found = bench.blocked(landing_ask(bench.worktree), bench.repo, bench.worktree)
    assert (found, str(picks.first(bench.errors))) == (False, peers.message)


def test_must_find_a_path_named_in_the_text() -> None:
    path = folder(word(), word())
    assert check.names_path(line(word(), path, word()), path) is True


def test_must_find_a_path_named_with_forward_slashes() -> None:
    letter, parent, child = generated.upper_letter() + DRIVE_MARK, word(), word()
    path = os.path.join(letter + os.sep, parent, child)
    assert check.names_path(line(word(), FORWARD_SLASH.join((letter, parent, child))), path) is True


def test_control_a_longer_name_does_not_name_the_path() -> None:
    path = folder(word(), word())
    assert check.names_path(line(word(), path + word()), path) is False


def test_control_a_path_beneath_it_does_not_name_the_path() -> None:
    path = folder(word(), word())
    assert check.names_path(line(word(), os.path.join(path, word())), path) is False
