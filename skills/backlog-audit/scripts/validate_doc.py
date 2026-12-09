import os
import sys


def main() -> int:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir))
    from harness.entries import backlog_audit_validate_doc

    return backlog_audit_validate_doc.main(sys.argv[1:])


sys.exit(main())
