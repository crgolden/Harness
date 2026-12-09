import os
from collections.abc import Mapping

from harness.shared import session_home


def spelled(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def listed_in(environ: Mapping[str, str], variable: str, workspace: str) -> frozenset[str]:
    setting = environ.get(variable)
    named = setting.split(os.pathsep) if setting else []
    return frozenset(spelled(os.path.join(workspace, name.strip())) for name in named if name.strip())


def holds(environ: Mapping[str, str], variable: str, path: str) -> bool:
    try:
        workspace = session_home.workspace_root(environ)
    except session_home.WorkspaceUnknown:
        return False
    return spelled(os.path.join(workspace, path)) in listed_in(environ, variable, workspace)
