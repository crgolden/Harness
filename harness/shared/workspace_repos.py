import re
from collections.abc import Iterable

from harness.ports import ReadDocs
from harness.shared import session_home, workspace_names

TABLE_ROW = re.compile(r"^\|\s*`([^`/|]+)/`\s*\|", re.M)
NO_INDEX = "the workspace holds no AGENTS.md to read its repositories from"
NO_ROWS = "{path} lists no repository in its Repositories table"


def names_in(workspace: str, files: ReadDocs) -> list[str]:
    path = session_home.workspace_doc(workspace_names.AGENTS_MD, workspace=workspace, files=files)
    if path is None:
        raise FileNotFoundError(NO_INDEX)
    found = TABLE_ROW.findall(files.read_text(path))
    if not found:
        raise ValueError(NO_ROWS.format(path=path))
    return found


def pattern(repos: Iterable[str]) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(re.escape(name) for name in repos) + r")\b")
