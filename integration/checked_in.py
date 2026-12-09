import json
import os
from typing import Any

from harness.adapters import file_io
from harness.shared import harness_root, session_home, text_lines
from tests.contracts import file_reads


def stem(module_file: str) -> str:
    named, _ = os.path.splitext(os.path.basename(module_file))
    return named


ROOT = os.path.join(harness_root.INTEGRATION_DATA, stem(file_io.__file__))


def layout() -> file_reads.Layout:
    with open(ROOT + session_home.JSON_SUFFIX, encoding=text_lines.UTF8) as handle:
        return file_reads.Layout(**json.load(handle))


LAYOUT = layout()
MISSING = os.path.join(ROOT, LAYOUT.missing)


def module_data(module_file: str) -> dict[str, Any]:
    path = os.path.join(harness_root.INTEGRATION_DATA, stem(module_file) + session_home.JSON_SUFFIX)
    with open(path, encoding=text_lines.UTF8) as handle:
        named: dict[str, Any] = json.load(handle)
    return named
