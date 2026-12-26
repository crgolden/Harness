import json
import os
import re
from collections.abc import Iterable, Iterator, Mapping
from typing import Any, Protocol

from harness.ports import FirstLines, PathProbes, RealPaths
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    claude_temp,
    deferred_pattern,
    git_args,
    harness_root,
    messages,
    plain_words,
    session_home,
    text_lines,
    tool_work,
    workspace_names,
)

NOT_FOUND = -1
NEXT_CHARACTER = 1
PY_NAME_BEFORE = r"(?<![\w$])"
PY_NAME_AFTER = r"(?!\w)"
PS_NAME_BEFORE = r"\$\{?"
PS_NAME_AFTER = r"(?![\w:])"
VALUE_GROUP = "value"
NAME_GROUP = "name"
ONE_OCCURRENCE = 1

CHANGED_THE_HOOKS_BLOCK_OF_SETTINGS_JSON = messages.Message(
    "main_checkout_check.CHANGED_THE_HOOKS_BLOCK_OF_SETTINGS_JSON", "changed the hooks block of settings.json"
)
MADE_UNPARSABLE = messages.Message(
    "main_checkout_check.MADE_UNPARSABLE", "made settings.json unparsable, which switches every hook off"
)
QUARANTINE_WRITE = messages.Message("main_checkout_check.QUARANTINE_WRITE", "wrote to a quarantine record: {target}")
STOP_STATE_WRITE = messages.Message(
    "main_checkout_check.STOP_STATE_WRITE", "wrote to the Stop hook's own state: {target}"
)
GATE_RECORD_WRITE = messages.Message(
    "main_checkout_check.GATE_RECORD_WRITE", "wrote to a gate record, which only a gate writes: {target}"
)
STORE_WRITE = messages.Message("main_checkout_check.STORE_WRITE", "wrote to the hooks' transcript store: {target}")
IN_SCRIPT = messages.Message("main_checkout_check.IN_SCRIPT", "{found} (in {path})")
COMMAND_TARGET = messages.Message("main_checkout_check.COMMAND_TARGET", "this command writes ({found}), and its target")
WRITE_SHOWN = 200
HOOKS_KEY = "hooks"
REPLACE_ALL = "replace_all"

DENY = "deny"
DEFER = "defer"
UNPARSABLE = object()

CHECKOUT_ENDINGS = ("\\", "/", '"', "'", " ", "\t", ")", ",")


def settings_in(environ: Mapping[str, str]) -> str | None:
    profile = claude_temp.home_named(environ)
    return os.path.join(profile, claude_temp.CLAUDE_FOLDER, workspace_names.SETTINGS_JSON) if profile else None


WRITE_TOOLS = (claude_code_protocol.EDIT, claude_code_protocol.WRITE, claude_code_protocol.NOTEBOOK_EDIT)
SCRIPT_BYTES_READ = 1 << 20

