import json
import os
import re
from collections.abc import Mapping
from typing import Any, Protocol

from harness.ports import ErrorRecorder
from harness.shared import (
    claude_code_protocol,
    deferred_pattern,
    gates_checkout,
    json_fields,
    messages,
    path_parts,
    session_home,
    text_lines,
)

UPDATE = "update"
STRUCTUREDPATCH = "structuredPatch"
TOOL_RESPONSE = "tool_response"
RESPONSE_TYPE = "type"
PATCH_LINES = "lines"
ADDED_MARK = "+"

COMMENT_PATTERNS = ("CommentAudit", "comment-patterns.json")


ALLOWED_PATTERN_NAMES = ("aaaBare", "pinnedActionVersion", "toolingDirective")
SUPPRESSION_PATTERN_NAME = "suppression"
EXTENSIONS = "extensions"
PATTERNS = "patterns"
RE_STRING_LITERAL = deferred_pattern.deferred(
    lambda: re.compile(r'"(?:[^"\\]|\\.)*"|' + r"'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`")
)

MIGRATIONS_FOLDER = "migrations"
MIGRATION_NUMBER_DIGITS = 4
MIGRATION_NUMBER_END = "_"
SQL_SUFFIX = ".sql"
RE_NUMBERED_MIGRATION = deferred_pattern.deferred(
    lambda: re.compile(
        r"[\\/]"
        + MIGRATIONS_FOLDER
        + r"[\\/]\d{"
        + str(MIGRATION_NUMBER_DIGITS)
        + "}"
        + MIGRATION_NUMBER_END
        + r"[^\\/]*"
        + re.escape(SQL_SUFFIX)
        + "$",
        re.IGNORECASE,
    )
)

CSHARP = "CSharp"
TYPESCRIPT = "TypeScript"
JAVASCRIPT = "JavaScript"
ASTRO = "Astro"
PYTHON = "Python"
SHELL = "Shell"
YAML = "Yaml"
CSS = "Css"
SQL = "Sql"
SLASH_LANGUAGES = {CSHARP, TYPESCRIPT, JAVASCRIPT, ASTRO}
HASH_LANGUAGES = {PYTHON, claude_code_protocol.POWERSHELL, SHELL, YAML}

RE_SLASH_COMMENT_START = deferred_pattern.deferred(lambda: re.compile(r"^\s*(?://|/\*)"))
RE_SLASH_COMMENT_TRAILING = deferred_pattern.deferred(lambda: re.compile(r"[;{}),]\s*//"))
RE_BLOCK_COMMENT = deferred_pattern.deferred(lambda: re.compile(r"^\s*/\*"))
RE_HASH_COMMENT_START = deferred_pattern.deferred(lambda: re.compile(r"^\s*#(?![!>])"))
RE_HASH_COMMENT_TRAILING = deferred_pattern.deferred(lambda: re.compile(r"\s#\s"))
RE_POWERSHELL_BLOCK = deferred_pattern.deferred(lambda: re.compile(r"^\s*<#\s*\S"))
HELP_KEYWORDS = ("SYNOPSIS", "DESCRIPTION", "EXAMPLE", "PARAMETER", "NOTES", "OUTPUTS", "INPUTS")
RE_POWERSHELL_HELP = deferred_pattern.deferred(
    lambda: re.compile(r"^\s*\.(" + "|".join(HELP_KEYWORDS) + r")\b", re.IGNORECASE)
)
RE_SQL_COMMENT = deferred_pattern.deferred(lambda: re.compile(r"^\s*(--|/\*)"))

FIRST_LINE_LIMIT = 120
CUT_MARK = "..."


