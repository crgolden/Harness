import os
import re
from pathlib import Path

import pytest

from harness.adapters import file_io, module_io
from harness.shared import workspace_names
from harness.testing import generated

HYPHEN = "-"
ASSIGNMENT = """{name} = {value}
"""


def written(folder: Path, file_name: str, name: str, value: int) -> str:
    path = os.path.join(folder, file_name)
    file_io.write_text(path, ASSIGNMENT.format(name=name, value=value))
    return path


def test_control_a_python_file_with_a_hyphenated_name_loads_under_the_name_asked_for(tmp_path: Path) -> None:
    stem, name, value = generated.lowercase_token(), generated.uppercase_token(), generated.number()
    path = written(tmp_path, stem + HYPHEN + generated.file_name(workspace_names.PYTHON_SUFFIX), name, value)
    module = module_io.load(stem, path)
    assert (module.__name__, getattr(module, name)) == (stem, value)


def test_must_block_a_file_no_loader_reads_raises_import_error_naming_it(tmp_path: Path) -> None:
    file_name = generated.file_name(generated.extension())
    path = written(tmp_path, file_name, generated.uppercase_token(), generated.number())
    with pytest.raises(ImportError, match=re.escape(file_name)):
        module_io.load(generated.lowercase_token(), path)


def test_control_a_module_is_imported_by_its_name() -> None:
    assert module_io.imported(module_io.__name__) is module_io
