import os

import pytest

from harness.shared import text_lines, workspace_names
from harness.skills.hook_status import hook_status
from harness.skills.hook_status import hook_status_data_lint as lint
from harness.testing import generated
from tests.fakes import FakeFiles

STOP, SESSION_START = lint.REQUIRED_EVENTS
WILDCARD = "*"


def folder() -> str:
    return os.path.join(generated.lowercase_token(), generated.lowercase_token())


def row(event: str, module: str) -> dict[str, str]:
    return {lint.EVENT_FIELD: event, lint.MODULE_FIELD: module}


def module_name() -> str:
    return generated.file_name(workspace_names.PYTHON_SUFFIX)


def dotted(name: str) -> str:
    return lint.MODULE_SEPARATOR.join((generated.lowercase_token(), generated.lowercase_token(), name))


def complete(files: FakeFiles, where: str, gate: str) -> list[dict[str, str]]:
    files.write_text(os.path.join(where, gate + workspace_names.PYTHON_SUFFIX), generated.text())
    return [row(STOP, gate + workspace_names.PYTHON_SUFFIX), row(SESSION_START, gate + workspace_names.PYTHON_SUFFIX)]


def chart(title: str) -> tuple[str, str]:
    return title, lint.FLOWCHART + generated.text()


def charts() -> list[tuple[str, str]]:
    return [chart(title) for title in hook_status.DIAGRAM_TITLES]


def linking_doc() -> str:
    return text_lines.LINE_END.join(lint.DIAGRAM_LINK.format(name) for _, name in hook_status.DIAGRAMS)


def test_must_name_each_needle_the_haystack_lacks_with_what_lacks_it() -> None:
    what, needle = generated.text(), generated.lowercase_token()
    assert lint.missing(generated.text(), [needle], what) == [lint.MISSING.format(what=what, needle=needle)]


def test_control_a_needle_the_haystack_holds_is_not_missing() -> None:
    needle = generated.lowercase_token()
    assert lint.missing(generated.text() + needle, [needle], generated.text()) == []


def test_must_name_a_dotted_module_by_its_last_segment_as_a_file() -> None:
    name = generated.lowercase_token()
    assert lint.module_file(dotted(name)) == name + workspace_names.PYTHON_SUFFIX


def test_control_an_undotted_module_is_its_own_file() -> None:
    name = generated.lowercase_token()
    assert lint.module_file(name) == name + workspace_names.PYTHON_SUFFIX


def test_must_list_a_launcher_a_check_and_an_invoked_hook_sorted() -> None:
    launcher = lint.LAUNCHER_PREFIX + module_name()
    check = generated.lowercase_token() + lint.CHECK_SUFFIX
    invoked = lint.HOOK_PREFIX + module_name()
    assert lint.hook_modules([invoked, check, launcher]) == sorted([invoked, check, launcher])


def test_control_a_plain_module_is_no_hook() -> None:
    assert lint.hook_modules([module_name()]) == []


def test_control_a_hook_prefix_on_a_file_that_is_no_python_is_no_hook() -> None:
    assert lint.hook_modules([lint.HOOK_PREFIX + generated.file_name(workspace_names.POWERSHELL_SUFFIX)]) == []


def test_must_read_every_script_a_module_cell_names_across_arrows_and_code_marks() -> None:
    first, second = module_name(), generated.file_name(workspace_names.POWERSHELL_SUFFIX)
    cell = lint.CODE_MARK + first + lint.CODE_MARK + lint.ARROW + second + lint.SPACE + generated.lowercase_token()
    assert lint.table_parts([row(generated.lowercase_token(), cell)]) == sorted([first, second])


def test_control_a_table_naming_every_gate_and_hook_has_no_problem() -> None:
    files, where, gate = FakeFiles(), folder(), generated.lowercase_token()
    rows = complete(files, where, gate)
    assert lint.table_problems(rows, [dotted(gate)], [gate + workspace_names.PYTHON_SUFFIX], [where], files) == []


