import os
import sys

FIRST_SEARCH_PATH = 0
ARGUMENTS_START = 1


def main() -> None:
    sys.path.insert(
        FIRST_SEARCH_PATH, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir)
    )
    from harness.entries import memory_audit_check_operator_quotes

    sys.exit(memory_audit_check_operator_quotes.main(sys.argv[ARGUMENTS_START:]))


main()
