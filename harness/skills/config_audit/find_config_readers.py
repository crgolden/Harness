from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from collections.abc import Iterator

from harness.ports import ConfigTree
from harness.shared import exit_codes, path_parts, plain_words, session_home, text_lines, workspace_names

CSHARP = ".cs"
TYPESCRIPT = ".ts"
TSX = ".tsx"
JAVASCRIPT = ".js"
MODULE_JAVASCRIPT = ".mjs"
COMMON_JAVASCRIPT = ".cjs"
POWERSHELL_MODULE = ".psm1"
SHELL = ".sh"
YAML = ".yml"
LONG_YAML = ".yaml"

DOTNET_CONFIG = "dotnet-config"
TRIGGER_CONNECTION = "dotnet-trigger-connection"
ENV_VAR = "env-var"
PS_SCRIPT_SETS = "ps-script-sets"
SHELL_SCRIPT_SETS = "shell-script-sets"
WORKFLOW_SECRET = "workflow-secret"
WORKFLOW_VAR = "workflow-var"
WORKFLOW_ENV_INJECTED = "workflow-env-injected"
CONST_STRING_KEY = "const-string-key"

SKIP_DIRS = {
    workspace_names.BIN_FOLDER,
    workspace_names.OBJ_FOLDER,
    workspace_names.NODE_MODULES,
    workspace_names.DIST_FOLDER,
    session_home.DOT_GIT,
    workspace_names.VIRTUAL_ENV,
    ".venv-validate",
    workspace_names.ANGULAR_CACHE,
    workspace_names.PYTHON_CACHE,
    workspace_names.PYTEST_CACHE,
    ".mypy_cache",
    ".ruff_cache",
    workspace_names.SYNC_VERSIONS,
    workspace_names.TEST_RESULTS,
    workspace_names.COVERAGE_OUTPUT,
    ".next",
    "out",
    workspace_names.PACKAGES_FOLDER,
}
SKIP_FILE_SUFFIXES = (".lock.json", ".min.js", ".map", ".dll", ".exe", ".png", ".jpg", ".svg")

CONFIGURATION = "Configuration"
GET_VALUE = "GetValue"
GET_REQUIRED = "GetRequired"
GET_REQUIRED_SECTION = "GetRequiredSection"
GET_SECTION = "GetSection"
GET_CONNECTION_STRING = "GetConnectionString"
CONFIGURED_VALUES = "ConfiguredValues"
NAMEOF = "nameof"
BIND_CONFIGURATION = "BindConfiguration"
SECTION_BINDING = "Section"
CONNECTION = "Connection"
GET_ENVIRONMENT_VARIABLE = "Environment.GetEnvironmentVariable"
PROCESS_ENV = "process.env"
OS_ENVIRON = "os.environ"
OS_ENVIRON_GET = OS_ENVIRON + ".get"
OS_GETENV = "os.getenv"
RESOLVE_SETTING = "resolve_setting"
IMPORT_META_ENV = "import.meta.env"
POWERSHELL_ENV = "$env:"
SHELL_EXPORT = "export"
WORKFLOW_SECRETS = "secrets"
WORKFLOW_VARS = "vars"
ENV_KEY = "env"
CONST_WORD = "const"
STRING_WORD = "string"
ENV_NAMES_SUFFIX = "ENV_NAMES"
QUOTED_ARGUMENT = r'\s*\(\s*"([^"]+)"'
GENERIC_ARGUMENT = r"\s*<[^>]*>"
QUOTED_CALL_ARGUMENT = r'\(\s*[\'"]([^\'"]+)[\'"]'
PATTERNS: list[tuple[str, re.Pattern[str], int]] = [
    (DOTNET_CONFIG, re.compile(CONFIGURATION + r'\s*\[\s*"([^"]+)"\s*\]'), 1),
    (DOTNET_CONFIG, re.compile(GET_VALUE + GENERIC_ARGUMENT + QUOTED_ARGUMENT), 1),
    (DOTNET_CONFIG, re.compile(GET_REQUIRED + GENERIC_ARGUMENT + QUOTED_ARGUMENT), 1),
    (DOTNET_CONFIG, re.compile(GET_REQUIRED_SECTION + QUOTED_ARGUMENT), 1),
    (DOTNET_CONFIG, re.compile(GET_SECTION + QUOTED_ARGUMENT), 1),
    (DOTNET_CONFIG, re.compile(GET_CONNECTION_STRING + QUOTED_ARGUMENT), 1),
    (DOTNET_CONFIG, re.compile(CONFIGURED_VALUES + QUOTED_ARGUMENT), 1),
    (DOTNET_CONFIG, re.compile(GET_REQUIRED_SECTION + r"\s*\(\s*" + NAMEOF + r"\s*\(\s*(\w+)\s*\)"), 1),
    (DOTNET_CONFIG, re.compile(BIND_CONFIGURATION + QUOTED_ARGUMENT), 1),
    (DOTNET_CONFIG, re.compile(r"\b" + SECTION_BINDING + r"\s*<\s*(\w+)\s*>\s*\("), 1),
    (TRIGGER_CONNECTION, re.compile(r"\b" + CONNECTION + r'\s*=\s*"([^"]+)"'), 1),
    (ENV_VAR, re.compile(re.escape(GET_ENVIRONMENT_VARIABLE) + QUOTED_ARGUMENT), 1),
    (ENV_VAR, re.compile(re.escape(PROCESS_ENV) + r"\.([A-Za-z_]\w*)", re.ASCII), 1),
    (ENV_VAR, re.compile(re.escape(PROCESS_ENV) + r'\[\s*[\'"]([^\'"]+)[\'"]\s*\]'), 1),
    (ENV_VAR, re.compile(re.escape(OS_ENVIRON) + r'\[\s*[\'"]([^\'"]+)[\'"]\s*\]'), 1),
    (ENV_VAR, re.compile(re.escape(OS_ENVIRON_GET) + QUOTED_CALL_ARGUMENT), 1),
    (ENV_VAR, re.compile(re.escape(OS_GETENV) + QUOTED_CALL_ARGUMENT), 1),
    (ENV_VAR, re.compile(RESOLVE_SETTING + QUOTED_CALL_ARGUMENT), 1),
    (ENV_VAR, re.compile(re.escape(IMPORT_META_ENV) + r"\.([A-Za-z_]\w*)", re.ASCII), 1),
    (PS_SCRIPT_SETS, re.compile(re.escape(POWERSHELL_ENV) + r"([A-Za-z_](?a:\w*))\s*="), 1),
    (SHELL_SCRIPT_SETS, re.compile(r"^\s*" + SHELL_EXPORT + r"\s+([A-Za-z_](?a:\w*))=", re.M), 1),
    (WORKFLOW_SECRET, re.compile(r"(?<![\w.])" + WORKFLOW_SECRETS + r"\.([A-Za-z_](?a:\w*))"), 1),
    (WORKFLOW_VAR, re.compile(r"(?<![\w.])" + WORKFLOW_VARS + r"\.([A-Za-z_](?a:\w*))"), 1),
]
WORKFLOW_MECHANISMS = (WORKFLOW_SECRET, WORKFLOW_VAR)

