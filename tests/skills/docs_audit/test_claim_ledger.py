import os
import time

import pytest

from harness.shared import plain_words, text_lines, verdict_ledger, workspace_names
from harness.skills.docs_audit import claim_ledger
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive, word

TAB = "\t"
SLASH = "/"
COLON = ":"
DOT = "."
EARLIER = float(generated.number())
LATER = EARLIER + generated.number()


def code_cite() -> str:
    return f"{word()}{SLASH}{word()}{DOT}{word()}{COLON}{generated.number()}"


def doc_cite() -> str:
    return f"{word()}{SLASH}{word()}{DOT}{workspace_names.MARKDOWN_EXTENSION}{COLON}{generated.number()}"


class Case:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.folder = os.path.join(drive(), word())
        moment = time.gmtime(generated.number())
        self.ledger = claim_ledger.ledger(self.files, lambda: moment)
        self.ids = [word(), word()]
        rows = "".join(claim_id + TAB + word() + text_lines.LINE_END for claim_id in self.ids)
        self.files.write_text(self.ledger.rows_path(self.folder), word() + text_lines.LINE_END + rows)

    def add(self, verdict: str, evidence: str) -> list[str]:
        return self.ledger.add(self.folder, picks.first(self.ids), verdict, evidence)

    def stamp(self, path: str, moment: float) -> None:
        self.files.stamps[os.path.normpath(path)] = moment

    def judge_all(self) -> None:
        for claim_id in self.ids:
            self.ledger.add(self.folder, claim_id, claim_ledger.VERIFIED, code_cite())
        self.stamp(self.ledger.rows_path(self.folder), EARLIER)
        self.stamp(self.ledger.verdicts_path(self.folder), LATER)


def refused(case: Case, verdict: str, evidence: str) -> None:
    with pytest.raises(verdict_ledger.Refused):
        case.add(verdict, evidence)


def test_must_refuse_free_text_as_verified_evidence() -> None:
    refused(Case(), claim_ledger.VERIFIED, generated.text())


def test_must_refuse_an_id_claims_tsv_lacks() -> None:
    case = Case()
    given = word()
    given_2 = code_cite()
    with pytest.raises(verdict_ledger.Refused):
        case.ledger.add(case.folder, given, claim_ledger.VERIFIED, given_2)


def test_must_refuse_delete_naming_no_criterion() -> None:
    refused(Case(), claim_ledger.DELETE, generated.text())


def test_must_refuse_a_markdown_file_line_alone_as_proof() -> None:
    refused(Case(), claim_ledger.VERIFIED, doc_cite())


def test_must_refuse_false_citing_only_a_doc() -> None:
    refused(Case(), claim_ledger.FALSE, doc_cite() + plain_words.SPACE + word())


def test_must_refuse_a_dollar_amount_as_a_command() -> None:
    refused(
        Case(), claim_ledger.VERIFIED, word() + plain_words.SPACE + claim_ledger.COMMAND_MARK + str(generated.number())
    )


def test_must_refuse_migrate_naming_no_markdown_destination() -> None:
    refused(Case(), claim_ledger.MIGRATE, generated.text())


def test_must_refuse_unresolved_naming_no_settle_probe() -> None:
    refused(Case(), verdict_ledger.UNRESOLVED, generated.text())


def test_must_refuse_a_verdict_outside_the_docs_audits_set() -> None:
    refused(Case(), generated.uppercase_token(), code_cite())


def accepted(case: Case, verdict: str, evidence: str) -> None:
    case.add(verdict, evidence)
    recorded, cited, *_ = case.ledger.latest(case.folder)[picks.first(case.ids)]
    assert (recorded, cited) == (verdict, evidence)


def test_control_must_accept_a_code_file_line() -> None:
    accepted(Case(), claim_ledger.VERIFIED, code_cite())


def test_control_must_accept_a_doc_beside_a_code_file_line() -> None:
    accepted(Case(), claim_ledger.VERIFIED, doc_cite() + plain_words.SPACE + code_cite())


