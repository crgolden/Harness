from collections.abc import Iterator

import pytest

from harness.shared import checkout_status
from tests import fakes


@pytest.fixture(autouse=True)
def transcripts_read_only_through_the_handler() -> Iterator[None]:
    with fakes.reads_held_to_the_handler():
        yield


@pytest.fixture(autouse=True)
def no_decision_left_open() -> Iterator[None]:
    yield
    checkout_status.end_decision()
