import ast
import itertools
import os

from harness.hooks import hook_exit_reach
from harness.shared import markdown_read_lint as lint
from harness.shared import workspace_names
from harness.testing import generated
from tests.words import word

STEP_PACKAGE = lint.ENTRY_PACKAGE.split(lint.MODULE_SEPARATOR)


def module_file(*parts: str) -> str:
    return os.path.join(*parts) + workspace_names.PYTHON_SUFFIX


def entry(name: str) -> str:
    return lint.MODULE_SEPARATOR.join((lint.ENTRY_PACKAGE, name))


def importing(package: str, name: str) -> str:
    return ast.unparse(
        ast.ImportFrom(module=package, names=[ast.alias(name=name)], level=hook_exit_reach.ABSOLUTE_IMPORT)
    )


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


class CountingTree(lint.Tree):
    def __init__(self, texts: dict[str, str]) -> None:
        super().__init__(texts)
        self.lookups: list[str] = []

    def scope(self, module: str) -> lint.Scope:
        self.lookups.append(module)
        return super().scope(module)


def diamond(names: list[str]) -> str:
    return "".join(f"{name} = ({below}, {below})\n" for name, below in itertools.pairwise(names))


def test_must_look_up_each_name_of_a_diamond_of_bindings_once() -> None:
    names, module = [word() for _ in range(generated.count())], word()
    tree = CountingTree({module_file(module): diamond(names)})
    tree.root_derived(ast.Name(id=next(iter(names))), module, set())
    assert len(tree.lookups) == len(names)


def test_must_report_a_tree_with_no_manifest() -> None:
    assert lint.markdown_reads(lint.planted_texts(), None) == [lint.NO_MANIFEST.format(manifest=lint.GATE_MANIFEST)]
