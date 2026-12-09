from collections.abc import Mapping

MASTER_SESSION_VARIABLE = "MASTER_SESSION"
MASTER_WAKE_VARIABLE = "MASTER_WAKE"
POKE_VARIABLE = "HARNESS_SESSION_POKE"
SET = "1"


def runs_as(variable: str, environ: Mapping[str, str]) -> bool:
    return environ.get(variable) == SET
