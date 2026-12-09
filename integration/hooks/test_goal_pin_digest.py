import os
import subprocess
import sys

from harness.hooks import goal_pin
from harness.shared import harness_root, python_args

SECOND_PROCESS = """\
from {module} import {name}
print({name}.{digest}())
"""


def second_process() -> str:
    name, _ = os.path.splitext(os.path.basename(goal_pin.__file__))
    return SECOND_PROCESS.format(module=goal_pin.__package__, name=name, digest=goal_pin.pin_reader_digest.__name__)


def test_must_compute_the_same_reader_digest_in_a_second_process() -> None:
    run = subprocess.run(
        [sys.executable, python_args.INLINE_OPTION, second_process()],
        capture_output=True,
        text=True,
        check=True,
        cwd=harness_root.ROOT,
    )
    assert run.stdout.strip() == goal_pin.pin_reader_digest()
