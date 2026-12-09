import re
from collections.abc import Mapping

from harness.shared import python_args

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
            found[match.group(3).strip()] = (int(match.group(1)), int(match.group(2)))
    return found


def added(baseline: Mapping[str, tuple[int, int]], measured: Spent) -> Spent:
    return {name: spent for name, spent in measured.items() if name not in baseline}
