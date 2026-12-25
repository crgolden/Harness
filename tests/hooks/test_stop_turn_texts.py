from datetime import UTC, datetime, timedelta

import pytest

from harness.hooks import parking_lot_fields, question_mentions
from harness.hooks import stop_check as check
from harness.shared import plain_words, text_lines
from harness.testing import generated
from tests import picks
from tests.words import line, word


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def doc_id(short: str) -> str:
    return short + parking_lot_fields.ID_JOIN + word()


def moment(offset: timedelta = timedelta()) -> str:
    return (ANSWERED_AT + offset).isoformat()


def written(offset: timedelta) -> datetime:
    return ANSWERED_AT + offset


def later() -> timedelta:
    return timedelta(seconds=generated.number())


def open_claim(short: str, open_claim_phrase: str = picks.first(question_mentions.OPEN_CLAIM_PHRASES)) -> str:
    return line(word(), short, open_claim_phrase)


def fenced(text: str) -> str:
    return plain_words.FENCE + text_lines.LINE_END + text + text_lines.LINE_END + plain_words.FENCE


ANSWERED_AT = datetime.fromtimestamp(generated.number(), UTC)


@pytest.mark.parametrize("open_claim_phrase", question_mentions.OPEN_CLAIM_PHRASES)
def test_must_charge_a_mid_turn_line_calling_a_question_open_after_its_answer(open_claim_phrase: str) -> None:
    short = short_id()
    found = check.earlier_open_claims(
        [(written(later()), open_claim(short, open_claim_phrase=open_claim_phrase))], {doc_id(short): moment()}
    )
    assert [picks.first(claim) for claim in found] == [short]


def test_control_a_mid_turn_line_written_before_the_answer_is_not_charged() -> None:
    short = short_id()
    assert check.earlier_open_claims([(written(-later()), open_claim(short))], {doc_id(short): moment()}) == []


def test_control_a_mid_turn_line_with_no_readable_time_is_not_charged() -> None:
    short = short_id()
    assert check.earlier_open_claims([(None, open_claim(short))], {doc_id(short): moment()}) == []


def test_must_read_a_final_message_reporting_the_question_answered_as_the_correction() -> None:
    short = short_id()
    assert check.corrected_ids(line(word(), short, parking_lot_fields.ANSWERED)) == {short}


def test_control_a_final_message_calling_it_open_again_corrects_nothing() -> None:
    assert check.corrected_ids(open_claim(short_id())) == set()


def test_control_a_correction_inside_a_fence_corrects_nothing() -> None:
    assert check.corrected_ids(fenced(line(word(), short_id(), parking_lot_fields.ANSWERED))) == set()
