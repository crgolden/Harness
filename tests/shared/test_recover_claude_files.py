import json
import os
from datetime import UTC, datetime
from typing import Any

import pytest

from harness.shared import claude_code_protocol, cli_paths, exit_codes, text_lines, workspace_names
from harness.shared import recover_claude_files as recovery
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

TAB = "\t"


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def source_path() -> str:
    return os.path.join(
        drive_folder(), generated.lowercase_token(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    )


def numbered(lines: list[str]) -> str:
    return "\n".join(
        generated.blank() + str(number) + TAB + line for number, line in enumerate(lines, text_lines.FIRST_LINE)
    )


def tool_use(path: str, use_id: str | None = None, **params: str) -> dict[str, Any]:
    return {
        recovery.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: use_id or generated.session_id(),
        claude_code_protocol.TOOL_INPUT_FIELD: {claude_code_protocol.FILE_PATH: path, **params},
    }


def tool_result(use_id: str, content: str) -> dict[str, str]:
    return {
        recovery.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: use_id,
        claude_code_protocol.CONTENT: content,
    }


def wrote(path: str, content: str) -> dict[str, Any]:
    return tool_use(path, **{claude_code_protocol.CONTENT: content})


def harvested(*nodes: dict[str, Any]) -> dict[str, str]:
    found: dict[str, str] = {}
    recovery.harvest(list(nodes), {}, found)
    return found


def nested(node: dict[str, Any], depth: int) -> Any:
    wrapped: Any = node
    for _ in range(depth):
        wrapped = [wrapped]
    return wrapped


class Home:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.profile = drive_folder()
        self.workspace = drive_folder()
        self.places = recovery.Places(self.profile, self.workspace, [self.profile])
        self.projects = os.path.join(self.places.home, recovery.PROJECTS)
        self.now = datetime.fromtimestamp(generated.number(), tz=UTC)

    def transcript(self, *records: dict[str, Any], extra: str | None = None) -> str:
        folder = os.path.join(self.projects, generated.lowercase_token())
        path = os.path.join(folder, generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX))
        lines = [
            json.dumps({claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [record]}}) for record in records
        ]
        self.files.write_text(path, "\n".join([*lines, extra or generated.text()]))
        return path

    def run(self, *arguments: str) -> tuple[int, list[str]]:
        return recovery.run(list(arguments), self.places, self.files, self.now)

    def out(self) -> str:
        return os.path.join(self.profile, generated.lowercase_token())


def test_must_strip_a_read_results_line_number_prefixes() -> None:
    lines = [generated.text() for _ in range(recovery.MIN_NUMBERED)]
    assert recovery.strip_line_numbers(numbered(lines)) == "\n".join(lines)


def test_control_text_whose_lines_are_mostly_unnumbered_is_kept_whole() -> None:
    body = "\n".join([numbered([generated.text()]), *(generated.text() for _ in range(recovery.MIN_NUMBERED))])
    assert recovery.strip_line_numbers(body) == body


def test_must_join_the_text_blocks_of_a_result_list() -> None:
    first, second = generated.text(), generated.text()
    content = [{recovery.TEXT: first}, {recovery.TEXT: second}]
    assert recovery.result_text({claude_code_protocol.CONTENT: content}) == first + "\n" + second


def test_must_read_a_result_with_no_content_as_none() -> None:
    assert recovery.result_text({claude_code_protocol.CONTENT: None}) is None


def test_must_keep_a_writes_content_under_its_path() -> None:
    path, content = source_path(), generated.text()
    assert harvested(wrote(path, content)) == {path: content}


def test_must_keep_a_reads_result_under_the_path_its_tool_use_named() -> None:
    path, use_id = source_path(), generated.session_id()
    lines = [generated.text() for _ in range(recovery.MIN_NUMBERED)]
    assert harvested(tool_use(path, use_id), tool_result(use_id, numbered(lines))) == {path: "\n".join(lines)}


def test_must_not_keep_an_error_result() -> None:
    path, use_id = source_path(), generated.session_id()
    assert harvested(tool_use(path, use_id), tool_result(use_id, recovery.ERROR_OPENING + generated.text())) == {}


def test_must_not_keep_a_capture_of_the_minimum_length() -> None:
    assert harvested(wrote(source_path(), generated.lowercase_token(recovery.MIN_CAPTURE))) == {}


def test_control_a_capture_past_the_minimum_is_kept() -> None:
    path, content = source_path(), generated.lowercase_token(generated.above(recovery.MIN_CAPTURE))
    assert harvested(wrote(path, content)) == {path: content}


