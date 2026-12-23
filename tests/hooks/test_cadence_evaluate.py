import os
from datetime import UTC, datetime

from harness.hooks import command_history, declaration_fields
from harness.hooks import gate_cadence_check as gate
from harness.shared import exit_codes, git_args, messages, python_args, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import narrowed
from tests.hooks.cadence_bench import Bench, powershell_command, printed, single_quoted
from tests.words import folder, line, word


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def param_block(*names: str) -> str:
    return (
        gate.PARAM_KEYWORD
        + gate.OPEN_PAREN
        + gate.PARAMETER_SEPARATOR.join(gate.PARAMETER_SIGIL + name for name in names)
        + gate.CLOSE_PAREN
    )


class Launch:
    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self.repo = generated.repo_name()
        self.command, self.checkout = bench.workspace_gate(self.repo)
        bench.repo(self.checkout)
        self.script = os.path.join(self.checkout, workspace_names.GATE_PS1)
        bench.files.write_text(self.script, param_block(gate.ONLY_NAME))
        self.transcript = bench.transcript()
        path = bench.declaration_path(bench.sessions[self.transcript])
        entry = {
            declaration_fields.ITEM: line(word(), word(), word(), word()),
            declaration_fields.DONE: True,
            declaration_fields.BASELINE: True,
        }
        bench.views[path] = {declaration_fields.REPOS: {self.repo: [entry]}, declaration_fields.DROPPED: {}}
        bench.replies[git_args.STATUS] = (
            exit_codes.SUCCEEDED,
            generated.uppercase_token(git_args.STATUS_PATH_START) + word(),
        )
        self.earlier = float(generated.number())
        self.now = self.earlier + generated.number() + generated.number()

    def judged(self, command: str | None = None, transcript: handle.Session | None = None) -> gate.Decision:
        return gate.evaluate(
            self.command if command is None else command,
            self.transcript if transcript is None else transcript,
            None,
            self.now,
            folder(word()),
            self.bench.workspace,
            None,
            cadence=self.bench.cadence,
        )


def test_must_render_an_override_of_the_inline_reason_behind_the_fixed_head() -> None:
    override = line(word(), gate.INLINE_REASON, word())
    reason = messages.render(gate.inline_reason(), {gate.INLINE_REASON.key: override})
    assert reason == gate.GATE_PROTOCOL_HEAD + override.format(listing=gate.data_listing())


def test_control_an_override_dropping_the_listing_keeps_the_default_inline_reason() -> None:
    reason = messages.render(gate.inline_reason(), {gate.INLINE_REASON.key: word()})
    assert reason == gate.GATE_PROTOCOL_HEAD + gate.INLINE_REASON.format(listing=gate.data_listing())


def test_must_render_an_override_of_the_missing_steps_reason_with_the_steps() -> None:
    missing, override = messages.Text(word()), line(word(), gate.MISSING_REASON)
    reason = messages.render(gate.missing_reason(missing), {gate.MISSING_REASON.key: override})
    assert reason == gate.GATE_PROTOCOL_HEAD + override.format(missing=missing, listing=gate.data_listing())


def test_must_render_an_override_of_a_standing_slot_inside_the_reason() -> None:
    override = line(word(), gate.OPT_OUT)
    reason = messages.render(gate.protocol_reason(gate.NARROWED_REASON, match=word()), {gate.OPT_OUT.key: override})
    assert override.format(listing=gate.data_listing()) in reason


def test_must_defer_a_command_that_runs_no_gate() -> None:
    launch = Launch(Bench())
    assert launch.judged(line(word(), word())) == (gate.DEFER, None)


def test_must_deny_a_gate_step_run_on_its_own() -> None:
    launch = Launch(Bench())
    step = line(gate.PYTHON, python_args.MODULE_OPTION, gate.PYTEST, word())
    reason = gate.GATE_PROTOCOL_HEAD + gate.INLINE_REASON.format(listing=gate.data_listing())
    assert launch.judged(step) == (gate.DENY, reason)


