import os
import sys


def main() -> int:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir))
    from harness.entries import docs_audit_audit_artifact

    return docs_audit_audit_artifact.main(sys.argv[1:])


sys.exit(main())
