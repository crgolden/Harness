import sys
import time

from harness.adapters import file_io
from harness.entries import verdict_ledger_cli
from harness.skills.docs_audit import claim_ledger


def main(arguments: list[str]) -> int:
    return verdict_ledger_cli.main(arguments, claim_ledger.ledger(file_io, time.gmtime), claim_ledger.USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
