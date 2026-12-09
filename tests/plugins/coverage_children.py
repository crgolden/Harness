import os
from collections.abc import Generator, MutableMapping

import pytest

from harness.shared import env_names


def hold_child_config(environ: MutableMapping[str, str]) -> None:
    value = environ.pop(env_names.COVERAGE_PROCESS_CONFIG, None)
    if value:
        environ[env_names.GATE_CHILD_COVERAGE_CONFIG] = value


def child_config(held: str) -> str:
    from coverage.config import CoverageConfig

    config = CoverageConfig.deserialize(held)
    config.parallel = True
    return config.serialize()


def hand_child_config(environ: MutableMapping[str, str]) -> None:
    held = environ.get(env_names.GATE_CHILD_COVERAGE_CONFIG)
    if held:
        environ[env_names.COVERAGE_PROCESS_CONFIG] = child_config(held)


def pytest_configure(config: pytest.Config) -> None:
    if not hasattr(config, "workerinput"):
        hold_child_config(os.environ)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item) -> Generator[None, object, object]:
    hand_child_config(os.environ)
    try:
        return (yield)
    finally:
        os.environ.pop(env_names.COVERAGE_PROCESS_CONFIG, None)
