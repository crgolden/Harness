import ast
import operator
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from harness.shared import workspace_names

LAST_STATEMENT = -1

COMPARISON_OPERATOR = "core/ReplaceComparisonOperator_"
OPERATOR_SEPARATOR = "_"
EQUAL = "Eq"
NOT_EQUAL = "NotEq"
LESS = "Lt"
LESS_OR_EQUAL = "LtE"
GREATER = "Gt"
GREATER_OR_EQUAL = "GtE"
IS = "Is"
IS_NOT = "IsNot"
COMPARISONS: dict[str, Callable[[int, int], bool]] = {
    EQUAL: operator.eq,
    NOT_EQUAL: operator.ne,
    LESS: operator.lt,
    LESS_OR_EQUAL: operator.le,
    GREATER: operator.gt,
    GREATER_OR_EQUAL: operator.ge,
    IS: operator.eq,
    IS_NOT: operator.ne,
}
IDENTITIES = (IS, IS_NOT)
CACHED_INTEGERS = range(-5, 257)
SINGLE_COMPARISON = 1
SINGLE_BINDING = 1
MODULE_SEPARATOR = "."
FOLDER_SEPARATOR = "/"

type Position = tuple[int, int]
type Function = ast.FunctionDef | ast.AsyncFunctionDef
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


@dataclass
class Sources:
    read: Callable[[str], str]
    trees: dict[str, ast.Module | None] = field(default_factory=dict)

    def tree(self, rel: str) -> ast.Module | None:
        if rel not in self.trees:
            try:
                self.trees[rel] = ast.parse(self.read(rel))
            except OSError, ValueError, SyntaxError:
                self.trees[rel] = None
        return self.trees[rel]


def operator_pair(name: str) -> tuple[str, str] | None:
    if not name.startswith(COMPARISON_OPERATOR):
        return None
    original, _, replaced = name.removeprefix(COMPARISON_OPERATOR).partition(OPERATOR_SEPARATOR)
    return (original, replaced) if original in COMPARISONS and replaced in COMPARISONS else None


def integer(node: ast.expr) -> int | None:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = integer(node.operand)
        return None if inner is None else -inner
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    return None


def module_values(tree: ast.Module) -> dict[str, ast.expr]:
    return {
        target.id: node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def imported(tree: ast.Module) -> dict[str, str]:
    names: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module is not None and not node.level:
            names.update(
                {alias.asname or alias.name: node.module + MODULE_SEPARATOR + alias.name for alias in node.names}
            )
        if isinstance(node, ast.Import):
            names.update({alias.asname: alias.name for alias in node.names if alias.asname is not None})
    return names


def module_file(dotted: str) -> str:
    return dotted.replace(MODULE_SEPARATOR, FOLDER_SEPARATOR) + workspace_names.PYTHON_SUFFIX


def named_integer(module: str, name: str, sources: Sources) -> int | None:
    tree = sources.tree(module_file(module))
    value = module_values(tree).get(name) if tree is not None else None
    return None if value is None else integer(value)


def resolved(node: ast.expr, tree: ast.Module, sources: Sources) -> int | None:
    if isinstance(node, ast.Name):
        local = module_values(tree).get(node.id)
        if local is not None:
            return integer(local)
        dotted = imported(tree).get(node.id)
        if dotted is None:
            return None
        module, _, name = dotted.rpartition(MODULE_SEPARATOR)
        return named_integer(module, name, sources)
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        owner = imported(tree).get(node.value.id)
        return None if owner is None else named_integer(owner, node.attr, sources)
    return integer(node)


def comparison_at(tree: ast.Module, position: Position) -> ast.Compare | None:
    return next(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Compare)
            and len(node.ops) == SINGLE_COMPARISON
            and end_of(node.left) <= position < start_of(next(iter(node.comparators)))
        ),
        None,
    )


def start_of(node: ast.expr) -> Position:
    return node.lineno, node.col_offset


def end_of(node: ast.expr) -> Position:
    return node.end_lineno or node.lineno, node.end_col_offset or node.col_offset


def enclosing(tree: ast.Module, line: int) -> Function | None:
    holding = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.lineno <= line <= (node.end_lineno or line)
    ]
    return max(holding, key=lambda node: node.lineno, default=None)


def own_nodes(function: Function) -> Iterator[ast.AST]:
    pending = list(ast.iter_child_nodes(function))
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, SCOPES):
            pending.extend(ast.iter_child_nodes(node))


def parameters(function: Function) -> set[str]:
    arguments = function.args
    named = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]
    return {argument.arg for argument in named if argument is not None}


def stores(function: Function, name: str) -> list[ast.Name]:
    return [
        node
        for node in own_nodes(function)
        if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store)
    ]


def binding(function: Function, name: str) -> tuple[ast.Call, int | None] | None:
    if name in parameters(function) or len(stores(function, name)) != SINGLE_BINDING:
        return None
    for node in own_nodes(function):
        if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)):
            continue
        for target in node.targets:
            found = bound_position(target, name)
            if found is not None:
                return node.value, found.index
    return None


@dataclass(frozen=True)
class Bound:
    index: int | None


def bound_position(target: ast.expr, name: str) -> Bound | None:
    if isinstance(target, ast.Name):
        return Bound(None) if target.id == name else None
    if not isinstance(target, ast.Tuple):
        return None
    names = [part.id for part in target.elts if isinstance(part, ast.Name)]
    return Bound(names.index(name)) if name in names and len(names) == len(target.elts) else None


def returned_part(value: ast.expr | None, index: int | None) -> ast.expr | None:
    if index is None:
        return value
    if isinstance(value, ast.Tuple) and index < len(value.elts):
        return value.elts[index]
    return None


def returned_values(callee: Function, index: int | None, tree: ast.Module, sources: Sources) -> list[int] | None:
    if not callee.body or not isinstance(callee.body[LAST_STATEMENT], (ast.Return, ast.Raise)):
        return None
    values: list[int] = []
    for node in own_nodes(callee):
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return None
        if isinstance(node, ast.Return):
            part = returned_part(node.value, index)
            value = None if part is None else resolved(part, tree, sources)
            if value is None:
                return None
            values.append(value)
    return values


def left_values(compare: ast.Compare, tree: ast.Module, sources: Sources) -> list[int] | None:
    function = enclosing(tree, compare.lineno)
    found = binding(function, compare.left.id) if function and isinstance(compare.left, ast.Name) else None
    if found is None:
        return None
    call, index = found
    callees = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    callee = callees.get(call.func.id) if isinstance(call.func, ast.Name) else None
    return None if callee is None else returned_values(callee, index, tree, sources)


def agree(original: str, replaced: str, values: list[int], constant: int) -> bool:
    return all(COMPARISONS[original](value, constant) == COMPARISONS[replaced](value, constant) for value in values)


def equivalent(name: str, rel: str, position: Position, sources: Sources) -> bool:
    pair = operator_pair(name)
    tree = sources.tree(rel) if pair is not None else None
    compare = comparison_at(tree, position) if tree is not None else None
    constant = (
        resolved(next(iter(compare.comparators)), tree, sources) if compare is not None and tree is not None else None
    )
    if pair is None or compare is None or tree is None or constant is None:
        return False
    original, replaced = pair
    identity = original in IDENTITIES or replaced in IDENTITIES
    values = left_values(compare, tree, sources)
    if values is None:
        return identity and constant in CACHED_INTEGERS and COMPARISONS[original] is COMPARISONS[replaced]
    cached = all(value in CACHED_INTEGERS for value in [constant, *values])
    return (cached or not identity) and agree(original, replaced, values, constant)
