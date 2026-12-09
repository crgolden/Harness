import os
import sys


def main() -> None:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, os.pardir, os.pardir))
    from harness.entries import artifact_usage_artifact_usage

    sys.exit(artifact_usage_artifact_usage.main(sys.argv[1:]))


main()
