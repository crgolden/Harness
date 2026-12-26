import dataclasses
import functools
import os
import types
from typing import Any

from harness.hooks import gate_cadence_check as check
from harness.hooks import parking_lot_commits
from harness.shared import claude_temp, exit_codes, git_args, session_home
from harness.testing import generated
from tests.fakes import FakeFiles, FakeGit, fake_adapters, generated_environ
from tests.hooks.cadence_bench import Bench
from tests.words import folder


def module_with(function: Any) -> types.ModuleType:
    module = types.ModuleType(generated.lowercase_token())
    setattr(module, function.__name__, function)
    return module


def handed(value: object, *, cadence: object) -> tuple[object, object]:
    return value, cadence


def unbound(value: object) -> object:
    return value


def workspace_adapters() -> Any:
    files = FakeFiles()
    return fake_adapters(
        files,
        environ={**generated_environ(files), session_home.WORKSPACE_VARIABLE: folder(generated.lowercase_token())},
    )


def test_must_hand_a_call_through_the_view_the_cadence_it_holds() -> None:
    cadence = Bench().cadence
    value = generated.lowercase_token()
    assert check.BoundCadence(module_with(handed), cadence).handed(value) == (value, cadence)


def test_control_a_function_taking_no_cadence_passes_through_unbound() -> None:
    assert check.BoundCadence(module_with(unbound), Bench().cadence).unbound is unbound


def test_control_a_constant_passes_through_unchanged() -> None:
    assert check.BoundCadence(check, Bench().cadence).SCRIPT is check.SCRIPT


def test_must_open_the_decision_memo_on_the_cadence_the_view_holds() -> None:
    cadence = Bench().cadence
    check.BoundCadence(check, cadence).begin_decision()
    assert cadence.readings.memo == {}


def test_must_bind_a_function_a_timing_wrapper_wraps() -> None:
    @functools.wraps(handed)
    def wrapped(*arguments: Any, **keywords: Any) -> Any:
        return handed(*arguments, **keywords)

    cadence = Bench().cadence
    value = generated.lowercase_token()
    assert check.BoundCadence(module_with(wrapped), cadence).handed(value) == (value, cadence)


def test_must_build_one_cadence_for_one_set_of_adapters() -> None:
    adapters = workspace_adapters()
    assert check.process_cadence(adapters) is check.process_cadence(adapters)


def test_control_another_set_of_adapters_gets_its_own_cadence() -> None:
    assert check.process_cadence(workspace_adapters()) is not check.process_cadence(workspace_adapters())


def test_must_read_the_hook_state_root_through_the_view_from_the_cadence_it_holds() -> None:
    bench = Bench()
    assert check.BoundCadence(check, bench.cadence).hook_state_root() == bench.state_root


def test_must_build_the_state_root_and_slot_root_from_the_handed_adapters() -> None:
    adapters = workspace_adapters()
    cadence = check.process_cadence(adapters)
    roots = (cadence.state_root, cadence.slot_root())
    assert roots == (claude_temp.account_root_of(adapters), claude_temp.gate_slot_root_of(adapters))


def test_must_judge_the_owed_message_by_the_status_the_decision_already_read() -> None:
    entry = generated.uppercase_token(git_args.STATUS_PATH_START) + generated.lowercase_token()
    git = FakeGit(lambda *_: (exit_codes.SUCCEEDED, entry))
    adapters = dataclasses.replace(workspace_adapters(), git=git)
    repo, session = generated.repo_name(), generated.session_id()
    cadence, checkout = check.process_cadence(adapters), folder(session, repo)
    adapters.files.make_dirs(os.path.join(cadence.workspace, repo, session_home.DOT_GIT))
    adapters.files.make_dirs(checkout)
    check.begin_decision(cadence=cadence)
    check.read_status(checkout, cadence=cadence)
    problems = check.live_commit_problems(cadence.workspace, session, repo, checkout, adapters=adapters)
    why = parking_lot_commits.WORKED_WHY.format(checkout=checkout)
    owed = parking_lot_commits.MISSING_MESSAGE_PROBLEM.format(repo=repo, why=why)
    flag = parking_lot_commits.CHECKOUT_FLAG.format(checkout=checkout)
    assert (problems, git.calls) == ([owed + flag], [(checkout, check.STATUS_ARGUMENTS)])


def test_must_share_one_decision_memo_between_two_views_of_one_set_of_adapters() -> None:
    adapters = workspace_adapters()
    check.bound_view(check, adapters).begin_decision()
    assert check.bound_view(check, adapters).cadence.readings.memo == {}
