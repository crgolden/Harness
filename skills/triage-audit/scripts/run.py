import os
import sys

FIRST_SEARCH_PATH = 0
ARGUMENTS_START = 1


def main() -> None:
    here = os.path.dirname(os.path.realpath(__file__))
    sys.path.insert(FIRST_SEARCH_PATH, os.path.join(here, os.pardir, os.pardir, os.pardir))
    from harness.entries import skill_command

    sys.exit(skill_command.main([os.path.basename(os.path.dirname(here)), *sys.argv[ARGUMENTS_START:]]))


main()
