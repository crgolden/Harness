import os
import re
from typing import Any

from harness.ports import PathProbes
from harness.shared import claude_code_protocol, claude_temp, deferred_pattern, messages

DENY = "deny"
DEFER = "defer"

FILE_PATH_TOOLS = (claude_code_protocol.READ, claude_code_protocol.EDIT, claude_code_protocol.WRITE)
FILE_TOOLS = (
    *FILE_PATH_TOOLS,
    claude_code_protocol.NOTEBOOK_EDIT,
    claude_code_protocol.GREP,
    claude_code_protocol.GLOB,
)
WILDCARD_MARKS = "*?[{"
SHORT_MARK = "~"
SHORT_STEM_LONGEST = 8
SHORT_SEGMENT = deferred_pattern.deferred(
    lambda: re.compile(
        r"(^|[\\/])[^\\/" + SHORT_MARK + r"]{1," + str(SHORT_STEM_LONGEST) + r"}" + SHORT_MARK + r"\d+([.\\/]|$)"
    )
)

REASON = messages.Message(
    "short_path_check.REASON",
    "Blocked: {path} uses an 8.3 short spelling, and allow rules match only a path's long spelling, so this call "
    "would ask the operator and freeze this session. Make the same call with {long} instead.",
)


def target(tool_name: object, tool_input: dict[str, Any]) -> object:
    if tool_name in FILE_PATH_TOOLS:
        return tool_input.get(claude_code_protocol.FILE_PATH)
    if tool_name == claude_code_protocol.NOTEBOOK_EDIT:
        return tool_input.get(claude_code_protocol.NOTEBOOK_PATH)
    return tool_input.get(claude_code_protocol.SEARCH_PATH)


def pattern_base(pattern: object) -> str | None:
    if not isinstance(pattern, str):
        return None
    wild = min([pattern.find(mark) for mark in WILDCARD_MARKS if mark in pattern] or [len(pattern)])
    base = os.path.dirname(pattern[:wild]) if wild < len(pattern) else pattern
    return base or None


def evaluate(
    tool_name: object, tool_input: object, *, files: PathProbes, platform: str = os.name
) -> tuple[str, messages.Text | None]:
    if tool_name not in FILE_TOOLS or not isinstance(tool_input, dict):
        return DEFER, None
    paths = [target(tool_name, tool_input)]
    if tool_name == claude_code_protocol.GLOB:
        paths.append(pattern_base(tool_input.get(claude_code_protocol.PATTERN)))
    for path in paths:
        if not isinstance(path, str) or not SHORT_SEGMENT.search(path):
            continue
        absolute = os.path.abspath(path)
        try:
            long = claude_temp.long_path_with(absolute, files, platform)
        except OSError, ValueError:
            continue
        if os.path.normcase(long) != os.path.normcase(absolute):
            return DENY, messages.text(REASON, path=path, long=long)
    return DEFER, None
