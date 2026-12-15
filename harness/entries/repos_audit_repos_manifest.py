import os
import sys

from harness.adapters import console_io
from harness.entries import live_adapters, live_paths, repos_audit_context
from harness.shared import claude_temp, python_args
from harness.skills.repos_audit import common, repos_manifest


def main(arguments: list[str]) -> int:
    parser = repos_manifest.parser()
    options = parser.parse_args(arguments)
    options.workspace = live_paths.argument(parser, options.workspace)
    named: list[str] = []
    if options.run is None and options.run_id is not None:
        audits = claude_temp.audits_root_of(live_adapters.live())
        options.run = os.path.join(audits, common.REPOS_AUDIT, options.run_id)
        named.append(repos_manifest.RUN_LINE.format(run=options.run))
    options.run = live_paths.argument(parser, options.run)
    code, lines = repos_manifest.run(options, repos_audit_context.audit())
    write = console_io.write_error if code else console_io.write_out
    write("".join(line + "\n" for line in [*named, *lines]))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
