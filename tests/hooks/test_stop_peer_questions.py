import os

from harness.hooks import parking_lot_fields, recorded_questions
from harness.hooks import stop_check as check
from harness.shared import claude_temp, plain_words, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks import parked_bench
from tests.transcripts import transcript_fixtures
from tests.words import line, phrase, word


def question() -> tuple[str, str]:
    doc_id = parked_bench.doc_id()
    return check.short_question_id(doc_id), doc_id


def two_questions() -> tuple[tuple[str, str], tuple[str, str]]:
    short, _ = question()
    longer = short + str(generated.number())
    return (short, short + parking_lot_fields.ID_JOIN + word()), (longer, longer + parking_lot_fields.ID_JOIN + word())


def needed(*words: str) -> str:
    return line(stop_tokens.NEEDED + stop_tokens.TOKEN_COLON, *words)


def asked(*words: str) -> str:
    return line(*words) + stop_tokens.QUESTION_MARK


def fenced(text: str) -> str:
    return text_lines.LINE_END.join((plain_words.FENCE, text, plain_words.FENCE))


def relayed(text: str, peer: str, *own: str) -> list[str]:
    return check.relayed_of(text, [peer], set(own))


class Desk:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.adapters = fake_adapters(self.files)
        self.transcript = transcript_fixtures.placed(self.files.temp, generated.session_id())
        self.peer = generated.session_id()

    def parks(self, *doc_ids: str) -> None:
        self.keep(self.transcript, *doc_ids)

    def peer_parks(self, *doc_ids: str) -> None:
        self.keep(transcript_fixtures.placed(self.files.temp, self.peer), *doc_ids)

    def keep(self, transcript: handle.Session, *doc_ids: str) -> None:
        rows = [parked_bench.recorded_question(doc_id) for doc_id in doc_ids]
        parked_bench.keep_record(self.files, self.adapters, transcript, *rows)

    def relayed(self, text: str) -> dict[str, str]:
        return check.relayed_peer_questions(text, self.transcript, adapters=self.adapters)

    @property
    def folder(self) -> str:
        return recorded_questions.records_folder(claude_temp.account_root_of(self.adapters))


def test_must_name_a_peers_question_with_the_session_that_parked_it() -> None:
    desk, (short, doc_id) = Desk(), question()
    desk.peer_parks(doc_id)
    assert desk.relayed(needed(word(), short)) == {doc_id: desk.peer}


def test_control_this_sessions_own_question_is_no_relay() -> None:
    desk, (short, doc_id) = Desk(), question()
    desk.parks(doc_id)
    assert desk.relayed(needed(word(), short)) == {}


def test_control_a_question_both_sessions_parked_under_one_id_is_no_relay() -> None:
    desk, (_, doc_id) = Desk(), question()
    desk.parks(doc_id)
    desk.peer_parks(doc_id)
    assert desk.relayed(needed(word(), doc_id)) == {}


def test_control_a_peers_question_the_stop_does_not_name_is_no_relay() -> None:
    desk, ((short, _), (_, other)) = Desk(), two_questions()
    desk.peer_parks(other)
    assert desk.relayed(needed(word(), short)) == {}


def test_control_with_no_records_nothing_is_relayed() -> None:
    desk, (short, _) = Desk(), question()
    assert desk.relayed(needed(word(), short)) == {}


def test_control_no_transcript_relays_nothing() -> None:
    desk, (short, doc_id) = Desk(), question()
    desk.peer_parks(doc_id)
    assert check.relayed_peer_questions(needed(word(), short), handle.EMPTY, adapters=desk.adapters) == {}


def test_control_a_file_that_is_no_record_is_passed_over() -> None:
    desk, (short, doc_id) = Desk(), question()
    desk.peer_parks(doc_id)
    desk.files.write_text(os.path.join(desk.folder, word()), word())
    assert desk.relayed(needed(word(), short)) == {doc_id: desk.peer}


def test_must_relay_a_queued_line_naming_a_peers_question() -> None:
    short, doc_id = question()
    assert relayed(line(check.QUEUED_TOKEN, word(), short), doc_id) == [doc_id]


def test_must_relay_a_closing_question_naming_a_peers_question() -> None:
    short, doc_id = question()
    assert relayed(text_lines.LINE_END.join((phrase(), asked(word(), short))), doc_id) == [doc_id]


def test_must_relay_an_earlier_asking_line_naming_a_peers_question() -> None:
    short, doc_id = question()
    text = text_lines.LINE_END.join((asked(word(), short), asked(phrase())))
    assert relayed(text, doc_id) == [doc_id]


def test_must_relay_a_whole_peer_id_even_when_its_short_id_is_this_sessions() -> None:
    short, doc_id = question()
    own = short + parking_lot_fields.ID_JOIN + word()
    assert relayed(needed(word(), doc_id), doc_id, own) == [doc_id]


def test_control_a_short_id_this_session_parked_itself_is_its_own_question() -> None:
    short, doc_id = question()
    own = short + parking_lot_fields.ID_JOIN + word()
    assert relayed(needed(word(), short), doc_id, own) == []


def test_control_a_line_that_asks_nothing_relays_nothing() -> None:
    short, doc_id = question()
    assert relayed(line(word(), short, word()), doc_id) == []


def test_control_a_fenced_ask_relays_nothing() -> None:
    short, doc_id = question()
    assert relayed(fenced(needed(word(), short)), doc_id) == []


def test_control_an_id_run_into_a_word_relays_nothing() -> None:
    short, doc_id = question()
    assert relayed(needed(word() + short), doc_id) == []


def test_must_seek_the_short_ids_the_asking_lines_name() -> None:
    (first, _), (second, _) = two_questions()
    text = text_lines.LINE_END.join((needed(word(), first), line(word(), second, word())))
    assert check.asked_shorts(text) == {first}


def test_must_seek_a_short_id_a_whole_id_names() -> None:
    short, doc_id = question()
    assert check.asked_shorts(needed(word(), doc_id)) == {short}


def test_must_relay_each_peer_question_named_once_in_order() -> None:
    (first, first_doc), (second, second_doc) = two_questions()
    text = text_lines.LINE_END.join((needed(second), needed(first), needed(second)))
    assert check.relayed_of(text, [first_doc, second_doc], set()) == sorted({first_doc, second_doc})
