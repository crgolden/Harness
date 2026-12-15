import sys

from harness.adapters import console_io, file_io
from harness.shared import python_args
from harness.skills.memory_audit import find_links

USAGE_EXIT = 1


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[python_args.ARGUMENTS_START :] if argv is None else argv
    try:
        (memory_root,) = args
    except ValueError:
        console_io.write_error(find_links.USAGE + "\n")
        raise SystemExit(USAGE_EXIT) from None
    console_io.write_out("".join(line + "\n" for line in find_links.run(memory_root, file_io)))


if __name__ == python_args.SCRIPT_RUN_NAME:
    main()
