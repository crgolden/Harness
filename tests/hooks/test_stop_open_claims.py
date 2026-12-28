from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from harness.hooks import parking_lot_fields, question_mentions, work_product_checks
from harness.hooks import stop_check as check
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import bound, fake_adapters, original
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def doc_id(short: str) -> str:
    return short + parking_lot_fields.ID_JOIN + word()


def open_claim(short: str, open_claim_phrase: str = picks.first(question_mentions.OPEN_CLAIM_PHRASES)) -> str:
    return line(word(), short, open_claim_phrase)


def answered_stamp() -> str:
    return ANSWERED_AT.isoformat()


def after_answer() -> datetime:
    return ANSWERED_AT + timedelta(seconds=generated.number())


ANSWERED_AT = datetime.fromtimestamp(generated.number(), UTC)


class Bench:
    def __init__(self) -> None:
        self.transcript = transcript_fixtures.placed(folder(word()), generated.session_id())
        self.short = short_id()
        self.doc = doc_id(self.short)
        self.cadence: Any = FakeCadence()
        self.sources: Any = Recorder([])
        self.corpus = Recorder([])
        self.parked = Recorder(set)
        self.settled = Recorder(lambda: {self.doc})
        self.answered: Any = Recorder({})
        self.errors: list[BaseException] = []
        self.facts: dict[str, Any] = {check.ASSISTANT_TEXT: word()}

    @property
    def claims(self) -> check.Claims:
        return check.Claims(
            cadence_module=lambda: self.cadence,
            quoted_sources=self.sources,
            operator_corpus=self.corpus,
            own_parked_lookup=self.parked,
            settled_lookup=self.settled,
            answered_times=self.answered,
            record=self.errors.append,
        )

    def found(self) -> list[tuple[str, str, str]]:
        return check.open_claims_about_answered(self.facts, self.transcript, claims=self.claims)


def test_must_build_the_live_bundle_from_the_module_readers() -> None:
    adapters = fake_adapters()
    reads = check.process_claims(adapters)
    loader, settled = reads.cadence_module, reads.settled_lookup
    sources, corpus = reads.quoted_sources, reads.operator_corpus
    built = (
        *bound(loader),
        *bound(sources),
        *original(corpus),
        *bound(settled),
    )
    assert built == (
        check.cadence_module,
        dict(adapters=adapters),
        check.quoted_sources,
        dict(since=adapters),
        work_product_checks.operator_corpus,
        dict(checks=adapters),
        check.settled_lookup,
        dict(items=adapters),
    )


def test_control_no_cadence_hook_finds_no_claim() -> None:
    bench = Bench()
    bench.cadence = None
    bench.facts[check.ASSISTANT_TEXT] = open_claim(bench.short)
    assert (bench.found(), bench.sources.asked) == ([], False)


def test_control_no_transcript_finds_no_claim() -> None:
    bench = Bench()
    bench.facts[check.ASSISTANT_TEXT] = open_claim(bench.short)
    assert check.open_claims_about_answered(bench.facts, handle.EMPTY, claims=bench.claims) == []


@pytest.mark.parametrize("open_claim_phrase", question_mentions.OPEN_CLAIM_PHRASES)
def test_must_charge_this_message_calling_an_answered_question_open(open_claim_phrase: str) -> None:
    bench = Bench()
    claim = open_claim(bench.short, open_claim_phrase=open_claim_phrase)
    bench.facts[check.ASSISTANT_TEXT] = claim
    assert bench.found() == [(bench.short, check.YOUR_MESSAGE, claim)]


def test_must_charge_a_message_sent_this_turn_calling_an_answered_question_open() -> None:
    bench = Bench()
    claim = open_claim(bench.short)
    bench.facts[check.MESSAGES] = [claim]
    assert bench.found() == [(bench.short, check.A_SENDMESSAGE_THIS_TURN, claim)]


def test_control_a_question_no_read_shows_settled_is_not_charged() -> None:
    bench = Bench()
    bench.facts[check.ASSISTANT_TEXT] = open_claim(short_id())
    assert bench.found() == []


def test_must_charge_an_earlier_line_of_the_turn_written_after_the_answer() -> None:
    bench = Bench()
    claim = open_claim(bench.short)
    bench.answered.answer = {bench.doc: answered_stamp()}
    bench.facts[check.TURN_TEXTS] = [(after_answer(), claim)]
    assert bench.found() == [(bench.short, check.EARLIER_IN_THIS_TURN, claim)]


def test_control_an_earlier_line_this_message_corrects_is_not_charged() -> None:
    bench = Bench()
    bench.answered.answer = {bench.doc: answered_stamp()}
    bench.facts[check.TURN_TEXTS] = [(after_answer(), open_claim(bench.short))]
    bench.facts[check.ASSISTANT_TEXT] = line(word(), bench.short, parking_lot_fields.ANSWERED)
    assert bench.found() == []


def test_must_ask_every_reader_for_this_transcript() -> None:
    bench = Bench()
    bench.facts[check.ASSISTANT_TEXT] = open_claim(bench.short)
    bench.found()
    asked = (bench.sources.args, bench.parked.args, bench.settled.args, bench.answered.args)
    assert asked == ((bench.transcript,), (bench.transcript,), (bench.transcript,), (bench.transcript,))


def test_must_read_nothing_when_no_text_of_the_turn_names_a_question() -> None:
    bench = Bench()
    bench.facts[check.MESSAGES] = [word()]
    bench.facts[check.TURN_TEXTS] = [(after_answer(), word())]
    found = bench.found()
    readers = (bench.sources, bench.parked, bench.settled, bench.answered)
    assert (found, [reader.asked for reader in readers]) == ([], [False] * len(readers))


def test_must_record_a_reader_that_raised_and_find_no_claim() -> None:
    bench, raising = Bench(), Raising()
    bench.sources = raising
    bench.facts[check.ASSISTANT_TEXT] = open_claim(bench.short)
    found = bench.found()
    assert (found, str(picks.first(bench.errors))) == ([], raising.message)
