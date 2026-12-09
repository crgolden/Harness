import ast
import os
from collections.abc import Iterator

from harness.ports import SourceFiles

EXIT_CALLS = {"sys.exit", "exit", "quit", "os._exit"}
INIT = "__init__"
EXIT_AT = "{file}:{line}"


def module_file(name: str, root: str, files: SourceFiles) -> str | None:
    base = os.path.join(root, *name.split("."))
    return next((path for path in (base + ".py", os.path.join(base, INIT + ".py")) if files.is_file(path)), None)


def named_modules(tree: ast.AST, package: str) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module
            yield from (f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith(package + "."):
            yield node.value


def reached_modules(start: str, root: str, files: SourceFiles) -> dict[str, str]:
    package = start.split(".")[0]
    reached: dict[str, str] = {}
    waiting = [start]
    while waiting:
        name = waiting.pop()
        path = None if name in reached else module_file(name, root, files)
        if path is None:
            continue
        reached[name] = path
        waiting.extend(named_modules(ast.parse(files.read_text(path)), package))
    return reached


def is_main_guard(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "__name__"
    )


def is_exit(node: ast.AST) -> bool:
    if isinstance(node, ast.Call):
        called = ast.unparse(node.func)
        return called in EXIT_CALLS or (called.endswith(".error") and "parser" in called)
    return isinstance(node, ast.Raise) and node.exc is not None and "SystemExit" in ast.unparse(node.exc)


def exit_lines(tree: ast.AST) -> Iterator[int]:
    for child in ast.iter_child_nodes(tree):
        if is_main_guard(child):
            continue
        if is_exit(child):
            yield getattr(child, "lineno", 0)
        yield from exit_lines(child)


def in_process_exits(reached: dict[str, str], root: str, files: SourceFiles) -> list[str]:
    found: list[str] = []
    for path in reached.values():
        tree = ast.parse(files.read_text(path))
        name = os.path.relpath(path, root).replace(os.sep, "/")
        found.extend(EXIT_AT.format(file=name, line=line) for line in exit_lines(tree))
    return sorted(found)
