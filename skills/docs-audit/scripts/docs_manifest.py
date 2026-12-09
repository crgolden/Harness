import os
import sys


def main() -> int:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir))
    from harness.entries import docs_audit_docs_manifest

    return docs_audit_docs_manifest.main(sys.argv[1:])


sys.exit(main())
