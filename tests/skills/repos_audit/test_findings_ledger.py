import json
import os
import time
from collections.abc import Callable
from typing import NamedTuple

import pytest

from harness.shared import plain_words, text_lines, verdict_ledger, workspace_names
from harness.skills.repos_audit import findings_ledger
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive, word

TAB = "\t"
SLASH = "/"
COLON = ":"
DOT = "."
BYTE_ORDER_MARK = "﻿"


def file_cite() -> str:
    return f"{word()}{SLASH}{word()}{DOT}{word()}{COLON}{generated.number()}"


class Case:
    def __init__(self, single: bool = False) -> None:
        self.files = FakeFiles()
        self.folder = os.path.join(drive(), word())
        moment = time.gmtime(generated.number())
        self.ledger = findings_ledger.ledger(self.files, lambda: moment)
        self.ids = [word()] if single else [word(), word()]
        self.inventory(self.ids)

    def inventory(self, ids: list[str]) -> None:
        rows = "".join(finding_id + TAB + word() + text_lines.LINE_END for finding_id in ids)
        self.files.write_text(self.ledger.rows_path(self.folder), word() + text_lines.LINE_END + rows)

    def content(self, hashes: dict[str, str], prefix: str = BYTE_ORDER_MARK) -> None:
        text = json.dumps({findings_ledger.CONTENT_KEY: hashes})
        self.files.write_text(os.path.join(self.folder, findings_ledger.INVENTORY_JSON), prefix + text)

    def add(self, verdict: str, evidence: str, which: Callable[[list[str]], str] = picks.first) -> None:
        self.ledger.add(self.folder, which(self.ids), verdict, evidence)


class Latest(NamedTuple):
    verdict: str
    cited: str
    recorded: str | None


def latest_of(case: Case) -> Latest:
    return Latest(*case.ledger.latest(case.folder)[picks.first(case.ids)])


def test_must_refuse_free_text_as_confirmed_evidence() -> None:
    case = Case()
    with pytest.raises(verdict_ledger.Refused):
        case.add(findings_ledger.CONFIRMED, generated.text())


def test_must_refuse_a_dollar_amount_as_a_command() -> None:
    case = Case()
    given = word() + plain_words.SPACE + findings_ledger.COMMAND_MARK + str(generated.number())
    with pytest.raises(verdict_ledger.Refused):
        case.add(findings_ledger.FIXED, given)


def test_must_refuse_unresolved_naming_no_settle_probe() -> None:
    case = Case()
    with pytest.raises(verdict_ledger.Refused):
        case.add(verdict_ledger.UNRESOLVED, generated.text())


def test_control_must_accept_a_command_as_proof() -> None:
    case = Case()
    evidence = findings_ledger.COMMAND_MARK + generated.text()
    case.add(findings_ledger.CONFIRMED, evidence)
    found = latest_of(case)
    verdict, cited = found.verdict, found.cited
    assert (verdict, cited) == (findings_ledger.CONFIRMED, evidence)


def test_control_must_accept_a_public_docs_own_file_line_as_proof() -> None:
    case = Case()
    evidence = f"{word()}{workspace_names.MARKDOWN_SUFFIX}{COLON}{generated.number()}"
    case.add(findings_ledger.CONFIRMED, evidence)
    found = latest_of(case)
    verdict, cited = found.verdict, found.cited
    assert (verdict, cited) == (findings_ledger.CONFIRMED, evidence)


def test_must_record_the_content_hash_a_verdict_was_given_on() -> None:
    case = Case()
    digest = generated.hex_token()
    case.content({picks.first(case.ids): digest})
    case.add(findings_ledger.CONFIRMED, file_cite())
    recorded = latest_of(case).recorded
    assert recorded == digest


def test_control_must_record_no_hash_for_a_finding_the_inventory_lacks() -> None:
    case = Case()
    case.add(findings_ledger.CONFIRMED, file_cite())
    recorded = latest_of(case).recorded
    assert recorded is None


def test_must_read_no_content_from_an_unparsable_inventory() -> None:
    case = Case()
    case.files.write_text(os.path.join(case.folder, findings_ledger.INVENTORY_JSON), word())
    assert findings_ledger.current_content(case.folder, case.files) == {}


def test_must_block_fixed_on_a_finding_the_inventory_still_reports() -> None:
    case = Case()
    case.add(findings_ledger.CONFIRMED, file_cite())
    case.add(findings_ledger.FIXED, file_cite(), picks.second)
    problems = findings_ledger.stale_verdicts(case.folder, case.ledger.latest(case.folder), case.files)
    assert problems == [findings_ledger.STILL_REPORTED.format(finding_id=picks.second(case.ids))]


def test_must_keep_a_findings_own_verdict_across_a_re_inventory() -> None:
    case = Case()
    case.add(findings_ledger.CONFIRMED, file_cite())
    case.add(findings_ledger.FIXED, file_cite(), picks.second)
    case.inventory([picks.first(case.ids)])
    assert picks.last(case.ledger.check(case.folder)) == verdict_ledger.COMPLETE_LINE


def test_control_must_complete_a_false_positive_on_unchanged_content() -> None:
    case = Case(single=True)
    case.content({picks.first(case.ids): generated.hex_token()})
    case.add(findings_ledger.FALSE_POSITIVE, file_cite())
    assert picks.last(case.ledger.check(case.folder)) == verdict_ledger.COMPLETE_LINE


def test_must_block_a_false_positive_whose_content_changed_since() -> None:
    case = Case(single=True)
    case.content({picks.first(case.ids): generated.hex_token()})
    case.add(findings_ledger.FALSE_POSITIVE, file_cite())
    case.content({picks.first(case.ids): generated.hex_token()})
    with pytest.raises(verdict_ledger.Refused) as refusal:
        case.ledger.check(case.folder)
    problem = findings_ledger.CONTENT_CHANGED.format(finding_id=picks.first(case.ids))
    assert verdict_ledger.BLOCK.format(problem=problem) in refusal.value.lines


def test_control_must_complete_a_false_positive_judged_with_no_content_on_none_since() -> None:
    case = Case(single=True)
    case.add(findings_ledger.FALSE_POSITIVE, file_cite())
    assert picks.last(case.ledger.check(case.folder)) == verdict_ledger.COMPLETE_LINE


def test_must_refuse_a_folder_with_no_findings() -> None:
    case = Case()
    folder = os.path.join(case.folder, word())
    with pytest.raises(verdict_ledger.Refused) as refusal:
        case.ledger.ids(folder)
    assert str(refusal.value) == verdict_ledger.NO_ROWS_FILE.format(
        rows_file=findings_ledger.FINDINGS_TSV, folder=folder
    )
