import os
import sys

from harness.adapters import console_io, file_io, module_io
from harness.entries import hook_status_cli
from harness.hooks import invoke_hook_dispatcher
from harness.shared import exit_codes, harness_root, python_args
from harness.skills.hook_status import hook_status
from harness.skills.hook_status import hook_status_data_lint as lint

VERDICT = "HOOK-STATUS DATA: {}\n"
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
    problems += lint.diagram_problems(page.charts)
    problems += lint.missing(page.template, lint.PAGE_NEEDLES, lint.PAGE_NEVER_HOLDS)
    console_io.write_out("".join(problem + "\n" for problem in problems))
    console_io.write_out(VERDICT.format(exit_codes.FAILED_VERDICT if problems else exit_codes.PASSED_VERDICT))
    return exit_codes.FAILED if problems else exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main())
