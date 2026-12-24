import os
import types
from typing import Any

from harness.hooks import gate_cadence_check as cadence_hook
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol, session_home
from harness.transcripts import handle
from tests.words import folder, word

FOREGROUND = cadence_hook.BACKGROUND + cadence_hook.BACKGROUND


def cadence(gates: list[dict[str, Any]], checkouts: dict[str, str]) -> Any:
    hook = types.SimpleNamespace(
        STATE=cadence_hook.STATE,
        BACKGROUND=cadence_hook.BACKGROUND,
        COMMAND=claude_code_protocol.COMMAND,
        collected=[],
        asked=[],
    )
    hook.session_files = lambda transcript: [transcript]
    hook.caching_classifier = lambda: str
    hook.open_gates = lambda files, classifier: hook.collected.append(files) or gates
    hook.gate_checkout = lambda command, workspace: (
        hook.asked.append(workspace)
        or (
            checkouts[command],
            os.path.join(workspace, checkouts[command]),
        )
    )
    return hook


def launch(state: str) -> tuple[dict[str, str], str, str]:
    command, repo = word(), word()
    return {cadence_hook.STATE: state, claude_code_protocol.COMMAND: command}, command, repo


def unknown_workspace() -> str:
    raise session_home.WorkspaceUnknown(word())


def gating(hook: Any, workspace: str, transcript: handle.Session | None = None) -> set[str]:
    errors: list[BaseException] = []
    held = handle.named(folder(word())) if transcript is None else transcript
    return gate.own_gating_repos(held, hook, lambda: workspace, errors.append)


def test_must_read_the_open_gates_of_the_session_files() -> None:
    hook = cadence([], {})
    transcript = handle.named(folder(word()))
    gating(hook, folder(word()), transcript)
    assert hook.collected == [[transcript]]


def test_must_name_the_repo_a_background_gate_checks_in_the_workspace_handed_in() -> None:
    record, command, repo = launch(cadence_hook.BACKGROUND)
    hook, workspace = cadence([record], {command: repo}), folder(word())
    assert gating(hook, workspace) == {repo}
    assert hook.asked == [workspace]


def test_control_a_gate_not_in_the_background_holds_no_repo() -> None:
    record, command, repo = launch(FOREGROUND)
    assert gating(cadence([record], {command: repo}), folder(word())) == set()


def test_must_hold_no_repo_and_record_why_when_the_workspace_cannot_be_named() -> None:
    record, command, repo = launch(cadence_hook.BACKGROUND)
    errors: list[BaseException] = []
    hook = cadence([record], {command: repo})
    found = gate.own_gating_repos(handle.named(folder(word())), hook, unknown_workspace, errors.append)
    assert (found, [type(error) for error in errors]) == (set(), [session_home.WorkspaceUnknown])
