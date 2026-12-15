import sys

from harness.adapters import console_io, file_io
from harness.shared import exit_codes, harness_root, python_args, skill_script_lint

VERDICT = "SKILL SCRIPTS: {}\n"


def main() -> int:
    problems = skill_script_lint.problems(harness_root.SKILLS, file_io)
    console_io.write_out("".join(problem + "\n" for problem in problems))
    console_io.write_out(VERDICT.format(exit_codes.FAILED_VERDICT if problems else exit_codes.PASSED_VERDICT))
    return exit_codes.FAILED if problems else exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main())