def test_must_hold_the_inline_reason_so_the_catalog_reaches_it() -> None:
    launch = Launch(Bench())
    step = line(gate.PYTHON, python_args.MODULE_OPTION, gate.PYTEST, word())
    assert messages.holds(narrowed(picks.second(launch.judged(step)), messages.Text), gate.INLINE_REASON)


def test_must_refuse_a_launch_given_probe_with_the_only_shape() -> None:
    launch = Launch(Bench())
    command = powershell_command(launch.script, gate.PROBE_OPTION, single_quoted(word()))
    assert launch.judged(command) == (gate.DENY, gate.GATE_PROTOCOL_HEAD + gate.PROBE_PARAMETER_REASON)


def test_must_refuse_a_launch_naming_a_parameter_its_gate_does_not_declare() -> None:
    launch = Launch(Bench())
    passed = word()
    command = powershell_command(launch.script, gate.PARAMETER_DASH + passed, single_quoted(word()))
    assert launch.judged(command) == (gate.DENY, gate.undeclared_reason([passed]))


def test_must_judge_a_only_launch_as_a_probe() -> None:
    launch = Launch(Bench())
    file = word() + workspace_names.PYTHON_SUFFIX
    command = powershell_command(launch.script, gate.ONLY_OPTION, single_quoted(file + gate.TEST_SEPARATOR + word()))
    problem = gate.NOT_A_FILE.format(file=file, checkout=launch.checkout)
    assert launch.judged(command) == (
        gate.DENY,
        gate.GATE_PROTOCOL_HEAD + gate.ONLY_PROBE_REASON.format(problem=problem),
    )


def owe_message(bench: Bench, launch: Launch) -> str:
    edited = os.path.join(launch.checkout, word(), generated.file_name(workspace_names.PYTHON_SUFFIX))
    bench.wrote(launch.transcript, edited, iso(launch.earlier))
    problem = launch.repo + gate.PROBLEM_KEY_END + word()
    bench.problems.append(problem)
    return problem


def test_must_refuse_a_full_gate_owing_its_parked_commit_message() -> None:
    bench = Bench()
    launch = Launch(bench)
    problem = owe_message(bench, launch)
    reason = gate.GATE_PROTOCOL_HEAD + gate.UNPARKED_COMMIT_REASON.format(checkout=launch.checkout, problems=problem)
    assert launch.judged() == (gate.DENY, reason)


def test_control_a_probe_never_waits_on_the_parked_commit_message() -> None:
    bench = Bench()
    launch = Launch(bench)
    owe_message(bench, launch)
    file = word() + workspace_names.PYTHON_SUFFIX
    command = powershell_command(launch.script, gate.ONLY_OPTION, single_quoted(file + gate.TEST_SEPARATOR + word()))
    problem = gate.NOT_A_FILE.format(file=file, checkout=launch.checkout)
    assert launch.judged(command) == (
        gate.DENY,
        gate.GATE_PROTOCOL_HEAD + gate.ONLY_PROBE_REASON.format(problem=problem),
    )


def test_must_refuse_a_gate_of_a_clean_checkout_not_at_origin() -> None:
    bench = Bench()
    launch = Launch(bench)
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, printed())
    reason = gate.GATE_PROTOCOL_HEAD + gate.CLEAN_REASON.format(checkout=launch.checkout, cli=bench.reader)
    assert launch.judged() == (gate.DENY, reason)


def test_control_an_unreadable_transcript_leaves_the_launch_to_the_other_rules() -> None:
    launch = Launch(Bench())
    assert launch.judged(transcript=handle.named(folder(word()))) == (gate.DEFER, None)


def test_must_reach_the_session_s_own_history_for_a_full_gate() -> None:
    bench = Bench()
    launch = Launch(bench)
    call = bench.launch(launch.transcript, launch.command)
    bench.scans[launch.transcript][command_history.GATES][call][command_history.LAUNCHED_AT] = iso(launch.earlier)
    bench.scans[launch.transcript][command_history.RESULTS][call] = [None, None]
    reason = gate.GATE_PROTOCOL_ASK_HEAD + gate.UNCHANGED_REASON.format(timestamp=gate.launch_moment(launch.earlier))
    assert launch.judged() == (gate.ASK, reason)
