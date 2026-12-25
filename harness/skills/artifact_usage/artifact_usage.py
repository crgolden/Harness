import argparse
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from harness.shared import argparse_words, claude_code_protocol, exit_codes, text_lines

PROGRAM = "artifact_usage.py"
CHECK_HELP = "judge one saved tool input as the artifact check would"
INPUT_HELP = "the saved tool input, as JSON"
TOOL_HELP = "the tool the input is for"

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
    return (REFUSED_EXIT, [reason]) if reason is not None else (exit_codes.SUCCEEDED, [OK])


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(prog=PROGRAM)
    commands = command.add_subparsers(dest=argparse_words.COMMAND_DEST, required=True)
    checking = commands.add_parser(CHECK, help=CHECK_HELP)
    checking.add_argument(INPUT_ARGUMENT, help=INPUT_HELP)
    checking.add_argument(TOOL_OPTION, default=next(iter(TOOLS)), choices=TOOLS, help=TOOL_HELP)
    return command
