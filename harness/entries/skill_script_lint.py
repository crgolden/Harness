import sys

from harness.adapters import console_io, file_io
from harness.shared import harness_root, skill_script_lint

VERDICT = "SKILL SCRIPTS: {}\n"


def main() -> int:
    problems = skill_script_lint.problems(harness_root.SKILLS, file_io)
    console_io.write_out("".join(problem + "\n" for problem in problems))
    console_io.write_out(VERDICT.format("FAILED" if problems else "PASSED"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
