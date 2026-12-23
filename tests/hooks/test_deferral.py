import json
import os
from typing import Any

from harness.hooks import declaration_fields as fields
from harness.hooks import deferral, stop_tokens
from harness.shared import claude_temp, plain_words, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.parked_bench import later, moment, words


class FakeBlocks:
    def __init__(
        self, answered: bool = False, measured: bool = False, messaged: bool = False, gate_active: bool = False
    ) -> None:
        self.answered, self.measured, self.messaged, self.gate_active = answered, measured, messaged, gate_active
        self.calls: list[tuple[Any, ...]] = []

    def question_answered(self, question: str) -> bool:
        self.calls.append((question,))
        return self.answered

    def peer_wait_measured(self, item: str) -> bool:
        self.calls.append((item,))
        return self.measured

    def messaged_since(self, peer: str, item_id: str | None) -> bool:
        self.calls.append((peer, item_id))
        return self.messaged

    def own_gate_active(self) -> bool:
        self.calls.append(())
        return self.gate_active


def item(**links: Any) -> dict[str, Any]:
    return {
        fields.ID: generated.lowercase_token(),
        fields.ITEM: words(deferral.QUOTE_WORDS),
        fields.DONE: False,
        **links,
    }


def done_item() -> dict[str, Any]:
    return item(**{fields.DONE: True})


