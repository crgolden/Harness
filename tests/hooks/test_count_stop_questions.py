import json
import os
from typing import Any

from harness.hooks import count_stop_questions as counter
from harness.shared import claude_code_protocol, exit_codes, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, narrowed
from tests.transcripts import transcript_fixtures
from tests.words import drive

NOT_JSON = "{"


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def user(content: str | list[dict[str, str]]) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.MESSAGE: {
            claude_code_protocol.ROLE: claude_code_protocol.USER,
            claude_code_protocol.CONTENT: content,
        },
    }


def transcript(files: FakeFiles, folder: str, *records: dict[str, Any]) -> handle.Session:
    return transcript_fixtures.written(
        files,
        folder,
        text_lines.LINE_END.join(json.dumps(record) for record in records)
        + text_lines.LINE_END
        + NOT_JSON
        + text_lines.LINE_END,
    )


def test_must_keep_the_users_prose_from_a_string_or_text_blocks() -> None:
    files, folder = FakeFiles(), drive_folder()
    typed, block = generated.text(), generated.text()
    path = transcript(
        files,
        folder,
        user(typed),
        user([{claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: block}]),
    )
    assert counter.user_texts(path, files) == [typed, block]


def test_must_drop_tool_results_assistant_records_and_injected_text() -> None:
    files, folder = FakeFiles(), drive_folder()
    path = transcript(
        files,
        folder,
        user(
            [
                {
                    claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
                    claude_code_protocol.CONTENT: picks.first(counter.ASKED_WHY_PHRASES),
                }
            ]
        ),
        {
            claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: picks.first(counter.ASKED_WHY_PHRASES)},
        },
        *(user(marker + picks.first(counter.ASKED_WHY_PHRASES)) for marker in counter.INJECTED_MARKERS),
    )
    assert counter.user_texts(path, files) == []


def test_must_count_each_distinct_matching_message_once() -> None:
    files, folder = FakeFiles(), drive_folder()
    asked = picks.first(counter.ASKED_WHY_PHRASES)
    scanned = [transcript(files, folder, user(asked), user(asked), user(generated.text()))]
    code, report = counter.run([folder, counter.SUMMARY], drive_folder(), files)
    assert code == exit_codes.SUCCEEDED
    assert counter.TOTAL_LINE.format(label=counter.ASKED_WHY, count=len({asked})) in report.splitlines()
    assert counter.TRANSCRIPTS_SCANNED_LINE.format(len(scanned)) in report.splitlines()


def test_must_print_each_match_verbatim_without_summary() -> None:
    files, folder = FakeFiles(), drive_folder()
    transcript(files, folder, user(picks.first(counter.KEEP_GOING_PHRASES)))
    _, report = counter.run([folder], drive_folder(), files)
    assert picks.first(counter.KEEP_GOING_PHRASES) in report


def test_control_a_summary_prints_no_match() -> None:
    files, folder = FakeFiles(), drive_folder()
    transcript(files, folder, user(picks.first(counter.KEEP_GOING_PHRASES)))
    _, report = counter.run([folder, counter.SUMMARY], drive_folder(), files)
    assert picks.first(counter.KEEP_GOING_PHRASES) not in report


def test_must_report_a_missing_transcript_folder_and_fail() -> None:
    missing = drive_folder()
    assert counter.run([missing], drive_folder(), FakeFiles()) == (counter.FAILED, counter.NO_FOLDER.format(missing))


def test_must_read_the_default_folder_when_none_is_named() -> None:
    files, folder = FakeFiles(), drive_folder()
    scanned = [transcript(files, folder, user(picks.first(counter.ASKED_WHY_PHRASES)))]
    _, report = counter.run([counter.SUMMARY], folder, files)
    assert counter.TRANSCRIPTS_SCANNED_LINE.format(len(scanned)) in report.splitlines()


def test_must_list_transcripts_oldest_first_and_only_transcripts() -> None:
    files, folder = FakeFiles(), drive_folder()
    newer, older = transcript(files, folder), transcript(files, folder)
    files.write_text(os.path.join(folder, generated.file_name(generated.extension())), generated.text())
    first = generated.number()
    transcript_fixtures.stamp(files, older, first)
    transcript_fixtures.stamp(files, newer, first + generated.number())
    listed = narrowed(session.transcripts_in(folder, files=files), list)
    assert counter.transcripts_by_age(listed) == [older, newer]
