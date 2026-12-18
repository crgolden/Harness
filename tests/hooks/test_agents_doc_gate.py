import json
import os
from typing import Any

from harness.hooks import agents_doc_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, fake_adapters

type Record = dict[str, Any]


class UnreadableGuides(FakeFiles):
    def read_lines(self, path: str, errors: str = text_lines.REPLACE) -> list[str]:
        raise PermissionError(path)


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.workspace = os.path.join(self.files.temp, generated.lowercase_token())
        self.repo, self.bare_repo = generated.repo_name(), generated.repo_name()
        self.lines = generated.count() + generated.count()
        self.split = generated.number(text_lines.FIRST_LINE + text_lines.ONE_LINE, self.lines - text_lines.ONE_LINE)
        self.template = check.REPO_SLOT + generated.lowercase_token()
        self.guide = self.guide_of(self.repo)
        self.files.write_text(
            self.guide,
            text_lines.LINE_END.join(generated.lowercase_token() for _ in range(self.lines)) + text_lines.LINE_END,
        )
        self.transcript_path = os.path.join(self.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.files.write_text(self.transcript_path, generated.text())
        self.transcript: list[Record] = []
        self.asked: list[tuple[str, str, tuple[bytes, ...]]] = []
        self.errors: list[BaseException] = []

    def fold(self, path: str, kind: str, needles: Any, initial: Any, step: Any) -> dict[str, Any]:
        self.asked.append((path, kind, tuple(needles)))
        state = initial()
        for record in self.transcript:
            state = step(state, record)
        return dict(state)

    def guide_of(self, repo: str) -> str:
        return os.path.join(self.workspace, check.guide_path(self.template, repo))

    def doc_check(self) -> check.DocCheck:
        return check.DocCheck(self.workspace, check.Reads(self.files, self.fold, self.errors.append), self.template)

    def source(self, repo: str | None = None) -> str:
        return os.path.join(self.workspace, repo or self.repo, generated.lowercase_token())

    def evaluate(self, path: str | None = None) -> tuple[str, messages.Text | None]:
        return check.evaluate(path or self.source(), None, self.transcript_path, check=self.doc_check())

    def read(self, path: str | None = None, **bounds: object) -> str:
        tool_id = generated.lowercase_token()
        block = {
            protocol.TYPE: protocol.TOOL_USE,
            protocol.BLOCK_ID: tool_id,
            check.BLOCK_NAME: protocol.READ,
            check.BLOCK_INPUT: {protocol.FILE_PATH: path or self.guide, **bounds},
        }
        self.transcript.append(assistant([block]))
        return tool_id

    def cut_short(self, tool_id: str, first: int, last: int) -> None:
        note = (
            check.PARTIAL_VIEW
            + generated.blank()
            + check.SHOWING_LINES
            + str(first)
            + check.SPAN_DASH
            + str(last)
            + check.LINES_OF
            + str(self.lines)
        )
        result = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: tool_id, protocol.CONTENT: note}
        self.transcript.append({protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [result]}})

    def compact(self) -> None:
        self.transcript.append({protocol.TYPE: protocol.USER, protocol.IS_COMPACT_SUMMARY: True})


def assistant(blocks: list[dict[str, Any]]) -> Record:
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: blocks}}


def test_must_refuse_an_edit_with_no_read_of_the_guide() -> None:
    assert picks.first(Bench().evaluate()) == check.DENY


def test_must_name_the_path_the_repo_and_the_guide_in_the_refusal() -> None:
    bench = Bench()
    path = bench.source()
    assert bench.evaluate(path) == (
        check.DENY,
        check.REASON_TEMPLATE.format(path=path, repo=bench.repo, agents_doc=bench.guide),
    )


def test_control_no_configured_guide_defers() -> None:
    bench = Bench()
    unconfigured = check.DocCheck(bench.workspace, check.Reads(bench.files, bench.fold, bench.errors.append))
    assert check.evaluate(bench.source(), None, bench.transcript_path, check=unconfigured) == (check.DEFER, None)


def test_must_name_the_repo_in_the_configured_guide() -> None:
    lead, repo = generated.lowercase_token(), generated.repo_name()
    assert check.guide_path(lead + check.REPO_SLOT, repo) == lead + repo


def test_control_a_whole_file_read_of_the_guide_defers() -> None:
    bench = Bench()
    bench.read()
    assert bench.evaluate() == (check.DEFER, None)


def test_must_ask_the_fold_for_the_guides_name_and_a_compaction() -> None:
    bench = Bench()
    bench.evaluate()
    needles = (os.path.basename(bench.guide).encode(), protocol.IS_COMPACT_SUMMARY.encode())
    assert bench.asked == [
        (bench.transcript_path, check.FOLD_KIND + os.path.normcase(os.path.abspath(bench.guide)), needles)
    ]


def test_must_refuse_a_single_limited_read() -> None:
    bench = Bench()
    bench.read(limit=bench.lines - text_lines.ONE_LINE)
    assert picks.first(bench.evaluate()) == check.DENY


