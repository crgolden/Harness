import os
import sys


def main() -> None:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir))
    from harness.entries import memory_audit_doc_refs

    sys.exit(memory_audit_doc_refs.main(sys.argv[1:]))


main()
