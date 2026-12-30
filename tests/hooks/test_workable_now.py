import json
import os
from collections.abc import Sequence
from typing import Any

from harness.hooks import rejection_hold, stop_check, turn_origin, workable_now
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, RefusingFolders, bound, fake_adapters
from tests.transcripts import transcript_fixtures


class Place:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.item: str | None = None
        self.expired: str | None = None
        self.owed_lines: list[str] = []
        self.rejected_scripts: list[str] = []
        self.unlined_repos: list[str] = []
        self.master = False
        self.held = False
        self.mark: workable_now.Work = [generated.number(), generated.text()]
        self.files = files or FakeFiles()
        self.asked: list[Any] = []
        self.transcript = transcript_fixtures.placed(self.files.temp)
        self.session = generated.session_id()
        self.root = os.path.join(self.files.temp, generated.lowercase_token())

    def workable(self) -> workable_now.Workable:
        return workable_now.Workable(
            item_or_holds=self.item_or_holds,
            owed=self.owed,
            is_master=self.is_master,
            holds_writes=self.holds_writes,
            work_mark=self.work_mark,
            rejected=self.rejected,
            unlined=self.unlined,
            files=self.files,
        )

    def rejected(self, transcript: handle.Session) -> list[str]:
        return list(self.rejected_scripts)

    def unlined(self, transcript: handle.Session) -> list[str]:
        return list(self.unlined_repos)

    def item_or_holds(self, transcript: handle.Session) -> tuple[str | None, str | None, Any]:
        self.asked.append(transcript)
        return self.item, self.expired, []

    def owed(self, session: str) -> list[str]:
        self.asked.append(session)
        return list(self.owed_lines)

    def is_master(self) -> bool:
        return self.master

    def holds_writes(self, transcript: handle.Session) -> bool:
        return self.held

    def work_mark(self, transcript: handle.Session) -> workable_now.Work:
        self.asked.append(transcript)
        return self.mark

    def found(self) -> Sequence[str]:
        return workable_now.workable(self.transcript, self.session, place=self.workable())

    def remember(self, items: list[str], work: workable_now.Work, marker: str | None = None) -> None:
        workable_now.remember(self.root, self.session, items, work, marker, files=self.files)

    def repeats(self, items: list[str], work: workable_now.Work, marker: str | None = None) -> bool:
        return workable_now.repeats(self.root, self.session, items, work, marker, files=self.files)


def card_and_red(place: Place) -> tuple[str, str]:
    card = generated.text() + workable_now.PAGE_WRITE + generated.text()
    red = generated.text()
    place.owed_lines = [card, red]
    return workable_now.OWED_LEAD.format(line=card), workable_now.OWED_LEAD.format(line=red)


def test_must_list_the_item_the_wait_and_each_owed_action_in_that_order() -> None:
    place = Place()
    place.item, place.expired, place.owed_lines = generated.text(), generated.text(), [generated.text()]
    assert place.found() == [
        workable_now.ITEM_LEAD.format(item=place.item),
        workable_now.EXPIRED_LEAD.format(wait=place.expired),
        workable_now.OWED_LEAD.format(line=picks.first(place.owed_lines)),
    ]


def test_must_list_each_finished_repo_nobody_has_gated_or_queued() -> None:
    place = Place()
    one, other = generated.repo_name(), generated.repo_name()
    place.unlined_repos = [one, other]
    assert place.found() == [
        workable_now.UNLINED_LEAD.format(repo=one),
        workable_now.UNLINED_LEAD.format(repo=other),
    ]


def test_must_read_the_finished_repos_through_the_handed_adapters() -> None:
    adapters = fake_adapters()
    found = workable_now.process_workable(adapters).unlined
    assert bound(found) == (workable_now.unlined, dict(adapters=adapters))


def test_control_nothing_open_and_nothing_owed_is_nothing_workable() -> None:
    assert Place().found() == []


def test_must_ask_the_item_measure_for_the_transcript_and_the_owed_actions_for_the_session() -> None:
    place = Place()
    place.found()
    assert place.asked == [place.transcript, place.session]


def test_must_hold_back_a_card_write_the_master_cannot_make_in_a_turn_the_operator_did_not_type() -> None:
    place = Place()
    place.master, place.held = True, True
    _card, red = card_and_red(place)
    assert place.found() == [red]


def test_control_the_master_in_a_typed_turn_is_still_sent_to_the_card_write() -> None:
    place = Place()
    place.master = True
    card, red = card_and_red(place)
    assert place.found() == [card, red]


