import sys

from harness.adapters import console_io, file_io, module_io
from harness.hooks import hook_source_lint
from harness.shared import exit_codes, harness_root, python_args
from harness.transcripts import session

VERDICT = "HOOK SOURCE: {}\n"


def main() -> int:
    found = hook_source_lint.problems(file_io, module_io.imported)
    found += session.changed_tables(harness_root.LANDED_TABLES, file_io.read_text(harness_root.LANDED_TABLES))
    console_io.write_out("".join(problem + "\n" for problem in found))
    console_io.write_out(VERDICT.format(exit_codes.FAILED_VERDICT if found else exit_codes.PASSED_VERDICT))
    return exit_codes.FAILED if found else exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main())
