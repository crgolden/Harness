import pytest

from harness.hooks import gate_cadence_check as cadence
from tests.words import line, word


@pytest.mark.parametrize("option", cadence.MYPY_VERSION_OPTIONS)
def test_control_a_version_query_is_no_gate_step(option: str) -> None:
    assert cadence.RE_GATE_STEP.search(line(cadence.MYPY, option)) is None


def test_must_block_mypy_over_a_path_is_a_gate_step() -> None:
    assert cadence.RE_GATE_STEP.search(line(cadence.MYPY, word())) is not None


@pytest.mark.parametrize("option", cadence.MYPY_VERSION_OPTIONS)
def test_must_block_a_version_flag_beside_a_path_is_a_gate_step(option: str) -> None:
    assert cadence.RE_GATE_STEP.search(line(cadence.MYPY, option, word())) is not None