REMINDER = messages.Message(
    "invoke_comment_reminder.REMINDER",
    "Are you adding a comment? Ensure it is compliant with Gates' COMMENTS.md, otherwise you'll just have to "
    "remove it later. This edit added {count} comment line(s) to {file}; the first is: {first}\nA comment is a "
    "running translation of the code into English, for a reader who cannot follow the code, because they are not "
    "fluent in its language or because it is written too poorly to follow. Fix that symptom instead: a better name "
    "or structure, a test, or a doc. A translation kept beside the code is a second copy that is guaranteed to "
    "drift.\nAllowed: a bare Arrange/Act/Assert marker, a numbered SQL migration's header, a SHA-pinned action's "
    "version annotation, a bare tooling directive that turns a check on. Anything else, PowerShell comment-based "
    "help included, gets exactly one disposition: a test, a doc line (the repo's agent guide or its "
    "ARCHITECTURE.md), a rename or named constant, or deletion.",
)

SUPPRESSION_REMINDER = messages.Message(
    "invoke_comment_reminder.SUPPRESSION_REMINDER",
    "Are you silencing a warning? This edit added {count} suppression directive(s) to {file}; the first is: "
    "{first}\nGates' COMMENTS.md allows no suppression directive, with or without a reason, in any repo: the "
    "warning found something, so fix that cause (restructure the code, correct the type, kill the mutant with a "
    "test) and remove the directive.",
)


HELP_REMINDER = messages.Message(
    "invoke_comment_reminder.HELP_REMINDER",
    "Are you writing PowerShell help? This edit added {count} comment-based help line(s) to {file}; the first is: "
    "{first}\nGates' COMMENTS.md allows no comment-based help in any repo: how to run the script goes to its "
    "folder's markdown, a parameter contract becomes the parameter's attributes ([Parameter(Mandatory)], "
    "[ValidateSet()], [ValidateScript()], its type), and the help block is deleted.",
)


def without_strings(line: str) -> str:
    return RE_STRING_LITERAL.sub("", line)


def shortened(line: str) -> str:
    return line if len(line) <= FIRST_LINE_LIMIT else line[: FIRST_LINE_LIMIT - len(CUT_MARK)] + CUT_MARK


class ScopeFiles(Protocol):
    def read_text(self, path: str, *, errors: str = text_lines.STRICT) -> str: ...


def read_text(path: str, *, files: ScopeFiles, record: ErrorRecorder) -> str | None:
    try:
        return files.read_text(path, errors=text_lines.REPLACE)
    except Exception as hook_error:
        record(hook_error)
        return None


def parse_scope(text: str | None) -> tuple[dict[str, str], list[re.Pattern[str]], re.Pattern[str]] | None:
    if text is None:
        return None
    try:
        scope = json.loads(text)
    except ValueError:
        return None
    extensions = scope.get(EXTENSIONS) if isinstance(scope, dict) else None
    patterns = scope.get(PATTERNS) if isinstance(scope, dict) else None
    if not isinstance(extensions, dict) or not extensions or not isinstance(patterns, dict):
        return None
    compiled = []
    for name in (*ALLOWED_PATTERN_NAMES, SUPPRESSION_PATTERN_NAME):
        pattern = patterns.get(name)
        if not isinstance(pattern, str) or not pattern:
            return None
        compiled.append(re.compile(pattern, re.IGNORECASE))
    mapped = {str(extension).lower(): str(language) for extension, language in extensions.items()}
    *allowed, suppression = compiled
    return mapped, allowed, suppression


def load_scope(
    gates: str | None, *, files: ScopeFiles, record: ErrorRecorder
) -> tuple[dict[str, str], list[re.Pattern[str]], re.Pattern[str]] | None:
    if not gates:
        return None
    return parse_scope(read_text(os.path.join(gates, *COMMENT_PATTERNS), files=files, record=record))


def repo_of(file_path: str, workspace: str) -> str | None:
    try:
        relative = os.path.relpath(os.path.abspath(file_path), os.path.abspath(workspace))
    except ValueError:
        return None
    parts = relative.replace("\\", "/").split("/")
    head, *rest = parts
    if not rest or not head or head in (os.pardir, os.curdir):
        return None
    return head


