import importlib
import importlib.util
import os
import types


def imported(name: str) -> types.ModuleType:
    return importlib.import_module(name)


def load(module_name: str, path: str | os.PathLike[str]) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
