import os
import sys

from harness.adapters import console_io, file_io
from harness.shared import fixture_teardown_lint, harness_root

VERDICT = "FIXTURE TEARDOWNS: {}\n"
JUDGED_FOLDERS = ("tests", "integration")


def main() -> int:
    roots = [os.path.join(harness_root.ROOT, name) for name in JUDGED_FOLDERS]
    problems = fixture_teardown_lint.problems(roots, file_io)
    console_io.write_out("".join(problem + "\n" for problem in problems))
    console_io.write_out(VERDICT.format("FAILED" if problems else "PASSED"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
