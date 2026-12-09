import os
import sys


def main() -> int:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir))
    from harness.entries import backlog_audit_check_migrated

    return backlog_audit_check_migrated.main(sys.argv[1:])


sys.exit(main())
