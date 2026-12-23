import ast
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from harness.shared import harness_root, workspace_names

GATE_MANIFEST = "gate.steps.psd1"
ENTRY_PACKAGE = "harness.entries"
RE_STEP_ENTRY = re.compile(re.escape(ENTRY_PACKAGE) + r"\.\w+")
TEST_TREES = (os.path.basename(harness_root.TESTS), os.path.basename(harness_root.INTEGRATION))
FILE_VARIABLE = "__file__"
PACKAGE_INIT = "__init__"
MODULE_SEPARATOR = "."
ROOT_PACKAGE, _, ROOT_NAME = harness_root.__name__.rpartition(MODULE_SEPARATOR)
LAST = -1
MARKDOWN_READ = (
    "{path}:{line}: joins the repository's own root with a markdown file; a test or a gate step judges code and "
    "configuration, never a document"
)
NO_MANIFEST = "{manifest} is not under the tree, so the markdown-read rule judged no gate step"
NO_STEP_ENTRY = "{manifest} names no {package} module, so the markdown-read rule judged no gate step"
CONTROL = "control: the markdown-read rule found {found} in the planted reader, not {expected}"

PLANTED_NAMES_MODULE = "planted_names"
PLANTED_READER_PATH = os.path.join(TEST_TREES[0], "test_planted" + workspace_names.PYTHON_SUFFIX)
PLANTED_ROOT = "{root_attribute} = {file}\n"
PLANTED_NAMES = "{doc} = {doc_value!r}\n{data} = {data_value!r}\n"
PLANTED_READER = (
    "from {package} import {root}, {names}\n"
    "{home} = {root}.{root_attribute}\n"
    "{found} = os.path.join({home}, {names}.{doc})\n"
    "{kept} = os.path.join({home}, {names}.{data})\n"
    "{fixture} = os.path.join({other}(), {names}.{doc})\n"
    "{literal} = os.path.join({root}.{root_attribute}, {literal_doc!r})\n"
)
PLANTED_FOUND_LINES = (3, 6)
PLANTED_FROM_PATH = os.path.join(TEST_TREES[LAST], "test_planted_from" + workspace_names.PYTHON_SUFFIX)
PLANTED_FROM_READER = (
    "from {root_module} import {root_attribute}\n"
    "from {names_module} import {doc}\n"
    "{found} = os.path.join({root_attribute}, {doc})\n"
)
PLANTED_FROM_LINE = 3
PLANTED_FIELDS = {
    "doc": "DOC",
    "doc_value": "PLANTED" + workspace_names.MARKDOWN_SUFFIX,
    "data": "DATA",
    "data_value": "planted.json",
    "home": "HOME",
    "root_attribute": "ROOT",
    "found": "FOUND",
    "kept": "KEPT",
    "fixture": "FIXTURE",
    "other": "folder",
    "literal": "LITERAL",
    "literal_doc": workspace_names.SKILL_MD,
}

type Texts = Mapping[str, str]
type Seen = set[tuple[str, str]]


@dataclass
class Scope:
    bindings: dict[str, list[ast.expr]] = field(default_factory=dict)
    modules: dict[str, str] = field(default_factory=dict)
    imported: dict[str, tuple[str, str]] = field(default_factory=dict)


def module_name(relative: str) -> str:
    parts = os.path.normpath(relative).removesuffix(workspace_names.PYTHON_SUFFIX).split(os.sep)
    if parts[LAST] == PACKAGE_INIT:
        parts = parts[:LAST]
    return MODULE_SEPARATOR.join(parts)


def module_path(dotted: str) -> str:
    return os.path.join(*dotted.split(MODULE_SEPARATOR)) + workspace_names.PYTHON_SUFFIX


def is_markdown(value: object) -> bool:
    return isinstance(value, str) and value.lower().endswith(workspace_names.MARKDOWN_SUFFIX)


