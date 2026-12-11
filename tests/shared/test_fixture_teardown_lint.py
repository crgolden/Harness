import os

from harness.shared import fixture_teardown_lint as lint
from harness.shared import pytest_args, text_lines, workspace_names
from tests.fakes import FakeFiles
from tests.words import folder, line, word

POWERSHELL_TEARDOWN = line(lint.REMOVE_ITEM, word(), lint.RECURSE, lint.ERROR_ACTION, lint.SILENTLY_CONTINUE)
PYTHON_TEARDOWN = lint.RMTREE + "(" + word() + ", " + lint.IGNORE_ERRORS + "=" + lint.TRUE + ")"


def harness_file(root: str, name: str, text: str, files: FakeFiles | None = None) -> tuple[FakeFiles, str]:
    files = files or FakeFiles()
    path = os.path.join(root, word(), name)
    files.write_text(path, text)
    return files, path


def python_harness() -> str:
    return pytest_args.TEST_PREFIX + word() + workspace_names.PYTHON_SUFFIX


def powershell_harness() -> str:
    return lint.POWERSHELL_HARNESS_PREFIX + word() + workspace_names.POWERSHELL_SUFFIX


def test_must_report_a_python_harness_deleting_its_tree_silently() -> None:
    root = folder(word())
    body = [word(), PYTHON_TEARDOWN]
    files, path = harness_file(root, python_harness(), "\n".join(body))
    expected = lint.SILENT_TEARDOWN.format(path=path, line=len(body), text=PYTHON_TEARDOWN)
    assert lint.problems([root], files) == [expected]


def test_must_report_a_powershell_harness_deleting_its_tree_silently() -> None:
    root = folder(word())
    files, path = harness_file(root, powershell_harness(), POWERSHELL_TEARDOWN)
    expected = lint.SILENT_TEARDOWN.format(path=path, line=text_lines.FIRST_LINE, text=POWERSHELL_TEARDOWN)
    assert lint.problems([root], files) == [expected]


def test_must_judge_a_file_carrying_a_step_marker_whatever_its_name() -> None:
    root = folder(word())
    name = word() + workspace_names.PYTHON_SUFFIX
    body = [line(lint.COMMENT_MARK, lint.STEP_MARKER, word()), PYTHON_TEARDOWN]
    files, path = harness_file(root, name, "\n".join(body))
    assert lint.problems([root], files) == [
        lint.SILENT_TEARDOWN.format(path=path, line=len(body), text=PYTHON_TEARDOWN)
    ]


def test_control_a_step_marker_past_the_head_makes_no_harness() -> None:
    root = folder(word())
    head = "\n".join(word() for _ in range(lint.MARKER_LINES))
    files, _ = harness_file(
        root, word() + workspace_names.PYTHON_SUFFIX, head + "\n" + lint.STEP_MARKER + "\n" + PYTHON_TEARDOWN
    )
    harness_file(root, python_harness(), word(), files)
    assert lint.problems([root], files) == []


def test_control_a_script_that_is_no_harness_is_not_judged() -> None:
    root = folder(word())
    files, _ = harness_file(root, word() + workspace_names.POWERSHELL_SUFFIX, POWERSHELL_TEARDOWN)
    harness_file(root, python_harness(), word(), files)
    assert lint.problems([root], files) == []


def test_control_a_commented_out_delete_is_not_reported() -> None:
    root = folder(word())
    files, _ = harness_file(root, python_harness(), line(lint.COMMENT_MARK, PYTHON_TEARDOWN))
    assert lint.problems([root], files) == []


def test_control_a_delete_that_does_not_recurse_is_not_reported() -> None:
    root = folder(word())
    text = line(lint.REMOVE_ITEM, word(), lint.ERROR_ACTION, lint.SILENTLY_CONTINUE)
    files, _ = harness_file(root, powershell_harness(), text)
    assert lint.problems([root], files) == []


def test_control_a_loud_tree_delete_is_not_reported() -> None:
    root = folder(word())
    files, _ = harness_file(root, python_harness(), lint.RMTREE + "(" + word() + ")")
    assert lint.problems([root], files) == []


def test_must_judge_every_root_handed_in() -> None:
    first, second = folder(word()), folder(word())
    files, _ = harness_file(first, python_harness(), word())
    _, path = harness_file(second, python_harness(), PYTHON_TEARDOWN, files)
    assert lint.problems([first, second], files) == [
        lint.SILENT_TEARDOWN.format(path=path, line=text_lines.FIRST_LINE, text=PYTHON_TEARDOWN)
    ]


def test_must_report_judging_nothing() -> None:
    roots = [folder(word())]
    assert lint.problems(roots, FakeFiles()) == [lint.NO_HARNESS.format(roots=roots)]
