import json
import os
from typing import NamedTuple

import pytest

from harness.shared import exit_codes, session_home, text_lines
from harness.skills.artifact_usage import artifact_usage as usage
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles

COLON = ":"


class Judge:
    def __init__(self, reason: str | None = None) -> None:
        self.reason = reason
        self.calls: list[tuple[str, object]] = []

    def __call__(self, tool: str, tool_input: object) -> str | None:
        self.calls.append((tool, tool_input))
        return self.reason


class UnreadableFiles(FakeFiles):
    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        raise OSError(self.message)


class SavedInput(NamedTuple):
    path: str
    tool_input: dict[str, str]
    files: FakeFiles


def saved_input() -> SavedInput:
    path = os.path.join(generated.upper_letter() + COLON + os.sep, generated.file_name(session_home.JSON_SUFFIX))
    tool_input = {generated.lowercase_token(): generated.text()}
    files = FakeFiles()
    files.write_text(path, json.dumps(tool_input))
    return SavedInput(path, tool_input, files)


def check(path: str) -> usage.Check:
    return usage.Check(path, picks.first(usage.TOOLS))


def test_must_exit_1_with_the_checks_reason_for_a_refused_input() -> None:
    found = saved_input()
    path, files = found.path, found.files
    reason = generated.text()
    assert usage.run(check(path), files, Judge(reason)) == (usage.REFUSED_EXIT, [reason])


def test_control_exit_0_with_ok_for_an_accepted_input() -> None:
    found = saved_input()
    path, files = found.path, found.files
    assert usage.run(check(path), files, Judge()) == (exit_codes.SUCCEEDED, [usage.OK])


def test_must_hand_the_check_the_parsed_input_and_its_tool() -> None:
    path, tool_input, files = saved_input()
    judge = Judge()
    usage.run(usage.Check(path, picks.last(usage.TOOLS)), files, judge)
    assert judge.calls == [(picks.last(usage.TOOLS), tool_input)]


def test_must_report_an_input_that_cannot_be_read_as_a_usage_error() -> None:
    path, message, judge = generated.file_name(session_home.JSON_SUFFIX), generated.text(), Judge()
    code, lines = usage.run(check(path), UnreadableFiles(message), judge)
    assert (code, lines, judge.calls) == (usage.USAGE_EXIT, [usage.CANNOT_READ.format(path=path, error=message)], [])


def test_must_report_an_input_that_is_not_json_as_a_usage_error() -> None:
    found = saved_input()
    path, files = found.path, found.files
    files.write_text(path, generated.text())
    judge = Judge()
    code, _ = usage.run(check(path), files, judge)
    assert (code, judge.calls) == (usage.USAGE_EXIT, [])


def test_must_default_the_tool_to_the_first_one_named() -> None:
    options = usage.parser().parse_args([usage.CHECK, generated.file_name(session_home.JSON_SUFFIX)])
    assert options.tool == picks.first(usage.TOOLS)


def test_must_read_the_tool_option() -> None:
    path = generated.file_name(session_home.JSON_SUFFIX)
    options = usage.parser().parse_args([usage.CHECK, path, usage.TOOL_OPTION, picks.last(usage.TOOLS)])
    assert (options.input, options.tool) == (path, picks.last(usage.TOOLS))


def test_must_refuse_a_tool_the_check_does_not_judge() -> None:
    arguments = [
        usage.CHECK,
        generated.file_name(session_home.JSON_SUFFIX),
        usage.TOOL_OPTION,
        generated.uppercase_token(),
    ]
    parser = usage.parser()
    with pytest.raises(SystemExit):
        parser.parse_args(arguments)
