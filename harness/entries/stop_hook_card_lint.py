import sys

from harness.adapters import console_io, file_io
from harness.hooks import invoke_hook_dispatcher, stop_check, stop_hook_card_lint
from harness.shared import exit_codes, python_args

VERDICT = "STOP HOOK CARD: {}\n"


def main() -> int:
    pointer, helps = stop_check.SLOT_MARK.format(stop_check.RULES_POINTER_SLOT), stop_check.said(stop_check.HOOK_HELPS)
    shipped = stop_hook_card_lint.Shipped(
        refuser=stop_check.refused.__name__,
        helps=(helps, pointer, stop_check.SLOT_MARK.format(stop_check.HOOK_HELPS_SLOT)),
        bugged=(pointer, stop_check.SLOT_MARK.format(stop_check.BUGGED_OPTION_SLOT)),
        help_lines=(helps, invoke_hook_dispatcher.CHECKS_HELP, stop_check.said(stop_check.STOP_RULES_POINTER)),
    )
    problems = stop_hook_card_lint.problems(file_io, shipped)
    console_io.write_out("".join(problem + "\n" for problem in problems))
    console_io.write_out(VERDICT.format(exit_codes.FAILED_VERDICT if problems else exit_codes.PASSED_VERDICT))
    return exit_codes.FAILED if problems else exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main())
