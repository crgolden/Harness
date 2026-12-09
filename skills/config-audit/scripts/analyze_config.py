import os
import sys


def main() -> int:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir))
    from harness.entries import config_audit_analyze_config

    return config_audit_analyze_config.main(sys.argv[1:])


sys.exit(main())
