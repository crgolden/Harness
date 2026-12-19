import json
import os
from typing import Any

from harness.hooks import declaration_fields, hook_timings, stop_check
from harness.hooks import invoke_page_read_reminder as reminder
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, messages, session_home
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RefusingFolders, fake_adapters


def test_must_build_the_live_notices_over_the_handed_adapters() -> None:
    adapters = fake_adapters()
    notices = reminder.process_notices(adapters)
    root = os.path.join(claude_temp.account_root_of(adapters), reminder.NOTICE_STATE_FOLDER)
    marker: Any = notices.marker
    assert notices.ready(generated.file_name(protocol.TRANSCRIPT_SUFFIX)) is False
    assert (notices.files, notices.root, marker.func, marker.keywords) == (
        adapters.files,
        root,
        stop_check.last_operator_marker,
        dict(adapters=adapters),
    )


class Place:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.session = generated.session_id()
        self.transcript = os.path.join(self.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.tool = generated.uppercase_token()
        self.marker_text: str | None = generated.hex_token()
        self.page: str | None = generated.host()
        self.declared: dict[str, Any] | None = {declaration_fields.REPOS: {}, declaration_fields.STANDING: []}
        self.answers: list[str] = []
        self.asked: list[Any] = []
        self.logged = True
        self.readied: list[str] = []
        self.timed: list[tuple[str, list[str], list[tuple[str, object]]]] = []

    def notices(self) -> reminder.Notices:
        return reminder.Notices(
            files=self.files,
            root=self.root,
            marker=self.marker,
            page_url=self.page_url,
            view=self.view,
            ready=self.ready,
            answered=self.answered,
            timings=self.timings,
        )

    def ready(self, transcript: str) -> bool:
        self.readied.append(transcript)
        return self.logged

    def marker(self, transcript: str | None) -> str | None:
        self.asked.append(transcript)
        return self.marker_text

    def page_url(self, session: str) -> str | None:
        self.asked.append(session)
        return self.page

    def view(self, session: str) -> dict[str, Any] | None:
        self.asked.append(session)
        return self.declared

    def answered(self, transcript: str) -> list[str]:
        self.asked.append(transcript)
        return self.answers

    def timings(self, hook: str, clock: hook_timings.Clock, fields: Any) -> None:
        self.timed.append((hook, sorted(clock.spans), list(fields)))

    def payload(self) -> dict[str, Any]:
        return {
            protocol.TRANSCRIPT_PATH: self.transcript,
            protocol.SESSION_ID: self.session,
            protocol.TOOL_NAME: self.tool,
        }

    def item(self, question: str, done: bool = False) -> dict[str, Any]:
        return {
            declaration_fields.ID: generated.lowercase_token(),
            declaration_fields.DONE: done,
            declaration_fields.PENDING: question,
        }

    def declare(self, item: dict[str, Any]) -> None:
        self.declared = {declaration_fields.REPOS: {generated.repo_name(): [item]}, declaration_fields.STANDING: []}

    def pending_on_answered(self) -> dict[str, Any]:
        question = generated.lowercase_token()
        self.answers = [question]
        item = self.item(question)
        self.declare(item)
        return item

    def remind(self) -> str | None:
        return reminder.reminder(self.payload(), notices=self.notices())

    def after_tool(self) -> str | None:
        return reminder.after_tool(self.payload(), notices=self.notices())

    def state(self) -> Any:
        return json.loads(self.files.read_text(reminder.notice_state_path(self.session, self.notices())))

    def write_state(self, text: str) -> None:
        self.files.write_text(reminder.notice_state_path(self.session, self.notices()), text)


def stale(item: dict[str, Any]) -> str:
    return reminder.STALE_ITEM.format(item=item[declaration_fields.ID], question=item[declaration_fields.PENDING])


def notice_of(named: str) -> str:
    return reminder.PREFIX.format(notices=reminder.PENDING_NOTICE.format(items=named))


def test_must_name_an_open_item_pending_on_an_answered_question() -> None:
    place = Place()
    item = place.pending_on_answered()
    assert place.remind() == notice_of(stale(item))


def test_control_an_item_pending_on_a_question_never_read_back_answered_is_not_named() -> None:
    place = Place()
    place.declare(place.item(generated.lowercase_token()))
    place.answers = [generated.lowercase_token()]
    assert place.remind() is None


def test_control_a_done_item_pending_on_an_answered_question_is_not_named() -> None:
    place = Place()
    question = generated.lowercase_token()
    place.answers = [question]
    place.declare(place.item(question, done=True))
    assert place.remind() is None


def test_must_name_a_standing_item_pending_on_an_answered_question() -> None:
    place = Place()
    question = generated.lowercase_token()
    place.answers = [question]
    item = place.item(question)
    place.declared = {declaration_fields.REPOS: {}, declaration_fields.STANDING: [item]}
    assert place.remind() == notice_of(stale(item))


def test_must_name_every_stale_item_repo_items_before_standing_ones() -> None:
    place = Place()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    place.answers = [first, second]
    repo_item, standing_item = place.item(first), place.item(second)
    place.declared = {
        declaration_fields.REPOS: {generated.repo_name(): [repo_item]},
        declaration_fields.STANDING: [standing_item],
    }
    assert place.remind() == notice_of(stale(repo_item) + reminder.ITEM_SEPARATOR + stale(standing_item))


def test_control_a_declaration_with_no_lists_names_nothing() -> None:
    place = Place()
    place.declared = {}
    assert place.remind() is None


def test_control_no_declaration_names_nothing() -> None:
    place = Place()
    place.answers = [generated.lowercase_token()]
    place.declared = None
    assert place.remind() is None


def test_control_a_session_with_no_page_names_nothing_and_reads_no_declaration() -> None:
    place = Place()
    place.pending_on_answered()
    place.page = None
    assert place.remind() is None
    assert place.asked == [place.session]


def test_control_a_payload_with_no_transcript_names_nothing() -> None:
    place = Place()
    place.pending_on_answered()
    payload = place.payload()
    payload.pop(protocol.TRANSCRIPT_PATH)
    assert reminder.reminder(payload, notices=place.notices()) is None


def test_control_a_payload_with_no_session_reads_nothing() -> None:
    place = Place()
    place.pending_on_answered()
    payload = place.payload()
    payload.pop(protocol.SESSION_ID)
    assert reminder.reminder(payload, notices=place.notices()) is None
    assert place.asked == []


def test_must_read_the_declaration_by_session_and_the_answers_by_transcript() -> None:
    place = Place()
    place.pending_on_answered()
    place.remind()
    assert place.asked == [place.session, place.session, place.transcript]


def test_must_not_read_the_answers_while_the_call_log_is_incomplete() -> None:
    place = Place()
    place.pending_on_answered()
    place.logged = False
    assert (place.remind(), place.asked) == (None, [place.session, place.session])


def test_must_ask_whether_the_payloads_transcript_has_a_complete_log() -> None:
    place = Place()
    place.pending_on_answered()
    place.remind()
    assert place.readied == [place.transcript]


def test_control_no_open_item_waiting_on_a_question_reads_no_answers() -> None:
    place = Place()
    place.answers = [generated.lowercase_token()]
    place.declare(place.item(generated.lowercase_token(), done=True))
    assert (place.remind(), place.readied, place.asked) == (None, [], [place.session, place.session])


def test_must_join_each_owed_reason_into_one_notice() -> None:
    first, second = messages.Text(generated.text()), messages.Text(generated.text())
    owed = {generated.lowercase_token(): first, generated.uppercase_token(): second}
    expected = reminder.PREFIX.format(notices=first + reminder.NOTICE_SEPARATOR + second)
    assert reminder.format_notice(owed) == expected


def test_control_nothing_owed_formats_no_notice() -> None:
    assert reminder.format_notice({}) is None


def test_must_give_the_notice_after_a_tool_call() -> None:
    place = Place()
    item = place.pending_on_answered()
    assert place.after_tool() == notice_of(stale(item))


def test_must_not_repeat_the_notice_after_the_next_tool_call() -> None:
    place = Place()
    place.pending_on_answered()
    place.after_tool()
    assert place.after_tool() is None


def test_control_a_new_operator_message_gives_the_notice_again() -> None:
    place = Place()
    item = place.pending_on_answered()
    place.after_tool()
    place.marker_text = generated.hex_token()
    assert place.after_tool() == notice_of(stale(item))


def test_must_ask_the_operator_marker_of_the_payloads_transcript() -> None:
    place = Place()
    place.after_tool()
    assert picks.first(place.asked) == place.transcript


def test_must_record_the_notice_given_under_the_operator_marker() -> None:
    place = Place()
    place.pending_on_answered()
    place.after_tool()
    assert place.state() == {reminder.MARKER_KEY: place.marker_text, reminder.STORES_KEY: [declaration_fields.PENDING]}


def test_must_record_nothing_owed_so_later_calls_compute_nothing() -> None:
    place = Place()
    place.after_tool()
    assert place.state() == {reminder.MARKER_KEY: place.marker_text, reminder.STORES_KEY: [reminder.NOTHING_OWED]}


def test_must_compute_nothing_once_this_message_was_told() -> None:
    place = Place()
    place.pending_on_answered()
    place.write_state(
        json.dumps({reminder.MARKER_KEY: place.marker_text, reminder.STORES_KEY: [reminder.NOTHING_OWED]})
    )
    assert place.after_tool() is None
    assert place.asked == [place.transcript]


def test_control_a_state_for_an_older_message_tells_again() -> None:
    place = Place()
    item = place.pending_on_answered()
    place.write_state(
        json.dumps({reminder.MARKER_KEY: generated.hex_token(), reminder.STORES_KEY: [reminder.NOTHING_OWED]})
    )
    assert place.after_tool() == notice_of(stale(item))


def test_control_an_unparsable_state_is_no_notice_given() -> None:
    place = Place()
    place.write_state(generated.text())
    assert reminder.stores_told(place.session, place.marker_text, place.notices()) == set()


def test_control_a_state_that_is_no_mapping_is_no_notice_given() -> None:
    place = Place()
    place.write_state(json.dumps([place.marker_text]))
    assert reminder.stores_told(place.session, place.marker_text, place.notices()) == set()


def test_control_a_state_with_no_stores_is_no_notice_given() -> None:
    place = Place()
    place.write_state(json.dumps({reminder.MARKER_KEY: place.marker_text}))
    assert reminder.stores_told(place.session, place.marker_text, place.notices()) == set()


def test_must_keep_the_state_in_the_notice_folder_named_for_the_session() -> None:
    place = Place()
    assert reminder.notice_state_path(place.session, place.notices()) == os.path.join(
        place.root, place.session + session_home.JSON_SUFFIX
    )


def test_must_grant_one_claim_per_session_and_operator_message() -> None:
    place = Place()
    assert reminder.claim_notice(place.session, place.marker_text, place.notices())
    assert not reminder.claim_notice(place.session, place.marker_text, place.notices())


def test_control_a_newer_operator_message_is_claimed_again() -> None:
    place = Place()
    reminder.claim_notice(place.session, place.marker_text, place.notices())
    assert reminder.claim_notice(place.session, generated.hex_token(), place.notices())


def test_control_another_session_claims_the_same_message() -> None:
    place = Place()
    reminder.claim_notice(place.session, place.marker_text, place.notices())
    assert reminder.claim_notice(generated.session_id(), place.marker_text, place.notices())


def test_must_grant_the_claim_when_its_folder_cannot_be_made() -> None:
    place = Place(RefusingFolders())
    assert reminder.claim_notice(place.session, place.marker_text, place.notices())
    assert reminder.claim_notice(place.session, place.marker_text, place.notices())


def test_must_keep_the_claim_in_the_notice_folder() -> None:
    place = Place()
    claim = reminder.claim_path(place.session, place.marker_text, place.notices())
    assert os.path.dirname(claim) == place.root
    assert claim.endswith(reminder.CLAIM_SUFFIX)


def test_must_hold_back_a_notice_another_call_claimed_first() -> None:
    place = Place()
    place.pending_on_answered()
    reminder.claim_notice(place.session, place.marker_text, place.notices())
    assert place.after_tool() is None


def test_control_a_payload_with_no_session_records_no_state() -> None:
    place = Place()
    place.pending_on_answered()
    payload = place.payload()
    payload.pop(protocol.SESSION_ID)
    assert reminder.after_tool(payload, notices=place.notices()) is None
    assert place.files.texts == {}


def test_must_time_each_check_on_one_page_read_line_naming_the_tool() -> None:
    place = Place()
    place.pending_on_answered()
    place.after_tool()
    spans = sorted([reminder.MARKER_SPAN, reminder.PAGE_URL_SPAN, declaration_fields.PENDING])
    assert place.timed == [(reminder.TIMING_HOOK, spans, [(reminder.TOOL_FIELD, place.tool)])]


def test_control_a_session_with_no_page_times_only_the_marker_and_the_page_lookup() -> None:
    place = Place()
    place.page = None
    place.after_tool()
    spans = sorted([reminder.MARKER_SPAN, reminder.PAGE_URL_SPAN])
    assert place.timed == [(reminder.TIMING_HOOK, spans, [(reminder.TOOL_FIELD, place.tool)])]
