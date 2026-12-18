import os
import re
import time

import pytest

from harness.shared import exit_codes, text_lines, verdict_ledger
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

TAB = "\t"


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


class Case:
    def __init__(self) -> None:
        self.files, self.folder = FakeFiles(), drive_folder()
        self.verdict, self.proof = generated.uppercase_token(), generated.lowercase_token()
        self.moment = time.gmtime(generated.number())
        self.ledger = verdict_ledger.Ledger(
            generated.file_name(generated.extension()),
            generated.lowercase_token(),
            {self.verdict: [re.compile(re.escape(self.proof))]},
            files=self.files,
            now=lambda: self.moment,
        )
        self.ids = [generated.lowercase_token(), generated.lowercase_token()]
        header = generated.lowercase_token() + text_lines.LINE_END
        self.files.write_text(
            self.ledger.rows_path(self.folder), header + "".join(i + text_lines.LINE_END for i in self.ids)
        )

    def evidence(self) -> str:
        return f"{generated.lowercase_token()} {self.proof}"

    def judge_every_row(self) -> None:
        for row_id in self.ids:
            self.ledger.add(self.folder, row_id, self.verdict, self.evidence())

    def stamp(self) -> str:
        return time.strftime(verdict_ledger.STAMP, self.moment)


def test_must_append_an_added_verdict_with_its_stamp() -> None:
    case = Case()
    evidence = case.evidence()
    case.ledger.add(case.folder, picks.first(case.ids), case.verdict, evidence)
    expected = TAB.join([case.stamp(), picks.first(case.ids), case.verdict, evidence]) + text_lines.LINE_END
    assert case.files.read_text(case.ledger.verdicts_path(case.folder)) == expected


def test_must_keep_the_latest_verdict_per_id() -> None:
    case = Case()
    first, second = case.evidence(), case.evidence()
    case.ledger.add(case.folder, picks.first(case.ids), case.verdict, first)
    case.ledger.add(case.folder, picks.first(case.ids), case.verdict, second)
    verdict, evidence, *_ = case.ledger.latest(case.folder)[picks.first(case.ids)]
    assert (verdict, evidence) == (case.verdict, second)


def test_must_refuse_a_verdict_outside_the_ledgers_set() -> None:
    case = Case()
    given = generated.lowercase_token()
    given_2 = case.evidence()
    with pytest.raises(verdict_ledger.Refused):
        case.ledger.add(case.folder, picks.first(case.ids), given, given_2)


def test_must_refuse_an_id_the_rows_file_lacks() -> None:
    case = Case()
    given = generated.lowercase_token()
    given_2 = case.evidence()
    with pytest.raises(verdict_ledger.Refused):
        case.ledger.add(case.folder, given, case.verdict, given_2)


def test_must_refuse_evidence_that_names_no_proof() -> None:
    case = Case()
    with pytest.raises(verdict_ledger.Refused):
        case.ledger.add(case.folder, picks.first(case.ids), case.verdict, generated.lowercase_token())


def test_must_append_nothing_from_a_bulk_file_holding_one_bad_row() -> None:
    case = Case()
    bulk = os.path.join(drive_folder(), generated.file_name(generated.extension()))
    good = TAB.join([picks.first(case.ids), case.verdict, case.evidence()])
    bad = TAB.join([picks.second(case.ids), case.verdict, generated.lowercase_token()])
    case.files.write_text(bulk, good + text_lines.LINE_END + bad + text_lines.LINE_END)
    with pytest.raises(verdict_ledger.Refused):
        case.ledger.bulk(case.folder, bulk)
    assert case.files.exists(case.ledger.verdicts_path(case.folder)) is False


def test_must_refuse_a_check_while_a_row_has_no_verdict() -> None:
    case = Case()
    case.ledger.add(case.folder, picks.first(case.ids), case.verdict, case.evidence())
    with pytest.raises(verdict_ledger.Refused):
        case.ledger.check(case.folder)


def test_control_a_check_with_every_row_judged_passes() -> None:
    case = Case()
    case.judge_every_row()
    assert picks.last(case.ledger.check(case.folder)) == verdict_ledger.COMPLETE_LINE


def test_must_report_an_added_verdict_by_its_id() -> None:
    case = Case()
    lines = case.ledger.add(case.folder, picks.first(case.ids), case.verdict, case.evidence())
    assert lines == [verdict_ledger.ADDED.format(row_id=picks.first(case.ids), verdict=case.verdict)]


def one_judged_summary(case: Case) -> str:
    judged, still_open = [picks.first(case.ids)], [picks.second(case.ids)]
    counts = sorted([(case.verdict, len(judged)), (verdict_ledger.OPEN, len(still_open))])
    return verdict_ledger.COUNT_SEPARATOR.join(verdict_ledger.COUNT.format(key=k, value=v) for k, v in counts)


def test_must_carry_the_status_lines_and_the_open_count_on_a_refused_check() -> None:
    case = Case()
    case.ledger.add(case.folder, picks.first(case.ids), case.verdict, case.evidence())
    with pytest.raises(verdict_ledger.Refused) as refusal:
        case.ledger.check(case.folder)
    unjudged = verdict_ledger.UNJUDGED.format(count=len([picks.second(case.ids)]), noun=case.ledger.noun)
    assert refusal.value.lines == [
        one_judged_summary(case),
        verdict_ledger.OPEN_IDS.format(ids=picks.second(case.ids)),
        verdict_ledger.BLOCK.format(problem=unjudged),
    ]


