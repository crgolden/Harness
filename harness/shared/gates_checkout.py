import os
from collections.abc import Mapping

GATE_LIBRARY = "GATE_LIBRARY"


def root(environ: Mapping[str, str]) -> str | None:
    library = environ.get(GATE_LIBRARY)
    if library is None or not library.strip():
        return None
    return os.path.dirname(library.strip())
