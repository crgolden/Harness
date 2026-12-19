import ast
import dataclasses
import os
from collections.abc import Iterable, Iterator
from typing import Protocol

from harness.shared import claude_code_protocol, harness_root, workspace_names

TRANSCRIPT = "transcript"
ENTRY_PACKAGE = os.path.join(harness_root.PACKAGE, "transcripts")
ADAPTER_PACKAGE = os.path.join(harness_root.PACKAGE, "adapters")
UNJUDGED_PACKAGES = (ENTRY_PACKAGE, ADAPTER_PACKAGE)
RAW_MODULE = "transcript_file"
RAW_CALLS = (
    "reverse_lines",
    "lines_newest_first",
    "transcript_tail",
    "opened",
    "read_bytes_from",
    "read_byte_range",
    "byte_lines_from",
)
FILE_READS = (
    "open",
    "opened",
    "read_text",
    "read_first_line",
    "read_text_head",
    "read_bytes",
    "read_bytes_from",
    "byte_lines_from",
    "read_byte_range",
    "read_json",
    "read_lines",
    "stream_lines",
)
PATH_KEEPERS = (
    "str",
    "fspath",
    "abspath",
    "normpath",
    "normcase",
    "realpath",
    "sorted",
    "list",
    "tuple",
    "set",
    "reversed",
    "iter",
    "next",
)
JOIN = "join"
SUFFIX_NAME = "TRANSCRIPT_SUFFIX"
SUFFIX_TEST = "endswith"
SEEK = "seek"
GETSIZE = "getsize"
PATH_ARGUMENT = 0
BOUND_PARAMETERS = ("self", "cls")
QUERY_CALL = "Query"
QUERY_TYPES = "types"
BOOKKEEPING_NAMES = ("DATA_FLOW_RECORDS", "FILE_HISTORY_SNAPSHOT")
SLASH = "/"
READER = "{module}:{function}"
AT = "{module}:{line}"
LISTED_READERS = frozenset(
    {
        "hooks/count_stop_questions.py:user_texts",
        "hooks/find_stop_hook_misfires.py:newest_assistant_text_before",
        "hooks/find_stop_hook_misfires.py:replay",
        "hooks/hook_latency_report.py:transcript_lines",
        "shared/recover_claude_files.py:build_index",
        "skills/hook_status/hook_status.py:tail_records",
        "skills/memory_audit/check_operator_quotes.py:tool_result_operator_texts",
        "skills/session_audit/session_audit.py:cited_line_text",
        "skills/session_audit/session_audit.py:find_record",
        "skills/session_audit/session_audit.py:first_reply",
        "skills/session_audit/session_audit.py:head_parent",
        "skills/session_audit/session_audit.py:line_count",
        "skills/session_audit/session_audit.py:lines_before",
        "skills/session_audit/session_audit.py:lines_between",
        "skills/session_audit/session_audit.py:locate_uuid",
        "skills/session_audit/session_audit.py:read",
        "skills/session_audit/session_audit.py:tail_hash",
    }
)
UNLISTED_READER = (
    "{reader} reads a session transcript outside harness/transcripts: ask the store (store.records, store.since, "
    "store.fold or folding) for the rows it needs; only a report or skill that reads whole histories by design is "
    "listed in LISTED_READERS, beside its row in TRANSCRIPT-READS.md"
)
LISTED_READER_GONE = "{reader} is in LISTED_READERS but reads no transcript now: remove it"
BOOKKEEPING_QUERY = (
    "{at} asks the store for a bookkeeping type ({names}), whose lines the store never indexes, so the query "
    "matches nothing: ask for the rows it does keep"
)
NO_SOURCES = "no module was found under {root}, so the transcript-read rule judged nothing"
PLANTED_MODULE = "planted.py"
PLANTED_NAMED = "def named_reader(files, transcript_path):\n    return files.read_text(transcript_path)\n"
PLANTED_LISTED = (
    "def transcripts_of(files, folder):\n"
    "    return [name for name in files.list_dir(folder) if name.endswith(protocol.TRANSCRIPT_SUFFIX)]\n\n\n"
    "def listed_reader(files, folder):\n"
    "    for path in transcripts_of(files, folder):\n"
    "        files.read_text(path)\n"
)
PLANTED_HANDED = (
    "def handed_reader(files, path):\n"
    "    return files.stream_lines(path)\n\n\n"
    "def handing(files, transcript_path):\n"
    "    return handed_reader(files, os.path.abspath(transcript_path))\n"
)
PLANTED_DERIVED = "def derived_reader(files, transcript_path):\n    return files.read_text(beside(transcript_path))\n"
PLANTED_RAW = "def raw_reader(files, path):\n    return transcript_file.byte_range(path, 0, 1, files)\n"
PLANTED_BOOKKEEPING = "WANTED = store.Query(types=frozenset({protocol.FILE_HISTORY_SNAPSHOT}))\n"
PLANTED_KEPT = "WANTED = store.Query(types=frozenset({protocol.USER}))\n"
NAMED_CONTROL = "control: the transcript-read rule no longer sees a planted read of a parameter named for a transcript"
LISTED_CONTROL = "control: the transcript-read rule no longer sees a planted read of a path a transcript listing returned"
HANDED_CONTROL = "control: the transcript-read rule no longer follows a transcript path handed to another function"
DERIVED_CONTROL = "control: the transcript-read rule reports a read of a path only derived from a transcript's path"
RAW_CONTROL = "control: the transcript-read rule no longer sees a planted call of the raw transcript module"
LISTED_PASS_CONTROL = "control: the transcript-read rule reports a reader its list names"
BOOKKEEPING_CONTROL = "control: the bookkeeping-query rule no longer sees a planted query for a bookkeeping type"
KEPT_CONTROL = "control: the bookkeeping-query rule reports a planted query for a type the store keeps"