def view(*items: dict[str, Any], standing: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {fields.REPOS: {generated.repo_name(): list(items)}, fields.STANDING: standing or []}


def defers() -> str:
    return plain_words.SPACE.join([generated.text(), picks.first(deferral.DEFERRAL_PHRASES), generated.text()])


def asks() -> str:
    return generated.text() + text_lines.LINE_END + generated.text() + stop_tokens.QUESTION_MARK


def refused(text: str, *items: dict[str, Any], blocks: FakeBlocks | None = None) -> bool:
    return deferral.deferral_problem(text, view(*items), blocks or FakeBlocks()) is not None


def phrase_of(text: str) -> tuple[str, str] | None:
    return deferral.deferral_phrase(plain_words.SPACE.join([generated.text(), text, generated.text()]))


def wrapped(opening: str, closing: str) -> str:
    return opening + picks.first(deferral.DEFERRAL_PHRASES) + closing


def test_must_read_until_then_as_a_deferral() -> None:
    phrase = picks.first(deferral.DEFERRAL_PHRASES)
    assert phrase_of(phrase) == (deferral.HOW_DEFERS, phrase)


def test_must_read_meanwhile_as_a_deferral() -> None:
    phrase = picks.second(deferral.DEFERRAL_PHRASES)
    assert phrase_of(phrase) == (deferral.HOW_DEFERS, phrase)


def test_must_read_in_the_meantime_as_a_deferral() -> None:
    phrase = picks.last(deferral.DEFERRAL_PHRASES)
    assert phrase_of(phrase) == (deferral.HOW_DEFERS, phrase)


def test_must_read_a_wait_behind_as_a_deferral() -> None:
    phrase = picks.first(deferral.WAITS_BEHIND)
    assert phrase_of(phrase) == (deferral.HOW_DEFERS, phrase)


def test_must_read_waits_behind_as_a_deferral() -> None:
    phrase = picks.last(deferral.WAITS_BEHIND)
    assert phrase_of(phrase) == (deferral.HOW_DEFERS, phrase)


def test_must_read_still_open_as_a_deferral() -> None:
    assert phrase_of(deferral.STILL_OPEN) == (deferral.HOW_DEFERS, deferral.STILL_OPEN)


def test_must_read_once_a_named_run_ends_as_a_deferral() -> None:
    phrase = plain_words.SPACE.join(
        [
            deferral.ONCE,
            picks.first(deferral.ONCE_SUBJECTS),
            picks.first(deferral.ONCE_OBJECTS),
            picks.last(deferral.ONCE_VERBS),
        ]
    )
    assert phrase_of(phrase) == (deferral.HOW_DEFERS, phrase)


def test_must_read_once_an_owners_run_ends_as_a_deferral() -> None:
    owner = generated.lowercase_token() + deferral.POSSESSIVE
    phrase = plain_words.SPACE.join(
        [deferral.ONCE, owner, picks.last(deferral.ONCE_OBJECTS), picks.first(deferral.ONCE_VERBS)]
    )
    assert phrase_of(phrase) == (deferral.HOW_DEFERS, phrase)


def test_must_read_a_deferral_in_capitals() -> None:
    phrase = picks.second(deferral.DEFERRAL_PHRASES).upper()
    assert phrase_of(phrase) == (deferral.HOW_DEFERS, phrase)


def test_control_a_deferral_word_running_into_another_is_none() -> None:
    assert phrase_of(picks.second(deferral.DEFERRAL_PHRASES) + generated.lowercase_token()) is None


def test_control_once_with_no_run_named_is_none() -> None:
    phrase = plain_words.SPACE.join(
        [
            deferral.ONCE,
            picks.first(deferral.ONCE_SUBJECTS),
            generated.lowercase_token(),
            picks.first(deferral.ONCE_VERBS),
        ]
    )
    assert phrase_of(phrase) is None


def test_control_a_deferral_in_double_quotes_is_none() -> None:
    assert phrase_of(wrapped(plain_words.DOUBLE_QUOTE, plain_words.DOUBLE_QUOTE)) is None


def test_control_a_deferral_in_curly_quotes_is_none() -> None:
    assert phrase_of(wrapped(plain_words.CURLY_OPEN, plain_words.CURLY_CLOSE)) is None


def test_control_a_deferral_in_a_code_span_is_none() -> None:
    assert phrase_of(wrapped(deferral.BACKTICK, deferral.BACKTICK)) is None


def test_control_a_deferral_in_a_code_fence_is_none() -> None:
    fence = plain_words.FENCE
    assert phrase_of(wrapped(fence + text_lines.LINE_END, text_lines.LINE_END + fence)) is None


def test_must_read_a_closing_question_as_its_last_line() -> None:
    question = generated.text() + stop_tokens.QUESTION_MARK
    assert deferral.deferral_phrase(generated.text() + text_lines.LINE_END + question + text_lines.LINE_END) == (
        deferral.HOW_ASKS,
        question,
    )


def test_must_cut_a_closing_question_to_its_tail() -> None:
    question = words(deferral.QUESTION_TAIL) + stop_tokens.QUESTION_MARK
    expected = (deferral.HOW_ASKS, question[-deferral.QUESTION_TAIL :])
    assert deferral.deferral_phrase(question) == expected


def test_control_a_question_before_the_last_line_is_none() -> None:
    assert (
        deferral.deferral_phrase(generated.text() + stop_tokens.QUESTION_MARK + text_lines.LINE_END + generated.text())
        is None
    )


def test_control_a_question_in_quotes_on_the_last_line_is_none() -> None:
    quoted = plain_words.DOUBLE_QUOTE + generated.text() + stop_tokens.QUESTION_MARK + plain_words.DOUBLE_QUOTE
    assert deferral.deferral_phrase(generated.text() + plain_words.SPACE + quoted) is None


def test_must_name_the_deferral_before_a_closing_question() -> None:
    phrase = picks.first(deferral.DEFERRAL_PHRASES)
    text = (
        plain_words.SPACE.join([generated.text(), phrase])
        + text_lines.LINE_END
        + generated.text()
        + stop_tokens.QUESTION_MARK
    )
    assert deferral.deferral_phrase(text) == (deferral.HOW_DEFERS, phrase)


def test_control_no_text_is_none() -> None:
    assert deferral.deferral_phrase(None) is None


def slot(files: FakeFiles, text: str) -> str:
    path = os.path.join(files.temp, claude_temp.GATE_SLOT_RECORD)
    files.write_text(path, text)
    return path


def test_must_read_the_slot_owner_lowercased() -> None:
    files, owner = FakeFiles(), generated.uppercase_token()
    path = slot(files, json.dumps({claude_temp.GATE_SLOT_OWNER: owner}))
    assert deferral.holder(path, files) == owner.lower()


def test_must_read_the_slot_owner_past_a_byte_order_mark() -> None:
    files, owner = FakeFiles(), generated.lowercase_token()
    path = slot(files, plain_words.BYTE_ORDER_MARK + json.dumps({claude_temp.GATE_SLOT_OWNER: owner}))
    assert deferral.holder(path, files) == owner


def test_control_no_slot_record_has_no_owner() -> None:
    files = FakeFiles()
    assert deferral.holder(os.path.join(files.temp, claude_temp.GATE_SLOT_RECORD), files) is None


def test_control_a_slot_record_that_is_no_json_has_no_owner() -> None:
    files = FakeFiles()
    assert deferral.holder(slot(files, generated.text()), files) is None


def test_control_a_slot_record_that_is_no_mapping_has_no_owner() -> None:
    files = FakeFiles()
    assert deferral.holder(slot(files, json.dumps([generated.text()])), files) is None


def test_control_a_slot_record_naming_no_owner_has_none() -> None:
    files = FakeFiles()
    assert deferral.holder(slot(files, json.dumps({generated.lowercase_token(): generated.text()})), files) is None


def event(command: str, item_id: str, at: object) -> dict[str, Any]:
    return {fields.EVENT_COMMAND: command, fields.ID: item_id, fields.EVENT_AT: at}


def test_must_date_a_wait_by_its_newest_add_or_link_event() -> None:
    item_id, added = generated.lowercase_token(), moment()
    linked = later(added)
    events = [
        event(fields.ADD, item_id, added.isoformat()),
        event(fields.LINK, item_id, linked.isoformat()),
        event(fields.DONE, item_id, later(linked).isoformat()),
        event(fields.LINK, generated.lowercase_token(), later(linked).isoformat()),
    ]
    assert deferral.link_time(events, item_id) == linked.timestamp()


def test_control_an_event_with_no_time_dates_nothing() -> None:
    item_id = generated.lowercase_token()
    assert deferral.link_time([event(fields.LINK, item_id, None)], item_id) is None


def test_control_no_add_or_link_event_dates_nothing() -> None:
    assert deferral.link_time([], generated.lowercase_token()) is None


def test_must_find_the_item_a_link_quotes_in_full() -> None:
    quoted = item()
    assert deferral.quoted_item(quoted[fields.ITEM], [item(), quoted]) == quoted


def test_control_a_link_one_word_short_quotes_nothing() -> None:
    quoted = item()
    _, *rest = str(quoted[fields.ITEM]).split()
    link = plain_words.SPACE.join(rest)
    assert deferral.quoted_item(link, [quoted]) is None


def test_control_a_link_no_item_holds_quotes_nothing() -> None:
    assert deferral.quoted_item(words(deferral.QUOTE_WORDS), [item()]) is None


def test_must_refuse_a_deferral_while_an_item_waits_on_nothing() -> None:
    assert refused(defers(), item())


def test_must_refuse_a_closing_question_while_an_item_waits_on_nothing() -> None:
    assert refused(asks(), item())


def test_must_refuse_a_deferral_while_a_standing_item_waits_on_nothing() -> None:
    problem = deferral.deferral_problem(defers(), view(standing=[item()]), FakeBlocks())
    assert problem is not None


def test_must_refuse_a_peer_wait_no_message_since_the_link_backs() -> None:
    wait = {fields.WAITS_ON: {fields.PEER: generated.session_id()}}
    assert refused(defers(), item(**wait), blocks=FakeBlocks(measured=True))


def test_must_refuse_a_peer_wait_that_does_not_measure() -> None:
    wait = {fields.WAITS_ON: {fields.PEER: generated.session_id()}}
    assert refused(defers(), item(**wait), blocks=FakeBlocks(messaged=True))


def test_control_a_peer_wait_measured_and_messaged_about_passes() -> None:
    wait = {fields.WAITS_ON: {fields.PEER: generated.session_id()}}
    assert not refused(defers(), item(**wait), blocks=FakeBlocks(measured=True, messaged=True))


def test_must_refuse_a_peer_wait_on_an_item_with_no_text() -> None:
    waiting = {fields.ID: generated.lowercase_token(), fields.WAITS_ON: {fields.PEER: generated.session_id()}}
    assert refused(defers(), waiting, blocks=FakeBlocks(measured=True, messaged=True))


def test_control_an_item_with_no_id_dates_no_link() -> None:
    assert deferral.link_time([event(fields.LINK, generated.lowercase_token(), moment().isoformat())], None) is None


def test_must_ask_the_peer_wait_about_the_item_and_its_peer() -> None:
    peer, blocks = generated.session_id(), FakeBlocks(measured=True)
    waiting = item(**{fields.WAITS_ON: {fields.PEER: peer}})
    refused(defers(), waiting, blocks=blocks)
    assert blocks.calls == [(waiting[fields.ITEM],), (peer, waiting[fields.ID])]


def test_must_refuse_a_pending_item_whose_question_is_answered() -> None:
    assert refused(defers(), item(**{fields.PENDING: generated.lowercase_token()}), blocks=FakeBlocks(answered=True))


def test_control_a_pending_item_whose_question_is_open_passes() -> None:
    assert not refused(defers(), item(**{fields.PENDING: generated.lowercase_token()}))


def test_must_refuse_a_link_to_open_work_while_no_gate_of_mine_runs() -> None:
    open_item = item(**{fields.PENDING: generated.lowercase_token()})
    follower = item(**{fields.AFTER: open_item[fields.ITEM]})
    assert refused(defers(), open_item, follower)


def test_control_a_link_while_my_gate_holds_or_waits_for_the_slot_passes() -> None:
    follower = item(**{fields.AFTER: words(deferral.QUOTE_WORDS)})
    assert not refused(defers(), follower, blocks=FakeBlocks(gate_active=True))


def test_control_an_after_link_to_a_done_item_passes() -> None:
    landed = done_item()
    assert not refused(defers(), landed, item(**{fields.AFTER: landed[fields.ITEM]}))


def test_control_an_until_link_to_a_done_item_passes() -> None:
    landed = done_item()
    assert not refused(defers(), landed, item(**{fields.UNTIL: landed[fields.ITEM]}))


def test_control_the_phrase_inside_double_quotes_passes() -> None:
    assert not refused(
        generated.text() + plain_words.SPACE + wrapped(plain_words.DOUBLE_QUOTE, plain_words.DOUBLE_QUOTE), item()
    )


def test_control_no_open_item_passes() -> None:
    assert not refused(defers(), done_item())


def test_control_no_declaration_passes() -> None:
    assert deferral.deferral_problem(defers(), None, FakeBlocks()) is None


def test_control_text_deferring_nothing_asks_no_block() -> None:
    blocks = FakeBlocks()
    assert deferral.deferral_problem(generated.text(), view(item()), blocks) is None
    assert blocks.calls == []


def test_must_name_the_open_item_and_the_phrase() -> None:
    open_item, text = item(), defers()
    expected = deferral.REASON.format(
        how=deferral.HOW_DEFERS,
        phrase=picks.first(deferral.DEFERRAL_PHRASES),
        count=len([open_item]),
        items=open_item[fields.ID],
    )
    assert deferral.deferral_problem(text, view(open_item), FakeBlocks()) == expected


def test_must_count_every_open_item_and_name_the_first_few() -> None:
    open_items = [item() for _ in range(deferral.SHOWN_ITEMS + generated.count())]
    shown = deferral.ITEM_JOIN.join(str(each[fields.ID]) for each in open_items[: deferral.SHOWN_ITEMS])
    expected = deferral.REASON.format(
        how=deferral.HOW_DEFERS, phrase=picks.first(deferral.DEFERRAL_PHRASES), count=len(open_items), items=shown
    )
    assert deferral.deferral_problem(defers(), view(*open_items), FakeBlocks()) == expected


class FakeSession:
    def __init__(self, found: dict[str, Any] | None) -> None:
        self.path = os.path.join(FakeFiles().temp, generated.lowercase_token())
        self.found = found
        self.asked: list[str] = []
        self.made: list[tuple[handle.Session, str, str]] = []

    def session(self) -> deferral.Session:
        return deferral.Session(declaration_path=self.declaration_path, view=self.view, blocks=self.blocks)

    def declaration_path(self, session_id: str) -> str:
        self.asked.append(session_id)
        return self.path

    def view(self, path: str) -> dict[str, Any] | None:
        return self.found if path == self.path else None

    def blocks(self, transcript: handle.Session, session_id: str, path: str) -> FakeBlocks:
        self.made.append((transcript, session_id, path))
        return FakeBlocks()


def test_must_judge_the_sessions_own_declaration_and_blocks() -> None:
    fake, session = FakeSession(view(item())), generated.session_id()
    transcript = handle.named(generated.lowercase_token())
    assert deferral.session_problem(defers(), transcript, session, fake.session()) is not None
    assert [fake.asked, fake.made] == [[session], [(transcript, session, fake.path)]]


def test_control_no_transcript_reads_no_declaration() -> None:
    fake = FakeSession(view(item()))
    assert deferral.session_problem(defers(), handle.EMPTY, generated.session_id(), fake.session()) is None
    assert fake.asked == []


def test_control_no_session_reads_no_declaration() -> None:
    fake = FakeSession(view(item()))
    assert deferral.session_problem(defers(), handle.named(generated.lowercase_token()), None, fake.session()) is None
    assert fake.asked == []


def test_control_text_deferring_nothing_reads_no_declaration() -> None:
    fake = FakeSession(view(item()))
    session = generated.session_id()
    transcript = handle.named(generated.lowercase_token())
    assert deferral.session_problem(generated.text(), transcript, session, fake.session()) is None
    assert fake.asked == []
