import io
import sys

from harness.shared import text_lines


def write_out(text: str) -> None:
    sys.stdout.write(text)


def write_out_now(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def write_error(text: str) -> None:
    sys.stderr.write(text)


def write_lines(lines: list[str]) -> None:
    sys.stdout.writelines(lines)


def use_utf8_output() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding=text_lines.UTF8)
