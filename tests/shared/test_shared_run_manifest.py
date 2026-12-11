import json
import os
from typing import Any

import pytest

from harness.shared import run_manifest
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles


class Run:
    def __init__(self, guards: dict[str, run_manifest.Guard] | None = None) -> None:
        self.rows, self.key, self.stamp = generated.lowercase_token(), generated.lowercase_token(), generated.text()
        self.folder, self.files = os.path.join(generated.lowercase_token(), generated.lowercase_token()), FakeFiles()
        self.manifest = run_manifest.RunManifest(self.rows, self.key, guards, clock=lambda: self.stamp)

    def row(self, state: str) -> dict[str, Any]:
        return {self.key: generated.lowercase_token(), run_manifest.STATE: state}

    def saved(self, *rows: dict[str, Any]) -> dict[str, Any]:
        data = {self.rows: list(rows)}
        self.manifest.save(self.folder, data, self.files)
        return data


def test_a_saved_manifest_loads_back_whole() -> None:
    run = Run()
    data = run.saved(run.row(generated.lowercase_token()))
    assert run.manifest.load(run.folder, run.files) == data


def test_control_a_missing_manifest_refuses() -> None:
    run = Run()
    with pytest.raises(run_manifest.Refused) as refused:
        run.manifest.load(run.folder, run.files)
    assert str(refused.value) == run_manifest.NO_MANIFEST.format(run=run.folder)


def test_control_a_manifest_that_is_no_object_refuses() -> None:
    run = Run()
    run.files.write_text(run.manifest.path(run.folder), json.dumps([generated.text()]))
    with pytest.raises(run_manifest.Refused) as refused:
        run.manifest.load(run.folder, run.files)
    assert str(refused.value) == run_manifest.NOT_AN_OBJECT.format(run=run.folder)


def test_counts_name_each_state_once_with_its_rows() -> None:
    run = Run()
    first, second = sorted([generated.lowercase_token(), generated.lowercase_token()])
    repeated = (run.row(second), run.row(second))
    data = {run.rows: [picks.first(repeated), run.row(first), picks.last(repeated)]}
    counted = ", ".join(
        [
            run_manifest.COUNT.format(state=first, count=len([first])),
            run_manifest.COUNT.format(state=second, count=len(repeated)),
        ]
    )
    assert run.manifest.counts(data) == run_manifest.COUNTS.format(counts=counted)


def test_the_next_row_is_the_first_not_finished() -> None:
    run, finished = Run(), generated.lowercase_token()
    waiting = run.row(generated.lowercase_token())
    assert run.manifest.next_row({run.rows: [run.row(finished), waiting]}, {finished}) == waiting


def test_control_with_every_row_finished_there_is_no_next_row() -> None:
    run, finished = Run(), generated.lowercase_token()
    assert run.manifest.next_row({run.rows: [run.row(finished)]}, {finished}) is None


def test_control_a_row_the_manifest_does_not_hold_refuses() -> None:
    run, name = Run(), generated.lowercase_token()
    given = {run.rows: [run.row(generated.lowercase_token())]}
    with pytest.raises(run_manifest.Refused) as refused:
        run.manifest.row(given, name)
    assert str(refused.value) == run_manifest.NOT_IN_MANIFEST.format(name=name)


def test_a_transition_moves_the_row_and_stamps_it_with_the_clock() -> None:
    run, target = Run(), generated.lowercase_token()
    row = run.row(generated.lowercase_token())
    run.saved(row)
    lines = run.manifest.transition(run.folder, row[run.key], target, run.files)
    moved = picks.first(run.manifest.load(run.folder, run.files)[run.rows])
    assert (moved[run_manifest.STATE], moved[target + run_manifest.AT_SUFFIX]) == (target, run.stamp)
    assert lines == [run_manifest.MOVED.format(name=row[run.key], target=target)]


def test_control_a_refusing_guard_leaves_the_row_where_it_was() -> None:
    reason, target = generated.text(), generated.lowercase_token()

    def refuse(run: str, data: dict[str, Any], row: dict[str, Any]) -> None:
        raise run_manifest.Refused(reason)

    run = Run({target: refuse})
    data = run.saved(run.row(generated.lowercase_token()))
    key = picks.first(data[run.rows])[run.key]
    with pytest.raises(run_manifest.Refused, match=reason):
        run.manifest.transition(run.folder, key, target, run.files)
    assert run.manifest.load(run.folder, run.files) == data
