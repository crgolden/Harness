import dataclasses
import dis
import enum
import functools
import hashlib
import re
import types
from collections.abc import Callable, Iterable
from typing import Any, TypeGuard

from harness.shared import text_lines

type SourceDigest = Callable[[str], str]
type Visit = tuple[object, str | None]

KEY_CHARACTERS = 16
PACKAGE = __name__.partition(".")[0]
PACKAGE_PREFIX = PACKAGE + "."
MODULE_NAME = "__name__"
MODULE_ATTRIBUTE = "__module__"
DATACLASS_PARAMS = "__dataclass_params__"
PART_END = b"\0"
FIELD_END = PART_END.decode(text_lines.UTF8)
NAME_JOIN = "."
SCALARS = (str, bytes, int, float, complex, bool, type(None))
AGAIN = "again"
CODE = "code"
FUNCTION = "function"
PARTIAL = "partial"
METHOD = "method"
TUPLE = "tuple"
FROZENSET = "frozenset"
RECORD = "record"
NAMED = "named"
OUTSIDE = "outside"
OPAQUE = "opaque"
PATTERN = "pattern"
ENUM = "enum"
MODULE = "module"
FIELD_MARK = "="
IMPORT_NAME = "IMPORT_NAME"
IMPORT_FROM = "IMPORT_FROM"
INSTRUMENTED = "__instrumented__"
WRAPPED = "__wrapped__"


def measured_function(value: object) -> object:
    while isinstance(value, types.FunctionType) and value.__dict__.get(INSTRUMENTED) is True:
        value = value.__dict__[WRAPPED]
    return value


def in_package(module: object) -> TypeGuard[str]:
    return isinstance(module, str) and (module == PACKAGE or module.startswith(PACKAGE_PREFIX))


def encoded(*fields: object) -> bytes:
    return FIELD_END.join(str(field) for field in fields).encode(text_lines.UTF8)


@functools.cache
def reached_names(code: types.CodeType) -> tuple[str, ...]:
    names = set(code.co_names)
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            names.update(reached_names(constant))
    return tuple(sorted(names))


@functools.cache
def body_imports(code: types.CodeType) -> tuple[tuple[str, str | None], ...]:
    found: list[tuple[str, str | None]] = []
    if any(in_package(name) for name in code.co_names):
        importing: str | None = None
        for instruction in dis.get_instructions(code):
            if instruction.opname == IMPORT_NAME:
                importing = instruction.argval
                found.append((instruction.argval, None))
            elif instruction.opname == IMPORT_FROM and importing is not None:
                found.append((importing, instruction.argval))
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            found.extend(body_imports(constant))
    return tuple(found)


def body_import_names(code: types.CodeType) -> list[str]:
    names: set[str] = set()
    for module, name in body_imports(code):
        if in_package(module):
            names.add(module)
            if name is not None:
                names.add(module + NAME_JOIN + name)
    return sorted(names)


def cell_values(function: types.FunctionType) -> list[object]:
    found: list[object] = []
    for cell in function.__closure__ or ():
        try:
            found.append(cell.cell_contents)
        except ValueError:
            continue
    return found


def named_values(function: types.FunctionType) -> list[tuple[str, object, str | None]]:
    module_globals = function.__globals__
    home = module_globals.get(MODULE_NAME)
    reachable = {id(value): value for value in (*module_globals.values(), *cell_values(function))}
    modules = sorted(
        (value for value in reachable.values() if isinstance(value, types.ModuleType)),
        key=lambda module: module.__name__,
    )
    found: list[tuple[str, object, str | None]] = []
    for name in reached_names(function.__code__):
        if name in module_globals:
            found.append((NAMED + FIELD_MARK + name, module_globals[name], home))
            continue
        found.extend(
            (NAMED + FIELD_MARK + module.__name__ + NAME_JOIN + name, vars(module)[name], module.__name__)
            for module in modules
            if in_package(module.__name__) and name in vars(module)
        )
    return found