WORKFLOW_ENV_BLOCK = re.compile(r"^(\s*)" + ENV_KEY + r":\s*$")
WORKFLOW_ENV_ASSIGN = re.compile(r"^(\s*)([A-Za-z_](?a:\w*))\s*:\s*\S")

KEY_HOLDER_NAMES = ("settingkeys", "configkeys", "configurationkeys", "settingnames", "appsettingkeys")
KEYISH_WORDS = ("setting", "config", "variable$", "envvar", "connectionvariable")
CONST_KEY = re.compile(CONST_WORD + r"\s+" + STRING_WORD + r'\s+(\w+)\s*=\s*"([^"]+)"\s*;')
KEYS_FILE = re.compile("(?i)(" + "|".join(KEY_HOLDER_NAMES) + ")")
KEYISH_IDENT = re.compile("(?i)(" + "|".join(KEYISH_WORDS) + ")")

SCRIPT_EXT = (TYPESCRIPT, TSX, JAVASCRIPT, MODULE_JAVASCRIPT, COMMON_JAVASCRIPT)
KEYS_OBJECT_OPEN = re.compile(r"(?i)\b\w*(?:" + "|".join(KEY_HOLDER_NAMES[:-1]) + r")\s*(?::[^=]+)?=\s*\{")
KEYS_OBJECT_ENTRY = re.compile(r"""\b\w+\s*:\s*['"]([^'"]+)['"]""")
OBJECT_CLOSE = "}"

PY_SETTINGS_FILES = ("settings" + workspace_names.PYTHON_SUFFIX, "config" + workspace_names.PYTHON_SUFFIX)
PY_CONST_KEY = re.compile(r'^_?[A-Z][A-Z0-9_]*\s*(?::[^=]+)?=\s*["\']([^"\']+)["\']\s*$')
PY_ENV_NAMES = re.compile(r"^_?[A-Z][A-Z0-9_]*" + ENV_NAMES_SUFFIX + r"\b[^=]*=\s*\((.*)\)")
QUOTED = re.compile(r"""["']([^"']+)["']""")
KEY_SHAPED = re.compile(r"[A-Za-z_][\w:]*", re.ASCII)

TEXT_EXT = {
    CSHARP,
    TYPESCRIPT,
    TSX,
    JAVASCRIPT,
    MODULE_JAVASCRIPT,
    COMMON_JAVASCRIPT,
    workspace_names.PYTHON_SUFFIX,
    workspace_names.POWERSHELL_SUFFIX,
    POWERSHELL_MODULE,
    SHELL,
    YAML,
    LONG_YAML,
    ".astro",
    ".vue",
    ".json",
    ".props",
    ".targets",
    ".csproj",
}

