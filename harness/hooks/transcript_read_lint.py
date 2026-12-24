import ast
import dataclasses
import os
from collections.abc import Iterable, Iterator, Sequence
from typing import Protocol

from harness.shared import allowed_paths, claude_code_protocol, harness_root, workspace_names

HARNESS = os.path.basename(harness_root.PACKAGE)
PACKAGE_NAME = os.path.basename(harness_root.TRANSCRIPTS)
HANDLER_PACKAGE_IMPORT = HARNESS + "." + PACKAGE_NAME
TESTS_FOLDER = os.path.basename(harness_root.TESTS)
INTEGRATION_FOLDER = os.path.basename(harness_root.INTEGRATION)
SKILLS_FOLDER = os.path.basename(harness_root.SKILLS)
QUERY_CALL = "Query"
STORE_TYPES = (QUERY_CALL, "Boundary")
MARK_BASES = (int.__name__, str.__name__, tuple.__name__)
NAMES_JOIN = ", "
MARK_BASE_LIST = NAMES_JOIN.join(MARK_BASES)
PRIVATE_MARK = "_"
MODULE_SCOPE = "<module>"
BOUND_PARAMETERS = ("self", "cls")
INIT = "__init__"
QUERY_TYPES = "types"
BOOKKEEPING_NAMES = tuple(
    sorted(
        name
        for name, value in vars(claude_code_protocol).items()
        if isinstance(value, str) and value in claude_code_protocol.BOOKKEEPING_TYPES
    )
)
SLASH = "/"
AT = "{module}:{line}"
UNLISTED_READER = (
    "{reader} reads or writes a session transcript outside "
    + HANDLER_PACKAGE_IMPORT
    + ": ask its transcript handler the question it needs answered, so every transcript read stays in one place"
)
HANDLER_REACH = (
    "{at} builds the transcript store's {names} outside the handler: ask the transcript handler in "
    + HANDLER_PACKAGE_IMPORT
    + " a question instead, so every transcript read stays in one place"
)
MINTED_MARK = (
    "{at} builds a {handler}.{names} outside the handler: a place in a transcript comes only from one of its "
    "questions, so nothing outside the handler sizes a transcript or does arithmetic on its bytes"
)
COMPUTED_MARK = (
    "{at} hands {handler}.{names} a value it computed: a persisted mark is read back as it was written, so nothing "
    "outside the handler does arithmetic on a place in a transcript"
)
OFF_SURFACE = (
    "{at} reaches {handler}.{name}, which is no top-level definition of the handler without a leading underscore: "
    "ask one of its public questions, or test the handler's own parts in the handler's own tests"
)
ESCAPED = (
    "{at} hands the transcript handler on as a value, where no rule can hold its reaches to its public names: "
    "ask its public questions by name"
)
BOOKKEEPING_QUERY = (
    "{at} asks the store for a bookkeeping type ({names}), whose lines are Claude Code's own file bookkeeping and "
    "never part of the session's conversation: ask for the conversation's rows"
)
PART_IMPORT = (
    "{at} imports "
    + HANDLER_PACKAGE_IMPORT
    + ".{name}, a part of the transcript handler: ask the handler instead, or test the part under the handler's "
    "own tests"
)
PACKAGE_IMPORT = (
    "{at} imports "
    + HANDLER_PACKAGE_IMPORT
    + " whole, which reaches every part of the transcript handler: import the handler module instead"
)
RELAYED = (
    "{at} reaches {name} of the transcript handler through another module: import the handler from "
    + HANDLER_PACKAGE_IMPORT
    + " itself and ask it"
)
NAMED_BY_STRING = (
    "{at} names {name} in a string, which loads the transcript handler past every import rule: import the handler "
    "from " + HANDLER_PACKAGE_IMPORT + " and ask it"
)
NO_SOURCES = "no module was found under {root}, so the transcript handler's rules judged nothing"
HANDLER_ROOTS = (
    "{package} holds {count} modules no other module of it imports ({roots}): the transcript handler is the one "
    "module the package's other parts serve, so keep exactly one"
)
NO_MARKS = (
    "the transcript handler {handler} defines no public mark type (a class built on {bases}), so the minted-mark "
    "rule judges nothing"
)
NO_MARK_READERS = (
    "the transcript handler {handler} has no public question that reads a persisted value back as a mark (one "
    "returning a mark and taking no port), so the computed-mark rule judges nothing"
)
BUILT_HANDLE = (
    "{at} builds a {handle}.{kind} outside the transcript handler: a handle comes only from a public function of "
    "{handle} or a question of the handler, so nothing outside them names a transcript by its path"
)
OPENED_HANDLE = (
    "{at} reads {name}, a private field of a {handle} class, outside the transcript handler: ask the handler the "
    "question instead, so nothing outside it holds a transcript path"
)
SPELLED_TEXT = (
    "{at} spells {text!r}, a private value of {handle}: a hook payload's transcript is read only through {handle}, "
    "so nothing outside it names the key that carries it"
)
NO_HANDLE_FIELDS = (
    "the handle module {handle} gives its classes no private field, so the opened-handle rule judges nothing"
)
NO_HANDLE_TEXTS = "the handle module {handle} holds no private text constant, so the spelled-text rule judges nothing"
HANDLE_PARTS = (
    "the transcript handler {handler} takes its transcript first as a class of {count} sibling modules importing no "
    "other part ({parts}): keep exactly one handle module, the only part besides the handler that other code imports"
)
PLANTED_STEM = "planted"
PLANTED_MODULE = PLANTED_STEM + workspace_names.PYTHON_SUFFIX
HOOKS_PACKAGE = HARNESS + "." + os.path.basename(harness_root.HOOKS)
PLANTED_DOTTED = HOOKS_PACKAGE + "." + PLANTED_STEM
PLANTED_ASKED = "asked"
PLANTED_SERVED = "served"
PLANTED_MARK_KINDS = ("Place", "Order", "Marker")
PLANTED_OTHER_KIND = "Shape"
PLANTED_MARK_READER = "persisted"
PLANTED_SIZER = "sized"
PLANTED_QUESTION_NAME = "tool_calls"
PLANTED_HANDLE = "handed"
PLANTED_HANDLE_KIND = "Handed"
PLANTED_OTHER_HANDLE = "carried"
PLANTED_OTHER_HANDLE_KIND = "Carried"
PLANTED_KIND = "class {kind}({base}):\n    pass\n\n\n"
PLANTED_KINDS = (
    PLANTED_KIND.format(kind=PLANTED_MARK_KINDS[0], base=MARK_BASES[0])
    + PLANTED_KIND.format(kind=PLANTED_MARK_KINDS[1], base=f"{MARK_BASES[2]}[{MARK_BASES[0]}, {MARK_BASES[0]}]")
    + PLANTED_KIND.format(kind=PLANTED_MARK_KINDS[2], base=MARK_BASES[1])
    + PLANTED_KIND.format(kind=PLANTED_OTHER_KIND, base="enum.Enum")
)
PLANTED_QUESTIONS = (
    f"def {PLANTED_MARK_READER}(value) -> {PLANTED_MARK_KINDS[0]} | None:\n"
    f"    return {PLANTED_SERVED}.read(value)\n\n\n"
    f"def {PLANTED_SIZER}(path, *, files) -> {PLANTED_MARK_KINDS[0]}:\n"
    f"    return {PLANTED_MARK_KINDS[0]}(files.size(path))\n\n\n"
    f"def {PLANTED_QUESTION_NAME}(path: {PLANTED_HANDLE}.{PLANTED_HANDLE_KIND}):\n"
    f"    return {PLANTED_SERVED}.calls(path)\n"
)
PLANTED_PART_IMPORT = "from {package} import {part}\n\n\n"
PLANTED_ASKING = PLANTED_PART_IMPORT.format(package=HANDLER_PACKAGE_IMPORT, part=PLANTED_SERVED)
PLANTED_HANDING = PLANTED_PART_IMPORT.format(package=HANDLER_PACKAGE_IMPORT, part=PLANTED_HANDLE)
PLANTED_HANDLER_IMPORT = PLANTED_PART_IMPORT.format(package=HANDLER_PACKAGE_IMPORT, part=PLANTED_ASKED)
PLANTED_SERVED_PART = (PLANTED_SERVED, "def read(value):\n    return value\n")
PLANTED_HIDDEN = "_place"
PLANTED_KEY_TAIL = "_key"
PLANTED_KEY = PLANTED_HANDLE + PLANTED_KEY_TAIL
PLANTED_HANDLE_TEXT = (
    f"_KEY = {PLANTED_KEY!r}\n\n\n"
    f"class {PLANTED_HANDLE_KIND}:\n    {PLANTED_HIDDEN}: str\n\n\n"
    f"def built(value):\n    return {PLANTED_HANDLE_KIND}(value)\n\n\n"
    "def _opened(value):\n    return value\n"
)
PLANTED_ROOT = PLANTED_ASKING + PLANTED_HANDING + PLANTED_KINDS + PLANTED_QUESTIONS
PLANTED_ROOTED = (
    (PLANTED_ASKED, PLANTED_ROOT),
    PLANTED_SERVED_PART,
    (PLANTED_HANDLE, PLANTED_HANDLE_TEXT),
)
PLANTED_LEANING_HANDLE = (
    (PLANTED_ASKED, PLANTED_ROOT),
    PLANTED_SERVED_PART,
    (PLANTED_HANDLE, PLANTED_ASKING + PLANTED_HANDLE_TEXT),
)
PLANTED_TWO_HANDLES = (
    (
        PLANTED_ASKED,
        PLANTED_PART_IMPORT.format(package=HANDLER_PACKAGE_IMPORT, part=PLANTED_OTHER_HANDLE)
        + PLANTED_ROOT
        + f"\n\ndef carried_calls(path: {PLANTED_OTHER_HANDLE}.{PLANTED_OTHER_HANDLE_KIND}):\n    return path\n",
    ),
    PLANTED_SERVED_PART,
    (PLANTED_HANDLE, PLANTED_HANDLE_TEXT),
    (PLANTED_OTHER_HANDLE, f"class {PLANTED_OTHER_HANDLE_KIND}:\n    pass\n"),
)
PLANTED_HANDLE_IMPORTS = (
    PLANTED_HANDING
    + f"import {HANDLER_PACKAGE_IMPORT}.{PLANTED_HANDLE} as handed_module\n"
    + f"from {HANDLER_PACKAGE_IMPORT}.{PLANTED_HANDLE} import {PLANTED_HANDLE_KIND}\n"
)
PLANTED_HANDLE_REACH = PLANTED_HANDING + f"def peek(path):\n    return {PLANTED_HANDLE}._opened(path)\n"
PLANTED_HANDLE_ESCAPE = PLANTED_HANDING + f"HANDED = {PLANTED_HANDLE}\n"
PLANTED_HANDLE_ESCAPE_COUNT = 1
PLANTED_BUILT = (
    PLANTED_HANDING
    + f"from {HANDLER_PACKAGE_IMPORT}.{PLANTED_HANDLE} import {PLANTED_HANDLE_KIND} as Made\n\n\n"
    + f"def make(path, transcript):\n    return {PLANTED_HANDLE}.{PLANTED_HANDLE_KIND}(path), Made(path), "
    + f"transcript.{PLANTED_HIDDEN}, map({PLANTED_HANDLE}.{PLANTED_HANDLE_KIND}, path), "
    + f"map(*[{PLANTED_HANDLE}.{PLANTED_HANDLE_KIND}, path])\n\n\n"
    + f"def keep(path, maker={PLANTED_HANDLE}.{PLANTED_HANDLE_KIND}):\n"
    + f"    for each in ({PLANTED_HANDLE}.{PLANTED_HANDLE_KIND},):\n        pass\n"
    + f"    found = [{PLANTED_HANDLE}.{PLANTED_HANDLE_KIND}] if path "
    + f"else (made := {PLANTED_HANDLE}.{PLANTED_HANDLE_KIND})\n"
    + f"    return path or {PLANTED_HANDLE}.{PLANTED_HANDLE_KIND}\n"
)
PLANTED_BUILT_COUNT = 10
PLANTED_SPELLED = (
    f"def peek(payload):\n    return payload[{PLANTED_KEY!r}], payload.get({PLANTED_HANDLE!r} + {PLANTED_KEY_TAIL!r})\n"
)
PLANTED_SPELLED_COUNT = 2
PLANTED_UNSPELLED = f"def peek(payload):\n    return payload[{PLANTED_HANDLE!r}], payload[{PLANTED_KEY_TAIL!r}]\n"
PLANTED_HANDLE_TYPE = f"{PLANTED_HANDLE}.{PLANTED_HANDLE_KIND}"
PLANTED_ASKED_FOR = (
    PLANTED_HANDING
    + f"Reader = Callable[[{PLANTED_HANDLE_TYPE}], int]\n\n\n"
    + f"def make(path, transcript: {PLANTED_HANDLE_TYPE}) -> list[{PLANTED_HANDLE_TYPE}]:\n"
    + f"    return {PLANTED_HANDLE}.built(path), {PLANTED_HANDLE_KIND}(path), "
    + f"other.{PLANTED_HANDLE_KIND}(path), transcript._other\n"
)
PLANTED_CIRCLE = (
    (PLANTED_ASKED, PLANTED_ASKING),
    (PLANTED_SERVED, PLANTED_HANDLER_IMPORT),
)
PLANTED_TWO_ROOTS = ((PLANTED_ASKED, PLANTED_QUESTIONS), (PLANTED_SERVED, PLANTED_KINDS))
PLANTED_ASKED_MODULE = HANDLER_PACKAGE_IMPORT + "." + PLANTED_ASKED
PLANTED_BOOKKEEPING = "WANTED = store.Query(types=frozenset({protocol.FILE_HISTORY_SNAPSHOT}))\n"
PLANTED_KEPT = "WANTED = store.Query(types=frozenset({protocol.USER}))\n"
PLANTED_REACH = (
    f"def reach(path):\n    return {PLANTED_ASKED}.store.since_stored(path, None,{PLANTED_ASKED}.store.Query())\n"
)
PLANTED_QUESTION = (
    f"def ask(path, adapters):\n    return {PLANTED_ASKED}.{PLANTED_QUESTION_NAME}(path, transcripts=adapters)\n"
)
PLANTED_OFF_SURFACE = PLANTED_HANDLER_IMPORT + f"def ask(path):\n    return {PLANTED_ASKED}.parsed(path)\n"
PLANTED_ALIASED = (
    f"from {HANDLER_PACKAGE_IMPORT} import {PLANTED_ASKED} as handler\n\n\n"
    "def ask(path):\n    return handler.parsed(path)\n"
)
PLANTED_IMPORTED = f"from {PLANTED_ASKED_MODULE} import parsed\n"
PLANTED_ON_SURFACE = (
    PLANTED_HANDLER_IMPORT + f"def ask(path):\n    return {PLANTED_ASKED}.{PLANTED_QUESTION_NAME}(path)\n"
)
PLANTED_SHADOWED = PLANTED_HANDLER_IMPORT + f"def ask({PLANTED_ASKED}):\n    return {PLANTED_ASKED}.parsed\n"
PLANTED_SURFACE = (
    PLANTED_ASKING + "OFFERED_LIMIT = 1\n_KEPT_LIMIT = 2\n\n\n"
    "class Offered:\n    pass\n\n\n"
    f"def {PLANTED_QUESTION_NAME}(path):\n    return _kept(path)\n\n\n"
    "def _kept(path):\n    return path\n"
)
PLANTED_SURFACE_NAMES = frozenset({"OFFERED_LIMIT", "Offered", PLANTED_QUESTION_NAME})
PLANTED_NAMESPACE = PLANTED_HANDLER_IMPORT + f"PARTS = {PLANTED_ASKED}.__dict__\n"
PLANTED_ESCAPED = (
    PLANTED_HANDLER_IMPORT
    + f"HANDLER = {PLANTED_ASKED}\n\n\ndef ask(path):\n    return getattr({PLANTED_ASKED}, 'parsed')(path)\n"
)
PLANTED_ESCAPE_COUNT = 2
PLANTED_ASKED_MARK = PLANTED_ASKED + "." + PLANTED_MARK_KINDS[0]
PLANTED_ASKED_READER = PLANTED_ASKED + "." + PLANTED_MARK_READER
PLANTED_MINTED = PLANTED_HANDLER_IMPORT + f"def place(size):\n    return {PLANTED_ASKED_MARK}(size - 1)\n"
PLANTED_COMPUTED = PLANTED_HANDLER_IMPORT + f"def place(size):\n    return {PLANTED_ASKED_READER}(size - 1)\n"
PLANTED_COMPUTED_HELD = (
    PLANTED_HANDLER_IMPORT + f"def place(size):\n    held = size - 1\n    return {PLANTED_ASKED_READER}(held)\n"
)
PLANTED_ASKED_QUESTION = PLANTED_ASKED + "." + PLANTED_QUESTION_NAME
PLANTED_COMPUTED_QUESTION = (
    PLANTED_HANDLER_IMPORT + f"def ask(path, end):\n    return {PLANTED_ASKED_QUESTION}(path, end - 1)\n"
)
PLANTED_NAMED_QUESTION = (
    PLANTED_PART_IMPORT.format(package=HANDLER_PACKAGE_IMPORT + "." + PLANTED_ASKED, part=PLANTED_QUESTION_NAME)
    + f"def ask(path, end):\n    return {PLANTED_QUESTION_NAME}(path, start=end - 1)\n"
)
PLANTED_SPELLED_QUESTION = (
    PLANTED_HANDLER_IMPORT + f"def ask(path):\n    return {PLANTED_ASKED_QUESTION}(path + '-' + path)\n"
)
PLANTED_ASSIGNED_READ_BACK = (
    PLANTED_HANDLER_IMPORT
    + f"def place(entry):\n    held = entry.get(OFFSET)\n    return {PLANTED_ASKED_READER}(held)\n"
)
PLANTED_READ_BACK = (
    PLANTED_HANDLER_IMPORT + "def read_back(entry, row, offset):\n"
    "    return (\n"
    f"        {PLANTED_ASKED_READER}(entry.get(OFFSET)),\n"
    f"        {PLANTED_ASKED_READER}(row[FIELDS].get(SIZE)),\n"
    f"        {PLANTED_ASKED_READER}(offset or text_lines.FILE_START),\n"
    "    )\n"
)
PLANTED_HELD = (
    PLANTED_HANDLER_IMPORT
    + f"def after(mark: {PLANTED_ASKED_MARK}, stop: {PLANTED_ASKED}.{PLANTED_MARK_KINDS[1]}) -> bool:\n"
    "    return mark > stop\n"
)
PLANTED_PARTS = (
    PLANTED_ASKING
    + f"import {HANDLER_PACKAGE_IMPORT}.columns as columns\n"
    + f"from {HANDLER_PACKAGE_IMPORT}.audit_rows import classify\n"
    + PLANTED_PART_IMPORT.format(package=HARNESS, part=PACKAGE_NAME)
    + f"import {HANDLER_PACKAGE_IMPORT} as handler_package\n"
)
PLANTED_PART_COUNT = 5
PLANTED_RELATIVE_PARTS = f"from ..{PACKAGE_NAME} import columns\nfrom .. import {PACKAGE_NAME}\n"
PLANTED_RELATIVE_PART_COUNT = 2
PLANTED_RELATIVE_OFF_SURFACE = (
    f"from ..{PACKAGE_NAME} import {PLANTED_ASKED}\n\n\ndef ask(path):\n    return {PLANTED_ASKED}.parsed(path)\n"
)
PLANTED_RELATIVE_SIBLING = "from . import relay\nfrom .relay import ask\n"
PLANTED_RELAY = HOOKS_PACKAGE + ".relay"
PLANTED_RELAYS = {PLANTED_RELAY: frozenset({PLANTED_ASKED})}
PLANTED_RELAYED = (
    f"from {HOOKS_PACKAGE} import relay\n"
    f"from {PLANTED_RELAY} import {PLANTED_ASKED}\n"
    f"import {PLANTED_ASKED_MODULE}\n\n\n"
    "def ask(path):\n"
    f"    return relay.{PLANTED_ASKED}.parsed(path), {HANDLER_PACKAGE_IMPORT}.store.Query()\n"
)
PLANTED_RELAYED_COUNT = 3
PLANTED_LOADING = "LOADED = importlib.import_module({module!r})\n"
PLANTED_LOADED = PLANTED_LOADING.format(module=PLANTED_ASKED_MODULE)
PLANTED_LOADED_ELSEWHERE = PLANTED_LOADING.format(module=HOOKS_PACKAGE)
PLANTED_SPLIT_LOADING = "LOADED = importlib.import_module({head!r} + {tail!r})\n"
PLANTED_SPLIT_LOADED = PLANTED_SPLIT_LOADING.format(head=HARNESS + ".", tail=PACKAGE_NAME + "." + PLANTED_ASKED)
PLANTED_SPLIT_COUNT = 1
PLANTED_SPLIT_ELSEWHERE = PLANTED_SPLIT_LOADING.format(head=HARNESS + ".", tail=os.path.basename(harness_root.HOOKS))
PLANTED_UNRELAYED = (
    f"from {HOOKS_PACKAGE} import relay\n"
    f"import {PLANTED_ASKED_MODULE}\n\n\n"
    "def ask(path):\n"
    f"    return relay.audit_rows(path), {PLANTED_ASKED_MODULE}.{PLANTED_QUESTION_NAME}(path)\n"
)
BOOKKEEPING_CONTROL = "control: the bookkeeping-query rule no longer sees a planted query for a bookkeeping type"
KEPT_CONTROL = "control: the bookkeeping-query rule reports a planted query for a type the store keeps"
REACH_CONTROL = "control: the handler-reach rule no longer sees a planted store query built outside the handler"
QUESTION_CONTROL = "control: the handler-reach rule reports a planted question asked of the handler"
OFF_SURFACE_CONTROL = "control: the surface rule no longer sees a planted reach past the handler's public names"
ALIASED_CONTROL = "control: the surface rule no longer sees a reach through the handler imported under another name"
IMPORTED_CONTROL = "control: the surface rule no longer sees a name imported from the handler past its surface"
ON_SURFACE_CONTROL = "control: the surface rule reports a planted question the handler offers"
SHADOWED_CONTROL = "control: the surface rule reports a local variable that shadows the handler's name"
PARTS_CONTROL = "control: the part-import rule no longer sees each planted import of a handler part"
HANDLER_IMPORT_CONTROL = "control: the part-import rule reports a planted import of the handler itself"
RELATIVE_PARTS_CONTROL = "control: the part-import rule no longer sees a handler part imported by a relative name"
RELATIVE_SURFACE_CONTROL = (
    "control: the surface rule no longer sees a reach past the handler imported by a relative name"
)
RELATIVE_SIBLING_CONTROL = "control: the part-import rule reports a relative import of a sibling hook module"
SURFACE_NAMES_CONTROL = (
    "control: the handler's public names are not exactly its top-level definitions without a leading underscore"
)
NAMESPACE_CONTROL = "control: the surface rule no longer sees a planted read of the handler's namespace"
ESCAPED_CONTROL = "control: the escape rule no longer sees each planted hand-off of the handler as a value"
ASKED_CONTROL = "control: the escape rule reports a planted question asked of the handler or a shadowing parameter"
ASSIGNED_READ_BACK_CONTROL = "control: the minted-mark rule reports a persisted mark read back through a local name"
MINTED_CONTROL = "control: the minted-mark rule no longer sees a planted transcript mark built outside the handler"
HELD_CONTROL = "control: the minted-mark rule reports a planted function that only holds and compares marks"
COMPUTED_CONTROL = "control: the minted-mark rule no longer sees a computed value handed to the handler's mark reader"
COMPUTED_QUESTION_CONTROL = (
    "control: the minted-mark rule no longer sees a computed offset handed to a question of the handler"
)
SPELLED_QUESTION_CONTROL = "control: the minted-mark rule reports text built by addition handed to a handler question"
READ_BACK_CONTROL = "control: the minted-mark rule reports a mark read back from what was persisted"
RELAYED_CONTROL = "control: the relay rule no longer sees each planted reach of the handler through another module"
LOADED_CONTROL = "control: the string rule no longer sees the handler loaded by its name in a string"
LOADED_ELSEWHERE_CONTROL = "control: the string rule reports a module outside the handler named in a string"
SPLIT_LOADED_CONTROL = "control: the string rule no longer sees the handler package named by strings added together"
SPLIT_ELSEWHERE_CONTROL = (
    "control: the string rule reports a module outside the handler named by strings added together"
)
UNRELAYED_CONTROL = (
    "control: the relay rule reports a planted name another module defines, or the handler reached by its own import"
)
ROOT_CONTROL = "control: the handler is no longer found as the one planted module no other part of the package imports"
CIRCLE_CONTROL = "control: a planted package whose every module another one imports still yields a handler"
TWO_ROOTS_CONTROL = "control: a planted package with two modules no other part imports still yields a handler"
MARKS_CONTROL = "control: the handler's mark types are not exactly its public classes built on an int, a str or a tuple"
MARK_READERS_CONTROL = "control: the handler's mark readers are not exactly its public questions returning a mark"
HANDLE_CONTROL = "control: the handle module is no longer found as the sibling whose class the handler's questions take"
LEANING_HANDLE_CONTROL = "control: a planted handle module that imports another part is still taken as the handle"
TWO_HANDLES_CONTROL = "control: a planted handler taking classes of two sibling modules no longer yields both"
HANDLE_IMPORT_CONTROL = "control: the part-import rule reports a planted import of the handle module"
HANDLE_REACH_CONTROL = "control: the surface rule no longer sees a planted reach past the handle module's public names"
HANDLE_ESCAPE_CONTROL = "control: the escape rule no longer sees the handle module handed on as a value"
SPELLED_CONTROL = "control: the key rule no longer sees each planted spelling of the handle module's private value"
UNSPELLED_CONTROL = "control: the key rule reports a planted text that only holds a piece of the handle's private value"
BUILT_CONTROL = "control: the handle rule no longer sees each planted handle built, or its private field read, outside"
ASKED_FOR_CONTROL = (
    "control: the handle rule reports a handle asked of its module, or a same-named class of another module"
)