WORD_START = r"(?<![\w-])"
WORD_END = r"(?![\w-])"
GIT_PROGRAM = WORD_START + re.escape(git_args.GIT) + r"(?:\.exe)?" + WORD_END
GIT_WRITE_VERBS = (
    "apply",
    "checkout",
    "switch",
    "restore",
    "reset",
    "am",
    "merge",
    "pull",
    "stash",
    "rm",
    "mv",
    "clean",
    "cherry-pick",
    "revert",
    "rebase",
)
SAME_LINE_GAP = r"[^\r\n]*?\s"
RE_GIT_WRITE = deferred_pattern.deferred(
    lambda: re.compile(
        GIT_PROGRAM + SAME_LINE_GAP + plain_words.either(GIT_WRITE_VERBS) + WORD_END,
        re.IGNORECASE,
    )
)
NEW_ITEM = "New-Item"
SET_CONTENT = "Set-Content"
OUT_FILE = "Out-File"
TEE_OBJECT = "Tee-Object"
FILE_WRITE_COMMANDS = (
    NEW_ITEM,
    SET_CONTENT,
    "Add-Content",
    OUT_FILE,
    "Clear-Content",
    "Move-Item",
    "Remove-Item",
    "Rename-Item",
    "Expand-Archive",
    "Set-Item",
    TEE_OBJECT,
    "tee",
    "ni",
    "sc",
    "ac",
    "mi",
    "move",
    "ri",
    "del",
    "erase",
    "rd",
    "rmdir",
    "ren",
)
EXPORT_COMMAND_PREFIX = "Export-"
OUT_FILE_OPTION = "-OutFile"
RE_FILE_WRITE = deferred_pattern.deferred(
    lambda: re.compile(
        WORD_START
        + r"(?:"
        + plain_words.alternation(FILE_WRITE_COMMANDS)
        + "|"
        + re.escape(EXPORT_COMMAND_PREFIX)
        + r"\w+)"
        + WORD_END
        + "|"
        + WORD_START
        + re.escape(OUT_FILE_OPTION)
        + WORD_END
        + r"|\[(?:System\.)?IO\.(?:File|Directory)\]::(?:Write\w*|Append\w*|Create\w*|Move|Delete|Copy|Replace)"
        r"|(?<![<>=\-\d])>>?(?![>=&])(?!\s*\$null)",
        re.IGNORECASE,
    )
)
WRITE_MODES = ("w", "a", "x")
PY_OPEN = "open"
PY_REPLACE = "replace"
OS_MODULE = "os"
PATHLIB_MODULE = "pathlib"
PATH_CLASS = "Path"
OS_PATH_JOIN = OS_MODULE + ".path.join"
PY_FILE_WRITES = tuple(
    re.compile(pattern)
    for pattern in (
        r"\b" + PY_OPEN + r"\s*\([^)]*['\"][rbt]*[" + "".join(WRITE_MODES) + r"][rbt+]*['\"]",
        r"\.write_(?:text|bytes)\s*\(",
        r"\.(?:touch|mkdir|unlink|rmdir|rename)\s*\(",
        r"\." + PY_REPLACE + r"\s*\((?!\s*[rRbBuUfF]{0,2}['\"][^'\"]*['\"]\s*,)",
        r"\bshutil\.(?:copy\w*|move|rmtree)\s*\(",
        r"\b" + OS_MODULE + r"\.(?:" + PY_REPLACE + r"|rename|remove|unlink|makedirs|mkdir|rmdir)\s*\(",
    )
)


def python_writes_a_file(statement: str) -> bool:
    return any(pattern.search(statement) for pattern in PY_FILE_WRITES)


RE_PS_ASSIGN = deferred_pattern.deferred(
    lambda: re.compile(r"^\s*\$(?P<name>[\w:]+)\s*=(?!=)(?P<value>.*)$", re.IGNORECASE)
)
RE_PY_ASSIGN = deferred_pattern.deferred(lambda: re.compile(r"^\s*(?P<name>[A-Za-z_]\w*)\s*=(?!=)(?P<value>.*)$"))
RE_PATH_VALUE = deferred_pattern.deferred(
    lambda: re.compile(
        r"^\s*(?:\(?\s*Join-Path\b|\[(?:System\.)?IO\.Path\]::Combine|[rRuUbB]?['\"]|"
        + re.escape(OS_PATH_JOIN)
        + r"\s*\(|(?:"
        + PATHLIB_MODULE
        + r"\.)?"
        + PATH_CLASS
        + r"\s*\()",
        re.IGNORECASE,
    )
)
SET_LOCATION = "Set-Location"
CHANGE_DIRECTORY_COMMANDS = (SET_LOCATION, "Push-Location", "cd", "chdir", "sl", "pushd")
RE_CHANGE_DIRECTORY = deferred_pattern.deferred(
    lambda: re.compile(
        WORD_START + plain_words.either(CHANGE_DIRECTORY_COMMANDS) + WORD_END + r"|\bos\.chdir\s*\(",
        re.IGNORECASE,
    )
)
PYTHON_PROGRAMS = ("python", "py")
PY_SUFFIX = re.escape(workspace_names.PYTHON_SUFFIX)
RE_PY_SCRIPT = deferred_pattern.deferred(
    lambda: re.compile(
        WORD_START
        + plain_words.either(PYTHON_PROGRAMS)
        + r"(?:\.exe)?\s+(?:-\w+\s+)*(?:\"([^\"]+"
        + PY_SUFFIX
        + r")\"|'([^']+"
        + PY_SUFFIX
        + r")'|(\S+"
        + PY_SUFFIX
        + r"))",
        re.IGNORECASE,
    )
)
FAST_FORWARD_VERBS = ("pull", "merge")
FAST_FORWARD_OPTION = "--ff-only"
RE_FAST_FORWARD = deferred_pattern.deferred(
    lambda: re.compile(
        GIT_PROGRAM
        + SAME_LINE_GAP
        + plain_words.either(FAST_FORWARD_VERBS)
        + WORD_END
        + SAME_LINE_GAP
        + re.escape(FAST_FORWARD_OPTION)
        + WORD_END,
        re.IGNORECASE,
    )
)
STASH_VERB = "stash"
STASH_READS = ("list", "show")
RE_STASH_READ = deferred_pattern.deferred(
    lambda: re.compile(
        GIT_PROGRAM + SAME_LINE_GAP + re.escape(STASH_VERB) + r"\s+" + plain_words.either(STASH_READS) + WORD_END,
        re.IGNORECASE,
    )
)
COPY_ITEM = "Copy-Item"
COPY_VERBS = (COPY_ITEM, "cpi", "copy", "cp")
RE_COPY = deferred_pattern.deferred(
    lambda: re.compile(WORD_START + plain_words.either(COPY_VERBS) + WORD_END, re.IGNORECASE)
)
DESTINATION_OPTION = "-Destination"
RE_DESTINATION = deferred_pattern.deferred(lambda: re.compile(re.escape(DESTINATION_OPTION) + r"\b", re.IGNORECASE))
PWSH_PROGRAM = "pwsh"
FILE_OPTION = "-File"
RE_SCRIPT = deferred_pattern.deferred(
    lambda: re.compile(
        WORD_START
        + re.escape(PWSH_PROGRAM)
        + r"(?:\.exe)?\s+"
        + re.escape(FILE_OPTION)
        + r"\s+(?:\"([^\"]+)\"|'([^']+)'|(\S+))",
        re.IGNORECASE,
    )
)
RE_STATEMENT_BREAK = deferred_pattern.deferred(lambda: re.compile(r"[\r\n;|]"))
RE_QUOTED_ARGUMENT = deferred_pattern.deferred(lambda: re.compile(r"'[^']*'|\"[^\"]*\""))