type Function = ast.FunctionDef | ast.AsyncFunctionDef
type Sources = list[tuple[str, ast.Module]]
type Key = tuple[str, str]


class LintFiles(Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def read_text(self, path: str) -> str: ...


@dataclasses.dataclass
class Scope:
    module: str
    function: Function
    nodes: list[ast.AST]
    imported: dict[str, str]
    seeded: set[str] = dataclasses.field(default_factory=set)
    tainted: set[str] = dataclasses.field(default_factory=set)

    @property
    def key(self) -> Key:
        return module_stem(self.module), self.function.name


def judged_folder(folder: str) -> bool:
    folder = os.path.normcase(os.path.normpath(folder))
    return not any(
        folder == os.path.normcase(skipped) or folder.startswith(os.path.normcase(skipped) + os.sep)
        for skipped in UNJUDGED_PACKAGES
    )


def tree_sources(files: LintFiles, root: str) -> Sources:
    return [
        (os.path.relpath(os.path.join(folder, name), root).replace(os.sep, SLASH), ast.parse(files.read_text(path)))
        for folder, _, names in files.walk(root)
        if judged_folder(folder)
        for name in sorted(names)
        if name.endswith(workspace_names.PYTHON_SUFFIX)
        for path in (os.path.join(folder, name),)
    ]


def called_name(call: ast.Call) -> str | None:
    function = call.func
    if isinstance(function, ast.Name):
        return function.id
    if isinstance(function, ast.Attribute):
        return function.attr
    return None


def own_nodes(function: Function) -> list[ast.AST]:
    inner = {
        id(node)
        for nested in ast.walk(function)
        if isinstance(nested, (ast.FunctionDef, ast.AsyncFunctionDef)) and nested is not function
        for node in ast.walk(nested)
    }
    return [node for node in ast.walk(function) if id(node) not in inner]


def module_stem(module: str) -> str:
    return os.path.splitext(os.path.basename(module))[0]


def imported_names(tree: ast.Module) -> dict[str, str]:
    return {
        alias.asname or alias.name: module_stem(node.module.rsplit(".", 1)[-1])
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
        for alias in node.names
    }


def scopes_of(sources: Sources) -> list[Scope]:
    return [
        Scope(module, function, own_nodes(function), imported)
        for module, tree in sources
        for imported in (imported_names(tree),)
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def callee_key(call: ast.Call, scope: Scope) -> Key | None:
    function = call.func
    if isinstance(function, ast.Name):
        return scope.imported.get(function.id, module_stem(scope.module)), function.id
    if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name):
        return function.value.id, function.attr
    return None


def parameters(function: Function) -> list[str]:
    arguments = function.args
    return [argument.arg for argument in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)]


