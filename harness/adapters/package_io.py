import functools
import hashlib
import importlib.machinery
import sys
from collections.abc import Sequence

from harness.shared import code_digest

UNREADABLE_SOURCE = "unreadable"
FILE_ATTRIBUTE = "__file__"
PATH_ATTRIBUTE = "__path__"
READ_BYTES = "rb"


def search_locations(name: str) -> Sequence[str] | None:
    module = sys.modules.get(name)
    if module is not None:
        return getattr(module, PATH_ATTRIBUTE, None)
    spec = unloaded_spec(name)
    return spec.submodule_search_locations if spec is not None else None


def unloaded_spec(name: str) -> importlib.machinery.ModuleSpec | None:
    parent, _, _ = name.rpartition(code_digest.NAME_JOIN)
    locations = search_locations(parent) if parent else None
    if parent and locations is None:
        return None
    return importlib.machinery.PathFinder.find_spec(name, locations)


def module_file(name: str) -> str | None:
    module = sys.modules.get(name)
    if module is not None:
        path = getattr(module, FILE_ATTRIBUTE, None)
        return path if isinstance(path, str) else None
    spec = unloaded_spec(name)
    return spec.origin if spec is not None and spec.has_location else None


@functools.cache
def module_digest(name: str) -> str:
    path = module_file(name)
    if not path:
        return UNREADABLE_SOURCE + code_digest.NAME_JOIN + name
    try:
        with open(path, READ_BYTES) as handle:
            return hashlib.sha256(handle.read()).hexdigest()[: code_digest.KEY_CHARACTERS]
    except OSError:
        return UNREADABLE_SOURCE + code_digest.NAME_JOIN + name
