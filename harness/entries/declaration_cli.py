import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import declaration

if __name__ == "__main__":
    code, text = declaration.run(sys.argv[1:], live_adapters.live())
    console_io.write_out(text + "\n")
    sys.exit(code)
