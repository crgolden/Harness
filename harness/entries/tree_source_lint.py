import sys

from harness.adapters import console_io, file_io
from harness.shared import harness_root, tree_source_lint

VERDICT = "TREE SOURCES: {}\n"


def main() -> int:
    problems = tree_source_lint.problems(harness_root.ROOT, file_io)
    console_io.write_out("".join(problem + "\n" for problem in problems))
    console_io.write_out(VERDICT.format("FAILED" if problems else "PASSED"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
