import os
from collections.abc import Mapping

from harness import ports
from harness.shared import env_names


def root_in(environ: Mapping[str, str]) -> str | None:
    return environ.get(env_names.HARNESS_TRIAGE_ROOT) or None


def confined(path: object, base: str | None, files: ports.RealPaths) -> str | None:
    if not base or not isinstance(path, str) or not path:
        return None
    base = files.real_path(base)
    resolved = files.real_path(path)
    if resolved != base and not resolved.startswith(base + os.sep):
        return None
    return resolved
