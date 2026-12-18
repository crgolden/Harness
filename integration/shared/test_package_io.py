import hashlib
import sys
import types
from pathlib import Path

import pytest

from harness.adapters import package_io
from harness.shared import code_digest, text_lines


def test_must_digest_a_loaded_module_by_its_source_bytes() -> None:
    source = Path(code_digest.__file__).read_bytes()
    expected = hashlib.sha256(source).hexdigest()[: code_digest.KEY_CHARACTERS]
    assert package_io.module_digest(code_digest.__name__) == expected


def test_must_name_a_loaded_module_whose_source_cannot_be_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    name = code_digest.PACKAGE_PREFIX + tmp_path.name
    module = types.ModuleType(name)
    module.__file__ = str(tmp_path / name)
    monkeypatch.setitem(sys.modules, name, module)
    assert package_io.module_digest(name) == package_io.UNREADABLE_SOURCE + code_digest.NAME_JOIN + name


def test_must_name_a_module_that_does_not_exist_without_reading_any_source() -> None:
    absent = code_digest.PACKAGE_PREFIX + package_io.UNREADABLE_SOURCE
    assert package_io.module_digest(absent) == package_io.UNREADABLE_SOURCE + code_digest.NAME_JOIN + absent


def test_must_find_the_source_of_a_module_that_is_not_loaded_without_importing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name, source = text_lines.__name__, text_lines.__file__
    parent, _, _ = name.rpartition(code_digest.NAME_JOIN)
    monkeypatch.delitem(sys.modules, name)
    monkeypatch.delitem(sys.modules, parent)
    assert (package_io.module_file(name), name in sys.modules, parent in sys.modules) == (source, False, False)


def test_control_an_attribute_of_a_plain_module_has_no_source() -> None:
    assert package_io.module_file(text_lines.__name__ + code_digest.NAME_JOIN + text_lines.UTF8) is None
