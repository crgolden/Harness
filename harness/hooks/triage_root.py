from collections.abc import Mapping

from harness.shared import env_names


def roots_in(environ: Mapping[str, str]) -> list[str]:
    root = environ.get(env_names.HARNESS_TRIAGE_ROOT)
    return [root] if root else []
