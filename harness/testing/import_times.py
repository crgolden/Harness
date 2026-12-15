import re
from collections.abc import Mapping

from harness.shared import python_args

SELF_GROUP = 1
CUMULATIVE_GROUP = 2
MODULE_GROUP = 3

IMPLEMENTATION_OPTION = "-X"
IMPORT_TIME = "importtime"
EMPTY_PROGRAM = "pass"
IMPORT_STATEMENT = "import {module}"
REPORT_LINE = re.compile(r"^import time:\s+(\d+)\s+\|\s+(\d+)\s+\|\s+(\S.*)$")

type Spent = dict[str, tuple[int, int]]


def arguments(program: str) -> list[str]:
    return [IMPLEMENTATION_OPTION, IMPORT_TIME, python_args.INLINE_OPTION, program]


def importing(module: str) -> str:
    return IMPORT_STATEMENT.format(module=module)


def parsed(report: str) -> Spent:
    found: Spent = {}
    for line in report.splitlines():
        match = REPORT_LINE.match(line)
        if match:
            found[match.group(MODULE_GROUP).strip()] = (
                int(match.group(SELF_GROUP)),
                int(match.group(CUMULATIVE_GROUP)),
            )
    return found


def added(baseline: Mapping[str, tuple[int, int]], measured: Spent) -> Spent:
    return {name: spent for name, spent in measured.items() if name not in baseline}
