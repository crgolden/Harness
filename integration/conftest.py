import dataclasses
from collections.abc import Generator
from pathlib import Path

import pytest

from harness.shared import claude_temp, env_names, gates_checkout, pytest_args, session_home
from harness.testing import generated

ACCOUNT_SETTINGS = (gates_checkout.GATE_LIBRARY, env_names.CLAUDE_PROJECT_DIR, *env_names.HARNESS_SETTINGS)


@dataclasses.dataclass(frozen=True)
class StateFolders:
    temp: str
    gates: str
    workspace: str


def state_folders() -> StateFolders:
    return StateFolders(*generated.distinct_letters(len(dataclasses.fields(StateFolders))))


def state_roots(patch: pytest.MonkeyPatch, basetemp: Path) -> None:
    folders = state_folders()
    workspace = basetemp / folders.workspace
    workspace.mkdir(exist_ok=True)
    patch.setenv(env_names.CLAUDE_CODE_TMPDIR, str(basetemp / folders.temp))
    patch.setenv(claude_temp.GATE_STATE_ROOT, str(basetemp / folders.gates))
    patch.setenv(env_names.GIT_CEILING_DIRECTORIES, str(basetemp))
    patch.setenv(session_home.WORKSPACE_VARIABLE, str(workspace))
    for setting in ACCOUNT_SETTINGS:
        patch.delenv(setting, raising=False)


@pytest.fixture(autouse=True, scope=pytest_args.MODULE_SCOPE)
def own_state_roots(tmp_path_factory: pytest.TempPathFactory) -> Generator[None]:
    with pytest.MonkeyPatch.context() as patch:
        state_roots(patch, tmp_path_factory.getbasetemp())
        yield
