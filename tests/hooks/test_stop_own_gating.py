import os
import types
from typing import Any

from harness.hooks import gate_cadence_check as cadence_hook
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol, session_home
from tests.words import folder, word

FOREGROUND = cadence_hook.BACKGROUND + cadence_hook.BACKGROUND


def cadence(gates: list[dict[str, Any]], checkouts: dict[str, str]) -> Any:
    hook = types.SimpleNamespace(
        state_root=folder(word()),
        SCAN_CACHE_DIRECTORY=word(),
        STATE=cadence_hook.STATE,
        BACKGROUND=cadence_hook.BACKGROUND,
        COMMAND=claude_code_protocol.COMMAND,
        collected=[],
        asked=[],
    )
    hook.hook_state_root = lambda: hook.state_root
    hook.session_files = lambda transcript: [transcript]
    hook.caching_classifier = lambda: str
    hook.collect = lambda files, classifier, **options: hook.collected.extend(options.values()) or (gates, None)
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


def gating(hook: Any, temp_root: str | None, workspace: str, errors: list[BaseException] | None = None) -> set[str]:
    recorded = [] if errors is None else errors
    return gate.own_gating_repos(folder(word()), hook, temp_root, lambda: workspace, recorded.append)


def test_must_read_the_scan_through_the_cache_under_the_temp_root_handed_in() -> None:
    hook, root = cadence([], {}), folder(word())
    gating(hook, root, folder(word()))
    assert hook.collected == [os.path.join(root, hook.SCAN_CACHE_DIRECTORY)]


def test_must_read_the_scan_under_the_cadence_hooks_root_with_none_handed_in() -> None:
    hook = cadence([], {})
    gating(hook, None, folder(word()))
    assert hook.collected == [os.path.join(hook.state_root, hook.SCAN_CACHE_DIRECTORY)]


def test_must_name_the_repo_a_background_gate_checks_in_the_workspace_handed_in() -> None:
    record, command, repo = launch(cadence_hook.BACKGROUND)
    hook, workspace = cadence([record], {command: repo}), folder(word())
    assert gating(hook, None, workspace) == {repo}
    assert hook.asked == [workspace]


def test_control_a_gate_not_in_the_background_holds_no_repo() -> None:
    record, command, repo = launch(FOREGROUND)
    assert gating(cadence([record], {command: repo}), None, folder(word())) == set()


def test_must_hold_no_repo_and_record_why_when_the_workspace_cannot_be_named() -> None:
    record, command, repo = launch(cadence_hook.BACKGROUND)
    errors: list[BaseException] = []
    hook = cadence([record], {command: repo})
    found = gate.own_gating_repos(folder(word()), hook, None, unknown_workspace, errors.append)
    assert (found, [type(error) for error in errors]) == (set(), [session_home.WorkspaceUnknown])
