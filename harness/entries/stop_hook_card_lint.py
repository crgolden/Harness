import sys

from harness.adapters import console_io, file_io
from harness.hooks import invoke_hook_dispatcher, stop_check, stop_hook_card_lint

VERDICT = "STOP HOOK CARD: {}\n"


def main() -> int:
    pointer, helps = stop_check.SLOT_MARK.format(stop_check.RULES_POINTER_SLOT), stop_check.said(stop_check.GATE_HELPS)
    shipped = stop_hook_card_lint.Shipped(
        read_only=stop_check.read_only_skills(files=file_io),
        refuser=stop_check.refused.__name__,
        helps=(helps, pointer, stop_check.SLOT_MARK.format(stop_check.GATE_HELPS_SLOT)),
        bugged=(pointer, stop_check.SLOT_MARK.format(stop_check.BUGGED_OPTION_SLOT)),
        help_lines=(helps, invoke_hook_dispatcher.GATE_HELPS, stop_check.said(stop_check.STOP_RULES_POINTER)),
    )
    problems = stop_hook_card_lint.problems(file_io, shipped)
    console_io.write_out("".join(problem + "\n" for problem in problems))
    console_io.write_out(VERDICT.format("FAILED" if problems else "PASSED"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
