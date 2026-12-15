import os
import sys

FIRST_SEARCH_PATH = 0
ARGUMENTS_START = 1


def main() -> int:
    sys.path.insert(
        FIRST_SEARCH_PATH, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir)
    )
    from harness.entries import repos_audit_findings_ledger

    return repos_audit_findings_ledger.main(sys.argv[ARGUMENTS_START:])


sys.exit(main())
