import json
import os
import re
from collections.abc import Iterable, Mapping
from typing import Protocol

from harness.shared import env_names, plain_words

REPOS_KEY = "repos"
NAME_KEY = "name"
NOT_CONFIGURED = "no fleet manifest is configured: set {variable} to its path relative to the workspace"
NO_ROWS = "{path} lists no repository under {key}"


class ManifestFiles(Protocol):
    def read_text(self, path: str) -> str: ...


def manifest_path(environ: Mapping[str, str], workspace: str) -> str | None:
    named = environ.get(env_names.HARNESS_FLEET_MANIFEST)
    return os.path.join(workspace, named) if named else None


def names_in(manifest: str | None, files: ManifestFiles) -> list[str]:
    if manifest is None:
        raise FileNotFoundError(NOT_CONFIGURED.format(variable=env_names.HARNESS_FLEET_MANIFEST))
    document = json.loads(files.read_text(manifest).removeprefix(plain_words.BYTE_ORDER_MARK))
    rows = document.get(REPOS_KEY) if isinstance(document, dict) else None
    listed = rows if isinstance(rows, list) else []
    found = [row[NAME_KEY] for row in listed if isinstance(row, dict) and isinstance(row.get(NAME_KEY), str)]
    if not found:
        raise ValueError(NO_ROWS.format(path=manifest, key=REPOS_KEY))
    return found


def pattern(repos: Iterable[str]) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(re.escape(name) for name in repos) + r")\b")
