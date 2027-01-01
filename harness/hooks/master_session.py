from collections.abc import Mapping

MASTER_SESSION_VARIABLE = "MASTER_SESSION"
MASTER_WAKE_VARIABLE = "MASTER_WAKE"
POKE_VARIABLE = "HARNESS_SESSION_POKE"
CARETAKER_RUN_VARIABLE = "HARNESS_CARETAKER_RUN"
SET = "1"


def runs_as(variable: str, environ: Mapping[str, str]) -> bool:
    return environ.get(variable) == SET


def unattended(environ: Mapping[str, str]) -> bool:
    return runs_as(MASTER_SESSION_VARIABLE, environ) or runs_as(CARETAKER_RUN_VARIABLE, environ)
