import sys
import time

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args, run_manifest
from harness.skills.docs_audit import docs_manifest


def main(arguments: list[str]) -> int:
    parser = docs_manifest.parser()
    options = parser.parse_args(arguments)
    options.run = live_paths.argument(parser, options.run)
    options.docs_root = live_paths.argument(parser, options.docs_root)
    options.also = [live_paths.argument(parser, path) for path in options.also]
    docs = docs_manifest.Docs(file_io, live_paths.roots(), run_manifest.now, time.gmtime)
    code, lines = docs_manifest.run(options, docs)
    write = console_io.write_error if code else console_io.write_out
    write("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