def test_control_a_session_not_the_master_is_still_sent_to_the_card_write() -> None:
    place = Place()
    place.held = True
    card, red = card_and_red(place)
    assert place.found() == [card, red]


def test_must_never_name_as_workable_an_owed_action_whose_call_the_operator_rejected_without_a_word() -> None:
    place, script = Place(), generated.text()
    kept = generated.text()
    place.owed_lines = [generated.text() + script + generated.text(), kept]
    place.rejected_scripts = [script]
    assert place.found() == [workable_now.OWED_LEAD.format(line=kept)]


def test_control_an_owed_action_naming_no_rejected_call_stays_workable() -> None:
    place = Place()
    place.owed_lines, place.rejected_scripts = [generated.text()], [generated.text()]
    assert place.found() == [workable_now.OWED_LEAD.format(line=picks.first(place.owed_lines))]


def test_must_read_the_rejected_calls_through_the_handed_adapters() -> None:
    adapters = fake_adapters()
    rejected = workable_now.process_workable(adapters).rejected
    assert bound(rejected) == (rejection_hold.refused_scripts, dict(adapters=adapters))


def test_must_mark_the_work_the_held_records_mark() -> None:
    place = Place()
    assert workable_now.work_mark(place.transcript, place=place.workable()) == place.mark
    assert place.asked == [place.transcript]


def test_must_build_the_live_workable_over_the_handed_adapters() -> None:
    adapters = fake_adapters()
    live = workable_now.process_workable(adapters)
    measure = live.item_or_holds
    assert (*bound(measure), live.files) == (
        stop_check.workable_item_or_holds,
        dict(items=adapters),
        adapters.files,
    )


def test_must_read_the_turns_page_writes_through_the_handed_adapters() -> None:
    adapters = fake_adapters()
    held = workable_now.process_workable(adapters).holds_writes
    assert bound(held) == (turn_origin.holds_writes, dict(turns=adapters))


def test_must_read_the_same_list_and_count_in_any_order_as_a_repeat() -> None:
    place, items = Place(), [generated.text(), generated.text()]
    place.remember(items, place.mark)
    assert place.repeats(list(reversed(items)), place.mark) is True


def test_must_read_the_same_list_under_the_same_operator_message_as_a_repeat() -> None:
    place, items, marker = Place(), [generated.text()], generated.text()
    place.remember(items, place.mark, marker)
    assert place.repeats(items, place.mark, marker) is True


def test_control_a_changed_list_is_no_repeat() -> None:
    place = Place()
    place.remember([generated.text()], place.mark)
    assert place.repeats([generated.text()], place.mark) is False


def test_control_a_working_call_since_is_no_repeat() -> None:
    place, items = Place(), [generated.text()]
    place.remember(items, place.mark)
    assert place.repeats(items, [*place.mark, generated.text()]) is False


def test_control_an_operator_message_between_two_stops_is_no_repeat() -> None:
    place, items = Place(), [generated.text()]
    place.remember(items, place.mark, generated.text())
    assert place.repeats(items, place.mark, generated.text()) is False


def test_control_no_state_is_no_repeat() -> None:
    place = Place()
    assert place.repeats([generated.text()], place.mark) is False


def test_control_a_state_that_is_no_json_is_no_repeat() -> None:
    place, items = Place(), [generated.text()]
    place.files.write_text(workable_now.state_path(place.root, place.session), generated.text())
    assert place.repeats(items, place.mark) is False


def test_must_write_the_state_under_the_sessions_name() -> None:
    place, items, marker = Place(), [generated.text()], generated.text()
    place.remember(items, place.mark, marker)
    written = place.files.read_text(workable_now.state_path(place.root, place.session))
    assert json.loads(written) == workable_now.state_of(items, place.mark, marker)


def test_must_name_the_state_file_for_the_session() -> None:
    place = Place()
    expected = os.path.join(place.root, place.session + workable_now.WORKABLE_SUFFIX)
    assert workable_now.state_path(place.root, place.session) == expected


def test_control_a_state_that_cannot_be_written_is_left_unwritten() -> None:
    place = Place(RefusingFolders())
    place.remember([generated.text()], place.mark)
    assert place.files.file_paths() == set()


def test_must_list_every_item_in_order() -> None:
    items = [generated.text(), generated.text()]
    assert workable_now.listing(items) == workable_now.LISTING.format(items=workable_now.ITEM_JOIN.join(items))


def test_must_name_every_item_in_the_repeat_reason() -> None:
    items = [generated.text(), generated.text()]
    expected = workable_now.REPEAT_REASON.format(items=workable_now.ITEM_JOIN.join(items))
    assert workable_now.repeat_reason(items) == expected