WORKTREE_ADD = messages.Message(
    "main_checkout_check.WORKTREE_ADD",
    'git -C "{checkout}" worktree add -b <session-id> "{worktrees}/<session-id>/{repo}" origin/main',
)
CHECKOUT_REASON = messages.Message(
    "main_checkout_check.CHECKOUT_REASON",
    "Blocked: {target} is in the shared checkout on main, which every session runs, so every change to it "
    "is made in a worktree. Make the change in this session's one worktree, on the branch named by its session id: "
    "{command}, with <session-id> written out literally in "
    "both places (it is $env:CLAUDE_CODE_SESSION_ID, the name of this session's transcript file). Gate it there, and "
    "give the operator the branch to commit, push and merge as a pull request.",
)

SETTINGS_REASON = messages.Message(
    "main_checkout_check.SETTINGS_REASON",
    "Blocked: this edit {why} ({settings}). Which hooks judge a session is the operator's to change, never a "
    "session's; give the operator the change instead.",
)


class CheckoutFiles(RealPaths, PathProbes, FirstLines, Protocol):
    def read_text(self, path: str) -> str: ...

    def read_text_head(self, path: str, limit: int, encoding: str, errors: str) -> str: ...


def resolved_spellings(path: str, *, files: CheckoutFiles) -> set[str]:
    full = claude_temp.long_path_with(os.path.abspath(path), files)
    return {
        os.path.normcase(claude_temp.long_path_with(form, files)).rstrip(os.sep)
        for form in (full, files.real_path(full))
    }


def under(path: str, root: str, *, files: CheckoutFiles) -> bool:
    try:
        targets, bases = resolved_spellings(path, files=files), resolved_spellings(root, files=files)
    except TypeError, ValueError, OSError:
        return False
    return any(allowed_paths.within(target, base) for target in targets for base in bases)


def guarded_target(target: str, checkout: str, *, files: CheckoutFiles) -> bool:
    return under(target, checkout, files=files)


PROFILE_SPELLINGS = (
    "%userprofile%",
    "$env:userprofile",
    "${env:userprofile}",
    "$env:home",
    "${env:home}",
    "$home",
    "${home}",
    "~",
)


