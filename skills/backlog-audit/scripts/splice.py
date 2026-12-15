import os
import sys

FIRST_SEARCH_PATH = 0


def main() -> None:
    sys.path.insert(
        FIRST_SEARCH_PATH, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir)
    )
    from harness.entries import backlog_audit_splice

    backlog_audit_splice.main()


main()