def test_must_count_each_latest_verdict_and_the_open_rows() -> None:
    case = Case()
    case.ledger.add(case.folder, picks.first(case.ids), case.verdict, case.evidence())
    open_ids, lines = case.ledger.status(case.folder)
    assert (open_ids, picks.first(lines)) == ([picks.second(case.ids)], one_judged_summary(case))


def test_must_note_an_unresolved_verdict_and_complete_the_check() -> None:
    files, folder = FakeFiles(), drive_folder()
    row_id, evidence = generated.lowercase_token(), generated.lowercase_token()
    ledger = verdict_ledger.Ledger(
        generated.file_name(generated.extension()),
        generated.lowercase_token(),
        {verdict_ledger.UNRESOLVED: [re.compile(re.escape(evidence))]},
        files=files,
        now=lambda: time.gmtime(generated.number()),
    )
    files.write_text(
        ledger.rows_path(folder), generated.lowercase_token() + text_lines.LINE_END + row_id + text_lines.LINE_END
    )
    ledger.add(folder, row_id, verdict_ledger.UNRESOLVED, evidence)
    lines = ledger.check(folder)
    assert lines == [
        verdict_ledger.COUNT.format(key=verdict_ledger.UNRESOLVED, value=len([row_id])),
        verdict_ledger.NOTE.format(row_id=row_id, evidence=evidence),
        verdict_ledger.COMPLETE_LINE,
    ]


def test_must_route_an_add_joining_its_evidence_words() -> None:
    folder, row_id, verdict = drive_folder(), generated.lowercase_token(), generated.uppercase_token()
    words = [generated.lowercase_token(), generated.lowercase_token()]
    request = verdict_ledger.route([verdict_ledger.ADD, folder, row_id, verdict, *words])
    assert request == verdict_ledger.Request(verdict_ledger.ADD, folder, row_id, verdict, " ".join(words))


def test_must_route_a_bulk_with_its_verdicts_file() -> None:
    folder, source = drive_folder(), drive_folder()
    request = verdict_ledger.route([verdict_ledger.BULK, folder, source])
    assert request == verdict_ledger.Request(verdict_ledger.BULK, folder, source=source)


def test_must_route_a_check_by_its_folder() -> None:
    folder = drive_folder()
    assert verdict_ledger.route([verdict_ledger.CHECK, folder]) == verdict_ledger.Request(verdict_ledger.CHECK, folder)


def test_control_must_route_nothing_for_a_bulk_missing_its_file() -> None:
    assert verdict_ledger.route([verdict_ledger.BULK, drive_folder()]) is None


def test_control_must_route_nothing_for_an_unknown_command() -> None:
    assert verdict_ledger.route([generated.lowercase_token(), drive_folder()]) is None


def test_must_run_a_routed_status_to_its_lines() -> None:
    case = Case()
    request = verdict_ledger.Request(verdict_ledger.STATUS, case.folder)
    assert case.ledger.run(request) == picks.second(case.ledger.status(case.folder))


def as_given(path: str) -> str:
    return path


def refuse_every_path(path: str) -> str:
    raise ValueError(path)


def test_must_answer_a_command_line_it_cannot_route_with_the_usage() -> None:
    usage = generated.text()
    found = verdict_ledger.answer([], Case().ledger, usage, as_given)
    assert found == verdict_ledger.Answer(verdict_ledger.REFUSED_EXIT, [], usage)


def test_must_answer_a_folder_outside_the_allowed_roots_with_its_refusal() -> None:
    case = Case()
    found = verdict_ledger.answer([verdict_ledger.CHECK, case.folder], case.ledger, None, refuse_every_path)
    assert found == verdict_ledger.Answer(verdict_ledger.OUTSIDE_EXIT, [], case.folder + text_lines.LINE_END)


def test_must_answer_a_refused_check_with_its_lines_and_its_reason() -> None:
    case = Case()
    with pytest.raises(verdict_ledger.Refused) as refusal:
        case.ledger.check(case.folder)
    found = verdict_ledger.answer([verdict_ledger.CHECK, case.folder], case.ledger, None, as_given)
    reason = str(refusal.value) + text_lines.LINE_END
    assert found == verdict_ledger.Answer(refusal.value.code, refusal.value.lines, reason)


def test_control_a_complete_check_answers_its_lines_with_no_error() -> None:
    case = Case()
    case.judge_every_row()
    found = verdict_ledger.answer([verdict_ledger.CHECK, case.folder], case.ledger, None, as_given)
    assert found == verdict_ledger.Answer(exit_codes.SUCCEEDED, case.ledger.check(case.folder))


def test_must_run_a_routed_bulk_appending_its_rows() -> None:
    case = Case()
    bulk = os.path.join(drive_folder(), generated.file_name(generated.extension()))
    rows = [TAB.join([picks.first(case.ids), case.verdict, case.evidence()]) + text_lines.LINE_END]
    case.files.write_text(bulk, "".join(rows))
    lines = case.ledger.run(verdict_ledger.Request(verdict_ledger.BULK, case.folder, source=bulk))
    assert lines == [verdict_ledger.APPENDED.format(count=len(rows), path=bulk)]