def test_must_refuse_a_single_offset_read() -> None:
    bench = Bench()
    bench.read(offset=generated.number(text_lines.FIRST_LINE + text_lines.ONE_LINE, bench.lines))
    assert picks.first(bench.evaluate()) == check.DENY


def test_must_refuse_chunks_that_stop_one_line_short_of_the_end() -> None:
    bench = Bench()
    half = bench.split
    bench.read(limit=half)
    bench.read(offset=half + text_lines.ONE_LINE, limit=bench.lines - half - text_lines.ONE_LINE)
    assert picks.first(bench.evaluate()) == check.DENY


def test_control_chunks_that_reach_the_last_line_defer() -> None:
    bench = Bench()
    half = bench.split
    bench.read(limit=half)
    bench.read(offset=half + text_lines.ONE_LINE, limit=bench.lines - half)
    assert picks.first(bench.evaluate()) == check.DEFER


def test_control_overlapping_chunks_that_cover_the_guide_defer() -> None:
    bench = Bench()
    half = bench.split
    bench.read(limit=half)
    bench.read(offset=half, limit=bench.lines)
    assert picks.first(bench.evaluate()) == check.DEFER


def test_must_refuse_chunks_with_a_hole_between_them() -> None:
    bench = Bench()
    half = bench.split
    bench.read(limit=half - text_lines.ONE_LINE)
    bench.read(offset=half + text_lines.ONE_LINE, limit=bench.lines)
    assert picks.first(bench.evaluate()) == check.DENY


def test_must_refuse_an_open_ended_read_starting_past_the_first_line() -> None:
    bench = Bench()
    bench.read(offset=text_lines.FIRST_LINE + text_lines.ONE_LINE)
    assert picks.first(bench.evaluate()) == check.DENY


def test_control_an_open_ended_read_after_a_chunk_reaching_its_start_defers() -> None:
    bench = Bench()
    half = bench.split
    bench.read(limit=half)
    bench.read(offset=half + text_lines.ONE_LINE)
    assert picks.first(bench.evaluate()) == check.DEFER


def test_must_refuse_a_hole_before_an_open_ended_and_a_bounded_read_sharing_a_start() -> None:
    bench = Bench()
    half = bench.split
    bench.read(limit=half - text_lines.ONE_LINE)
    bench.read(offset=half + text_lines.ONE_LINE)
    bench.read(offset=half + text_lines.ONE_LINE, limit=text_lines.ONE_LINE)
    assert picks.first(bench.evaluate()) == check.DENY


def test_must_refuse_an_edit_in_another_repo_after_reading_this_ones_guide() -> None:
    bench = Bench()
    other = generated.repo_name()
    other_guide = bench.guide_of(other)
    bench.files.write_text(other_guide, generated.text())
    bench.read()
    assert picks.first(bench.evaluate(bench.source(other))) == check.DENY


def test_must_refuse_a_full_read_a_later_compaction_dropped() -> None:
    bench = Bench()
    bench.read()
    bench.compact()
    assert picks.first(bench.evaluate()) == check.DENY


def test_must_refuse_chunked_coverage_a_later_compaction_dropped() -> None:
    bench = Bench()
    half = bench.split
    bench.read(limit=half)
    bench.read(offset=half + text_lines.ONE_LINE)
    bench.compact()
    assert picks.first(bench.evaluate()) == check.DENY


def test_control_a_read_after_the_compaction_restores_the_credit() -> None:
    bench = Bench()
    bench.read()
    bench.compact()
    bench.read()
    assert picks.first(bench.evaluate()) == check.DEFER


def test_must_refuse_a_whole_file_read_the_tool_cut_short() -> None:
    bench = Bench()
    bench.cut_short(bench.read(), text_lines.FIRST_LINE, bench.lines - text_lines.ONE_LINE)
    assert picks.first(bench.evaluate()) == check.DENY


def test_control_a_cut_short_read_and_one_reading_the_rest_defer() -> None:
    bench = Bench()
    shown = bench.split
    bench.cut_short(bench.read(), text_lines.FIRST_LINE, shown)
    bench.read(offset=shown + text_lines.ONE_LINE)
    assert picks.first(bench.evaluate()) == check.DEFER


def test_control_a_cut_short_note_for_another_call_narrows_nothing() -> None:
    bench = Bench()
    bench.read()
    bench.cut_short(generated.lowercase_token(), text_lines.FIRST_LINE, text_lines.FIRST_LINE)
    assert picks.first(bench.evaluate()) == check.DEFER


def test_must_refuse_a_read_of_another_file_of_the_same_name() -> None:
    bench = Bench()
    bench.read(os.path.join(bench.files.temp, os.path.basename(bench.guide)))
    assert picks.first(bench.evaluate()) == check.DENY


def test_must_refuse_a_call_of_another_tool_naming_the_guide() -> None:
    bench = Bench()
    block = {
        protocol.TYPE: protocol.TOOL_USE,
        check.BLOCK_NAME: generated.uppercase_token(),
        check.BLOCK_INPUT: {protocol.FILE_PATH: bench.guide},
    }
    bench.transcript.append(assistant([block]))
    assert picks.first(bench.evaluate()) == check.DENY