def names_the_suffix(node: ast.AST) -> bool:
    return any(
        (isinstance(part, ast.Name) and part.id == SUFFIX_NAME)
        or (isinstance(part, ast.Attribute) and part.attr == SUFFIX_NAME)
        for part in ast.walk(node)
    )


def tainted(node: ast.expr, names: set[str], producers: set[Key], scope: Scope) -> bool:
    if isinstance(node, ast.Name):
        return node.id in names or TRANSCRIPT in node.id.lower()
    if isinstance(node, ast.Attribute):
        return TRANSCRIPT in ast.unparse(node).lower()
    if isinstance(node, ast.Call):
        return call_tainted(node, names, producers, scope)
    if isinstance(node, ast.BinOp):
        return names_the_suffix(node)
    if isinstance(node, (ast.Subscript, ast.Starred)):
        return tainted(node.value, names, producers, scope)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(tainted(element, names, producers, scope) for element in node.elts)
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        filtered = any(names_the_suffix(test) for generator in node.generators for test in generator.ifs)
        return filtered or tainted(node.elt, names, producers, scope)
    if isinstance(node, ast.IfExp):
        return tainted(node.body, names, producers, scope) or tainted(node.orelse, names, producers, scope)
    if isinstance(node, ast.BoolOp):
        return any(tainted(value, names, producers, scope) for value in node.values)
    return False


def call_tainted(node: ast.Call, names: set[str], producers: set[Key], scope: Scope) -> bool:
    if callee_key(node, scope) in producers:
        return True
    name = called_name(node)
    if name in PATH_KEEPERS and node.args:
        return tainted(node.args[PATH_ARGUMENT], names, producers, scope)
    if name == JOIN and node.args:
        return tainted(node.args[-1], names, producers, scope)
    return False


def target_names(target: ast.expr) -> set[str]:
    return {node.id for node in ast.walk(target) if isinstance(node, ast.Name)}


def bindings(node: ast.AST) -> Iterator[tuple[ast.expr, ast.expr]]:
    if isinstance(node, ast.Assign):
        yield from ((target, node.value) for target in node.targets)
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value is not None:
        yield node.target, node.value
    elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
        yield node.target, node.iter
    elif isinstance(node, ast.withitem) and node.optional_vars is not None:
        yield node.optional_vars, node.context_expr


def suffix_tested(nodes: Iterable[ast.AST]) -> set[str]:
    return {
        node.func.value.id
        for node in nodes
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == SUFFIX_TEST
        and isinstance(node.func.value, ast.Name)
        and any(names_the_suffix(argument) for argument in node.args)
    }


def local_taint(scope: Scope, producers: set[Key]) -> set[str]:
    names = set(scope.seeded) | {name for name in parameters(scope.function) if TRANSCRIPT in name.lower()}
    names |= suffix_tested(scope.nodes)
    grown = True
    while grown:
        grown = False
        for node in scope.nodes:
            for target, value in bindings(node):
                found = target_names(target) - names
                if found and tainted(value, names, producers, scope):
                    names |= found
                    grown = True
    return names


def returns_taint(scope: Scope, producers: set[Key]) -> bool:
    return any(
        isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom))
        and node.value is not None
        and tainted(node.value, scope.tainted, producers, scope)
        for node in scope.nodes
    )


