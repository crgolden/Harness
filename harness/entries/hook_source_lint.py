import sys

from harness.adapters import console_io, file_io
from harness.hooks import hook_source_lint

VERDICT = "HOOK SOURCE: {}\n"


def main() -> int:
    found = hook_source_lint.problems(file_io)
    console_io.write_out("".join(problem + "\n" for problem in found))
    console_io.write_out(VERDICT.format("FAILED" if found else "PASSED"))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
