import os
import types
from typing import Any

from harness.hooks import commit_blocks as blocks
from harness.hooks import stop_check as gate
from harness.hooks import stop_tokens
from harness.shared import plain_words, text_lines
from harness.testing import generated
from tests import picks
from tests.words import line, word


def file() -> str:
    return generated.file_name(os.extsep + word())


def done() -> str:
    return line(stop_tokens.DONE + stop_tokens.TOKEN_COLON, generated.text())


def listing(*paths: str, files_label: str = picks.first(blocks.FILES_LABELS)) -> str:
    label = files_label + blocks.LABEL_MARK
    listed = line(label, (blocks.LIST_COMMA + plain_words.SPACE).join(paths))
    return text_lines.LINE_END.join((plain_words.FENCE, generated.text(), generated.blank(), listed, plain_words.FENCE))


def stop(*parts: str) -> str:
    return text_lines.LINE_END.join(parts)


def verdict(
    text: str, paths: blocks.SessionPaths, dirty: blocks.RepoPaths, landed: dict[str, set[str]]
) -> dict[str, Any]:
    judged, _ = gate.commit_block_verdict(text, paths, dirty, landed, {})
    return judged


def test_must_owe_a_block_for_a_dirty_file_a_done_stop_names_nowhere() -> None:
    repo, path = generated.repo_name(), file()
    assert verdict(done(), {repo: {path}}, {repo: [path]}, {})[gate.MISSING_BLOCK] is True


def test_control_a_block_naming_the_dirty_file_owes_nothing_more() -> None:
    repo, path = generated.repo_name(), file()
    assert verdict(stop(done(), listing(path)), {repo: {path}}, {repo: [path]}, {})[gate.MISSING_BLOCK] is False


def test_must_read_a_block_naming_a_clean_file_as_stale() -> None:
    repo, path, clean = generated.repo_name(), file(), file()
    found = verdict(stop(done(), listing(path, clean)), {repo: {path, clean}}, {repo: [path]}, {})
    assert (found[gate.MISSING_BLOCK], found[gate.STALE_FILES]) == (True, {repo: [clean]})


def test_must_owe_nothing_for_a_write_that_landed() -> None:
    repo, path = generated.repo_name(), file()
    assert verdict(done(), {repo: {path}}, {repo: [path]}, {repo: {path}})[gate.MISSING_BLOCK] is False


def test_must_describe_a_landed_write_in_the_readings() -> None:
    repo, path = generated.repo_name(), file()
    described = picks.second(gate.commit_block_verdict(done(), {repo: {path}}, {repo: [path]}, {repo: {path}}, {}))
    assert gate.LANDED_READING + gate.KEY_VALUE.format(repo, path) in described


def test_must_name_a_repo_git_could_not_read_as_unjudged() -> None:
    repo = generated.repo_name()
    described = picks.second(gate.commit_block_verdict(done(), {repo: {file()}}, {}, {}, {}))
    assert described == [gate.UNJUDGED_READING + repo]


def test_must_describe_owed_files_by_repo_in_order() -> None:
    repo, first, second = generated.repo_name(), file(), file()
    pair = gate.KEY_VALUE.format(repo, gate.READING_PATHS.join(sorted((first, second))))
    assert gate.commit_block_readings({repo: [second, first]}, {}, {}, []) == [gate.OWED_READING + pair]


def phase(text: str, paths: dict[str, set[str]]) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        facts={gate.ASSISTANT_TEXT: text}, carved_out=False, trailer=False, misstated=False, session_paths=paths
    )


def test_control_a_stop_with_no_done_line_reads_no_git_and_owes_nothing() -> None:
    found = gate.commit_block_state(phase(generated.text(), {generated.repo_name(): {file()}}))
    assert found[gate.MISSING_BLOCK] is False


def test_control_a_session_that_wrote_nothing_reads_no_git_and_owes_nothing() -> None:
    assert gate.commit_block_state(phase(done(), {}))[gate.MISSING_BLOCK] is False
