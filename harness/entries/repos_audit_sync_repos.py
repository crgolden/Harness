import sys

from harness.adapters import console_io
from harness.entries import live_paths, repos_audit_context
from harness.shared import python_args
from harness.skills.repos_audit import sync_repos


def main(arguments: list[str]) -> int:
    parser = sync_repos.parser()
    options = parser.parse_args(arguments)
    options.run = live_paths.argument(parser, options.run)
    code, lines = sync_repos.run(options, repos_audit_context.audit())
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
