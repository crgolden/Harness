import os
from datetime import UTC, datetime

from harness.hooks import command_history, declaration_fields
from harness.hooks import gate_cadence_check as check
from harness.shared import workspace_names
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import Bench, powershell_command, single_quoted
from tests.words import folder, line, word


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def classified_a_gate(text: object) -> str:
    return check.SCRIPT


class History:
    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self.repo = generated.repo_name()
        self.command, self.checkout = bench.workspace_gate(self.repo)
        bench.repo(self.checkout)
        bench.files.write_bytes(os.path.join(self.checkout, workspace_names.GATE_PS1), generated.text().encode())
        self.transcript = bench.transcript()
        self.path = bench.declaration_path(bench.sessions[self.transcript])
        self.declared(True)
        self.earlier = float(generated.number())
        self.now = self.earlier + generated.number() + generated.number()

    def declared(self, done: bool) -> str:
        text = line(word(), word(), word(), word())
        entry = {declaration_fields.ITEM: text, declaration_fields.DONE: done, declaration_fields.BASELINE: True}
        self.bench.views[self.path] = {
            declaration_fields.REPOS: {self.repo: [entry]},
            declaration_fields.DROPPED: {},
        }
        return text

    def ran(self, command: str, at: float) -> None:
        call = self.bench.launch(self.transcript, command)
        self.bench.scans[self.transcript][command_history.GATES][call][command_history.LAUNCHED_AT] = iso(at)
        self.bench.scans[self.transcript][command_history.RESULTS][call] = [None, None]

    def decision(self, current: str | None = None) -> check.Decision:
        return check.session_history_decision(
            self.command,
            self.transcript,
            current,
            self.now,
            folder(word()),
            self.bench.workspace,
            None,
            classified_a_gate,
            check.GateShape(self.command, self.bench.cadence),
        )


def test_must_let_a_first_gate_of_a_finished_work_product_run() -> None:
    assert History(Bench()).decision() == (check.DEFER, None)


def test_must_refuse_a_gate_while_its_repo_holds_an_open_item() -> None:
    history = History(Bench())
    open_items = [history.declared(False)]
    reason = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_OPEN_REASON.format(
        repo=history.repo, count=len(open_items), items=picks.first(open_items), path=history.path
    )
    assert history.decision() == (check.DENY, reason)


def test_must_ask_before_repeating_a_full_gate_on_the_unchanged_tree() -> None:
    history = History(Bench())
    history.ran(history.command, history.earlier)
    reason = check.GATE_PROTOCOL_ASK_HEAD + check.UNCHANGED_REASON.format(
        timestamp=check.launch_moment(history.earlier)
    )
    assert history.decision() == (check.ASK, reason)


def test_control_an_earlier_probe_of_the_checkout_is_no_gate_to_repeat() -> None:
    history = History(Bench())
    probe = powershell_command(
        os.path.join(history.checkout, workspace_names.GATE_PS1), check.ONLY_OPTION, single_quoted(word())
    )
    history.ran(probe, history.earlier)
    assert history.decision() == (check.DEFER, None)


def test_control_an_operator_message_since_the_last_gate_lets_it_run() -> None:
    bench = Bench()
    history = History(bench)
    history.ran(history.command, history.earlier)
    bench.written.append(history.earlier + generated.number())
    assert history.decision() == (check.DEFER, None)


def test_must_refuse_a_gate_beside_this_session_s_own_live_gate() -> None:
    bench = Bench()
    history = History(bench)
    live = bench.launch(history.transcript, history.command)
    bench.scans[history.transcript][command_history.GATES][live][command_history.LAUNCHED_AT] = iso(history.now)
    current = bench.launch(history.transcript, history.command)
    reason = check.GATE_PROTOCOL_HEAD + check.IN_FLIGHT_REASON.format(command=history.command)
    assert history.decision(current) == (check.DENY, reason)


def test_must_ask_whether_the_operator_wrote_after_the_last_gate_launch() -> None:
    bench = Bench()
    history = History(bench)
    history.ran(history.command, history.earlier)
    history.decision()
    assert bench.wrote_asks == [(history.transcript, history.earlier)]
