import sys

from harness.adapters import console_io, file_io
from harness.skills.memory_audit import find_links

USAGE_EXIT = 1


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        console_io.write_error(find_links.USAGE + "\n")
        raise SystemExit(USAGE_EXIT)
    console_io.write_out("".join(line + "\n" for line in find_links.run(args[0], file_io)))


if __name__ == "__main__":
    main()
