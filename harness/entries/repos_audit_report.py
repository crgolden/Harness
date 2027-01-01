import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths, remedies_config_lint, repos_audit_context
from harness.shared import harness_root, python_args
from harness.skills.repos_audit import findings_ledger, report


def main(arguments: list[str]) -> int:
    parser = report.parser()
    options = parser.parse_args(arguments)
    options.run = live_paths.argument(parser, options.run)
    options.out = live_paths.argument(parser, options.out)
    audit = repos_audit_context.audit()
    path = remedies_config_lint.config_path()
    code, lines = report.run(
        options,
        file_io.read_text(path),
        path,
        audit.files,
        findings_ledger.ledger(audit.files, audit.clock),
        file_io.read_text(harness_root.REPORT_HEAD),
    )
    write = console_io.write_error if code else console_io.write_out
    write("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
