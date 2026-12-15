import sys
import time

from harness.adapters import file_io
from harness.entries import verdict_ledger_cli
from harness.shared import python_args
from harness.skills.repos_audit import findings_ledger


def main(arguments: list[str]) -> int:
    return verdict_ledger_cli.main(arguments, findings_ledger.ledger(file_io, time.gmtime), findings_ledger.USAGE)


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
