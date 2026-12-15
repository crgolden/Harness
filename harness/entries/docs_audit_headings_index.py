import sys

from harness.adapters import console_io, file_io
from harness.shared import python_args
from harness.skills.docs_audit import headings_index


def main(argv: list[str] | None = None) -> None:
    lines = headings_index.run(sys.argv[python_args.ARGUMENTS_START :] if argv is None else argv, file_io)
    console_io.write_out("".join(line + "\n" for line in lines))


if __name__ == python_args.SCRIPT_RUN_NAME:
    main()