def handed_parameters(call: ast.Call, callee: Function, scope: Scope, producers: set[Key]) -> set[str]:
    named = parameters(callee)
    if isinstance(call.func, ast.Attribute) and named and next(iter(named)) in BOUND_PARAMETERS:
        named = named[1:]
    found = {
        parameter
        for parameter, argument in zip(named, call.args, strict=False)
        if tainted(argument, scope.tainted, producers, scope)
    }
    return found | {
        keyword.arg
        for keyword in call.keywords
        if keyword.arg in named and tainted(keyword.value, scope.tainted, producers, scope)
    }


def spread(scopes: list[Scope]) -> set[Key]:
    by_key: dict[Key, list[Scope]] = {}
    for scope in scopes:
        by_key.setdefault(scope.key, []).append(scope)
    producers: set[Key] = set()
    changed = True
    while changed:
        changed = False
        for scope in scopes:
            scope.tainted = local_taint(scope, producers)
            if scope.key not in producers and returns_taint(scope, producers):
                producers.add(scope.key)
                changed = True
        for scope in scopes:
            for node in scope.nodes:
                if not isinstance(node, ast.Call):
                    continue
                key = callee_key(node, scope)
                for callee in by_key.get(key, []) if key is not None else []:
                    handed = handed_parameters(node, callee.function, scope, producers) - callee.seeded
                    if handed:
                        callee.seeded |= handed
                        changed = True
    return producers


def reads_a_transcript(node: ast.Call, scope: Scope, producers: set[Key]) -> bool:
    name = called_name(node)
    if name in RAW_CALLS:
        return True
    if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
        if node.func.value.id == RAW_MODULE:
            return True
    if name == SEEK:
        return GETSIZE in ast.unparse(node)
    return (
        name in FILE_READS
        and bool(node.args)
        and tainted(node.args[PATH_ARGUMENT], scope.tainted, producers, scope)
    )


def transcript_readers(sources: Sources) -> set[str]:
    scopes = scopes_of(sources)
    producers = spread(scopes)
    return {
        READER.format(module=scope.module, function=scope.function.name)
        for scope in scopes
        if any(isinstance(node, ast.Call) and reads_a_transcript(node, scope, producers) for node in scope.nodes)
    }


def reader_problems(sources: Sources, listed: frozenset[str] = LISTED_READERS) -> list[str]:
    readers = transcript_readers(sources)
    found = [UNLISTED_READER.format(reader=reader) for reader in sorted(readers - listed)]
    return found + [LISTED_READER_GONE.format(reader=reader) for reader in sorted(listed - readers)]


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


def problems(files: LintFiles, root: str = harness_root.PACKAGE) -> list[str]:
    sources = tree_sources(files, root)
    if not sources:
        return [NO_SOURCES.format(root=root)]
    return reader_problems(sources) + bookkeeping_queries(sources) + control_problems()


def planted(text: str) -> Sources:
    return [(PLANTED_MODULE, ast.parse(text))]


def planted_readers(text: str) -> set[str]:
    return transcript_readers(planted(text))


def planted_reader(function: str) -> str:
    return READER.format(module=PLANTED_MODULE, function=function)


def reader_controls() -> Iterable[tuple[bool, str]]:
    yield planted_reader("named_reader") in planted_readers(PLANTED_NAMED), NAMED_CONTROL
    yield planted_reader("listed_reader") in planted_readers(PLANTED_LISTED), LISTED_CONTROL
    yield planted_reader("handed_reader") in planted_readers(PLANTED_HANDED), HANDED_CONTROL
    yield not planted_readers(PLANTED_DERIVED), DERIVED_CONTROL
    yield planted_reader("raw_reader") in planted_readers(PLANTED_RAW), RAW_CONTROL
    listed = frozenset({planted_reader("named_reader")})
    yield reader_problems(planted(PLANTED_NAMED), listed) == [], LISTED_PASS_CONTROL
    yield bool(bookkeeping_queries(planted(PLANTED_BOOKKEEPING))), BOOKKEEPING_CONTROL
    yield not bookkeeping_queries(planted(PLANTED_KEPT)), KEPT_CONTROL


def control_problems() -> list[str]:
    return [message for held, message in reader_controls() if not held]