def test_control_must_accept_an_explicit_doc_pointer() -> None:
    accepted(Case(), claim_ledger.VERIFIED, claim_ledger.DOC_PREFIX + doc_cite())


def test_control_must_accept_a_dotfile_line() -> None:
    accepted(Case(), claim_ledger.VERIFIED, f"{word()}{SLASH}{DOT}{word()}{COLON}{generated.number()}")


def test_control_must_accept_a_command() -> None:
    accepted(Case(), claim_ledger.VERIFIED, word() + plain_words.SPACE + claim_ledger.COMMAND_MARK + generated.text())


def test_control_must_accept_a_vendor_source() -> None:
    accepted(Case(), claim_ledger.VERIFIED, claim_ledger.VENDOR_PREFIX + plain_words.SPACE + generated.text())


def test_control_must_accept_delete_with_its_criterion() -> None:
    accepted(Case(), claim_ledger.DELETE, picks.last(claim_ledger.CRITERIA) + plain_words.SPACE + word())


def test_control_must_accept_migrate_with_its_destination() -> None:
    accepted(Case(), claim_ledger.MIGRATE, f"{word()}{SLASH}{word()}{DOT}{workspace_names.MARKDOWN_EXTENSION}")


def test_control_must_accept_unresolved_with_its_probe() -> None:
    accepted(Case(), verdict_ledger.UNRESOLVED, claim_ledger.SETTLE + plain_words.SPACE + generated.text())


def test_must_keep_a_disproved_claim_in_the_yield_after_its_later_verdict() -> None:
    case = Case()
    case.add(claim_ledger.FALSE, code_cite())
    case.add(claim_ledger.DELETE, picks.first(claim_ledger.CRITERIA))
    assert claim_ledger.ever_false(case.ledger, case.folder) == {picks.first(case.ids)}


def test_must_note_every_disproved_claim_in_the_status() -> None:
    case = Case()
    case.add(claim_ledger.FALSE, code_cite())
    lines = picks.second(case.ledger.status(case.folder))
    assert claim_ledger.EVER_FALSE.format(ids=picks.first(case.ids)) in lines


def test_control_must_note_nothing_while_no_claim_was_disproved() -> None:
    case = Case()
    case.add(claim_ledger.VERIFIED, code_cite())
    assert claim_ledger.disproved_note(case.ledger, case.folder) == []


def test_must_owe_no_staleness_before_any_verdict() -> None:
    case = Case()
    case.stamp(case.ledger.rows_path(case.folder), LATER)
    assert claim_ledger.stale_claims(case.ledger, case.folder, case.files) == []


def test_must_judge_claims_newer_than_the_verdicts_stale() -> None:
    case = Case()
    case.judge_all()
    case.stamp(case.ledger.rows_path(case.folder), LATER)
    case.stamp(case.ledger.verdicts_path(case.folder), EARLIER)
    assert claim_ledger.stale_claims(case.ledger, case.folder, case.files) == [claim_ledger.STALE]


def test_must_block_a_check_of_claims_rewritten_after_the_last_verdict() -> None:
    case = Case()
    case.judge_all()
    case.stamp(case.ledger.verdicts_path(case.folder), EARLIER)
    case.stamp(case.ledger.rows_path(case.folder), LATER)
    with pytest.raises(verdict_ledger.Refused) as refusal:
        case.ledger.check(case.folder)
    assert verdict_ledger.BLOCK.format(problem=claim_ledger.STALE) in refusal.value.lines


def test_control_must_complete_a_judged_ledger_newer_than_its_claims() -> None:
    case = Case()
    case.judge_all()
    assert picks.last(case.ledger.check(case.folder)) == verdict_ledger.COMPLETE_LINE


def test_must_block_a_check_while_a_claim_has_no_verdict() -> None:
    case = Case()
    case.add(claim_ledger.VERIFIED, code_cite())
    with pytest.raises(verdict_ledger.Refused):
        case.ledger.check(case.folder)