def checkout_spellings(checkout: str, environ: Mapping[str, str]) -> list[str]:
    full = os.path.normcase(os.path.abspath(checkout)).rstrip("\\/")
    forms = {full}
    home = claude_temp.home_named(environ)
    profile = os.path.normcase(os.path.abspath(home)).rstrip("\\/") if home else None
    if profile and allowed_paths.beneath(full, profile):
        rest = full[len(profile) :]
        forms.update(spelling + rest for spelling in PROFILE_SPELLINGS)
    return sorted(
        {form.lower() for spelling in forms for form in (spelling, spelling.replace("\\", "/"))}, key=len, reverse=True
    )


def names_checkout(text: str, spellings: Iterable[str]) -> bool:
    lowered = text.lower()
    for spelling in spellings:
        start = lowered.find(spelling)
        while start != NOT_FOUND:
            after = lowered[start + len(spelling) : start + len(spelling) + NEXT_CHARACTER]
            if not after or after in CHECKOUT_ENDINGS:
                return True
            start = lowered.find(spelling, start + NEXT_CHARACTER)
    return False


def held_names(statement: str, held: Iterable[str], python: bool) -> bool:
    for name in held:
        pattern = (
            PY_NAME_BEFORE + re.escape(name) + PY_NAME_AFTER
            if python
            else PS_NAME_BEFORE + re.escape(name) + PS_NAME_AFTER
        )
        if re.search(pattern, statement, re.IGNORECASE):
            return True
    return False


def writing_statement(text: str, spellings: list[str], python: bool = False) -> str | None:
    held: set[str] = set()
    inside = False
    for statement in RE_STATEMENT_BREAK.split(text):
        names = names_checkout(statement, spellings)
        assignment = (RE_PY_ASSIGN if python else RE_PS_ASSIGN).match(statement)
        if assignment and names and RE_PATH_VALUE.match(assignment.group(VALUE_GROUP)):
            held.add(assignment.group(NAME_GROUP))
        if RE_CHANGE_DIRECTORY.search(statement):
            inside = names or held_names(statement, held, python)
        elif (names or inside or held_names(statement, held, python)) and statement_writes(
            statement, spellings, python
        ):
            return statement.strip()
    return None


def statement_writes(statement: str, spellings: list[str], python: bool) -> bool:
    if RE_GIT_WRITE.search(statement) and not (RE_FAST_FORWARD.search(statement) or RE_STASH_READ.search(statement)):
        return True
    if python_writes_a_file(statement) if python else RE_FILE_WRITE.search(RE_QUOTED_ARGUMENT.sub(" ", statement)):
        return True
    copy = RE_COPY.search(statement)
    if not copy:
        return False
    target = copy_target(statement[copy.end() :])
    return target is not None and names_checkout(target, spellings)


def copy_target(tail: str) -> str | None:
    destination = RE_DESTINATION.search(tail)
    if destination:
        return tail[destination.end() :]
    words = tail.split()
    return next(reversed(words), None)


def script_paths(command: str) -> Iterator[tuple[str, bool]]:
    for pattern, python in ((RE_SCRIPT, False), (RE_PY_SCRIPT, True)):
        for match in pattern.finditer(command):
            yield next(group for group in match.groups() if group), python


def shell_write(
    command: str, checkout: str, *, files: CheckoutFiles, environ: Mapping[str, str]
) -> str | messages.Text | None:
    spellings = checkout_spellings(checkout, environ)
    found = writing_statement(command, spellings)
    if found:
        return found[:WRITE_SHOWN]
    for path, python in script_paths(command):
        try:
            body = files.read_text_head(
                claude_temp.expand_in(path, environ), SCRIPT_BYTES_READ, text_lines.UTF8_SIG, text_lines.REPLACE
            )
        except OSError:
            continue
        found = writing_statement(body, spellings, python)
        if found:
            return messages.text(IN_SCRIPT, found=found[:WRITE_SHOWN], path=path)
    return None


def same_file(path: str, other: str, *, files: CheckoutFiles) -> bool:
    try:
        return os.path.normcase(files.real_path(path)) == os.path.normcase(files.real_path(other))
    except TypeError, ValueError, OSError:
        return False


def hooks_block(text: str | None) -> Any:
    if text is None:
        return UNPARSABLE
    try:
        parsed = json.loads(text)
    except TypeError, ValueError:
        return UNPARSABLE
    return parsed.get(HOOKS_KEY) if isinstance(parsed, dict) else UNPARSABLE