PLATFORM_NOISE = {
    "PATH",
    "HOME",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "COMPUTERNAME",
    "PYTHONPATH",
    "MYPYPATH",
    "NODE_ENV",
    "CI",
    "PORT",
    "pm_id",
    "GITHUB_TOKEN",
}
PLATFORM_NOISE_PREFIXES = ("GITHUB_", "RUNNER_", "AGENT_", "SYSTEM_", "BUILD_")

WHERE = "{path}:{line}"
JSON_FLAG = "--json"
KEYS_ONLY_FLAG = "--keys-only"
MECHANISMS = "mechanisms"
LOCATIONS = "locations"
LOCATION = "{mechanism}@{where}"
INDENT = 2
NOT_A_DIRECTORY = "not a directory: {root}"
USAGE_EXIT = 2
MECHANISMS_LINE = "  mechanisms: {mechanisms}"
LOCATION_LINE = "    {mechanism:<26} {where}"
CONSUMED = "{count} keys consumed."
UNBOUND = (
    "Consumed WITHOUT IConfiguration binding - a grep for Configuration[...] would call these\n"
    "dead. Treat their placeholders as load-bearing documentation:"
)
UNBOUND_KEY = "  {key}"
FIRST_ROW = 0
KEY_GROUP = 1
NAME_GROUP = 1
VALUE_GROUP = 2
INDENT_GROUP = 1
ASSIGNED_KEY_GROUP = 2
INDENT_SPACE = " "
DEEPER = 1
ROOT_ARGUMENT = "root"
STORE_TRUE = "store_true"
JSON_HELP = "emit JSON"
KEYS_ONLY_HELP = "emit one key per line"
MECHANISM_JOIN = ", "

type Hits = dict[str, set[tuple[str, str]]]
type ConstKeys = dict[str, set[str]]


def is_noise(key: str) -> bool:
    return key in PLATFORM_NOISE or key.startswith(PLATFORM_NOISE_PREFIXES)


def iter_files(root: str, files: ConfigTree) -> Iterator[str]:
    for dirpath, dirnames, filenames in files.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(workspace_names.SYNC_VERSIONS)]
        for name in filenames:
            if name.endswith(SKIP_FILE_SUFFIXES):
                continue
            if path_parts.extension(name).lower() not in TEXT_EXT:
                continue
            yield os.path.join(dirpath, name)


def file_lines(path: str, files: ConfigTree) -> list[str]:
    lines = list(files.stream_lines(path, errors=text_lines.REPLACE))
    if lines and lines[FIRST_ROW].startswith(plain_words.BYTE_ORDER_MARK):
        lines[FIRST_ROW] = lines[FIRST_ROW].removeprefix(plain_words.BYTE_ORDER_MARK)
    return lines


def scan(root: str, files: ConfigTree) -> Hits:
    hits: Hits = defaultdict(set)
    const_keys: ConstKeys = defaultdict(set)

    for path in iter_files(root, files):
        try:
            lines = file_lines(path, files)
        except OSError:
            continue
        scan_file(path, os.path.relpath(path, root), lines, hits, const_keys)
    add_const_indirection(hits, const_keys)
    return hits


def scan_file(path: str, rel: str, lines: list[str], hits: Hits, const_keys: ConstKeys) -> None:
    is_workflow = (
        os.sep + workspace_names.GITHUB_FOLDER + os.sep in path
        or workspace_names.WORKFLOWS_FOLDER in rel.replace(session_home.SLASH, os.sep)
    )
    keys_file = bool(KEYS_FILE.search(os.path.basename(path)))
    patterns = [(mechanism, pattern, group) for mechanism, pattern, group in PATTERNS if applies(mechanism, path)]
    script = path.lower().endswith(SCRIPT_EXT)
    py_settings = os.path.basename(path).lower() in PY_SETTINGS_FILES
    env_indent: int | None = None
    in_keys_object = False
    for n, line in enumerate(lines, text_lines.FIRST_LINE):
        where = WHERE.format(path=rel, line=n)
        add_pattern_hits(line, patterns, where, hits)
        if is_workflow:
            env_indent = workflow_env_step(line.rstrip(text_lines.LINE_END), env_indent, where, hits)
        add_const_keys(line, keys_file, where, const_keys)
        if script:
            in_keys_object = keys_object_step(line, in_keys_object, where, const_keys)
        if py_settings:
            add_python_setting_keys(line, where, const_keys)