def test_must_let_the_longest_capture_of_a_path_win() -> None:
    path, short = source_path(), generated.text()
    longer = short + generated.text()
    edit = tool_use(path, **{claude_code_protocol.NEW_STRING: short})
    assert harvested(wrote(path, longer), edit) == {path: longer}


def test_must_ignore_a_tool_call_that_names_no_file() -> None:
    call = {
        recovery.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.TOOL_INPUT_FIELD: {claude_code_protocol.CONTENT: generated.text()},
    }
    assert harvested(call) == {}


def test_must_ignore_a_result_whose_call_named_no_file() -> None:
    assert harvested(tool_result(generated.session_id(), generated.text())) == {}


def test_must_stop_walking_a_record_nested_past_the_depth_limit() -> None:
    found: dict[str, str] = {}
    recovery.harvest(nested(wrote(source_path(), generated.text()), recovery.MAX_DEPTH + generated.count()), {}, found)
    assert found == {}


def test_control_a_record_nested_within_the_depth_limit_is_walked() -> None:
    path, content = source_path(), generated.text()
    found: dict[str, str] = {}
    recovery.harvest(nested(wrote(path, content), generated.positive_below(recovery.MAX_DEPTH)), {}, found)
    assert found == {path: content}


def test_must_drop_the_drive_colon_and_parent_segments_when_flattening() -> None:
    drive, folder, name = (
        generated.upper_letter(),
        generated.lowercase_token(),
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
    )
    source = drive + recovery.DRIVE_COLON + os.sep + folder + os.sep + ".." + os.sep + name
    assert recovery.flatten(source) == os.path.join(drive, folder, name)


def test_must_name_the_fallback_file_for_a_path_of_no_segments() -> None:
    assert recovery.flatten(os.sep) == recovery.FALLBACK_NAME


def test_must_read_every_transcript_and_skip_lines_that_are_not_records() -> None:
    home, path, content = Home(), source_path(), generated.text()
    transcripts = [home.transcript(wrote(path, content))]
    assert recovery.build_index(home.projects, home.files) == ({path: content}, len(transcripts))


def test_must_skip_a_line_that_opens_like_a_record_but_does_not_parse() -> None:
    home = Home()
    transcripts = [home.transcript(extra=recovery.RECORD_OPENING + generated.text())]
    assert recovery.build_index(home.projects, home.files) == ({}, len(transcripts))


def test_must_count_only_transcript_files() -> None:
    home = Home()
    home.files.write_text(
        os.path.join(home.projects, generated.file_name(workspace_names.MARKDOWN_SUFFIX)), generated.text()
    )
    transcripts: list[str] = []
    assert recovery.build_index(home.projects, home.files) == ({}, len(transcripts))


def test_must_read_no_transcript_under_a_root_that_is_no_folder() -> None:
    home, transcripts = Home(), list[str]()
    assert recovery.build_index(home.projects, home.files) == ({}, len(transcripts))


