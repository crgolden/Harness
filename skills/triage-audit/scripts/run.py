import os
import sys


def main() -> None:
    here = os.path.dirname(os.path.realpath(__file__))
    sys.path.insert(0, os.path.join(here, os.pardir, os.pardir, os.pardir))
    from harness.entries import skill_command

    sys.exit(skill_command.main([os.path.basename(os.path.dirname(here)), *sys.argv[1:]]))


main()
