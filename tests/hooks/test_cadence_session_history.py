import os
from datetime import UTC, datetime

from harness.hooks import declaration_fields, transcript_scan
from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_code_protocol, workspace_names
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import Bench, powershell_command, single_quoted
from tests.words import folder, line, word


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def classified_a_gate(text: object) -> str:
    return gate.SCRIPT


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
        self.bench.scans[self.transcript][transcript_scan.GATES][call][claude_code_protocol.TIMESTAMP] = iso(at)
        self.bench.scans[self.transcript][transcript_scan.RESULTS][call] = [None, None]

    def decision(self, current: str | None = None) -> gate.Decision:
        return gate.session_history_decision(
            self.command,
            self.transcript,
            current,
            self.now,
            folder(word()),
            self.bench.workspace,
            None,
            classified_a_gate,
            gate.GateShape(self.command, self.bench.cadence),
        )


def test_must_let_a_first_gate_of_a_finished_work_product_run() -> None:
    assert History(Bench()).decision() == (gate.DEFER, None)


def test_must_refuse_a_gate_while_its_repo_holds_an_open_item() -> None:
    history = History(Bench())
    open_items = [history.declared(False)]
    reason = gate.GATE_PROTOCOL_HEAD + gate.WORK_PRODUCT_OPEN_REASON.format(
        repo=history.repo, count=len(open_items), items=picks.first(open_items), path=history.path
    )
    assert history.decision() == (gate.DENY, reason)


def test_must_ask_before_repeating_a_full_gate_on_the_unchanged_tree() -> None:
    history = History(Bench())
    history.ran(history.command, history.earlier)
    reason = gate.GATE_PROTOCOL_ASK_HEAD + gate.UNCHANGED_REASON.format(timestamp=gate.launch_moment(history.earlier))
    assert history.decision() == (gate.ASK, reason)


def test_control_an_earlier_probe_of_the_checkout_is_no_gate_to_repeat() -> None:
    history = History(Bench())
    probe = powershell_command(
        os.path.join(history.checkout, workspace_names.GATE_PS1), gate.ONLY_OPTION, single_quoted(word())
    )
    history.ran(probe, history.earlier)
    assert history.decision() == (gate.DEFER, None)


def test_control_an_operator_message_since_the_last_gate_lets_it_run() -> None:
    bench = Bench()
    history = History(bench)
    history.ran(history.command, history.earlier)
    bench.timed_said.append((history.earlier + generated.number(), word()))
    assert history.decision() == (gate.DEFER, None)


def test_must_refuse_a_gate_beside_this_session_s_own_live_gate() -> None:
    bench = Bench()
    history = History(bench)
    live = bench.launch(history.transcript, history.command)
    bench.scans[history.transcript][transcript_scan.GATES][live][claude_code_protocol.TIMESTAMP] = iso(history.now)
    current = bench.launch(history.transcript, history.command)
    reason = gate.GATE_PROTOCOL_HEAD + gate.IN_FLIGHT_REASON.format(command=history.command)
    assert history.decision(current) == (gate.DENY, reason)


def test_must_read_every_operator_turn_and_page_answer_in_order() -> None:
    bench = Bench()
    first = float(generated.number())
    second = first + generated.number()
    third = second + generated.number()
    bench.timed_said.extend([(third, word()), (first, word())])
    bench.timed_answered.append((second, word()))
    assert gate.operator_message_times(bench.transcript(), cadence=bench.cadence) == [first, second, third]


def test_control_a_pinned_goal_and_an_untimed_message_are_no_operator_moment() -> None:
    bench = Bench()
    at = float(generated.number())
    bench.timed_said.extend([(None, word()), (at, word())])
    bench.timed_pinned.append((float(generated.number()), word()))
    assert gate.operator_message_times(bench.transcript(), cadence=bench.cadence) == [at]
