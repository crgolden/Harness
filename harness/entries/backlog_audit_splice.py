import os

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args
from harness.skills.backlog_audit import splice


def main(argv: list[str] | None = None) -> int:
    ap = splice.parser()
    a = ap.parse_args(argv)
    a.doc = os.path.normpath(live_paths.argument(ap, a.doc))
    a.anchors = live_paths.argument(ap, a.anchors)
    a.new_file = live_paths.argument(ap, a.new_file)
    outcome = splice.run(ap, a, file_io)
    write = console_io.write_error if outcome.code else console_io.write_out
    write("".join(line + "\n" for line in outcome.lines))
    return outcome.code


if __name__ == python_args.SCRIPT_RUN_NAME:
    raise SystemExit(main())
