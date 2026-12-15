import ast
import os

from harness.shared import markdown_read_lint as lint
from harness.shared import workspace_names
from tests.words import word

STEP_PACKAGE = lint.ENTRY_PACKAGE.split(lint.MODULE_SEPARATOR)


def module_file(*parts: str) -> str:
    return os.path.join(*parts) + workspace_names.PYTHON_SUFFIX


def entry(name: str) -> str:
    return lint.MODULE_SEPARATOR.join((lint.ENTRY_PACKAGE, name))


def importing(package: str, name: str) -> str:
    return ast.unparse(ast.ImportFrom(module=package, names=[ast.alias(name=name)], level=0))


def moved(texts: dict[str, str], target: str) -> dict[str, str]:
    reader = texts.pop(lint.PLANTED_READER_PATH)
    texts.pop(lint.PLANTED_FROM_PATH)
    texts[target] = reader
    return texts


def found_in(target: str) -> list[str]:
    return [lint.MARKDOWN_READ.format(path=target, line=line) for line in lint.PLANTED_FOUND_LINES]


def test_control_the_planted_readers_report_exactly_their_markdown_joins() -> None:
    assert lint.control_problems() == []


def test_must_judge_a_step_entry_itself() -> None:
    name = word()
    target = module_file(*STEP_PACKAGE, name)
    assert lint.markdown_reads(moved(lint.planted_texts(), target), entry(name)) == found_in(target)


def test_must_judge_a_module_a_step_entry_imports() -> None:
    name, package, module = word(), word(), word()
    target = module_file(package, module)
    texts = moved(lint.planted_texts(), target)
    texts[module_file(*STEP_PACKAGE, name)] = importing(package, module)
    assert lint.markdown_reads(texts, entry(name)) == found_in(target)


def test_control_a_module_no_step_reaches_is_not_judged() -> None:
    target = module_file(word(), word())
    assert lint.markdown_reads(moved(lint.planted_texts(), target), entry(word())) == []


def test_must_report_a_manifest_naming_no_step_entry() -> None:
    assert lint.markdown_reads(lint.planted_texts(), word()) == [
        lint.NO_STEP_ENTRY.format(manifest=lint.GATE_MANIFEST, package=lint.ENTRY_PACKAGE)
    ]


def test_must_report_a_tree_with_no_manifest() -> None:
    assert lint.markdown_reads(lint.planted_texts(), None) == [lint.NO_MANIFEST.format(manifest=lint.GATE_MANIFEST)]