def global_values(function: types.FunctionType) -> list[Visit]:
    home = function.__globals__.get(MODULE_NAME)
    return [visit for name, value, owner in named_values(function) for visit in ((name, home), (value, owner))]


def function_children(function: types.FunctionType) -> list[Visit]:
    if not in_package(function.__module__):
        return []
    home = function.__globals__.get(MODULE_NAME)
    visits: list[Visit] = [(function.__code__, home)]
    visits.extend((default, home) for default in function.__defaults__ or ())
    visits.extend((default, home) for default in sorted((function.__kwdefaults__ or {}).items()))
    visits.extend((held, home) for held in cell_values(function))
    visits.extend(global_values(function))
    return visits


def frozen_fields(value: object) -> tuple[tuple[str, object], ...] | None:
    if not dataclasses.is_dataclass(value) or isinstance(value, type):
        return None
    if not getattr(type(value), DATACLASS_PARAMS).frozen:
        return None
    return tuple((field.name, getattr(value, field.name)) for field in dataclasses.fields(value))


def frozen_record(value: object) -> bool:
    return frozen_fields(value) is not None


def children(value: object, home: str | None) -> list[Visit]:
    if isinstance(value, (tuple, frozenset)):
        return [(element, home) for element in value]
    if isinstance(value, functools.partial):
        keywords = tuple(sorted(value.keywords.items()))
        return [(value.func, home), (value.args, home), (keywords, home)]
    if isinstance(value, types.MethodType):
        return [(value.__func__, home)]
    if isinstance(value, types.FunctionType):
        return function_children(value)
    if isinstance(value, types.CodeType):
        return [(constant, home) for constant in value.co_consts]
    fields = frozen_fields(value)
    return [] if fields is None else [(fields, home)]


def opaque(value: object, home: str | None, source_digest: SourceDigest) -> bytes:
    kind = type(value)
    defined = getattr(value, MODULE_ATTRIBUTE, None) if isinstance(value, type) else None
    owners = sorted({module for module in (home, kind.__module__, defined) if in_package(module)})
    return encoded(OPAQUE, kind.__module__, kind.__qualname__, *(source_digest(owner) for owner in owners))


def leaf(value: object) -> bytes | None:
    if isinstance(value, SCALARS):
        return encoded(type(value).__qualname__, repr(value))
    if isinstance(value, re.Pattern):
        return encoded(PATTERN, repr(value.pattern), value.flags)
    if isinstance(value, enum.Enum):
        return encoded(ENUM, type(value).__qualname__, value.name)
    if isinstance(value, types.ModuleType):
        return encoded(MODULE, value.__name__)
    module = getattr(value, MODULE_ATTRIBUTE, None)
    if isinstance(value, (types.BuiltinFunctionType, type)) and not in_package(module):
        return encoded(OUTSIDE, module, value.__qualname__)
    return None


def part_of(value: object, home: str | None, source_digest: SourceDigest) -> bytes:
    if isinstance(value, tuple):
        return encoded(TUPLE, len(value))
    if isinstance(value, frozenset):
        return encoded(FROZENSET, len(value))
    if isinstance(value, functools.partial):
        return encoded(PARTIAL)
    if isinstance(value, types.MethodType):
        return encoded(METHOD)
    if isinstance(value, types.FunctionType) and not in_package(value.__module__):
        return encoded(OUTSIDE, value.__module__, value.__qualname__)
    if isinstance(value, types.FunctionType):
        imports = (source_digest(name) for name in body_import_names(value.__code__))
        return encoded(FUNCTION, value.__qualname__, *imports)
    if isinstance(value, types.CodeType):
        return encoded(CODE) + PART_END + value.co_code + PART_END + encoded(*value.co_names)
    if frozen_record(value):
        return opaque(value, None, source_digest) + PART_END + encoded(RECORD)
    return opaque(value, home, source_digest)


def ordered(visits: list[Visit], source_digest: SourceDigest) -> list[Visit]:
    return sorted(visits, key=lambda visit: walk_key([visit], source_digest))


