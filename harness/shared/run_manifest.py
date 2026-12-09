import json
import os
import time
from collections.abc import Callable, Container, Sequence
from typing import Any

from harness.ports import ReplacedFiles
from harness.shared import atomic_write, text_lines

type Guard = Callable[[str, dict[str, Any], dict[str, Any]], None]
type Clock = Callable[[], str]

MANIFEST_FILE = "manifest.json"
STAMP = "%Y-%m-%dT%H:%M:%SZ"
STATE = "state"
AT_SUFFIX = "_at"
INDENT = 2
NO_MANIFEST = "no readable " + MANIFEST_FILE + " in {run}; run the skill's manifest init first"
NOT_AN_OBJECT = MANIFEST_FILE + " in {run} is not a JSON object; run the skill's manifest init first"
NOT_IN_MANIFEST = "{name} is not in the manifest"
COUNTS = "state counts: {counts}"
COUNT = "{state}={count}"
MOVED = "{name}: {target}"


class Refused(Exception):
    def __init__(self, message: str, lines: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.lines = list(lines)


def now() -> str:
    return time.strftime(STAMP, time.gmtime())


class RunManifest:
    def __init__(self, rows: str, key: str, guards: dict[str, Guard] | None = None, clock: Clock = now) -> None:
        self.rows = rows
        self.key = key
        self.guards = guards or {}
        self.clock = clock

    def path(self, run: str) -> str:
        return os.path.join(run, MANIFEST_FILE)

    def load(self, run: str, files: ReplacedFiles) -> dict[str, Any]:
        try:
            data = json.loads(files.read_text(self.path(run)))
        except (OSError, ValueError) as error:
            raise Refused(NO_MANIFEST.format(run=run)) from error
        if not isinstance(data, dict):
            raise Refused(NOT_AN_OBJECT.format(run=run))
        return data

    def save(self, run: str, data: dict[str, Any], files: ReplacedFiles) -> None:
        atomic_write.write(self.path(run), (json.dumps(data, indent=INDENT) + "\n").encode(text_lines.UTF8), files)

    def counts(self, data: dict[str, Any]) -> str:
        counts: dict[Any, Any] = {}
        for row in data[self.rows]:
            counts[row[STATE]] = counts.get(row[STATE], 0) + 1
        return COUNTS.format(
            counts=", ".join(COUNT.format(state=key, count=value) for key, value in sorted(counts.items()))
        )

    def next_row(self, data: dict[str, Any], finished: Container[str]) -> dict[str, Any] | None:
        return next((row for row in data[self.rows] if row[STATE] not in finished), None)

    def row(self, data: dict[str, Any], name: str) -> dict[str, Any]:
        found = next((row for row in data[self.rows] if row[self.key] == name), None)
        if not isinstance(found, dict):
            raise Refused(NOT_IN_MANIFEST.format(name=name))
        return found

    def transition(
        self, run: str, name: str, target: str, files: ReplacedFiles, guard: Guard | None = None
    ) -> list[str]:
        data = self.load(run, files)
        row = self.row(data, name)
        guard = guard or self.guards.get(target)
        if guard:
            guard(run, data, row)
        row[STATE] = target
        row[target + AT_SUFFIX] = self.clock()
        self.save(run, data, files)
        return [MOVED.format(name=name, target=target)]
