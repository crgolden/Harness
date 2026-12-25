import os

from harness.hooks import short_path_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, os_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import folder, word


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.parent = folder(word())
        self.long = os.path.join(self.parent, generated.uppercase_token(check.SHORT_STEM_LONGEST + generated.count()))
        stem = generated.uppercase_token(generated.at_most(check.SHORT_STEM_LONGEST))
        self.short = os.path.join(self.parent, stem + check.SHORT_MARK + str(generated.number()))
        self.files.make_dirs(self.long)
        self.files.make_dirs(self.short)
        self.files.long_names[os.path.normpath(self.short)] = self.long

    def judge(self, tool: object, tool_input: object) -> tuple[str, messages.Text | None]:
        return check.evaluate(tool, tool_input, files=self.files, platform=os_names.WINDOWS)

    def denied(self, path: str, long: str) -> tuple[str, str]:
        return check.DENY, check.REASON.format(path=path, long=long)


def file_named(folder_path: str) -> str:
    return os.path.join(folder_path, word() + "." + word())


def test_must_block_a_read_through_an_8_3_folder_naming_the_long_one() -> None:
    bench = Bench()
    name = word()
    path = os.path.join(bench.short, name)
    assert bench.judge(protocol.READ, {protocol.FILE_PATH: path}) == bench.denied(path, os.path.join(bench.long, name))


def test_must_block_a_write_and_an_edit_through_an_8_3_folder() -> None:
    bench = Bench()
    path = file_named(bench.short)
    found = [picks.first(bench.judge(tool, {protocol.FILE_PATH: path})) for tool in (protocol.WRITE, protocol.EDIT)]
    assert found == [check.DENY, check.DENY]


def test_must_block_a_notebook_edit_through_an_8_3_folder() -> None:
    bench = Bench()
    assert (
        picks.first(bench.judge(protocol.NOTEBOOK_EDIT, {protocol.NOTEBOOK_PATH: file_named(bench.short)}))
        == check.DENY
    )


def test_must_block_a_grep_rooted_at_an_8_3_folder() -> None:
    bench = Bench()
    assert bench.judge(protocol.GREP, {protocol.SEARCH_PATH: bench.short}) == bench.denied(bench.short, bench.long)


def test_must_block_a_glob_rooted_at_an_8_3_folder() -> None:
    bench = Bench()
    assert bench.judge(protocol.GLOB, {protocol.SEARCH_PATH: bench.short}) == bench.denied(bench.short, bench.long)


def test_must_block_a_glob_pattern_naming_an_8_3_folder() -> None:
    bench = Bench()
    pattern = os.path.join(bench.short, picks.first(check.WILDCARD_MARKS) + "." + word())
    assert bench.judge(protocol.GLOB, {protocol.PATTERN: pattern}) == bench.denied(bench.short, bench.long)


def test_must_block_a_new_file_under_an_8_3_folder() -> None:
    bench = Bench()
    child, name = word(), word()
    path = os.path.join(bench.short, child, name)
    found = bench.judge(protocol.WRITE, {protocol.FILE_PATH: path})
    assert found == bench.denied(path, os.path.join(bench.long, child, name))


def test_control_the_long_spelling_defers() -> None:
    bench = Bench()
    assert bench.judge(protocol.READ, {protocol.FILE_PATH: file_named(bench.long)}) == (check.DEFER, None)


def test_control_a_tilde_segment_that_expands_to_itself_defers() -> None:
    bench = Bench()
    bench.files.long_names.clear()
    assert bench.judge(protocol.READ, {protocol.FILE_PATH: file_named(bench.short)}) == (check.DEFER, None)


def test_control_a_tilde_in_a_name_that_is_no_8_3_segment_defers() -> None:
    bench = Bench()
    name = word() + check.SHORT_MARK + word()
    assert bench.judge(protocol.READ, {protocol.FILE_PATH: os.path.join(bench.parent, name)}) == (check.DEFER, None)


def test_control_a_stem_past_eight_characters_is_no_8_3_segment() -> None:
    bench = Bench()
    stem = generated.uppercase_token(check.SHORT_STEM_LONGEST + generated.count())
    path = os.path.join(bench.parent, stem + check.SHORT_MARK + str(generated.number()))
    bench.files.make_dirs(path)
    bench.files.long_names[os.path.normpath(path)] = bench.long
    assert bench.judge(protocol.READ, {protocol.FILE_PATH: path}) == (check.DEFER, None)


def test_control_off_windows_nothing_expands() -> None:
    bench = Bench()
    found = check.evaluate(
        protocol.READ, {protocol.FILE_PATH: file_named(bench.short)}, files=bench.files, platform=word()
    )
    assert found == (check.DEFER, None)


def test_control_a_shell_command_is_not_judged() -> None:
    bench = Bench()
    assert bench.judge(protocol.POWERSHELL, {protocol.COMMAND: bench.short}) == (check.DEFER, None)


def test_control_an_input_that_is_no_mapping_is_not_judged() -> None:
    assert Bench().judge(protocol.WRITE, None) == (check.DEFER, None)
