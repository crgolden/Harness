import os
import sys

FIRST_SEARCH_PATH = 0


def main() -> int:
    sys.path.insert(
        FIRST_SEARCH_PATH, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir)
    )
    from harness.entries import config_audit_find_config_readers

    return config_audit_find_config_readers.main()


raise SystemExit(main())