def added_lines(payload: dict[str, Any]) -> list[str]:
    tool_input = json_fields.mapping(payload, claude_code_protocol.TOOL_INPUT)
    response = json_fields.mapping(payload, TOOL_RESPONSE)
    patch = response.get(STRUCTUREDPATCH)
    if isinstance(patch, list) and patch:
        return [
            line[len(ADDED_MARK) :]
            for hunk in patch
            if isinstance(hunk, dict)
            for line in (hunk.get(PATCH_LINES) or [])
            if isinstance(line, str) and line.startswith(ADDED_MARK)
        ]
    if payload.get(claude_code_protocol.TOOL_NAME) == claude_code_protocol.WRITE:
        content = tool_input.get(claude_code_protocol.CONTENT)
        if response.get(RESPONSE_TYPE) == UPDATE or not isinstance(content, str):
            return []
        return content.splitlines()
    new = tool_input.get(claude_code_protocol.NEW_STRING)
    if not isinstance(new, str):
        return []
    old = json_fields.text(tool_input, claude_code_protocol.OLD_STRING)
    existing = set(old.splitlines()) if old else set()
    return [line for line in new.splitlines() if line not in existing]


def is_comment(line: str, language: str) -> bool:
    line = without_strings(line)
    if language in SLASH_LANGUAGES:
        return bool(RE_SLASH_COMMENT_START.search(line) or RE_SLASH_COMMENT_TRAILING.search(line))
    if language == CSS:
        return bool(RE_BLOCK_COMMENT.search(line))
    if language == SQL:
        return bool(RE_SQL_COMMENT.search(line))
    if language == claude_code_protocol.POWERSHELL and RE_POWERSHELL_BLOCK.search(line):
        return True
    if language in HASH_LANGUAGES:
        return bool(RE_HASH_COMMENT_START.search(line) or RE_HASH_COMMENT_TRAILING.search(line))
    return False


Scope = tuple[dict[str, str], list[re.Pattern[str]], re.Pattern[str]]


def reminder(
    payload: dict[str, Any],
    workspace: str | None = None,
    scope: Scope | None = None,
    *,
    files: ScopeFiles,
    environ: Mapping[str, str],
    record: ErrorRecorder,
) -> messages.Text | None:
    workspace = workspace or session_home.workspace_root(environ)
    if payload.get(claude_code_protocol.TOOL_NAME) not in (claude_code_protocol.EDIT, claude_code_protocol.WRITE):
        return None
    tool_input = json_fields.mapping(payload, claude_code_protocol.TOOL_INPUT)
    file_path = tool_input.get(claude_code_protocol.FILE_PATH)
    if not isinstance(file_path, str) or not file_path:
        return None
    repo = repo_of(file_path, workspace)
    if repo is None:
        return None
    scope = scope if scope is not None else load_scope(gates_checkout.root(environ), files=files, record=record)
    if scope is None:
        return None
    extensions, allowed, suppression = scope
    language = extensions.get(path_parts.extension(file_path).lower())
    if language is None:
        return None
    lines = added_lines(payload)
    suppressed = [line.strip() for line in lines if suppression.search(without_strings(line))]
    if suppressed:
        return messages.text(
            SUPPRESSION_REMINDER, count=len(suppressed), file=file_path, first=shortened(next(iter(suppressed)))
        )
    helped = [
        line.strip() for line in lines if language == claude_code_protocol.POWERSHELL and RE_POWERSHELL_HELP.match(line)
    ]
    if helped:
        return messages.text(HELP_REMINDER, count=len(helped), file=file_path, first=shortened(next(iter(helped))))
    if language == SQL and RE_NUMBERED_MIGRATION.search(file_path):
        return None
    found = [
        line.strip()
        for line in lines
        if is_comment(line, language) and not any(pattern.search(line) for pattern in allowed)
    ]
    if not found:
        return None
    return messages.text(REMINDER, count=len(found), file=file_path, first=shortened(next(iter(found))))
