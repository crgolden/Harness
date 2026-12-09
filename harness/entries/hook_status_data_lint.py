import os
import sys

from harness.adapters import console_io, file_io, module_io
from harness.entries import hook_status_cli
from harness.hooks import invoke_hook_dispatcher
from harness.shared import harness_root
from harness.skills.hook_status import hook_status
from harness.skills.hook_status import hook_status_data_lint as lint

VERDICT = "HOOK-STATUS DATA: {}\n"
SKILL_FOLDER = harness_root.skill_folder(hook_status.SKILL)
HOOKS = os.path.join(harness_root.PACKAGE, "hooks")
HOOK_FOLDERS = (
    harness_root.PACKAGE,
    HOOKS,
    os.path.join(harness_root.PACKAGE, "adapters"),
    os.path.join(harness_root.PACKAGE, "entries"),
)
TEST_FOLDERS = (os.path.join(harness_root.ROOT, "tests"), os.path.join(harness_root.ROOT, "integration"))


def suite_file_names() -> list[str]:
    return [name for folder in TEST_FOLDERS for _, _, names in file_io.walk(folder) for name in names]


def main() -> int:
    page = hook_status_cli.page()
    gates = [name for name, _, _ in invoke_hook_dispatcher.PRE_GATES + invoke_hook_dispatcher.POST_REMINDERS]
    hooks = lint.hook_modules(file_io.list_dir(HOOKS) + file_io.list_dir(harness_root.PACKAGE))
    modules = {name: module_io.imported(name) for name in hook_status.GATE_MODULES}
    problems = lint.table_problems(page.rows, gates, hooks, HOOK_FOLDERS, file_io)
    problems += lint.harness_problems(page.rows, suite_file_names())
    problems += lint.signature_problems(hook_status.GATE_MODULES.values(), hook_status.load_signatures(modules, {}))
    problems += lint.doc_problems(file_io.read_text(os.path.join(SKILL_FOLDER, hook_status.MAP_DOC_FILE)), page.charts)
    problems += lint.missing(
        file_io.read_text(os.path.join(SKILL_FOLDER, lint.SKILL_FILE)), lint.SKILL_NAMES, lint.SKILL_NEVER_NAMES
    )
    problems += lint.missing(page.template, lint.PAGE_NEEDLES, lint.PAGE_NEVER_HOLDS)
    console_io.write_out("".join(problem + "\n" for problem in problems))
    console_io.write_out(VERDICT.format("FAILED" if problems else "PASSED"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