def settings_after(tool_name: object, tool_input: dict[str, Any], settings: str, *, files: CheckoutFiles) -> str | None:
    if tool_name == claude_code_protocol.WRITE:
        content = tool_input.get(claude_code_protocol.CONTENT)
        return content if isinstance(content, str) else None
    try:
        current = files.read_text(settings)
    except OSError:
        return None
    old, new = tool_input.get(claude_code_protocol.OLD_STRING), tool_input.get(claude_code_protocol.NEW_STRING)
    if not isinstance(old, str) or not isinstance(new, str) or old not in current:
        return None
    return current.replace(old, new) if tool_input.get(REPLACE_ALL) else current.replace(old, new, ONE_OCCURRENCE)


def hook_change(
    tool_name: object,
    tool_input: object,
    settings: str | None = None,
    *,
    files: CheckoutFiles,
    environ: Mapping[str, str],
) -> messages.Text | None:
    settings = settings_in(environ) if settings is None else settings
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name not in WRITE_TOOLS:
        return None
    target = tool_input.get(claude_code_protocol.FILE_PATH) or tool_input.get(claude_code_protocol.NOTEBOOK_PATH)
    if not isinstance(target, str):
        return None
    refusal = state_write_refusal(target, files=files, environ=environ)
    if refusal is not None:
        return refusal
    if settings is None or not same_file(target, settings, files=files):
        return None
    return settings_change(tool_name, tool_input, settings, files=files)


def state_write_refusal(target: str, *, files: CheckoutFiles, environ: Mapping[str, str]) -> messages.Text | None:
    account = claude_temp.account_root_in(environ, files)
    if under(target, claude_temp.quarantine_under(account), files=files):
        return messages.text(QUARANTINE_WRITE, target=target)
    if under(target, claude_temp.stop_hook_state_under(account), files=files):
        return messages.text(STOP_STATE_WRITE, target=target)
    if under(target, claude_temp.gate_records_under_root(claude_temp.gate_slot_root_in(environ, files)), files=files):
        return messages.text(GATE_RECORD_WRITE, target=target)
    if under(target, claude_temp.index_stores_under(account), files=files):
        return messages.text(STORE_WRITE, target=target)
    return None


def settings_change(
    tool_name: object, tool_input: dict[str, Any], settings: str, *, files: CheckoutFiles
) -> messages.Text | None:
    after = settings_after(tool_name, tool_input, settings, files=files)
    if after is None:
        return None
    try:
        before = hooks_block(files.read_text(settings))
    except OSError:
        before = UNPARSABLE
    changed = hooks_block(after)
    if changed is UNPARSABLE:
        return messages.text(MADE_UNPARSABLE)
    if changed != before:
        return messages.text(CHANGED_THE_HOOKS_BLOCK_OF_SETTINGS_JSON)
    return None


def checkout_refusal(target: str | messages.Text, checkout: str, worktrees: str) -> messages.Text:
    repo = os.path.basename(os.path.normpath(checkout))
    command = messages.text(WORKTREE_ADD, checkout=checkout, worktrees=worktrees, repo=repo)
    return messages.text(CHECKOUT_REASON, target=target, command=command)


def evaluate(
    tool_name: object,
    tool_input: object,
    checkout: str | None = None,
    settings: str | None = None,
    *,
    files: CheckoutFiles,
    environ: Mapping[str, str],
) -> tuple[str, messages.Text | None]:
    checkout = session_home.main_checkout_with(harness_root.ROOT, files) if checkout is None else checkout
    settings = settings_in(environ) if settings is None else settings
    worktrees = session_home.worktrees_in(environ)
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name in tool_work.SHELL_TOOLS:
        command = tool_input.get(claude_code_protocol.COMMAND)
        found = (
            shell_write(command, checkout, files=files, environ=environ)
            if isinstance(command, str) and checkout
            else None
        )
        if found:
            return DENY, checkout_refusal(messages.text(COMMAND_TARGET, found=found), checkout, worktrees)
        return DEFER, None
    if tool_name not in WRITE_TOOLS:
        return DEFER, None
    target = tool_input.get(claude_code_protocol.FILE_PATH) or tool_input.get(claude_code_protocol.NOTEBOOK_PATH)
    if isinstance(target, str) and guarded_target(target, checkout, files=files):
        return DENY, checkout_refusal(target, checkout, worktrees)
    why = hook_change(tool_name, tool_input, settings, files=files, environ=environ)
    if why:
        return DENY, messages.text(SETTINGS_REASON, why=why, settings=settings)
    return DEFER, None
