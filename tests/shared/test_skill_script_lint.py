import os

from harness.shared import skill_script_lint as lint
from harness.shared import text_lines, workspace_names
from tests.fakes import FakeFiles
from tests.words import folder, line, word


def script(root: str, suffix: str, text: str) -> tuple[FakeFiles, str]:
    files = FakeFiles()
    path = os.path.join(root, word(), word() + suffix)
    files.write_text(path, text)
    return files, path


def test_must_report_a_python_script_reading_its_own_path_unresolved() -> None:
    root = folder(word())
    files, path = script(root, workspace_names.PYTHON_SUFFIX, line(word(), lint.PYTHON_ANCHOR))
    expected = lint.UNRESOLVED_ANCHOR.format(
        path=path, line=text_lines.FIRST_LINE, anchor=lint.PYTHON_ANCHOR, resolved=lint.PYTHON_RESOLVED
    )
    assert lint.problems(root, files) == [expected]


def test_control_a_python_script_resolving_its_own_path_is_no_problem() -> None:
    root = folder(word())
    files, _ = script(root, workspace_names.PYTHON_SUFFIX, line(word(), lint.PYTHON_RESOLVED))
    assert lint.problems(root, files) == []


def test_must_report_a_powershell_script_reading_its_own_folder_unresolved() -> None:
    root = folder(word())
    body = [word(), line(word(), lint.POWERSHELL_ANCHOR)]
    files, path = script(root, workspace_names.POWERSHELL_SUFFIX, "\n".join(body))
    expected = lint.UNRESOLVED_ANCHOR.format(
        path=path, line=len(body), anchor=lint.POWERSHELL_ANCHOR, resolved=lint.POWERSHELL_RESOLVED
    )
    assert lint.problems(root, files) == [expected]


def test_control_a_powershell_script_resolving_its_folder_is_no_problem() -> None:
    root = folder(word())
    files, _ = script(root, workspace_names.POWERSHELL_SUFFIX, line(lint.POWERSHELL_RESOLVED, lint.POWERSHELL_ANCHOR))
    assert lint.problems(root, files) == []


def test_control_a_file_of_another_kind_is_never_judged() -> None:
    root = folder(word())
    files, _ = script(root, workspace_names.PYTHON_SUFFIX, word())
    files.write_text(os.path.join(root, word() + "." + word()), lint.PYTHON_ANCHOR)
    assert lint.problems(root, files) == []


def test_must_report_judging_nothing() -> None:
    root = folder(word())
    assert lint.problems(root, FakeFiles()) == [lint.NO_SCRIPTS.format(root=root)]
