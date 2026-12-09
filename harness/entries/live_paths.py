from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, NoReturn, overload

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.shared import allowed_paths, cli_paths, text_lines

if TYPE_CHECKING:
    import argparse


def roots() -> list[str]:
    return allowed_paths.roots_of(live_adapters.live())


def confined(path: str, allowed: Iterable[str] | None = None) -> str:
    return allowed_paths.confined_in(path, roots() if allowed is None else allowed, live_adapters.live().files)


def payload_path(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return allowed_paths.payload_path_in(value, roots(), live_adapters.live().files)


def refuse(message: str) -> NoReturn:
    console_io.write_error(message + text_lines.LINE_END)
    raise SystemExit(cli_paths.USAGE_EXIT)


@overload
def cli_path(value: str) -> str: ...


@overload
def cli_path(value: None) -> None: ...


def cli_path(value: str | None) -> str | None:
    return cli_paths.cli_path(value, confine=confined, refuse=refuse)


@overload
def argument(parser: argparse.ArgumentParser, value: str) -> str: ...


@overload
def argument(parser: argparse.ArgumentParser, value: None) -> None: ...


def argument(parser: argparse.ArgumentParser, value: str | None) -> str | None:
    return cli_paths.cli_path(value, confine=confined, refuse=parser.error)
