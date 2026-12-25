import os
from typing import Final

WINDOWS = "nt"
MACOS = "darwin"
POSIX_LOCKS = "fcntl"
ON_WINDOWS: Final = os.name == WINDOWS
