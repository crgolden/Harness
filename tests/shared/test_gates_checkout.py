import os

from harness.shared import gates_checkout, workspace_names
from harness.testing import generated
from tests.words import folder, word


def test_must_name_the_folder_holding_the_gate_library() -> None:
    library = folder(word())
    script = os.path.join(library, generated.file_name(workspace_names.POWERSHELL_SUFFIX))
    assert gates_checkout.root({gates_checkout.GATE_LIBRARY: script}) == library


def test_must_name_no_folder_when_the_library_is_unset() -> None:
    assert gates_checkout.root({}) is None


def test_must_name_no_folder_when_the_library_is_blank() -> None:
    assert gates_checkout.root({gates_checkout.GATE_LIBRARY: generated.blank()}) is None


def test_control_a_library_padded_with_spaces_names_its_folder() -> None:
    library = folder(word())
    padded = (
        generated.blank()
        + os.path.join(library, generated.file_name(workspace_names.POWERSHELL_SUFFIX))
        + generated.blank()
    )
    assert gates_checkout.root({gates_checkout.GATE_LIBRARY: padded}) == library
