import os
import sys

from harness.adapters import console_io, file_io
from harness.shared import harness_root
from harness.skills.parking_lot import parking_lot, parking_lot_page_lint

VERDICT = "PARKING-LOT PAGE: {}\n"
TEMPLATE = os.path.join(harness_root.skill_folder(parking_lot.SKILL), *parking_lot.TEMPLATE_PARTS)


def main() -> int:
    template = parking_lot.template_text(TEMPLATE, file_io)
    problems = parking_lot_page_lint.page_problems(template, parking_lot_page_lint.MARKERS)
    console_io.write_out("".join(problem + "\n" for problem in problems))
    console_io.write_out(VERDICT.format("FAILED" if problems else "PASSED"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