def test_must_read_a_boolean_limit_as_none_given() -> None:
    bench = Bench()
    bench.read(limit=True)
    assert picks.first(bench.evaluate()) == check.DEFER


def test_must_refuse_and_record_the_error_when_the_guide_cannot_be_read() -> None:
    bench = Bench(UnreadableGuides())
    bench.read(limit=bench.lines)
    assert (picks.first(bench.evaluate()), [type(error) for error in bench.errors]) == (check.DENY, [PermissionError])


def test_control_an_edit_in_a_repo_with_no_guide_defers() -> None:
    bench = Bench()
    assert bench.evaluate(bench.source(bench.bare_repo)) == (check.DEFER, None)


def test_control_an_edit_outside_the_workspace_defers() -> None:
    bench = Bench()
    outside = os.path.join(bench.files.temp, generated.lowercase_token(), generated.lowercase_token())
    assert bench.evaluate(outside) == (check.DEFER, None)


def test_control_an_edit_of_the_workspace_folder_itself_defers() -> None:
    bench = Bench()
    assert bench.evaluate(bench.workspace) == (check.DEFER, None)


def test_control_a_missing_transcript_defers() -> None:
    bench = Bench()
    bench.transcript_path = os.path.join(bench.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
    assert bench.evaluate() == (check.DEFER, None)


def test_must_find_the_workspace_from_a_working_folder_inside_it() -> None:
    bench = Bench()
    outside = os.path.join(bench.files.temp, generated.lowercase_token())
    assert check.find_workspace_root(outside, bench.source(), bench.workspace) == bench.workspace


def test_control_two_paths_outside_the_workspace_find_none() -> None:
    bench = Bench()
    outside = os.path.join(bench.files.temp, generated.lowercase_token())
    assert check.find_workspace_root(outside, None, bench.workspace) is None


def test_must_join_a_results_text_parts() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    parts = [{check.PART_TEXT: first}, {check.PART_TEXT: second}]
    assert check.result_text(parts) == first + check.PART_JOIN + second


def test_control_a_result_of_no_text_or_list_reads_as_none() -> None:
    assert check.result_text(generated.number()) is None


def test_control_a_result_whose_parts_hold_no_text_reads_as_none() -> None:
    assert check.result_text([{check.PART_TEXT: generated.number()}, generated.lowercase_token()]) is None


def live(bench: Bench) -> check.Reads:
    bench.files.write_text(
        bench.transcript_path,
        text_lines.LINE_END.join(json.dumps(record) for record in bench.transcript) + text_lines.LINE_END,
    )
    return check.process_reads(fake_adapters(bench.files))


def live_check(bench: Bench) -> tuple[str, messages.Text | None]:
    doc_check = check.DocCheck(bench.workspace, live(bench), bench.template)
    return check.evaluate(bench.source(), None, bench.transcript_path, check=doc_check)


def test_must_fold_only_the_records_from_the_newest_compaction_on() -> None:
    bench = Bench()
    before = bench.read()
    bench.compact()
    after = bench.read()
    seen: list[str] = []

    def step(state: dict[str, Any], record: Record) -> dict[str, Any]:
        seen.extend(str(block.get(protocol.BLOCK_ID)) for block in check.iter_tool_uses(record))
        return state

    needles = (os.path.basename(bench.guide).encode(), check.COMPACT_NEEDLE)
    live(bench).fold(bench.transcript_path, check.FOLD_KIND, needles, check.no_reads, step)
    assert (seen, before in seen) == ([after], False)


def test_must_credit_a_read_after_the_newest_compaction_through_the_live_fold() -> None:
    bench = Bench()
    bench.read()
    bench.compact()
    bench.read()
    assert live_check(bench) == (check.DEFER, None)


def test_must_refuse_a_read_the_newest_compaction_dropped_through_the_live_fold() -> None:
    bench = Bench()
    bench.read()
    bench.compact()
    assert picks.first(live_check(bench)) == check.DENY


def test_control_a_read_with_no_compaction_is_credited_through_the_live_fold() -> None:
    bench = Bench()
    bench.read()
    assert live_check(bench) == (check.DEFER, None)


def test_must_start_the_fold_at_a_compaction_record() -> None:
    record = {protocol.TYPE: protocol.USER, protocol.IS_COMPACT_SUMMARY: True}
    assert check.starts_after_compaction(json.dumps(record).encode()) is True


def test_control_a_line_quoting_the_compaction_field_starts_nothing() -> None:
    record = assistant([{protocol.TYPE: protocol.TEXT, protocol.TEXT: protocol.IS_COMPACT_SUMMARY}])
    assert check.starts_after_compaction(json.dumps(record).encode()) is False


def test_control_an_unparsable_line_starts_nothing() -> None:
    assert check.starts_after_compaction(check.COMPACT_NEEDLE + generated.lowercase_token().encode()) is False