type Function = ast.FunctionDef | ast.AsyncFunctionDef
type Sources = list[tuple[str, ast.Module]]
type Relays = dict[str, frozenset[str]]


class LintFiles(Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def read_text(self, path: str) -> str: ...


@dataclasses.dataclass(frozen=True)
class Part:
    name: str
    offered: frozenset[str]

    @property
    def module(self) -> str:
        return HANDLER_PACKAGE_IMPORT + "." + self.name


@dataclasses.dataclass(frozen=True)
class Handle(Part):
    kinds: frozenset[str]
    hidden: frozenset[str]
    texts: frozenset[str]


@dataclasses.dataclass(frozen=True)
class Handler(Part):
    marks: frozenset[str]
    mark_readers: frozenset[str]
    handles: tuple[Handle, ...]

    @property
    def parts(self) -> tuple[Part, ...]:
        return (self, *self.handles)


def inside(folder: str, package: str) -> bool:
    folder, package = os.path.normcase(os.path.normpath(folder)), os.path.normcase(package)
    return allowed_paths.within(folder, package)


@dataclasses.dataclass(frozen=True)
class Source:
    module: str
    tree: ast.Module
    in_handler: bool


def absolute_imports(tree: ast.Module, module: str) -> ast.Module:
    package = module.split(".")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = package[: len(package) - node.level + 1]
            node.module = ".".join([*base, *([node.module] if node.module else [])])
            node.level = 0
    return tree


def tree_sources(files: LintFiles, root: str, handler: str, top: str) -> list[Source]:
    return [
        Source(
            relative,
            absolute_imports(ast.parse(files.read_text(os.path.join(folder, name))), dotted_module(relative, top)),
            inside(folder, handler),
        )
        for folder, _, names in files.walk(root)
        for name in sorted(names)
        if name.endswith(workspace_names.PYTHON_SUFFIX)
        for relative in (os.path.relpath(os.path.join(folder, name), root).replace(os.sep, SLASH),)
    ]


def called_name(call: ast.Call) -> str | None:
    function = call.func
    if isinstance(function, ast.Name):
        return function.id
    if isinstance(function, ast.Attribute):
        return function.attr
    return None


def own_nodes(function: Function | ast.Lambda) -> list[ast.AST]:
    inner = {
        id(node)
        for nested in ast.walk(function)
        if isinstance(nested, (ast.FunctionDef, ast.AsyncFunctionDef)) and nested is not function
        for node in ast.walk(nested)
    }
    return [node for node in ast.walk(function) if id(node) not in inner]


def last_part(dotted: str) -> str:
    _, _, last = dotted.rpartition(".")
    return last


def module_stem(module: str) -> str:
    return os.path.splitext(os.path.basename(module))[0]


def module_body(tree: ast.Module) -> ast.FunctionDef:
    return ast.FunctionDef(name=MODULE_SCOPE, args=ast.arguments(), body=list(tree.body))


def own_field(node: ast.expr) -> str | None:
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in BOUND_PARAMETERS:
        return node.attr
    return None


def target_names(target: ast.expr) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        return {name for element in target.elts for name in target_names(element)}
    if isinstance(target, ast.Starred):
        return target_names(target.value)
    if own_field(target) is not None:
        return set()
    if isinstance(target, (ast.Attribute, ast.Subscript)):
        return target_names(target.value)
    return set()


def bindings(node: ast.AST) -> Iterator[tuple[ast.expr, ast.expr]]:
    if isinstance(node, ast.Assign):
        yield from ((target, node.value) for target in node.targets)
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value is not None:
        yield node.target, node.value
    elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
        yield node.target, node.iter
    elif isinstance(node, ast.withitem) and node.optional_vars is not None:
        yield node.optional_vars, node.context_expr


def handler_reach(sources: Sources) -> list[str]:
    return [
        HANDLER_REACH.format(at=AT.format(module=module, line=node.lineno), names=called_name(node))
        for module, tree in sources
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and called_name(node) in STORE_TYPES
    ]


def minted_marks(sources: Sources, handler: Handler) -> list[str]:
    return [
        MINTED_MARK.format(
            at=AT.format(module=module, line=node.lineno), handler=handler.module, names=called_name(node)
        )
        for module, tree in sources
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and called_name(node) in handler.marks
    ] + [
        COMPUTED_MARK.format(
            at=AT.format(module=module, line=node.lineno), handler=handler.module, names=called_name(node)
        )
        for module, tree in sources
        for asked in (handler_questions(tree, handler),)
        for function in (module_body(tree), *ast.walk(tree))
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node, assigned in mark_reads(function, handler, asked)
        if any(computed(argument, assigned) for argument in (*node.args, *(item.value for item in node.keywords)))
    ]


def handler_questions(tree: ast.Module, handler: Handler) -> tuple[set[str], set[str]]:
    return handler_spellings(tree, handler), {name for _, name in imported_from_handler(tree, handler)}


def asks_the_handler(node: ast.Call, handler: Handler, asked: tuple[set[str], set[str]]) -> bool:
    spellings, imported = asked
    if called_name(node) in handler.marks:
        return False
    if called_name(node) in handler.mark_readers:
        return True
    if isinstance(node.func, ast.Attribute):
        return dotted(node.func.value) in spellings
    return isinstance(node.func, ast.Name) and node.func.id in imported


def mark_reads(
    function: Function, handler: Handler, asked: tuple[set[str], set[str]]
) -> Iterator[tuple[ast.Call, dict[str, list[ast.expr]]]]:
    nodes = own_nodes(function)
    assigned: dict[str, list[ast.expr]] = {}
    for node in nodes:
        for target, value in bindings(node):
            for name in target_names(target):
                assigned.setdefault(name, []).append(value)
    for node in nodes:
        if isinstance(node, ast.Call) and asks_the_handler(node, handler, asked):
            yield node, assigned


def text_built(side: ast.expr) -> bool:
    if isinstance(side, ast.BinOp) and isinstance(side.op, ast.Add):
        return text_built(side.left) or text_built(side.right)
    return isinstance(side, ast.JoinedStr) or (isinstance(side, ast.Constant) and isinstance(side.value, str))


def arithmetic(node: ast.AST) -> bool:
    return isinstance(node, ast.BinOp) and not text_built(node)


def computed(argument: ast.expr, assigned: dict[str, list[ast.expr]]) -> bool:
    if any(arithmetic(part) for part in ast.walk(argument)):
        return True
    return isinstance(argument, ast.Name) and any(
        arithmetic(part) for value in assigned.get(argument.id, []) for part in ast.walk(value)
    )


def handler_spellings(tree: ast.Module, part: Part) -> set[str]:
    found = {part.module}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == HANDLER_PACKAGE_IMPORT:
            found |= {alias.asname or alias.name for alias in node.names if alias.name == part.name}
        elif isinstance(node, ast.Import):
            found |= {alias.asname for alias in node.names if alias.name == part.module and alias.asname}
    return found


def bound_in(function: Function | ast.Lambda) -> set[str]:
    arguments = function.args
    named = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]
    stored = {node.id for node in own_nodes(function) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
    return {argument.arg for argument in named if argument is not None} | stored


def handler_reaches(node: ast.AST, spellings: set[str]) -> Iterator[ast.Attribute]:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            yield from handler_reaches(child, spellings - bound_in(child))
            continue
        if isinstance(child, ast.Attribute) and dotted(child.value) in spellings:
            yield child
        yield from handler_reaches(child, spellings)


def dotted(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = dotted(node.value)
        return None if head is None else head + "." + node.attr
    return None


def imported_from_handler(tree: ast.Module, part: Part) -> Iterator[tuple[int, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == part.module:
            yield from ((node.lineno, alias.name) for alias in node.names)


def off_surface(sources: Sources, part: Part) -> list[str]:
    return [
        OFF_SURFACE.format(at=AT.format(module=module, line=line), handler=part.module, name=name)
        for module, tree in sources
        for line, name in (
            *((reach.lineno, reach.attr) for reach in handler_reaches(tree, handler_spellings(tree, part))),
            *imported_from_handler(tree, part),
        )
        if name not in part.offered
    ]


def defined_names(node: ast.stmt) -> Iterator[str]:
    match node:
        case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
            yield node.name
        case ast.Assign():
            yield from (name.id for target in node.targets for name in ast.walk(target) if isinstance(name, ast.Name))
        case ast.AnnAssign(target=ast.Name(id=name)) | ast.TypeAlias(name=ast.Name(id=name)):
            yield name


def offered_by(handler: ast.Module) -> frozenset[str]:
    return frozenset(name for node in handler.body for name in defined_names(node) if not name.startswith(PRIVATE_MARK))


def handler_escapes(node: ast.AST, spellings: set[str]) -> Iterator[ast.expr]:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            yield from handler_escapes(child, spellings - bound_in(child))
        elif isinstance(child, ast.Attribute) and dotted(child.value) in spellings:
            continue
        elif isinstance(child, (ast.Name, ast.Attribute)) and dotted(child) in spellings:
            if isinstance(child, ast.Attribute) or isinstance(child.ctx, ast.Load):
                yield child
        else:
            yield from handler_escapes(child, spellings)


def escaped_handler(sources: Sources, part: Part) -> list[str]:
    return [
        ESCAPED.format(at=AT.format(module=module, line=escape.lineno))
        for module, tree in sources
        for escape in handler_escapes(tree, handler_spellings(tree, part))
    ]


def handler_parts_imported(tree: ast.Module, handler: Handler) -> Iterator[tuple[int, str]]:
    prefix = HANDLER_PACKAGE_IMPORT + "."
    names = {part.name for part in handler.parts}
    modules = {part.module for part in handler.parts}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == HANDLER_PACKAGE_IMPORT:
            yield from ((node.lineno, alias.name) for alias in node.names if alias.name not in names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(prefix):
            if node.module not in modules:
                yield node.lineno, node.module.removeprefix(prefix)
        elif isinstance(node, ast.Import):
            yield from (
                (node.lineno, alias.name.removeprefix(prefix))
                for alias in node.names
                if alias.name.startswith(prefix) and alias.name not in modules
            )


def handler_package_imported(tree: ast.Module) -> Iterator[int]:
    parent, _, leaf = HANDLER_PACKAGE_IMPORT.rpartition(".")
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == parent:
            yield from (node.lineno for alias in node.names if alias.name == leaf)
        elif isinstance(node, ast.Import):
            yield from (node.lineno for alias in node.names if alias.name == HANDLER_PACKAGE_IMPORT)


def dotted_module(module: str, top: str = HARNESS) -> str:
    return top + "." + os.path.splitext(module)[0].replace(SLASH, ".")


def handler_bindings(tree: ast.Module) -> frozenset[str]:
    bound: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and in_handler_package(node.module):
            bound |= {alias.asname or alias.name for alias in node.names}
        elif isinstance(node, ast.Import):
            bound |= {alias.asname for alias in node.names if alias.asname and in_handler_package(alias.name)}
    return frozenset(bound)


def in_handler_package(module: str) -> bool:
    return module == HANDLER_PACKAGE_IMPORT or module.startswith(HANDLER_PACKAGE_IMPORT + ".")


def relaying_modules(sources: list[Source]) -> Relays:
    return {
        dotted_module(source.module): bound
        for source in sources
        if not source.in_handler
        for bound in (handler_bindings(source.tree),)
        if bound
    }


def imported_modules(tree: ast.Module) -> dict[str, str]:
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(HARNESS + "."):
            found |= {alias.asname or alias.name: node.module + "." + alias.name for alias in node.names}
        elif isinstance(node, ast.Import):
            found |= {
                alias.asname: alias.name for alias in node.names if alias.asname and alias.name.startswith(HARNESS)
            }
    return found


def relayed_reaches(tree: ast.Module, relays: Relays, handler: Handler) -> Iterator[tuple[int, str]]:
    modules = imported_modules(tree)
    spellings = {spelling for part in handler.parts for spelling in handler_spellings(tree, part)}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None and node.module in relays:
            yield from ((node.lineno, alias.name) for alias in node.names if alias.name in relays[node.module])
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            module = modules.get(node.value.id)
            if module is not None and node.attr in relays.get(module, frozenset()):
                yield node.lineno, node.attr
        elif (
            isinstance(node, ast.Attribute)
            and dotted(node.value) == HANDLER_PACKAGE_IMPORT
            and dotted(node) not in spellings
        ):
            yield node.lineno, node.attr


def folded_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = folded_text(node.left), folded_text(node.right)
        return None if left is None or right is None else left + right
    return None


def names_handler_package(node: ast.AST) -> bool:
    text = folded_text(node)
    if text is None or not in_handler_package(text):
        return False
    operands = (node.left, node.right) if isinstance(node, ast.BinOp) else ()
    return not any(names_handler_package(operand) for operand in operands)


def spells(node: ast.AST, texts: frozenset[str]) -> bool:
    if folded_text(node) not in texts:
        return False
    operands = (node.left, node.right) if isinstance(node, ast.BinOp) else ()
    return not any(spells(operand, texts) for operand in operands)


def spelled_texts(sources: Sources, handle: Handle) -> list[str]:
    return [
        SPELLED_TEXT.format(at=AT.format(module=module, line=node.lineno), handle=handle.module, text=folded_text(node))
        for module, tree in sources
        for node in ast.walk(tree)
        if isinstance(node, ast.expr) and spells(node, handle.texts)
    ]


def named_by_string(sources: Sources) -> list[str]:
    return [
        NAMED_BY_STRING.format(at=AT.format(module=module, line=node.lineno), name=folded_text(node))
        for module, tree in sources
        for node in ast.walk(tree)
        if isinstance(node, ast.expr) and names_handler_package(node)
    ]


def relayed_handler(sources: Sources, relays: Relays, handler: Handler) -> list[str]:
    return [
        RELAYED.format(at=AT.format(module=module, line=line), name=name)
        for module, tree in sources
        for line, name in relayed_reaches(tree, relays, handler)
    ]


def part_imports(sources: Sources, handler: Handler) -> list[str]:
    return [
        *(
            PART_IMPORT.format(at=AT.format(module=module, line=line), name=name)
            for module, tree in sources
            for line, name in handler_parts_imported(tree, handler)
        ),
        *(
            PACKAGE_IMPORT.format(at=AT.format(module=module, line=line))
            for module, tree in sources
            for line in handler_package_imported(tree)
        ),
    ]


def kinds_imported(tree: ast.Module, handle: Handle) -> dict[str, str]:
    return {
        alias.asname or alias.name: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == handle.module
        for alias in node.names
        if alias.name in handle.kinds
    }


def kind_named(node: ast.AST, spellings: set[str], imported: dict[str, str], handle: Handle) -> str | None:
    if isinstance(node, ast.Attribute) and node.attr in handle.kinds and dotted(node.value) in spellings:
        return node.attr
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        return imported.get(node.id)
    return None


def type_roots(node: ast.AST) -> Iterator[ast.expr | None]:
    if isinstance(node, ast.arg):
        yield node.annotation
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        yield node.returns
    elif isinstance(node, ast.AnnAssign):
        yield node.annotation
    elif isinstance(node, ast.TypeAlias):
        yield node.value
    elif isinstance(node, ast.TypeVar):
        yield from (node.bound, node.default_value)
    elif isinstance(node, (ast.ParamSpec, ast.TypeVarTuple)):
        yield node.default_value
    elif isinstance(node, ast.Subscript):
        yield node.slice


def typed_nodes(tree: ast.Module) -> set[int]:
    roots = (root for node in ast.walk(tree) for root in type_roots(node) if root is not None)
    return {id(inner) for root in roots for inner in ast.walk(root)}


def handed_values(tree: ast.Module) -> Iterator[ast.expr]:
    typed = typed_nodes(tree)
    return (node for node in ast.walk(tree) if isinstance(node, ast.expr) and id(node) not in typed)


def handle_builds(tree: ast.Module, handle: Handle) -> Iterator[tuple[int, str]]:
    spellings, imported = handler_spellings(tree, handle), kinds_imported(tree, handle)
    for value in handed_values(tree):
        kind = kind_named(value, spellings, imported, handle)
        if kind is not None:
            yield value.lineno, kind


def handle_opens(tree: ast.Module, handle: Handle) -> Iterator[tuple[int, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in handle.hidden:
            yield node.lineno, node.attr


def built_handles(sources: Sources, handle: Handle) -> list[str]:
    return [
        *(
            BUILT_HANDLE.format(at=AT.format(module=module, line=line), handle=handle.module, kind=kind)
            for module, tree in sources
            for line, kind in handle_builds(tree, handle)
        ),
        *(
            OPENED_HANDLE.format(at=AT.format(module=module, line=line), handle=handle.module, name=name)
            for module, tree in sources
            for line, name in handle_opens(tree, handle)
        ),
    ]


def bookkeeping_named(node: ast.expr) -> list[str]:
    return sorted(
        {
            part.id if isinstance(part, ast.Name) else part.attr
            for part in ast.walk(node)
            if (isinstance(part, ast.Name) and part.id in BOOKKEEPING_NAMES)
            or (isinstance(part, ast.Attribute) and part.attr in BOOKKEEPING_NAMES)
        }
        | {
            part.value
            for part in ast.walk(node)
            if isinstance(part, ast.Constant) and part.value in claude_code_protocol.BOOKKEEPING_TYPES
        }
    )


def bookkeeping_queries(sources: Sources) -> list[str]:
    return [
        BOOKKEEPING_QUERY.format(at=AT.format(module=module, line=node.lineno), names=", ".join(names))
        for module, tree in sources
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and called_name(node) == QUERY_CALL
        for keyword in node.keywords
        if keyword.arg == QUERY_TYPES
        for names in (bookkeeping_named(keyword.value),)
        if names
    ]


def package_modules(found: Sequence[Source]) -> dict[str, ast.Module]:
    return {
        stem: source.tree
        for source in found
        if source.in_handler
        for stem in (module_stem(source.module),)
        if stem != INIT
    }


def siblings_imported(tree: ast.Module) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == HANDLER_PACKAGE_IMPORT:
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and in_handler_package(node.module):
            yield last_part(node.module)
        elif isinstance(node, ast.Import):
            yield from (last_part(alias.name) for alias in node.names if in_handler_package(alias.name))


def handler_roots(modules: dict[str, ast.Module]) -> list[str]:
    served = {part for stem, tree in modules.items() for part in siblings_imported(tree) if part != stem}
    return sorted(stem for stem in modules if stem not in served)


def annotation_names(annotation: ast.expr | None) -> set[str]:
    return set() if annotation is None else {part.id for part in ast.walk(annotation) if isinstance(part, ast.Name)}


def base_name(base: ast.expr) -> str | None:
    held = base.value if isinstance(base, ast.Subscript) else base
    return held.id if isinstance(held, ast.Name) else None


def public_classes(tree: ast.Module) -> dict[str, ast.ClassDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and not node.name.startswith(PRIVATE_MARK)
    }


def mark_kinds(classes: dict[str, ast.ClassDef]) -> frozenset[str]:
    return frozenset(
        name for name, node in classes.items() if len(node.bases) == 1 and base_name(node.bases[0]) in MARK_BASES
    )


def public_questions(tree: ast.Module) -> dict[str, Function]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith(PRIVATE_MARK)
    }


def first_parameter_types(tree: ast.Module) -> set[tuple[str, str]]:
    return {
        (annotation.value.id, annotation.attr)
        for question in public_questions(tree).values()
        for first in [*question.args.posonlyargs, *question.args.args][:1]
        for annotation in (first.annotation,)
        if isinstance(annotation, ast.Attribute) and isinstance(annotation.value, ast.Name)
    }


def private_fields(classes: dict[str, ast.ClassDef]) -> frozenset[str]:
    return frozenset(
        item.target.id
        for node in classes.values()
        for item in node.body
        if isinstance(item, ast.AnnAssign)
        and isinstance(item.target, ast.Name)
        and item.target.id.startswith(PRIVATE_MARK)
    )


def bound_names(node: ast.Assign | ast.AnnAssign) -> list[ast.expr]:
    return node.targets if isinstance(node, ast.Assign) else [node.target]


def private_texts(tree: ast.Module) -> frozenset[str]:
    return frozenset(
        node.value.value
        for node in tree.body
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        and all(isinstance(target, ast.Name) and target.id.startswith(PRIVATE_MARK) for target in bound_names(node))
    )


def handle_of(name: str, tree: ast.Module) -> Handle:
    classes = public_classes(tree)
    return Handle(
        name=name,
        offered=offered_by(tree),
        kinds=frozenset(classes),
        hidden=private_fields(classes),
        texts=private_texts(tree),
    )


def handle_parts(modules: dict[str, ast.Module], root: str) -> tuple[Handle, ...]:
    held = {
        stem
        for stem, kind in first_parameter_types(modules[root])
        if stem != root
        and stem in modules
        and kind in public_classes(modules[stem])
        and not any(part != stem for part in siblings_imported(modules[stem]))
    }
    return tuple(handle_of(stem, modules[stem]) for stem in sorted(held))


def handler_of(name: str, modules: dict[str, ast.Module]) -> Handler:
    tree = modules[name]
    marks = mark_kinds(public_classes(tree))
    return Handler(
        name=name,
        offered=offered_by(tree),
        marks=marks,
        mark_readers=frozenset(
            question
            for question, node in public_questions(tree).items()
            if annotation_names(node.returns) & marks and not node.args.kwonlyargs
        ),
        handles=handle_parts(modules, name),
    )


def handlers_in(found: Sequence[Source]) -> list[Handler]:
    modules = package_modules(found)
    return [handler_of(stem, modules) for stem in handler_roots(modules)]


def handle_problems(handle: Handle) -> list[str]:
    return [
        *([NO_HANDLE_FIELDS.format(handle=handle.module)] if not handle.hidden else []),
        *([NO_HANDLE_TEXTS.format(handle=handle.module)] if not handle.texts else []),
    ]


def handler_problems(handler: Handler) -> list[str]:
    handles = NAMES_JOIN.join(part.name for part in handler.handles)
    return [
        *([NO_MARKS.format(handler=handler.module, bases=MARK_BASE_LIST)] if not handler.marks else []),
        *([NO_MARK_READERS.format(handler=handler.module)] if not handler.mark_readers else []),
        *(
            [HANDLE_PARTS.format(handler=handler.module, count=len(handler.handles), parts=handles)]
            if len(handler.handles) != 1
            else []
        ),
        *[problem for handle in handler.handles for problem in handle_problems(handle)],
    ]


def problems(files: LintFiles, root: str = harness_root.PACKAGE) -> list[str]:
    package = os.path.join(root, PACKAGE_NAME)
    found = tree_sources(files, root, package, HARNESS)
    if all(source.in_handler for source in found):
        return [NO_SOURCES.format(root=root)]
    match handlers_in(found):
        case [handler]:
            return handler_problems(handler) + judged_problems(files, root, found, handler) + control_problems()
        case handlers:
            roots = NAMES_JOIN.join(handler.name for handler in handlers)
            found_roots = HANDLER_ROOTS.format(package=HANDLER_PACKAGE_IMPORT, count=len(handlers), roots=roots)
            return [found_roots, *control_problems()]


def judged_problems(files: LintFiles, root: str, found: list[Source], handler: Handler) -> list[str]:
    package = os.path.join(root, PACKAGE_NAME)
    every = [(source.module, source.tree) for source in found]
    top = os.path.dirname(root)
    scripts = tree_sources(files, os.path.join(top, SKILLS_FOLDER), package, SKILLS_FOLDER)
    judged = [(source.module, source.tree) for source in [*found, *scripts] if not source.in_handler]
    tests = os.path.join(top, TESTS_FOLDER)
    tested = tree_sources(files, tests, os.path.join(tests, PACKAGE_NAME), TESTS_FOLDER)
    integration = tree_sources(files, os.path.join(top, INTEGRATION_FOLDER), package, INTEGRATION_FOLDER)
    outside = judged + [(source.module, source.tree) for source in [*tested, *integration] if not source.in_handler]
    return (
        handler_reach(judged)
        + minted_marks(judged, handler)
        + bookkeeping_queries(every)
        + [problem for part in handler.parts for problem in off_surface(outside, part)]
        + part_imports(outside, handler)
        + [problem for part in handler.parts for problem in escaped_handler(outside, part)]
        + [problem for handle in handler.handles for problem in built_handles(outside, handle)]
        + [problem for handle in handler.handles for problem in spelled_texts(outside, handle)]
        + relayed_handler(outside, relaying_modules(found), handler)
        + named_by_string(outside)
    )


def planted(text: str) -> Sources:
    return [(PLANTED_MODULE, absolute_imports(ast.parse(text), PLANTED_DOTTED))]


def planted_package(parts: Iterable[tuple[str, str]]) -> list[Source]:
    return [
        Source(PACKAGE_NAME + SLASH + stem + workspace_names.PYTHON_SUFFIX, ast.parse(text), in_handler=True)
        for stem, text in parts
    ]


def derivation_controls(handler: Handler) -> Iterable[tuple[bool, str]]:
    yield handler.name == PLANTED_ASKED, ROOT_CONTROL
    yield not handlers_in(planted_package(PLANTED_CIRCLE)), CIRCLE_CONTROL
    yield len(handlers_in(planted_package(PLANTED_TWO_ROOTS))) == len(PLANTED_TWO_ROOTS), TWO_ROOTS_CONTROL
    yield handler.marks == frozenset(PLANTED_MARK_KINDS), MARKS_CONTROL
    yield handler.mark_readers == {PLANTED_MARK_READER}, MARK_READERS_CONTROL
    yield [part.name for part in handler.handles] == [PLANTED_HANDLE], HANDLE_CONTROL
    yield not planted_handles(PLANTED_LEANING_HANDLE), LEANING_HANDLE_CONTROL
    yield planted_handles(PLANTED_TWO_HANDLES) == [PLANTED_OTHER_HANDLE, PLANTED_HANDLE], TWO_HANDLES_CONTROL


def planted_handles(parts: Iterable[tuple[str, str]]) -> list[str]:
    return [part.name for handler in handlers_in(planted_package(parts)) for part in handler.handles]


def rule_controls(handler: Handler) -> Iterable[tuple[bool, str]]:
    yield bool(bookkeeping_queries(planted(PLANTED_BOOKKEEPING))), BOOKKEEPING_CONTROL
    yield not bookkeeping_queries(planted(PLANTED_KEPT)), KEPT_CONTROL
    yield bool(handler_reach(planted(PLANTED_REACH))), REACH_CONTROL
    yield not handler_reach(planted(PLANTED_QUESTION)), QUESTION_CONTROL
    yield bool(minted_marks(planted(PLANTED_MINTED), handler)), MINTED_CONTROL
    yield not minted_marks(planted(PLANTED_HELD), handler), HELD_CONTROL
    yield bool(minted_marks(planted(PLANTED_COMPUTED), handler)), COMPUTED_CONTROL
    yield bool(minted_marks(planted(PLANTED_COMPUTED_HELD), handler)), COMPUTED_CONTROL
    yield bool(minted_marks(planted(PLANTED_COMPUTED_QUESTION), handler)), COMPUTED_QUESTION_CONTROL
    yield bool(minted_marks(planted(PLANTED_NAMED_QUESTION), handler)), COMPUTED_QUESTION_CONTROL
    yield not minted_marks(planted(PLANTED_SPELLED_QUESTION), handler), SPELLED_QUESTION_CONTROL
    yield not minted_marks(planted(PLANTED_READ_BACK), handler), READ_BACK_CONTROL
    yield not minted_marks(planted(PLANTED_ASSIGNED_READ_BACK), handler), ASSIGNED_READ_BACK_CONTROL
    yield bool(off_surface(planted(PLANTED_OFF_SURFACE), handler)), OFF_SURFACE_CONTROL
    yield bool(off_surface(planted(PLANTED_ALIASED), handler)), ALIASED_CONTROL
    yield bool(off_surface(planted(PLANTED_IMPORTED), handler)), IMPORTED_CONTROL
    yield not off_surface(planted(PLANTED_ON_SURFACE), handler), ON_SURFACE_CONTROL
    yield not off_surface(planted(PLANTED_SHADOWED), handler), SHADOWED_CONTROL
    yield offered_by(ast.parse(PLANTED_SURFACE)) == PLANTED_SURFACE_NAMES, SURFACE_NAMES_CONTROL
    yield bool(off_surface(planted(PLANTED_NAMESPACE), handler)), NAMESPACE_CONTROL
    yield len(escaped_handler(planted(PLANTED_ESCAPED), handler)) == PLANTED_ESCAPE_COUNT, ESCAPED_CONTROL
    yield not escaped_handler(planted(PLANTED_ON_SURFACE + PLANTED_SHADOWED), handler), ASKED_CONTROL
    yield len(part_imports(planted(PLANTED_PARTS), handler)) == PLANTED_PART_COUNT, PARTS_CONTROL
    yield not part_imports(planted(PLANTED_HANDLER_IMPORT + PLANTED_IMPORTED), handler), HANDLER_IMPORT_CONTROL
    yield not part_imports(planted(PLANTED_HANDLE_IMPORTS), handler), HANDLE_IMPORT_CONTROL
    yield any(off_surface(planted(PLANTED_HANDLE_REACH), part) for part in handler.handles), HANDLE_REACH_CONTROL
    escapes = [escape for part in handler.handles for escape in escaped_handler(planted(PLANTED_HANDLE_ESCAPE), part)]
    yield len(escapes) == PLANTED_HANDLE_ESCAPE_COUNT, HANDLE_ESCAPE_CONTROL
    built = [problem for handle in handler.handles for problem in built_handles(planted(PLANTED_BUILT), handle)]
    yield len(built) == PLANTED_BUILT_COUNT, BUILT_CONTROL
    asked = [problem for handle in handler.handles for problem in built_handles(planted(PLANTED_ASKED_FOR), handle)]
    yield bool(handler.handles) and not asked, ASKED_FOR_CONTROL
    spelled = [problem for handle in handler.handles for problem in spelled_texts(planted(PLANTED_SPELLED), handle)]
    yield len(spelled) == PLANTED_SPELLED_COUNT, SPELLED_CONTROL
    unspelled = [problem for handle in handler.handles for problem in spelled_texts(planted(PLANTED_UNSPELLED), handle)]
    yield bool(handler.handles) and not unspelled, UNSPELLED_CONTROL
    relative = part_imports(planted(PLANTED_RELATIVE_PARTS), handler)
    yield len(relative) == PLANTED_RELATIVE_PART_COUNT, RELATIVE_PARTS_CONTROL
    yield bool(off_surface(planted(PLANTED_RELATIVE_OFF_SURFACE), handler)), RELATIVE_SURFACE_CONTROL
    yield not part_imports(planted(PLANTED_RELATIVE_SIBLING), handler), RELATIVE_SIBLING_CONTROL
    relayed = relayed_handler(planted(PLANTED_RELAYED), PLANTED_RELAYS, handler)
    yield len(relayed) == PLANTED_RELAYED_COUNT, RELAYED_CONTROL
    yield not relayed_handler(planted(PLANTED_UNRELAYED), PLANTED_RELAYS, handler), UNRELAYED_CONTROL
    yield bool(named_by_string(planted(PLANTED_LOADED))), LOADED_CONTROL
    yield not named_by_string(planted(PLANTED_LOADED_ELSEWHERE)), LOADED_ELSEWHERE_CONTROL
    yield len(named_by_string(planted(PLANTED_SPLIT_LOADED))) == PLANTED_SPLIT_COUNT, SPLIT_LOADED_CONTROL
    yield not named_by_string(planted(PLANTED_SPLIT_ELSEWHERE)), SPLIT_ELSEWHERE_CONTROL


def control_problems() -> list[str]:
    match handlers_in(planted_package(PLANTED_ROOTED)):
        case [handler]:
            held = [*derivation_controls(handler), *rule_controls(handler)]
            return [message for kept, message in held if not kept]
    return [ROOT_CONTROL]