def test_must_name_a_dispatcher_check_the_table_lacks_by_its_file() -> None:
    files, where, absent = FakeFiles(), folder(), generated.lowercase_token()
    rows = complete(files, where, generated.lowercase_token())
    assert lint.table_problems(rows, [dotted(absent)], [], [where], files) == [
        lint.MISSING.format(what=lint.NO_DISPATCHER_CHECK, needle=absent + workspace_names.PYTHON_SUFFIX)
    ]


def test_must_name_a_hook_module_the_table_lacks() -> None:
    files, where, absent = FakeFiles(), folder(), module_name()
    rows = complete(files, where, generated.lowercase_token())
    assert lint.table_problems(rows, [], [absent], [where], files) == [
        lint.MISSING.format(what=lint.NO_HOOK, needle=absent)
    ]


def test_must_name_a_module_the_table_names_that_is_gone() -> None:
    files, where, gone = FakeFiles(), folder(), module_name()
    rows = [*complete(files, where, generated.lowercase_token()), row(generated.lowercase_token(), gone)]
    assert lint.table_problems(rows, [], [], [where], files) == [lint.GONE_MODULE.format(part=gone)]


def test_control_a_module_in_any_hook_folder_is_present() -> None:
    files, first, second = FakeFiles(), folder(), folder()
    rows = complete(files, second, generated.lowercase_token())
    assert lint.table_problems(rows, [], [], [first, second], files) == []


def harness_row(*parts: str) -> dict[str, str]:
    return {
        lint.HARNESS_FIELD: (lint.LIST_SEPARATOR + lint.SPACE).join(
            lint.CODE_MARK + part + lint.CODE_MARK for part in parts
        )
    }


def test_must_name_a_harness_file_no_test_file_matches() -> None:
    gone = module_name()
    assert lint.harness_problems([harness_row(gone)], [module_name()]) == [lint.GONE_TEST.format(part=gone)]


def test_control_a_pattern_and_a_folder_named_file_matching_test_files_are_no_problem() -> None:
    prefix, named = generated.lowercase_token(), module_name()
    pattern = prefix + WILDCARD + workspace_names.PYTHON_SUFFIX
    rows = [harness_row(pattern, os.path.join(generated.lowercase_token(), named))]
    assert lint.harness_problems(rows, [named, prefix + module_name()]) == []


def test_must_name_a_missing_stop_row() -> None:
    files, where, gate = FakeFiles(), folder(), generated.lowercase_token()
    _, start_row = complete(files, where, gate)
    rows = [start_row]
    assert lint.table_problems(rows, [], [], [where], files) == [lint.NO_EVENT_ROW.format(event=STOP)]


def test_must_name_a_missing_session_start_row() -> None:
    files, where, gate = FakeFiles(), folder(), generated.lowercase_token()
    stop_row, _ = complete(files, where, gate)
    rows = [stop_row]
    assert lint.table_problems(rows, [], [], [where], files) == [lint.NO_EVENT_ROW.format(event=SESSION_START)]


def test_must_name_a_gate_label_no_signature_carries() -> None:
    label = generated.text()
    assert lint.signature_problems([label], []) == [
        lint.UNSIGNED_GATE.format(label=label, size=hook_status.SIGNATURE_MIN_CHARS)
    ]


def test_control_a_signed_gate_label_is_no_problem() -> None:
    label = generated.text()
    assert lint.signature_problems([label], [(label, generated.text())]) == []


def test_control_every_flowchart_top_down_and_linked_is_no_problem() -> None:
    assert lint.doc_problems(linking_doc(), charts()) == []


@pytest.mark.parametrize("diagram_title", hook_status.DIAGRAM_TITLES)
def test_must_name_a_flowchart_that_is_not_top_down(diagram_title: str) -> None:
    title = diagram_title
    found = [*charts(), (title, generated.text())]
    assert lint.doc_problems(linking_doc(), found) == [lint.NOT_TOP_DOWN.format(title=title)]


@pytest.mark.parametrize("diagram", hook_status.DIAGRAMS)
def test_must_name_a_flowchart_the_doc_does_not_link(diagram: tuple[str, ...]) -> None:
    title, name = diagram
    link = lint.DIAGRAM_LINK.format(name)
    assert lint.doc_problems(linking_doc().replace(link, ""), charts()) == [
        lint.UNLINKED_DIAGRAM.format(title=title, link=link)
    ]
