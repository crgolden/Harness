import dataclasses
from datetime import UTC, datetime
from typing import Any

from harness.hooks import declaration_fields, operator_words
from harness.hooks import gate_cadence_check as check
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import Bench
from tests.words import line, word


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def stamp() -> str:
    return moment().isoformat()


def item_text() -> str:
    return line(word(), word(), word())


def test_must_put_an_added_item_in_from_its_add_event_on() -> None:
    bench, session, repo, text = Bench(), generated.session_id(), generated.repo_name(), item_text()
    path = bench.declaration_path(session)
    bench.logged(path, generated.hex_token(), word(), stamp())
    bench.declare(session, repo, text, stamp())
    assert [items for _, items in check.declaration_changes(path, cadence=bench.cadence)] == [set(), {(repo, text)}]


def test_must_take_a_dropped_item_out_from_its_drop_event_on() -> None:
    bench, session, repo, text = Bench(), generated.session_id(), generated.repo_name(), item_text()
    item = bench.declare(session, repo, text, stamp())
    bench.drop(session, item, stamp())
    path = bench.declaration_path(session)
    assert [items for _, items in check.declaration_changes(path, cadence=bench.cadence)] == [{(repo, text)}, set()]


def test_control_another_event_keeps_the_set() -> None:
    bench, session, repo, text = Bench(), generated.session_id(), generated.repo_name(), item_text()
    item = bench.declare(session, repo, text, stamp())
    path = bench.declaration_path(session)
    bench.logged(path, item, word(), stamp())
    states = [items for _, items in check.declaration_changes(path, cadence=bench.cadence)]
    assert states == [{(repo, text)}, {(repo, text)}]


def test_control_an_event_naming_no_declared_item_keeps_the_set() -> None:
    bench, session, repo, text = Bench(), generated.session_id(), generated.repo_name(), item_text()
    bench.declare(session, repo, text, stamp())
    path = bench.declaration_path(session)
    bench.logged(path, generated.hex_token(), declaration_fields.DROP, stamp())
    states = [items for _, items in check.declaration_changes(path, cadence=bench.cadence)]
    assert states == [{(repo, text)}, {(repo, text)}]


def test_must_name_a_reworded_item_by_its_current_text_from_its_add_on() -> None:
    bench, session, repo, reworded = Bench(), generated.session_id(), generated.repo_name(), item_text()
    item = bench.declare(session, repo, item_text(), stamp())
    path = bench.declaration_path(session)
    bench.docs[path][declaration_fields.ITEMS][item][declaration_fields.TEXT] = reworded
    assert check.declaration_changes(path, cadence=bench.cadence) == [
        (operator_words.parse_timestamp(picks.first(bench.logs[path])[declaration_fields.EVENT_AT]), {(repo, reworded)})
    ]


def test_must_read_standing_items_apart_from_repo_items() -> None:
    bench, session, repo = Bench(), generated.session_id(), generated.repo_name()
    standing, text = item_text(), item_text()
    bench.declare_standing(session, standing, generated.session_id(), stamp())
    bench.declare(session, repo, text, stamp())
    path = bench.declaration_path(session)
    assert (
        picks.second(picks.last(check.declaration_changes(path, standing=True, cadence=bench.cadence))),
        picks.second(picks.last(check.declaration_changes(path, cadence=bench.cadence))),
    ) == ({(declaration_fields.STANDING, standing)}, {(repo, text)})


def test_must_time_each_state_by_its_event() -> None:
    bench, session, at = Bench(), generated.session_id(), moment()
    bench.declare(session, generated.repo_name(), item_text(), at.isoformat())
    changes = check.declaration_changes(bench.declaration_path(session), cadence=bench.cadence)
    assert [when for when, _ in changes] == [at.timestamp()]


def test_control_a_missing_declaration_reads_as_no_changes() -> None:
    bench = Bench()
    path = bench.declaration_path(generated.session_id())
    bench.logged(path, generated.hex_token(), declaration_fields.ADD, stamp())
    assert check.declaration_changes(path, cadence=bench.cadence) == []


def test_must_read_an_unreadable_declaration_as_no_changes() -> None:
    bench, session = Bench(), generated.session_id()
    bench.declare(session, generated.repo_name(), item_text(), stamp())

    def unreadable(path: str) -> dict[str, Any]:
        raise OSError(path)

    reads = dataclasses.replace(bench.cadence.declarations, load=unreadable)
    cadence = dataclasses.replace(bench.cadence, declarations=reads)
    assert check.declaration_changes(bench.declaration_path(session), cadence=cadence) == []


def test_must_see_an_item_first_at_the_change_that_shows_it() -> None:
    repo, text, first, second = generated.repo_name(), item_text(), moment(), moment()
    changes = [(first.timestamp(), set()), (second.timestamp(), {(repo, text)})]
    assert check.item_first_seen(repo, text, changes) == second.timestamp()


def test_control_an_item_no_change_shows_is_never_seen() -> None:
    changes = [(moment().timestamp(), {(generated.repo_name(), item_text())})]
    assert check.item_first_seen(generated.repo_name(), item_text(), changes) is None


def test_must_stop_at_a_change_the_replay_lost() -> None:
    repo, text = generated.repo_name(), item_text()
    changes = [(moment().timestamp(), None), (moment().timestamp(), {(repo, text)})]
    assert check.item_first_seen(repo, text, changes) is None
