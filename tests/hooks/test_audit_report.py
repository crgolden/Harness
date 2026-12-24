from typing import Any

import pytest

from harness.hooks import audit_report, parking_lot_fields
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, phrase, word

type Record = dict[str, Any]


def pin(goal: str) -> Record:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {protocol.TYPE: protocol.GOAL_STATUS, protocol.GOAL_CONDITION: goal},
    }


def publish(call_id: str, **given: object) -> Record:
    tool_input = {protocol.FILE_PATH: folder(word()), **given}
    block = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call_id,
        protocol.TOOL_NAME_FIELD: protocol.ARTIFACT,
        protocol.TOOL_INPUT_FIELD: tool_input,
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [block]}}


def result(call_id: str, failed: bool = False) -> Record:
    block = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: call_id, protocol.IS_ERROR: failed}
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [block]}}


class Transcript:
    def __init__(self, records: list[Record], results: list[Record]) -> None:
        self.files, self.transcript = FakeFiles(), handle.named(folder(word(), word()))
        transcript_fixtures.write_bytes(self.files, self.transcript, compact_lines(*records, *results))
        self.reports = audit_report.process_reports(fake_adapters(self.files))

    def published(self, goal: str, parking_url: str | None = None) -> bool:
        return audit_report.published_report(self.transcript, goal, parking_url, reports=self.reports)


@pytest.mark.parametrize("audit_stem", audit_report.AUDIT_STEMS)
def test_must_read_a_goal_naming_an_audit_as_an_audit_goal(audit_stem: str) -> None:
    goal = line(word(), audit_stem.upper() + word(), word())
    assert audit_report.audit_goal(goal) is True


def test_control_a_goal_naming_no_audit_is_none() -> None:
    assert audit_report.audit_goal(phrase()) is False


def test_control_no_goal_is_no_audit_goal() -> None:
    assert audit_report.audit_goal(None) is False


def test_must_count_a_report_published_after_the_goal_was_pinned() -> None:
    goal, call = phrase(), word()
    assert Transcript([pin(goal), publish(call)], [result(call)]).published(goal) is True


def test_control_a_report_published_before_the_goal_was_pinned_counts_nothing() -> None:
    goal, call = phrase(), word()
    assert Transcript([publish(call), pin(goal)], [result(call)]).published(goal) is False


def test_must_judge_each_goal_from_one_folded_transcript() -> None:
    goal, later_goal, call = phrase(), phrase(), word()
    transcript = Transcript([pin(goal), publish(call), pin(later_goal)], [result(call)])
    assert (transcript.published(goal), transcript.published(later_goal)) == (True, False)


def test_must_count_a_report_published_before_the_same_goal_was_pinned_again() -> None:
    goal, call = phrase(), word()
    assert Transcript([pin(goal), publish(call), pin(goal)], [result(call)]).published(goal) is True


def test_must_find_the_pin_of_a_goal_spelled_with_padding() -> None:
    goal, call = phrase(), word()
    padded = pin(goal + plain_words.SPACE)
    assert Transcript([padded, publish(call)], [result(call)]).published(plain_words.SPACE + goal) is True


def test_control_a_pin_of_another_goal_counts_nothing() -> None:
    goal, call = phrase(), word()
    assert Transcript([pin(phrase()), publish(call)], [result(call)]).published(goal) is False


def test_control_a_publish_that_failed_counts_nothing() -> None:
    goal, call = phrase(), word()
    assert Transcript([pin(goal), publish(call)], [result(call, failed=True)]).published(goal) is False


def test_control_the_parking_lot_page_by_its_file_is_no_report() -> None:
    goal, call = phrase(), word()
    page = publish(call, **{protocol.FILE_PATH: folder(word(), parking_lot_fields.PAGE_FILE)})
    assert Transcript([pin(goal), page], [result(call)]).published(goal) is False


def test_control_the_parking_lot_page_by_its_url_is_no_report() -> None:
    goal, call, url = phrase(), word(), word()
    page = publish(call, **{protocol.ARTIFACT_URL: url})
    assert Transcript([pin(goal), page], [result(call)]).published(goal, url) is False


def test_control_an_asset_upload_is_no_report() -> None:
    goal, call = phrase(), word()
    asset = publish(call, **{protocol.ARTIFACT_ASSET: True})
    assert Transcript([pin(goal), asset], [result(call)]).published(goal) is False


def test_control_a_read_is_no_report() -> None:
    goal, call = phrase(), word()
    read = publish(call, **{protocol.ACTION: protocol.READ_ACTION})
    assert Transcript([pin(goal), read], [result(call)]).published(goal) is False


def test_must_count_a_report_made_from_a_type() -> None:
    goal, call = phrase(), word()
    typed = publish(call, **{protocol.FILE_PATH: None, protocol.ARTIFACT_TYPE_URL: word()})
    assert Transcript([pin(goal), typed], [result(call)]).published(goal) is True
