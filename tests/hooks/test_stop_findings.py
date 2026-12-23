from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from harness.hooks import declaration_fields
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, safe_names, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.items_bench import Bench, declaration
from tests.transcript_records import compact_lines, user
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, phrase, quoted, word


def entry(text: str, *, done: bool = False) -> dict[str, Any]:
    return {declaration_fields.ITEM: text, declaration_fields.DONE: done}


def standing(text: str, peer: str, *, done: bool = False) -> dict[str, Any]:
    return {**entry(text, done=done), declaration_fields.PEER: peer}


def holding(repo: str, *entries: dict[str, Any], kept: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    return {**declaration({repo: list(entries)}), declaration_fields.STANDING: list(kept)}


def noun() -> str:
    return generated.RANDOM.choice(sorted(gate.FINDING_NOUNS))


def reported(repo: str) -> str:
    return line(repo, word(), noun(), word())


@pytest.mark.parametrize("noun", sorted(gate.FINDING_NOUNS))
def test_must_refuse_a_line_reporting_a_finding_in_a_declared_repo_that_names_no_item(noun: str) -> None:
    repo = generated.repo_name()
    report = line(word(), noun, word(), repo)
    assert gate.unnamed_finding_lines(report, holding(repo, entry(phrase()))) == [report]


def test_must_list_only_the_lines_that_report_an_unnamed_finding() -> None:
    repo = generated.repo_name()
    report = reported(repo)
    text = text_lines.LINE_END.join([phrase(), report, phrase()])
    assert gate.unnamed_finding_lines(text, holding(repo, entry(phrase()))) == [report]


@pytest.mark.parametrize("negation", sorted(gate.FINDING_NEGATIONS))
def test_control_a_negated_finding_is_no_report(negation: str) -> None:
    repo = generated.repo_name()
    report = line(negation, word(), noun(), repo)
    assert gate.unnamed_finding_lines(report, holding(repo, entry(phrase()))) == []


def test_must_refuse_a_finding_whose_negation_lies_past_the_reach() -> None:
    repo, negation = generated.repo_name(), generated.RANDOM.choice(sorted(gate.FINDING_NEGATIONS))
    report = line(negation, phrase(gate.FINDING_NEGATION_REACH), noun(), repo)
    assert gate.unnamed_finding_lines(report, holding(repo, entry(phrase()))) == [report]


def test_control_a_finding_naming_an_open_item_of_its_repo_is_held() -> None:
    repo, held = generated.repo_name(), phrase()
    report = line(reported(repo), held)
    assert gate.unnamed_finding_lines(report, holding(repo, entry(held))) == []


def test_must_refuse_a_finding_naming_only_a_done_item_of_its_repo() -> None:
    repo, done = generated.repo_name(), phrase()
    report = line(reported(repo), done)
    assert gate.unnamed_finding_lines(report, holding(repo, entry(done, done=True))) == [report]


def test_control_a_finding_quoting_its_item_is_held() -> None:
    repo, held = generated.repo_name(), phrase()
    report = line(reported(repo), quoted(held))
    assert gate.unnamed_finding_lines(report, holding(repo, entry(held))) == []


def test_control_a_finding_naming_an_open_standing_item_is_held() -> None:
    repo, held = generated.repo_name(), phrase()
    report = line(reported(repo), held)
    data = holding(repo, entry(phrase()), kept=(standing(held, generated.session_id()),))
    assert gate.unnamed_finding_lines(report, data) == []


def test_control_a_finding_naming_an_open_standing_items_peer_is_held() -> None:
    repo, peer = generated.repo_name(), generated.session_id()
    report = line(reported(repo), peer[: safe_names.SHORT_ID_LENGTH])
    data = holding(repo, entry(phrase()), kept=(standing(phrase(), peer),))
    assert gate.unnamed_finding_lines(report, data) == []


def test_control_a_finding_naming_an_open_item_tied_to_no_repo_is_held() -> None:
    repo, held = generated.repo_name(), phrase()
    report = line(reported(repo), held)
    data = {**holding(repo, entry(phrase())), declaration_fields.ASKS: [entry(held)]}
    assert gate.unnamed_finding_lines(report, data) == []


def test_must_refuse_a_finding_naming_only_a_done_item_tied_to_no_repo() -> None:
    repo, done = generated.repo_name(), phrase()
    report = line(reported(repo), done)
    data = {**holding(repo, entry(phrase())), declaration_fields.ASKS: [entry(done, done=True)]}
    assert gate.unnamed_finding_lines(report, data) == [report]


def test_must_refuse_a_finding_naming_only_a_done_standing_items_peer() -> None:
    repo, peer = generated.repo_name(), generated.session_id()
    report = line(reported(repo), peer)
    data = holding(repo, entry(phrase()), kept=(standing(phrase(), peer, done=True),))
    assert gate.unnamed_finding_lines(report, data) == [report]


def test_control_a_finding_in_an_undeclared_repo_is_no_report() -> None:
    report = reported(generated.repo_name())
    assert gate.unnamed_finding_lines(report, holding(generated.repo_name(), entry(phrase()))) == []


def test_control_the_repo_name_in_lower_case_is_another_word() -> None:
    repo = generated.repo_name()
    assert gate.unnamed_finding_lines(reported(repo.lower()), holding(repo, entry(phrase()))) == []


def test_control_the_repo_name_run_into_another_word_is_no_repo() -> None:
    repo = generated.repo_name()
    assert gate.unnamed_finding_lines(reported(repo + word()), holding(repo, entry(phrase()))) == []


def test_control_a_finding_inside_a_quote_is_no_report() -> None:
    repo = generated.repo_name()
    report = line(word(), quoted(reported(repo)))
    assert gate.unnamed_finding_lines(report, holding(repo, entry(phrase()))) == []


def test_control_a_finding_inside_a_fence_is_no_report() -> None:
    repo = generated.repo_name()
    fenced = text_lines.LINE_END.join([plain_words.FENCE, reported(repo), plain_words.FENCE])
    assert gate.unnamed_finding_lines(fenced, holding(repo, entry(phrase()))) == []


def test_control_no_declaration_holds_no_repo() -> None:
    assert gate.unnamed_finding_lines(reported(generated.repo_name()), None) == []


def test_control_no_text_reports_nothing() -> None:
    repo = generated.repo_name()
    assert gate.unnamed_finding_lines(None, holding(repo, entry(phrase()))) == []


def test_must_join_every_unnamed_finding_read_from_the_declaration_the_cadence_names() -> None:
    bench, repo = Bench(), generated.repo_name()
    first, second = reported(repo), reported(repo)
    bench.data = holding(repo, entry(phrase()))
    found = gate.unnamed_findings(text_lines.LINE_END.join([first, second]), bench.transcript, items=bench.items)
    assert (found, bench.reads) == (gate.LIST_JOIN.join([first, second]), [bench.cadence.path])


def test_control_a_stop_with_no_unnamed_finding_finds_none() -> None:
    bench = Bench()
    bench.data = holding(generated.repo_name(), entry(phrase()))
    assert gate.unnamed_findings(phrase(), bench.transcript, items=bench.items) is None


def test_control_no_transcript_reads_no_declaration_for_a_finding() -> None:
    bench = Bench()
    assert (gate.unnamed_findings(phrase(), handle.EMPTY, items=bench.items), bench.reads) == (None, [])


def advised(files: FakeFiles, written_before: str) -> handle.Session:
    operator_at = datetime.fromtimestamp(generated.number(), UTC)
    called_at = operator_at + timedelta(seconds=generated.count())
    operator = {**user(word()), protocol.TIMESTAMP: operator_at.isoformat()}
    call = {
        protocol.TYPE: protocol.ASSISTANT,
        protocol.TIMESTAMP: called_at.isoformat(),
        protocol.MESSAGE: {
            protocol.BLOCK_ID: generated.lowercase_token(),
            protocol.CONTENT: [
                {protocol.TYPE: protocol.TEXT, protocol.TEXT: written_before},
                {
                    protocol.TYPE: protocol.SERVER_TOOL_USE,
                    protocol.BLOCK_ID: generated.lowercase_token(),
                    protocol.TOOL_NAME_FIELD: protocol.ADVISOR_TOOL,
                },
            ],
        },
    }
    placed = transcript_fixtures.placed(folder(word()), generated.session_id())
    return transcript_fixtures.write_bytes(files, placed, compact_lines(operator, call))


def test_must_refuse_an_advisor_call_whose_text_leaves_a_declared_item_unquoted() -> None:
    bench, files, item = Bench(), FakeFiles(), phrase()
    bench.data = holding(generated.repo_name(), entry(item))
    bench.transcript = advised(files, phrase())
    found = gate.unquoted_advice(bench.transcript, items=bench.items, transcripts=fake_adapters(files))
    assert found == gate.said(gate.ADVICE_UNQUOTED_ITEMS, items=item)


def test_control_an_advisor_call_whose_text_quotes_every_declared_item_passes() -> None:
    bench, files, item = Bench(), FakeFiles(), phrase()
    bench.data = holding(generated.repo_name(), entry(item))
    bench.transcript = advised(files, line(word(), item, word()))
    assert gate.unquoted_advice(bench.transcript, items=bench.items, transcripts=fake_adapters(files)) is None


def test_control_no_transcript_reads_no_declaration_for_an_advisor_call() -> None:
    bench = Bench()
    found = gate.unquoted_advice(handle.EMPTY, items=bench.items, transcripts=fake_adapters())
    assert (found, bench.reads, bench.cadence.asked) == (None, [], [])
