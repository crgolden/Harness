import os
import sys

from harness.adapters import console_io, file_io
from harness.skills.config_audit import find_config_readers


def main(argv: list[str] | None = None) -> int:
    args = find_config_readers.parser().parse_args(sys.argv[1:] if argv is None else argv)
    code, printed = find_config_readers.run(os.path.abspath(args.root), args.json, args.keys_only, file_io)
    write = console_io.write_error if code else console_io.write_out
    write(printed + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