def walk_key(roots: list[Visit], source_digest: SourceDigest) -> str:
    digest = hashlib.sha256()
    seen: set[int] = set()
    held: list[object] = []
    pending = list(reversed(roots))
    while pending:
        held_value, home = pending.pop()
        value = measured_function(held_value)
        part = leaf(value)
        if part is None and id(value) in seen:
            part = encoded(AGAIN)
        elif part is None:
            seen.add(id(value))
            held.append(value)
            part = part_of(value, home, source_digest)
            visits = children(value, home)
            if isinstance(value, frozenset):
                visits = ordered(visits, source_digest)
            pending.extend(reversed(visits))
        digest.update(part + PART_END)
    return digest.hexdigest()[:KEY_CHARACTERS]


def key_of(values: Iterable[Any], source_digest: SourceDigest) -> str:
    return walk_key([(value, None) for value in values], source_digest)


def walked_callable(held_value: object) -> bool:
    value = measured_function(held_value)
    if isinstance(value, types.FunctionType):
        return in_package(value.__module__)
    return isinstance(value, (functools.partial, types.MethodType))


def global_signature(value: object, held: list[object], visiting: frozenset[int]) -> object:
    return signature(value, held, visiting) if walked_callable(value) else id(value)


def named_globals(
    function: types.FunctionType, held: list[object], visiting: frozenset[int]
) -> tuple[tuple[str, object], ...]:
    named = named_values(function)
    held.extend(value for _, value, _ in named)
    return tuple((name, global_signature(value, held, visiting)) for name, value, _ in named)


def function_signature(value: types.FunctionType, held: list[object], visiting: frozenset[int]) -> tuple[object, ...]:
    keywords = sorted((value.__kwdefaults__ or {}).items())
    return (
        value.__code__,
        value.__module__,
        value.__qualname__,
        id(value.__globals__),
        named_globals(value, held, visiting),
        tuple(signature(default, held, visiting) for default in value.__defaults__ or ()),
        tuple((name, signature(default, held, visiting)) for name, default in keywords),
        tuple(cell_signature(cell, held, visiting) for cell in cell_values(value)),
    )


def signature(held_value: object, held: list[object], visiting: frozenset[int] = frozenset()) -> tuple[object, object]:
    value = measured_function(held_value)
    if isinstance(value, types.FunctionType) and id(value) in visiting:
        return AGAIN, id(value)
    if isinstance(value, types.FunctionType):
        return FUNCTION, function_signature(value, held, visiting | {id(value)})
    if isinstance(value, functools.partial):
        keywords = tuple(sorted(value.keywords.items()))
        return PARTIAL, (signature(value.func, held, visiting), value.args, keywords)
    if isinstance(value, types.MethodType):
        return METHOD, signature(value.__func__, held, visiting)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        fields = dataclasses.fields(value)
        return type(value), tuple(signature(getattr(value, field.name), held, visiting) for field in fields)
    if isinstance(value, tuple):
        return TUPLE, tuple(signature(element, held, visiting) for element in value)
    return type(value), value


def cell_signature(value: object, held: list[object], visiting: frozenset[int]) -> object:
    held.append(value)
    if isinstance(value, (types.FunctionType, functools.partial, types.MethodType)):
        return signature(value, held, visiting)
    return (type(value), value) if isinstance(value, SCALARS) else id(value)


KEYS: dict[object, tuple[str, list[Any]]] = {}


def code_key(values: Iterable[Any], source_digest: SourceDigest) -> str:
    listed = list(values)
    held: list[object] = [*listed]
    try:
        memo_key: object = (source_digest, tuple(signature(value, held) for value in listed))
        hash(memo_key)
    except TypeError:
        return key_of(listed, source_digest)
    found = KEYS.get(memo_key)
    if found is None:
        found = KEYS[memo_key] = key_of(listed, source_digest), held
    key, _ = found
    return key