def test_must_name_the_oldest_time_and_its_age() -> None:
    oldest = datetime.fromtimestamp(generated.number(), tz=UTC)
    days, hours = generated.number(), generated.natural_below(recovery.DAY // recovery.HOUR)
    expected = recovery.AGE.format(oldest=oldest, days=days, hours=hours)
    assert recovery.describe_age(oldest, oldest + days * recovery.DAY + hours * recovery.HOUR) == expected


def test_must_list_each_recoverable_path_with_its_size() -> None:
    home, path, content = Home(), source_path(), generated.text()
    home.transcript(wrote(path, content))
    listed = [path]
    code, (_, *paragraphs) = home.run(recovery.PROJECTS_OPTION, home.projects, recovery.LIST_OPTION)
    assert (code, paragraphs) == (
        exit_codes.SUCCEEDED,
        [recovery.LISTED.format(size=len(content), path=path), recovery.LIST_COUNT.format(count=len(listed))],
    )


def test_must_list_only_paths_holding_the_filter() -> None:
    home, kept, content = Home(), source_path(), generated.text()
    writes = (wrote(kept, content), wrote(source_path(), generated.text()))
    transcripts, listed = [home.transcript(*writes)], [kept]
    wanted = os.path.basename(kept).upper()
    _, lines = home.run(recovery.LIST_OPTION, recovery.FILTER_OPTION, wanted)
    assert lines == [
        recovery.SCANNED.format(count=len(transcripts), paths=len(writes)),
        recovery.LISTED.format(size=len(content), path=kept),
        recovery.LIST_COUNT.format(count=len(listed)) + recovery.LIST_MATCHING.format(wanted=wanted),
    ]


def test_must_write_each_matching_file_under_out_as_its_text() -> None:
    home, path, content = Home(), source_path(), generated.text()
    home.transcript(wrote(path, content))
    out = home.out()
    code, _ = home.run(recovery.RECOVER_OPTION, os.path.basename(path), recovery.OUT_OPTION, out)
    assert (code, home.files.stored(os.path.join(out, recovery.flatten(path)))) == (exit_codes.SUCCEEDED, content)


def test_must_write_nothing_on_a_dry_run() -> None:
    home, path = Home(), source_path()
    home.transcript(wrote(path, generated.text()))
    before = home.files.file_paths()
    code, _ = home.run(recovery.RECOVER_OPTION, os.path.basename(path), recovery.DRY_RUN_OPTION)
    assert (code, home.files.file_paths()) == (exit_codes.SUCCEEDED, before)


def test_must_fail_a_recovery_no_path_matches() -> None:
    home = Home()
    home.transcript(wrote(source_path(), generated.text()))
    wanted = generated.lowercase_token()
    _, lines = home.run(recovery.RECOVER_OPTION, wanted, recovery.DRY_RUN_OPTION)
    assert picks.last(lines) == recovery.NO_MATCH.format(wanted=wanted)


def test_must_refuse_a_recovery_with_neither_out_nor_a_dry_run(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        Home().run(recovery.RECOVER_OPTION, generated.lowercase_token())
    assert (stop.value.code, recovery.NEEDS_OUT in capsys.readouterr().err) == (cli_paths.USAGE_EXIT, True)


def test_must_refuse_an_out_folder_outside_every_allowed_folder() -> None:
    home, session, outside = Home(), generated.lowercase_token(), drive_folder()
    with pytest.raises(SystemExit) as stop:
        home.run(recovery.RECOVER_OPTION, session, recovery.OUT_OPTION, outside)
    assert stop.value.code == cli_paths.USAGE_EXIT


def test_must_skip_a_recovered_name_that_leads_outside_the_output_folder() -> None:
    home = Home()
    out, flat = home.out(), os.path.join("..", generated.lowercase_token())
    line = recovery.write_recovered(out, flat, generated.text(), home.files)
    assert (line, home.files.file_paths()) == (recovery.SKIPPED.format(path=flat, out=out), set())


def test_must_print_the_usage_when_no_action_is_asked() -> None:
    _, lines = Home().run()
    assert picks.last(lines) == recovery.parser().format_help()


def test_must_count_the_transcripts_under_the_home_it_is_given_and_name_the_oldest() -> None:
    home = Home()
    path = home.transcript(wrote(source_path(), generated.text()))
    transcripts = [path]
    stamp = home.now.timestamp() - generated.number()
    home.files.stamps[path] = stamp
    _, paragraphs = home.run(recovery.SOURCES_OPTION)
    age = recovery.describe_age(datetime.fromtimestamp(stamp, UTC), home.now)
    assert picks.second(paragraphs) == text_lines.LINE_END.join(
        [
            recovery.TRANSCRIPTS_HEADING,
            recovery.FOLDER_LINE.format(folder=home.projects),
            recovery.TRANSCRIPT_COUNT.format(count=len(transcripts)),
            recovery.OLDEST.format(age=age),
            recovery.TRANSCRIPTS_AGE_OUT,
        ]
    )


def test_control_a_home_with_no_transcripts_names_no_oldest() -> None:
    home, transcripts = Home(), list[str]()
    _, paragraphs = home.run(recovery.SOURCES_OPTION)
    assert picks.second(paragraphs) == text_lines.LINE_END.join(
        [
            recovery.TRANSCRIPTS_HEADING,
            recovery.FOLDER_LINE.format(folder=home.projects),
            recovery.TRANSCRIPT_COUNT.format(count=len(transcripts)),
            recovery.TRANSCRIPTS_AGE_OUT,
        ]
    )


def test_must_report_whether_file_history_and_workspace_versions_are_present() -> None:
    home = Home()
    history = os.path.join(home.places.home, recovery.FILE_HISTORY)
    versions = os.path.join(home.workspace, workspace_names.SYNC_VERSIONS)
    home.files.make_dirs(history)
    _, paragraphs = home.run(recovery.SOURCES_OPTION)
    assert {
        text_lines.LINE_END.join(
            [recovery.HISTORY_HEADING, recovery.HISTORY_LINE.format(folder=history, state=recovery.PRESENT)]
        ),
        text_lines.LINE_END.join(
            [recovery.VERSIONS_HEADING, recovery.VERSIONS_LINE.format(folder=versions, state=recovery.ABSENT)]
        ),
    } <= set(paragraphs)