def add_pattern_hits(line: str, patterns: list[tuple[str, re.Pattern[str], int]], where: str, hits: Hits) -> None:
    for mechanism, pattern, group in patterns:
        for m in pattern.finditer(line):
            key = m.group(group)
            if mechanism in WORKFLOW_MECHANISMS or not is_noise(key):
                hits[key].add((mechanism, where))


def add_const_keys(line: str, keys_file: bool, where: str, const_keys: ConstKeys) -> None:
    for m in CONST_KEY.finditer(line):
        if keys_file or KEYISH_IDENT.search(m.group(NAME_GROUP)):
            const_keys[m.group(VALUE_GROUP)].add(where)


def keys_object_step(line: str, inside: bool, where: str, const_keys: ConstKeys) -> bool:
    opened = KEYS_OBJECT_OPEN.search(line)
    if not inside and not opened:
        return False
    body = line[opened.end() :] if opened else line
    entries, _, _ = body.partition(OBJECT_CLOSE)
    for m in KEYS_OBJECT_ENTRY.finditer(entries):
        const_keys[m.group(KEY_GROUP)].add(where)
    return OBJECT_CLOSE not in body


def add_python_setting_keys(line: str, where: str, const_keys: ConstKeys) -> None:
    names = PY_ENV_NAMES.match(line)
    if names:
        for m in QUOTED.finditer(names.group(KEY_GROUP)):
            const_keys[m.group(KEY_GROUP)].add(where)
        return
    constant = PY_CONST_KEY.match(line)
    if constant:
        const_keys[constant.group(KEY_GROUP)].add(where)


def applies(mechanism: str, path: str) -> bool:
    if mechanism == PS_SCRIPT_SETS:
        return path.lower().endswith((workspace_names.POWERSHELL_SUFFIX, POWERSHELL_MODULE))
    if mechanism == SHELL_SCRIPT_SETS:
        return path.lower().endswith(SHELL)
    if mechanism in WORKFLOW_MECHANISMS:
        return path.lower().endswith((YAML, LONG_YAML))
    return True


def workflow_env_step(stripped_line: str, env_indent: int | None, where: str, hits: Hits) -> int | None:
    block = WORKFLOW_ENV_BLOCK.match(stripped_line)
    if block:
        return len(block.group(INDENT_GROUP))
    if env_indent is None:
        return None
    assign = WORKFLOW_ENV_ASSIGN.match(stripped_line)
    if assign and len(assign.group(INDENT_GROUP)) > env_indent:
        if not is_noise(assign.group(ASSIGNED_KEY_GROUP)):
            hits[assign.group(ASSIGNED_KEY_GROUP)].add((WORKFLOW_ENV_INJECTED, where))
        return env_indent
    if stripped_line.strip() and not stripped_line.startswith(INDENT_SPACE * (env_indent + DEEPER)):
        return None
    return env_indent


def add_const_indirection(hits: Hits, const_keys: ConstKeys) -> None:
    for value, locs in const_keys.items():
        if not value or value in hits or is_noise(value) or not KEY_SHAPED.fullmatch(value):
            continue
        for loc in locs:
            hits[value].add((CONST_STRING_KEY, loc))


def report(hits: Hits, as_json: bool, keys_only: bool) -> str:
    if keys_only:
        return text_lines.LINE_END.join(sorted(hits))
    if as_json:
        payload = {
            key: {
                MECHANISMS: sorted({mechanism for mechanism, _ in found}),
                LOCATIONS: sorted(LOCATION.format(mechanism=mechanism, where=where) for mechanism, where in found),
            }
            for key, found in sorted(hits.items())
        }
        return json.dumps(payload, indent=INDENT)
    lines, unbound = [], []
    for key in sorted(hits):
        mechanisms = sorted({mechanism for mechanism, _ in hits[key]})
        lines += [key, MECHANISMS_LINE.format(mechanisms=MECHANISM_JOIN.join(mechanisms))]
        lines += [LOCATION_LINE.format(mechanism=mechanism, where=where) for mechanism, where in sorted(hits[key])]
        if DOTNET_CONFIG not in mechanisms:
            unbound.append(key)
    listed = [UNBOUND, *(UNBOUND_KEY.format(key=key) for key in unbound)] if unbound else []
    return text_lines.PARAGRAPH_BREAK.join(text_lines.paragraphs(lines, [CONSUMED.format(count=len(hits))], listed))


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(ROOT_ARGUMENT)
    found.add_argument(JSON_FLAG, action=STORE_TRUE, help=JSON_HELP)
    found.add_argument(KEYS_ONLY_FLAG, action=STORE_TRUE, help=KEYS_ONLY_HELP)
    return found


def run(root: str, as_json: bool, keys_only: bool, files: ConfigTree) -> tuple[int, str]:
    if not files.is_dir(root):
        return USAGE_EXIT, NOT_A_DIRECTORY.format(root=root)
    return exit_codes.SUCCEEDED, report(scan(root, files), as_json, keys_only)