class Tree:
    def __init__(self, texts: Texts) -> None:
        self.texts = texts
        self.paths = {module_name(relative): relative for relative in texts}
        self.parsed: dict[str, ast.Module] = {}
        self.scopes: dict[str, Scope] = {}

    def syntax_tree(self, module: str) -> ast.Module:
        if module not in self.parsed:
            self.parsed[module] = ast.parse(self.texts[self.paths[module]])
        return self.parsed[module]

    def scope(self, module: str) -> Scope:
        if module not in self.scopes:
            self.scopes[module] = self.scope_of(self.syntax_tree(module))
        return self.scopes[module]

    def scope_of(self, tree: ast.Module) -> Scope:
        found = Scope()
        for node in ast.walk(tree):
            match node:
                case ast.Assign(targets=[ast.Name(id=name)], value=value):
                    found.bindings.setdefault(name, []).append(value)
                case ast.Import(names=aliases):
                    for alias in aliases:
                        found.modules[alias.asname or alias.name] = alias.name
                case ast.ImportFrom(module=str(package), names=aliases) if package:
                    for alias in aliases:
                        self.bind_import(found, package, alias)
        return found

    def bind_import(self, found: Scope, package: str, alias: ast.alias) -> None:
        dotted = package + MODULE_SEPARATOR + alias.name
        if dotted in self.paths or dotted == harness_root.__name__:
            found.modules[alias.asname or alias.name] = dotted
        else:
            found.imported[alias.asname or alias.name] = (package, alias.name)

    def tree_module(self, module: str | None) -> str | None:
        return module if module is not None and module in self.paths else None

    def attribute_module(self, node: ast.Attribute, module: str) -> str | None:
        return self.scope(module).modules.get(node.value.id) if isinstance(node.value, ast.Name) else None

    def root_derived(self, node: ast.expr, module: str, seen: Seen) -> bool:
        if isinstance(node, ast.Name):
            return self.root_name(node.id, module, seen)
        if isinstance(node, ast.Attribute):
            named = self.attribute_module(node, module)
            if named == harness_root.__name__:
                return True
            source = self.tree_module(named)
            if source is not None:
                return self.root_name(node.attr, source, seen)
        return any(self.root_derived(child, module, seen) for child in expressions(node))

    def root_name(self, name: str, module: str, seen: Seen) -> bool:
        if name == FILE_VARIABLE:
            return True
        if (module, name) in seen:
            return False
        seen.add((module, name))
        scope = self.scope(module)
        if name in scope.imported:
            source, imported = scope.imported[name]
            if source == harness_root.__name__:
                return True
            tree_source = self.tree_module(source)
            return tree_source is not None and self.root_name(imported, tree_source, seen)
        return any(self.root_derived(value, module, seen) for value in scope.bindings.get(name, []))

    def markdown(self, node: ast.expr, module: str, seen: Seen) -> bool:
        if isinstance(node, ast.Constant):
            return is_markdown(node.value)
        if isinstance(node, (ast.Tuple, ast.List)):
            return bool(node.elts) and self.markdown(node.elts[LAST], module, seen)
        if isinstance(node, ast.Starred):
            return self.markdown(node.value, module, seen)
        if isinstance(node, ast.JoinedStr):
            return bool(node.values) and self.markdown(node.values[LAST], module, seen)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.markdown(node.right, module, seen)
        if isinstance(node, ast.Name):
            return self.markdown_name(node.id, module, seen)
        if isinstance(node, ast.Attribute):
            source = self.tree_module(self.attribute_module(node, module))
            return source is not None and self.markdown_name(node.attr, source, seen)
        return False

    def markdown_name(self, name: str, module: str, seen: Seen) -> bool:
        if (module, name) in seen:
            return False
        seen.add((module, name))
        scope = self.scope(module)
        if name in scope.imported:
            source, imported = scope.imported[name]
            tree_source = self.tree_module(source)
            return tree_source is not None and self.markdown_name(imported, tree_source, seen)
        return any(self.markdown(value, module, seen) for value in scope.bindings.get(name, []))

    def joins(self, node: ast.AST, module: str) -> bool:
        parts = path_parts(node)
        roots = {index for index, part in enumerate(parts) if self.root_derived(part, module, set())}
        docs = {index for index, part in enumerate(parts) if self.markdown(part, module, set())}
        return any(root != doc for root in roots for doc in docs)

    def reads(self, module: str) -> list[int]:
        return sorted(
            {
                node.lineno
                for node in ast.walk(self.syntax_tree(module))
                if isinstance(node, (ast.Call, ast.BinOp)) and self.joins(node, module)
            }
        )

    def step_modules(self, entries: Iterable[str]) -> set[str]:
        direct = {entry for entry in entries if entry in self.paths}
        imported = {named for entry in direct for named in self.scope(entry).modules.values() if named in self.paths}
        return direct | imported


def expressions(node: ast.AST) -> list[ast.expr]:
    return [child for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr)]


def path_parts(node: ast.AST) -> list[ast.expr]:
    if isinstance(node, ast.Call):
        receiver = [node.func.value] if isinstance(node.func, ast.Attribute) else []
        return receiver + list(node.args) + [keyword.value for keyword in node.keywords]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return [node.left, node.right]
    return []


def in_test_tree(relative: str) -> bool:
    top, _, _ = os.path.normpath(relative).partition(os.sep)
    return top in TEST_TREES


def step_entries(manifest: str) -> list[str]:
    return RE_STEP_ENTRY.findall(manifest)


def markdown_reads(texts: Texts, manifest: str | None) -> list[str]:
    if manifest is None:
        return [NO_MANIFEST.format(manifest=GATE_MANIFEST)]
    entries = step_entries(manifest)
    if not entries:
        return [NO_STEP_ENTRY.format(manifest=GATE_MANIFEST, package=ENTRY_PACKAGE)]
    tree = Tree(texts)
    judged = {module_name(relative) for relative in texts if in_test_tree(relative)} | tree.step_modules(entries)
    return [
        MARKDOWN_READ.format(path=tree.paths[module], line=line)
        for module in sorted(judged)
        for line in tree.reads(module)
    ]


def planted_texts() -> dict[str, str]:
    names = os.path.join(*ROOT_PACKAGE.split(MODULE_SEPARATOR), PLANTED_NAMES_MODULE + workspace_names.PYTHON_SUFFIX)
    reader = PLANTED_READER.format(package=ROOT_PACKAGE, root=ROOT_NAME, names=PLANTED_NAMES_MODULE, **PLANTED_FIELDS)
    from_reader = PLANTED_FROM_READER.format(
        root_module=harness_root.__name__, names_module=module_name(names), **PLANTED_FIELDS
    )
    return {
        module_path(harness_root.__name__): PLANTED_ROOT.format(file=FILE_VARIABLE, **PLANTED_FIELDS),
        names: PLANTED_NAMES.format(**PLANTED_FIELDS),
        PLANTED_READER_PATH: reader,
        PLANTED_FROM_PATH: from_reader,
    }


def planted_reads() -> list[str]:
    found = [MARKDOWN_READ.format(path=PLANTED_FROM_PATH, line=PLANTED_FROM_LINE)]
    return found + [MARKDOWN_READ.format(path=PLANTED_READER_PATH, line=line) for line in PLANTED_FOUND_LINES]


def control_problems() -> list[str]:
    expected = planted_reads()
    found = markdown_reads(planted_texts(), ENTRY_PACKAGE + MODULE_SEPARATOR + PLANTED_NAMES_MODULE)
    return [] if found == expected else [CONTROL.format(found=found, expected=expected)]
