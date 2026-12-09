import argparse
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from harness.shared import claude_code_protocol, text_lines

CHECK = "check"
INPUT_ARGUMENT = "input"
TOOL_OPTION = "--tool"
TOOLS = (*claude_code_protocol.DB_TOOLS, *claude_code_protocol.PAGE_TOOLS)
USAGE_EXIT = 2
REFUSED_EXIT = 1

CANNOT_READ = "cannot read {path}: {error}"
OK = "OK"

type Refusal = Callable[[str, object], str | None]


class InputFiles(Protocol):
    def read_text(self, path: str, *, errors: str) -> str: ...


@dataclass(frozen=True)
class Check:
    input: str
    tool: str


def run(check: Check, files: InputFiles, refusal: Refusal) -> tuple[int, list[str]]:
    try:
        tool_input = json.loads(files.read_text(check.input, errors=text_lines.STRICT))
    except (OSError, ValueError) as error:
        return USAGE_EXIT, [CANNOT_READ.format(path=check.input, error=error)]
    reason = refusal(check.tool, tool_input)
    return (REFUSED_EXIT, [reason]) if reason is not None else (0, [OK])


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(prog="artifact_usage.py")
    commands = command.add_subparsers(dest="command", required=True)
    checking = commands.add_parser(CHECK, help="judge one saved tool input as the artifact gate would")
    checking.add_argument(INPUT_ARGUMENT, help="the saved tool input, as JSON")
    checking.add_argument(TOOL_OPTION, default=TOOLS[0], choices=TOOLS, help="the tool the input is for")
    return command
