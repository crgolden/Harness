import os
import sys

FIRST_SEARCH_PATH = 0
sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import declaration
from harness.shared import python_args

if __name__ == python_args.SCRIPT_RUN_NAME:
    code, text = declaration.run(sys.argv[python_args.ARGUMENTS_START :], live_adapters.live())
    console_io.write_out(text + "\n")
    sys.exit(code)
