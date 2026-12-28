import os
import tempfile
from datetime import UTC, datetime

from harness import failed_launches
from harness.adapters import appending_io


def same_folder(first: str, second: str) -> bool:
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def record(hook: str, raw: bytes, failure: BaseException, response: str | None) -> None:
    now = datetime.now(UTC)
    root = failed_launches.account_root(os.environ, tempfile.gettempdir(), same_folder)
    path = failed_launches.log_path(hook, root, now)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    appending_io.append_text(path, failed_launches.line(raw, failure, response, now), failed_launches.UTF8)
