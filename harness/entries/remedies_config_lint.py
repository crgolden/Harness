import os
import sys

from harness.adapters import console_io, file_io
from harness.shared import python_args
from harness.skills.repos_audit import remedies, remedies_config_lint


def config_path() -> str:
    return os.path.join(os.path.dirname(file_io.real_path(remedies.__file__)), remedies.CONFIG_FILE)


def main() -> int:
    path = config_path()
    code, lines = remedies_config_lint.run(file_io.read_text(path), path)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main())
