import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from harness.hooks import user_settings
from harness.ports import PathProbes, RealPaths, TextFiles
from harness.shared import allowed_paths, claude_code_protocol, claude_temp, env_names, messages
from harness.shared.adapter_set import Adapters, built

PATH = "path"

DENY = "deny"
DEFER = "defer"

FILE_TOOLS = (claude_code_protocol.READ, claude_code_protocol.GREP, claude_code_protocol.GLOB)
WILDCARDS = "*?[{"

REASON = messages.Message(
    "read_scope_check.REASON",
    "Blocked: {path} is in the temp folder outside {root}, where no allow rule reaches, so reading it asks the "
    "operator for approval and freezes this session until they answer. Every script's and session's state is under "
    "{root}, and every file there is readable: read it there.",
)


class ScopeFiles(PathProbes, RealPaths, TextFiles, Protocol):
    def cwd(self) -> str: ...


@dataclass(frozen=True)
class Scope:
    environ: Mapping[str, str]
    home: str
    files: ScopeFiles


def process_scope(adapters: Adapters) -> Scope:
    return Scope(adapters.environ, claude_temp.home_in(adapters.environ), adapters.files)


def resolved(path: str, files: RealPaths) -> str:
    try:
        return files.real_path(path)
    except OSError:
        return path


def spellings(path: str, files: ScopeFiles) -> set[str]:
    full = os.path.abspath(path)
    forms = (full, claude_temp.long_path_with(full, files), resolved(full, files))
    return {os.path.normcase(form) for form in forms}


def profile_temp(environ: Mapping[str, str]) -> str | None:
    local = environ.get(env_names.LOCALAPPDATA)
    return os.path.join(local, claude_temp.TEMP_FOLDER) if local else None


def temp_roots(scope: Scope) -> set[str]:
    environ = scope.environ
    roots: set[str] = set()
    for candidate in (
        scope.files.temp_dir(),
        environ.get(env_names.TEMP),
        environ.get(env_names.TMP),
        profile_temp(environ),
    ):
        if candidate:
            roots |= spellings(candidate, scope.files)
    return {root.rstrip(allowed_paths.SEPARATORS) for root in roots if root}


def relative_parts(form: str, root: str) -> list[str] | None:
    if form == root:
        return []
    if allowed_paths.beneath(form, root):
        return form.removeprefix(root + os.sep).split(os.sep)
    return None


def under_temp(path: str, scope: Scope) -> bool:
    roots = temp_roots(scope)
    return any(relative_parts(form, root) is not None for form in spellings(path, scope.files) for root in roots)


def read_rules(scope: Scope) -> tuple[str, ...]:
    path = user_settings.user_settings_path(scope.environ)
    return user_settings.allow_rules(user_settings.read_settings(path, scope.files), claude_code_protocol.READ)


def readable(path: str, rules: Iterable[str], scope: Scope, scratch: str) -> bool:
    scratch_forms = (
        {form.rstrip(allowed_paths.SEPARATORS) for form in spellings(scratch, scope.files)} if scratch else set()
    )
    for form in spellings(path, scope.files):
        if any(relative_parts(form, root) is not None for root in scratch_forms):
            return True
        if any(user_settings.rule_reaches(rule, form, scope.home) for rule in rules):
            return True
    return False


def glob_base(pattern: str, folder: str) -> str:
    wild = min([pattern.find(mark) for mark in WILDCARDS if mark in pattern] or [len(pattern)])
    prefix = (
        os.path.dirname(pattern[:wild].rstrip(allowed_paths.SEPARATORS) + os.sep) if wild < len(pattern) else pattern
    )
    return os.path.normpath(os.path.join(folder, prefix)) if prefix else folder


def evaluate(
    tool_name: object, tool_input: object, cwd: str | None = None, *, scope: Scope | Adapters
) -> tuple[str, messages.Text | None]:
    if tool_name not in FILE_TOOLS or not isinstance(tool_input, dict):
        return DEFER, None
    place = built(scope, process_scope)
    try:
        for path in read_targets(tool_name, tool_input, cwd, place.files):
            reason = path_refusal(path, place)
            if reason:
                return DENY, reason
    except TypeError, ValueError:
        return DEFER, None
    return DEFER, None


def read_targets(tool_name: object, tool_input: dict[str, Any], cwd: str | None, files: ScopeFiles) -> list[str]:
    target = (
        tool_input.get(claude_code_protocol.FILE_PATH)
        if tool_name == claude_code_protocol.READ
        else tool_input.get(PATH)
    )
    targets = [target] if isinstance(target, str) and target.strip() else []
    pattern = tool_input.get(claude_code_protocol.PATTERN)
    if tool_name == claude_code_protocol.GLOB and isinstance(pattern, str) and pattern.strip():
        targets.append(glob_base(pattern, next(iter(targets), None) or cwd or files.cwd()))
    return targets


def path_refusal(path: str, scope: Scope, rules: Iterable[str] | None = None) -> messages.Text | None:
    if not under_temp(path, scope):
        return None
    rules = read_rules(scope) if rules is None else rules
    scratch = claude_temp.scratch_root_in(scope.environ, scope.files)
    if readable(path, rules, scope, scratch):
        return None
    return messages.text(REASON, path=path, root=scratch)
