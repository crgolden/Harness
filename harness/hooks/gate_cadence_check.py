import ast
import contextlib
import copy
import functools
import json
import os
import re
import shlex
import threading
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import datetime
from types import FunctionType, ModuleType
from typing import Any, NamedTuple, Protocol, cast

from harness.hooks import (
    browser_wait,
    command_history,
    declaration_fields,
    hook_timings,
    master_session,
    operator_approval,
    parking_lot_fields,
    reviewed_code,
    work_product_items,
)
from harness.hooks.command_history import (
    EDIT_TOOLS,
    RE_EDITING_COMMAND,
    plain_build_target,
)
from harness.hooks.operator_words import operator_texts, parse_timestamp, wrote_since
from harness.ports import (
    ErrorRecorder,
    FileChecks,
    FirstLines,
    FolderEntries,
    FolderListing,
    LogAppends,
    PathChecks,
    Ran,
    RealPaths,
)
from harness.shared import (
    allowed_paths,
    checkout_status,
    claude_code_protocol,
    claude_temp,
    data_scripts,
    deferred_pattern,
    env_names,
    exit_codes,
    gates_checkout,
    git_args,
    harness_root,
    json_fields,
    judge_names,
    messages,
    plain_words,
    pwsh_args,
    pytest_args,
    python_args,
    run_output,
    session_home,
    sha256_digest,
    signatures,
    skill_commands,
    stop_tokens,
    text_lines,
    tool_work,
    utc_marks,
    workspace_names,
)
from harness.shared.adapter_set import Adapters
from harness.shared.plain_words import normalised_words
from harness.transcripts import handle, session

SPAN_CHECKOUT_CLEAN = "checkout.clean"
SPAN_CHECKOUT_GREEN = "checkout.green"
SPAN_HISTORY_READ = "history.read"
SPAN_COMMAND_REFUSAL = "command_refusal"
SPAN_EVALUATE = "evaluate"
SPAN_HISTORY_COLLECT = "history.collect"
SPAN_HISTORY_DECLARATION = "history.declaration"
SPAN_HISTORY_DECLARATION_WORK_PRODUCT = "history.declaration.work_product"
SPAN_HISTORY_MACHINE_BUSY = "history.machine_busy"
SPAN_HISTORY_NARROWING = "history.narrowing"
SPAN_HISTORY_READINESS = "history.readiness"
SPAN_HISTORY_RERUN = "history.rerun"
SPAN_HISTORY_RERUN_OPERATOR_TIMES = "history.rerun.operator_times"
SPAN_IN_TURN_POLL_RUNNING_OUTPUTS = "in_turn_poll.running_outputs"
SPAN_IN_TURN_POLL_STREAK = "in_turn_poll.streak"
SPAN_PROBE_CALL_ID = "probe_call_id"
SPAN_PROBE_CLEAN_CHECKOUT = "probe_clean_checkout"
SPAN_PROBE_COLLECT = "probe_collect"
SPAN_PROBE_FILE = "probe_file"
SPAN_PROBE_MACHINE_BUSY = "probe_machine_busy"
SPAN_SCRIPT_BYPASSED = "script.bypassed"
SPAN_SCRIPT_MISSING_STEPS = "script.missing_steps"
SPAN_SCRIPT_UNPARKED_MESSAGE = "script.unparked_message"
SPAN_SCRIPT_UNPARKED_MESSAGE_EDITED = "script.unparked_message.edited"
SPAN_SCRIPT_UNPARKED_MESSAGE_PROBLEMS = "script.unparked_message.problems"
SPAN_SCRIPT_AND_CHECKOUT_REFUSAL = "script_and_checkout_refusal"
AMOUNT_GROUP = "amount"
BODY_GROUP = "body"
MODULES_GROUP = "modules"
NAMES_GROUP = "names"
PACKAGE_GROUP = "package"
TARGET_GROUP = "target"
UNIT_GROUP = "unit"
VALUE_GROUP = "value"

SESSION_HISTORY = "session_history"

OPTIONS = "options"
REPOPATH = "repoPath"
MACHINE = "machine"
COMPLETEDAT = "completedAt"
FORMAT_H_CI = "--format=%H %cI"
FORMAT_CT = "--format=%ct"
NAME_ONLY = "--name-only"
OFFSET = "offset"
IN_TURN_POLL = "in_turn_poll"
EVALUATE_PROBE = "evaluate_probe"
CLASSIFY = "classify"
SCRIPT_ABUSE = "script_abuse"
OUTPUT_FILE = "output_file"
PASSED = "PASSED"
VERDICT = "verdict"
HARNESS = "harness"
INPUTS = "inputs"
SHELL_ID = "shell_id"
GATE_TASK_ID = "taskId"

type Decision = tuple[str, messages.Text | None]
type Edit = tuple[float, str | None]
type DeclaredItem = tuple[str, bool, str | None]
type Classifier = Callable[[str], object]
type Evaluator = Callable[[str, handle.Session, str | None], Decision]

DENY = "deny"
ASK = "ask"
DEFER = "defer"

INLINE = "inline"
SCRIPT = "script"

BACKGROUND = "background"
STATE = "state"
FINISHED = "finished"


MYPY = "mypy"
PWSH = "pwsh"
POWERSHELL_EXE = "powershell"
PYTHON = "python"
FILE_OPTION = "-File"
CALL_OPERATOR = "&"
START_PROCESS = "Start-Process"
INVOKE_EXPRESSION = "Invoke-Expression"
IEX = "iex"
HARNESS_PS_PREFIX = "Test-"
SYS_EXECUTABLE = "sys.executable"
SYS_ARGV = "sys.argv"
SYS_PATH = "sys.path"
PATH_MUTATIONS = ("insert", "append", "extend")
PS_ARGS = "$args"
SUBPROCESS = "subprocess"
POPEN = "Popen"
OS_MODULE = "os"
OS_LAUNCHERS = ("system", "popen", "exec", "spawn")
RUNPY = "runpy"
PY_COMPILE = "py_compile"
COMPILEALL = "compileall"
IMPORT = "import"
FROM = "from"
PYTEST = "pytest"
UNITTEST = "unittest"
PACKAGE_NAME = os.path.basename(harness_root.PACKAGE)
MODULE_SEPARATOR = "."
LIST_COMMA = ","
TESTS_SUFFIX = ".Tests"
CATALOG_SCRIPTS = ("Get-CodeStyleCatalog.ps1", "Get-CommentCatalog.ps1")
HARNESS_NAMES = (
    "(?:"
    + re.escape(pytest_args.TEST_PREFIX)
    + r"\w+"
    + re.escape(workspace_names.PYTHON_SUFFIX)
    + "|"
    + re.escape(HARNESS_PS_PREFIX)
    + r"[\w-]+"
    + re.escape(workspace_names.POWERSHELL_SUFFIX)
    + ")"
)
FIRST_INDEX = 0
OUTSIDE = 0
NO_CALLS = 0
ONE_LEVEL = 1
ONE_CHARACTER = 1
NEXT_LINE = 1
ONE_CALL = 1
ONE_SLEEP = 1
ONE_TOKEN = 1
INCLUSIVE_END = 1
ESCAPE_AND_CHARACTER = 2
OPTION_AND_VALUE = 2
WORKTREE_GITDIR_PARTS = 4
SEPARATORS_AFTER_MAIN = 3
NOT_FOUND = -1
LAST_CHARACTER = -1
WITHOUT_LAST_CHARACTER = -1
KEY_PARTS = -2
SCRIPT_NAME_GROUP = 1
DESTINATION_GROUP = 1
PARKED_NUMBER_GROUP = 1
QUESTION_NUMBER_GROUP = 1
ARGUMENT_QUOTES = ("'", '"')
FOLDER_CHILD = r"{folder}[\\/]+([A-Za-z0-9_.-]+)"
COMPARED_EVENT = r"{operator}\s*{event}"
VARIABLE_USE = r"\${name}(?![\w:])"
TOKEN_CHARACTER = r"[\w:.-]"
TOKEN = r"(?<![\w:.-]){name}(?!{trailing})"
HYPHENATED_WORD_START = r"(?<![\w-])"
PROCESS_EXIT_WAIT = r"(?<![\w$])\$?{name}{wait}"
LIBRARY_LOAD = (
    r"{line_start}{dot_source}\s*[('\"$]|{import_module}\b)[^\r\n]*?(?<![\w-]){folder}[\\/](?P<module>[\w-]+){suffixes}"
)


NPX = "npx"
VITEST = "vitest"
NG = "ng"
POETRY = "poetry"
INSPECTCODE = "inspectcode"
SONAR_SCANNER = "sonar-scanner"
DOTNET_COVERAGE = "dotnet-coverage"
PLAYWRIGHT = "playwright"
ASTRO = "astro"
TEST_WORD = "test"
COLLECT_WORD = "collect"
DOTNET_STEP_VERBS = (TEST_WORD, command_history.FORMAT_WORD, "coverlet", DOTNET_COVERAGE, "stryker", "sonarscanner")
TARGET_OPTIONS = ("target", "t")
OPTION_LEADS = "-/"
NPM_TEST_WORDS = (TEST_WORD, "t")
E2E_SCRIPT = "e2e"
SYNTHETIC_SCRIPT = E2E_SCRIPT + ":synthetic"
NPM_STEP_SCRIPTS = ("lint", "typecheck", TEST_WORD, E2E_SCRIPT, command_history.BUILD_WORD, command_history.CHECK_WORD)
NG_STEPS = ("lint", TEST_WORD, command_history.BUILD_WORD)
NPX_STEPS = (
    (VITEST,),
    ("tsc",),
    ("eslint",),
    ("stylelint",),
    (PLAYWRIGHT, TEST_WORD),
    *((NG, step) for step in NG_STEPS),
    (ASTRO, command_history.CHECK_WORD),
)
RUFF_STEPS = (command_history.CHECK_WORD, command_history.FORMAT_WORD)
PY_TEST_SPELLINGS = (PYTEST, "py.test")
PYTEST_MAIN = PYTEST + ".main"
PESTER_RUNS = ("Invoke-Pester", "New-PesterConfiguration")
FILE_PATH_OPTION = "-FilePath"
MYPY_VERSION_OPTIONS = ("--version", "-V")
BATCH_SUFFIX = ".bat"
BIN_FOLDER = "bin"
EXE_SUFFIX = ".exe"
CMD_SUFFIX = ".cmd"
OPTIONAL_EXE = r"(?:" + re.escape(EXE_SUFFIX) + r")?"
OPTIONAL_CMD = r"(?:" + re.escape(CMD_SUFFIX) + r")?"
OPTIONAL_BATCH = r"(?:" + re.escape(BATCH_SUFFIX) + r")?"
POETRY_CHECK = r"\b" + plain_words.phrase_pattern((POETRY, command_history.CHECK_WORD)) + r"\b"
JB_INSPECTCODE = r"\b" + re.escape(command_history.JB) + OPTIONAL_EXE + r"\s+" + re.escape(INSPECTCODE) + r"\b"
CALL_OPEN_SPACED = r"\s*\("
GATE_STEP_PATTERNS = [
    re.compile(
        r"\b" + re.escape(command_history.DOTNET) + r"\s+" + plain_words.either(DOTNET_STEP_VERBS) + r"\b(?!-)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b"
        + plain_words.phrase_pattern((command_history.DOTNET, command_history.BUILD_WORD))
        + r"\b(?!-)[^\r\n]*\s["
        + re.escape(OPTION_LEADS)
        + r"]"
        + plain_words.either(TARGET_OPTIONS)
        + r":",
        re.IGNORECASE,
    ),
    re.compile(r"\b" + plain_words.phrase_pattern((DOTNET_COVERAGE, COLLECT_WORD)) + r"\b", re.IGNORECASE),
    re.compile(
        r"\b" + re.escape(command_history.NPM) + r"\s+" + plain_words.either(NPM_TEST_WORDS) + r"(\s|$)", re.IGNORECASE
    ),
    re.compile(
        r"\b"
        + re.escape(command_history.NPM)
        + r"\s+"
        + command_history.RUN_WORD
        + r"(?:"
        + re.escape(command_history.RUN_SCRIPT_SUFFIX)
        + r")?\s+(?!"
        + re.escape(SYNTHETIC_SCRIPT)
        + r"\b)"
        + plain_words.either(NPM_STEP_SCRIPTS)
        + r"[\w:.-]*",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b" + re.escape(NPX) + r"\s+(?:" + "|".join(plain_words.phrase_pattern(step) for step in NPX_STEPS) + r")\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b" + re.escape(VITEST) + OPTIONAL_CMD + r"\s+" + command_history.RUN_WORD + r"\b", re.IGNORECASE),
    re.compile(r"(^|\s)" + re.escape(NG) + r"\s+" + plain_words.either(NG_STEPS) + r"\b", re.IGNORECASE),
    re.compile(
        r"(?:(?m:^)|[;&|(=]|"
        + re.escape(python_args.MODULE_OPTION)
        + r"|\b"
        + re.escape(START_PROCESS)
        + r"(?:\s+"
        + re.escape(FILE_PATH_OPTION)
        + r")?|\b"
        + command_history.RUN_WORD
        + r"\s)\s*[\"']?(?:[^\s\"';&|()]*[\\/])?"
        + plain_words.either(PY_TEST_SPELLINGS)
        + OPTIONAL_EXE
        + r"(?![\w.-])|\b"
        + re.escape(PYTEST_MAIN)
        + CALL_OPEN_SPACED,
        re.IGNORECASE,
    ),
    re.compile(r"(?:^|[;&|(={])\s*" + re.escape(PESTER_RUNS[0]) + r"\b", re.IGNORECASE | re.MULTILINE),
    re.compile(
        r"\b" + re.escape(MYPY) + r"\s(?!\s*" + plain_words.either(MYPY_VERSION_OPTIONS) + r"\s*$)", re.IGNORECASE
    ),
    re.compile(
        r"\b" + re.escape(command_history.RUFF) + r"\s+" + plain_words.either(RUFF_STEPS) + r"\b", re.IGNORECASE
    ),
    re.compile(POETRY_CHECK, re.IGNORECASE),
    re.compile(
        r"(?<![\w\\/.-])"
        + re.escape(SONAR_SCANNER)
        + OPTIONAL_BATCH
        + r"(?![\w.-])|[\\/]"
        + re.escape(BIN_FOLDER)
        + r"[\\/]"
        + re.escape(SONAR_SCANNER)
        + OPTIONAL_BATCH
        + r"(?![\w.-])",
        re.IGNORECASE,
    ),
    re.compile(JB_INSPECTCODE, re.IGNORECASE),
    re.compile(plain_words.either(CATALOG_SCRIPTS), re.IGNORECASE),
    re.compile(re.escape(TESTS_SUFFIX) + r"(\.\w+)*" + re.escape(EXE_SUFFIX) + r"\b", re.IGNORECASE),
]
RE_GATE_STEP = deferred_pattern.deferred(
    "|".join(f"(?:{pattern.pattern})" for pattern in GATE_STEP_PATTERNS), re.IGNORECASE
)
RE_DOTNET_BUILD = deferred_pattern.deferred(
    r"\b" + plain_words.phrase_pattern((command_history.DOTNET, command_history.BUILD_WORD)) + r"\b(?!-)",
    re.IGNORECASE,
)

PIP = "pip"
INSTALL_WORD = "install"
PY_LAUNCHER = "py"
PYTHON_LAUNCHERS = (PY_LAUNCHER, PYTHON)
VERSION_THREE = "3"
OPTIONAL_THREE = r"(?:" + re.escape(VERSION_THREE) + r")?"
RE_PACKAGE_INSTALL = deferred_pattern.deferred(
    plain_words.WORD_GROUP
    + plain_words.either(PYTHON_LAUNCHERS)
    + OPTIONAL_THREE
    + OPTIONAL_EXE
    + r"\s+"
    + re.escape(python_args.MODULE_OPTION)
    + r"\s+)?"
    + re.escape(PIP)
    + OPTIONAL_THREE
    + OPTIONAL_EXE
    + r"\s+"
    + re.escape(INSTALL_WORD)
    + r"\b[^\r\n|;&)]*",
    re.IGNORECASE,
)

GIT_DIRECTORY_OPTION = "-C"
READ_ONLY_GIT_VERBS = ("diff", "show", "log", "blame", "grep", "status", "ls-files")
READ_ONLY_READERS = (
    "Get-Content",
    "Select-String",
    "Get-Item",
    "Get-ChildItem",
    "Get-FileHash",
    "rg",
    "findstr",
    "type",
    "cat",
)
EVALUATORS = ("Invoke-Expression", "iex", PWSH, PYTHON, "node")
COMMAND_JOINERS = "|;&"
LINE_START_GROUP = r"^\s*(?:"
RE_READ_ONLY_HEAD = deferred_pattern.deferred(
    LINE_START_GROUP
    + re.escape(git_args.GIT)
    + r"(?:\s+"
    + re.escape(GIT_DIRECTORY_OPTION)
    + r"\s+(?:\"[^\"]+\"|\S+))?\s+"
    + plain_words.either(READ_ONLY_GIT_VERBS)
    + r"\b|"
    + plain_words.either(READ_ONLY_READERS)
    + r"\b)",
    re.IGNORECASE,
)
RE_INVOKES_WHAT_IT_READS = deferred_pattern.deferred(
    r"[" + re.escape(COMMAND_JOINERS) + r"]|\b" + plain_words.either(EVALUATORS) + r"\b", re.IGNORECASE
)
RE_HARNESS_NAME = deferred_pattern.deferred(r"(?:^|[\\/])" + HARNESS_NAMES + "$", re.IGNORECASE)
RE_PWSH_SCRIPT_CALL = deferred_pattern.deferred(
    r"^\s*" + re.escape(PWSH) + r"\s+" + re.escape(FILE_OPTION) + r"\s+(?P<path>\"[^\"]+\"|[^\s\"]+)", re.IGNORECASE
)
RE_PYTHON_SCRIPT_CALL = deferred_pattern.deferred(
    r"^\s*" + re.escape(PYTHON) + r"(?:\s+-[A-Za-z]\S*)*\s+(?P<path>\"[^\"]+\"|[^\s\"]+)", re.IGNORECASE
)


PATH_QUOTE = '"'
PROBE_CLIENT_FOLDER = "entries"
PROBE_CLIENT_FILE = "probe_cli.py"
PROBE_CLIENT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), PROBE_CLIENT_FOLDER, PROBE_CLIENT_FILE
)
CLIENT_GROUP = "client"
RE_PROBE_CLIENT_CALL = deferred_pattern.deferred(
    r"^\s*"
    + re.escape(PYTHON)
    + r"(?:\s+-[A-Za-z]\S*)*\s+(?P<"
    + CLIENT_GROUP
    + r">\"[^\"]+\"|[^\s\"]+)\s+(?P<path>\"[^\"]+\"|[^\s\"]+)",
    re.IGNORECASE,
)


def is_probe_client(path: str, client: str = PROBE_CLIENT) -> bool:
    return os.path.normcase(os.path.abspath(path.strip(PATH_QUOTE))) == os.path.normcase(os.path.abspath(client))


def script_call(command: str, client: str = PROBE_CLIENT) -> re.Match[str] | None:
    pwsh = RE_PWSH_SCRIPT_CALL.match(command)
    if pwsh:
        return pwsh
    probe = RE_PROBE_CLIENT_CALL.match(command)
    if probe and is_probe_client(probe.group(CLIENT_GROUP), client):
        return probe
    return RE_PYTHON_SCRIPT_CALL.match(command)


PATH_GROUP = "path"


def script_path(match: re.Match[str]) -> str:
    return match.group(PATH_GROUP).strip(PATH_QUOTE)


def called_script(command: str | None) -> str | None:
    match = script_call(command) if command else None
    return script_path(match) if match else None


RE_GATE_TARGET = deferred_pattern.deferred(
    r"(?:^|[\\/\"'\s=(,])(?:" + re.escape(workspace_names.GATE_PS1) + "|" + HARNESS_NAMES + r")\b", re.IGNORECASE
)
RE_PS_RUNNER = deferred_pattern.deferred(
    r"(?:^|[\s;=(|{])"
    + re.escape(CALL_OPERATOR)
    + r"\s*\S|\b"
    + re.escape(PWSH)
    + r"(?:\.exe)?\b|\b"
    + re.escape(POWERSHELL_EXE)
    + r"(?:\.exe)?\b|\b"
    + re.escape(PYTHON)
    + r"[0-9.]*(?:\.exe)?\b|\b"
    + plain_words.either((START_PROCESS, INVOKE_EXPRESSION, IEX))
    + r"\b",
    re.IGNORECASE,
)
RE_PY_ARGV_RUNNER = deferred_pattern.deferred(
    r"\b"
    + re.escape(SYS_EXECUTABLE)
    + r"\b|[\"']"
    + plain_words.either((PWSH, POWERSHELL_EXE, PYTHON))
    + r"(?:\.exe)?[\"']",
    re.IGNORECASE,
)
RE_PY_LAUNCHES = (
    re.compile(r"\b" + re.escape(SUBPROCESS) + r"\.\w+\s*\(", re.IGNORECASE),
    re.compile(r"\b" + re.escape(POPEN) + CALL_OPEN_SPACED, re.IGNORECASE),
    re.compile(r"\b" + re.escape(OS_MODULE) + r"\." + plain_words.either(OS_LAUNCHERS) + r"\w*\s*\(", re.IGNORECASE),
    re.compile(r"\b" + re.escape(RUNPY) + r"\.", re.IGNORECASE),
)
QUOTED_OPERAND = " _ "
RE_COMPILE_ONLY = deferred_pattern.deferred(r"\b" + plain_words.either((PY_COMPILE, COMPILEALL)) + r"\b", re.IGNORECASE)
WAIT_PROCESS = "Wait-Process"
HANDLE_WAITS = ("WaitForSingleObject", "WaitForMultipleObjects", "MsgWaitForMultipleObjects")
HANDLE_WAIT_SUFFIX = "Ex"
OS_WAITPID = "os.waitpid"
PROCESS_LOOKUPS = ("GetProcessById", "Get-Process")
WAIT_FOR_EXIT = "WaitForExit"
ASYNC_SUFFIX = "Async"
RE_EXIT_WAIT = r"\." + re.escape(WAIT_FOR_EXIT) + r"(?:" + ASYNC_SUFFIX + r")?\s*\("
CALL_OR_WORD = r"\s*\(|\b"
WORD_OR_WORD = r"\b|\b"
RE_PROCESS_WAIT = deferred_pattern.deferred(
    r"\b"
    + re.escape(WAIT_PROCESS)
    + WORD_OR_WORD
    + plain_words.either(HANDLE_WAITS)
    + r"(?:"
    + HANDLE_WAIT_SUFFIX
    + r")?\b|\b"
    + re.escape(OS_WAITPID)
    + CALL_OR_WORD
    + plain_words.either(PROCESS_LOOKUPS)
    + r"\b[^\n]*"
    + RE_EXIT_WAIT,
    re.IGNORECASE,
)
RE_PROCESS_LOOKUP = deferred_pattern.deferred(
    r"^\s*\$?(?P<name>[A-Za-z_]\w*)\s*=(?!=)[^\n]*\b" + plain_words.either(PROCESS_LOOKUPS) + r"\b",
    re.IGNORECASE | re.M,
)
GH_CLI = "gh"
AZ_CLI = "az"
WATCH_WORD = "watch"
PR_WORD = "pr"
CHECKS_WORD = "checks"
WATCH_OPTION = "--watch"
WAIT_WORD = "wait"
CMD_SHELL = "cmd"
CMD_RUN_SWITCH = "/c"
CLI_ARGUMENT_GAP = r"(?:[\"']\s*,\s*[\"']|[\"']?\s+[\"']?)"
RE_CLI_WAIT = deferred_pattern.deferred(
    r"\b"
    + GH_CLI
    + OPTIONAL_EXE
    + CLI_ARGUMENT_GAP
    + command_history.RUN_WORD
    + CLI_ARGUMENT_GAP
    + WATCH_WORD
    + WORD_OR_WORD
    + GH_CLI
    + OPTIONAL_EXE
    + CLI_ARGUMENT_GAP
    + PR_WORD
    + CLI_ARGUMENT_GAP
    + CHECKS_WORD
    + r"\b[^\n]*?[\s\"']"
    + re.escape(WATCH_OPTION)
    + WORD_OR_WORD
    + AZ_CLI
    + OPTIONAL_CMD
    + r"(?:"
    + CLI_ARGUMENT_GAP
    + r"[a-z][\w-]*)*?"
    + CLI_ARGUMENT_GAP
    + WAIT_WORD
    + r"(?![\w-])",
    re.IGNORECASE,
)
RE_CLI_WAIT_COMMAND = deferred_pattern.deferred(
    LINE_START_GROUP
    + re.escape(CALL_OPERATOR)
    + r"\s*)?(?:"
    + CMD_SHELL
    + OPTIONAL_EXE
    + r"\s+"
    + re.escape(CMD_RUN_SWITCH)
    + r"\s+)?(?:\"[^\"]*[\\/]|'[^']*[\\/]|[^\s\"']*[\\/])?(?:"
    + GH_CLI
    + OPTIONAL_EXE
    + r"[\"']?\s+(?:"
    + command_history.RUN_WORD
    + r"\s+"
    + WATCH_WORD
    + r"\b|"
    + PR_WORD
    + r"\s+"
    + CHECKS_WORD
    + r"\b[^\n]*?\s"
    + re.escape(WATCH_OPTION)
    + r"\b)|"
    + AZ_CLI
    + OPTIONAL_CMD
    + r"[\"']?(?:\s+[a-z][\w-]*)*?\s+"
    + WAIT_WORD
    + r"(?![\w-]))",
    re.IGNORECASE,
)
STATUS_SCRIPTS = ("gate_status_cli", "gate_status", "hook_status")
GATE_SLOT_SCRIPT = "GateSlot.ps1"
STATUS_SWITCH = "-Status"
GATE_QUEUE_SCRIPT = "Join-GateQueue.ps1"
SHOW_SWITCH = "-Show"
SCHEDULED_TASK_INFO = "Get-ScheduledTaskInfo"
OPTIONAL_QUOTE = r"[\"']?"
RE_PYTHON_STATUS = (
    re.escape(PYTHON)
    + r"(?:\.exe)?\s+(?:-[A-Za-z]\s+)*"
    + OPTIONAL_QUOTE
    + r"[^\"'\s]*(?:"
    + "|".join(map(re.escape, STATUS_SCRIPTS))
    + r")\.py\b"
)
EXE_THEN_SPACE = r"(?:\.exe)?\s+"
RE_PWSH_FILE = re.escape(PWSH) + EXE_THEN_SPACE + re.escape(FILE_OPTION) + r"\s+" + OPTIONAL_QUOTE + r"[^\"'\s]*"
RE_SLOT_STATUS = re.escape(GATE_SLOT_SCRIPT) + OPTIONAL_QUOTE + r"\s+" + re.escape(STATUS_SWITCH)
RE_QUEUE_SHOW = re.escape(GATE_QUEUE_SCRIPT) + OPTIONAL_QUOTE + r"\s+" + re.escape(SHOW_SWITCH)
RE_STATUS_POLL = deferred_pattern.deferred(
    LINE_START_GROUP
    + RE_PYTHON_STATUS
    + "|"
    + RE_PWSH_FILE
    + RE_SLOT_STATUS
    + r"\b|"
    + re.escape(SCHEDULED_TASK_INFO)
    + r"\b)",
    re.IGNORECASE,
)
PYTHON_SLEEPS = ("time.sleep", "asyncio.sleep", "Event().wait")
POWERSHELL_SLEEPS = ("Start-Sleep", "Wait-Job", "Wait-Event")
STATIC_SLEEPS = (("Thread", "Sleep"), ("Task", "Delay"))
THREAD_SLEEP = "Thread.Sleep"
SHELL_SLEEP = "sleep"
TIMEOUT_COMMAND = "timeout"
TIMEOUT_SWITCH = "/t"
PING_COMMAND = "ping"
PING_COUNTS = ("-n", "/n")
RE_SLEEP_CALL = deferred_pattern.deferred(
    r"\b"
    + plain_words.either(PYTHON_SLEEPS)
    + CALL_OR_WORD
    + plain_words.either(POWERSHELL_SLEEPS)
    + r"\b|"
    + "|".join(r"\b" + owner + r"\]?::" + member + r"\b" for owner, member in STATIC_SLEEPS)
    + r"|\b"
    + re.escape(THREAD_SLEEP)
    + r"\b|(?<![\w.-])"
    + SHELL_SLEEP
    + r"\s+(?=\d)|(?<![\w.])"
    + SHELL_SLEEP
    + CALL_OR_WORD
    + TIMEOUT_COMMAND
    + EXE_THEN_SPACE
    + re.escape(TIMEOUT_SWITCH)
    + WORD_OR_WORD
    + PING_COMMAND
    + EXE_THEN_SPACE
    + plain_words.either(PING_COUNTS)
    + r"\s+\d",
    re.IGNORECASE,
)
MILLISECOND_UNITS = ("Milliseconds", "ms")
SECOND_UNITS = ("Seconds", "s")
UNIT_OPTION = "-"
RE_LITERAL_PAUSE = deferred_pattern.deferred(
    r"^\s*(?:\(\s*)?(?:"
    + re.escape(UNIT_OPTION)
    + r"(?P<unit>"
    + "|".join((*MILLISECOND_UNITS, *SECOND_UNITS))
    + r")\s+)?(?P<amount>\d+(?:\.\d+)?)\s*(?:\)\s*)?$",
    re.IGNORECASE,
)
RE_IMPORT_LINE = deferred_pattern.deferred(
    LINE_START_GROUP + IMPORT + r"\s|" + FROM + r"\s+\S+\s+" + IMPORT + r"\s)", re.IGNORECASE
)
WATCHED_STATE_WORDS = (
    "GATE:",
    "gate_status",
    "gate.ps1",
    ".last.json",
    claude_temp.GATE_STATE_FOLDER,
    claude_temp.GATE_SLOT_RECORD,
    claude_temp.GATE_SLOT_LOCK,
    claude_temp.GATE_QUEUE_RECORD,
    "GateSlot",
    claude_temp.CLAUDE_STOP_HOOK,
    "gateresults",
    "gatejobs",
    ".gate.log",
)
RE_WATCHED_STATE = deferred_pattern.deferred(
    plain_words.either(WATCHED_STATE_WORDS)
    + r"|"
    + re.escape(claude_code_protocol.OUTPUT_SUFFIX)
    + r"\b|[\\/]"
    + claude_code_protocol.TASKS_FOLDER
    + r"[\\/]|"
    + re.escape(pytest_args.TEST_PREFIX)
    + r"\w+"
    + re.escape(workspace_names.PYTHON_SUFFIX)
    + r"|"
    + re.escape(HARNESS_PS_PREFIX)
    + r"[\w-]+"
    + re.escape(workspace_names.POWERSHELL_SUFFIX),
    re.IGNORECASE,
)
LOOP_STATEMENTS = ("while", "for", "until")
LOOP_HEADS = ("while", "foreach", "for")
DO_WORD = "do"
RE_LOOP_STATEMENT = deferred_pattern.deferred(
    r"^\s*" + plain_words.either(LOOP_STATEMENTS) + r"\b", re.IGNORECASE | re.MULTILINE
)
RE_LOOP_HEAD = deferred_pattern.deferred(r"\b" + plain_words.either(LOOP_HEADS) + CALL_OPEN_SPACED, re.IGNORECASE)
RE_DO_BLOCK = deferred_pattern.deferred(r"\b" + DO_WORD + r"\s*\{", re.IGNORECASE)
LOOP_PATTERNS = (RE_LOOP_STATEMENT, RE_LOOP_HEAD, RE_DO_BLOCK)
RE_GIT_LAUNCH = deferred_pattern.deferred(
    r"[\[(]\s*[\"']" + re.escape(git_args.GIT) + r"(?:\.exe)?[\"']", re.IGNORECASE
)
RE_GATE_PS1 = deferred_pattern.deferred(
    r"(?:^|[\\/\"'\s])" + re.escape(workspace_names.GATE_PS1) + r"\b", re.IGNORECASE
)
PROBE_OPTION = "-Probe"
SINGLE_GROUP = "single"
DOUBLE_GROUP = "double"
BARE_GROUP = "bare"
OPTION_VALUE = (
    r"\s+(?:'(?P<"
    + SINGLE_GROUP
    + r">[^']*)'|\"(?P<"
    + DOUBLE_GROUP
    + r">[^\"]*)\"|(?P<"
    + BARE_GROUP
    + r">[^\s'\"]+))"
)
RE_PROBE_ARGUMENT = deferred_pattern.deferred(r"\s" + re.escape(PROBE_OPTION) + OPTION_VALUE, re.IGNORECASE)
GREP_OPTION = "--grep"
NAME_PATTERN_OPTION = "--testNamePattern"
FILTER_OPTION = "--filter-"
FILTER_KINDS = ("class", "method", "namespace", "uid", "query")
TRAIT_KIND = "trait"
FULLY_QUALIFIED_NAME = "FullyQualifiedName"
TEST_NAME_OPTION = "-t"
KEYWORD_OPTION = "-k"
SPEC_KINDS = ("spec", TEST_WORD)
SCRIPT_EXTENSIONS = ("js", "jsx", "ts", "tsx")
TEST_EXE_SELECTORS = ("method", "class")
INSPECT_NARROWINGS = ("include", "project")
LONG_LEAD = "--"
SHORT_LEAD = "-"
HARNESS_SELECTORS = ("--only", "-Only", "-Rule")
CSHARP_SUFFIX = ".cs"
TEST_CLASS_WORD = "Test"
GATE_DELTA_NAME = "GATE_DELTA"
GATE_DELTA_VARIABLE = "$GateDelta"
SPEC_FILE = r"[\w./\\-]+\." + plain_words.either(SPEC_KINDS) + r"\." + plain_words.either(SCRIPT_EXTENSIONS) + r"\b"
LINE_REST = r"[^\r\n]*"
QUOTE_MARKS = "['\"]"
FILTERED = re.escape(FILTER_OPTION) + plain_words.either(FILTER_KINDS)
VITEST_RUN = r"\b" + re.escape(VITEST) + OPTIONAL_CMD + QUOTE_MARKS + r"?\s+" + command_history.RUN_WORD + r"\b"
PLAYWRIGHT_TEST = r"\b" + plain_words.phrase_pattern((PLAYWRIGHT, TEST_WORD)) + r"\b"
NAMED_TEST = r"\s" + re.escape(TEST_NAME_OPTION) + r"\s"
RE_NARROWED_RUN = deferred_pattern.deferred(
    plain_words.either((GREP_OPTION, NAME_PATTERN_OPTION))
    + r"\b|"
    + FILTERED
    + r"\b|"
    + re.escape(FULLY_QUALIFIED_NAME)
    + r"|"
    + VITEST_RUN
    + LINE_REST
    + r"?(?:"
    + NAMED_TEST
    + r"|"
    + SPEC_FILE
    + r")|"
    + PLAYWRIGHT_TEST
    + LINE_REST
    + r"?"
    + SPEC_FILE
    + r"|\b"
    + re.escape(PYTEST)
    + r"\b"
    + LINE_REST
    + r"?(?:\s"
    + re.escape(KEYWORD_OPTION)
    + r"\s|[\w./\\-]+"
    + re.escape(workspace_names.PYTHON_SUFFIX)
    + r"\b)|"
    + re.escape(TESTS_SUFFIX)
    + r"(?:\.\w+)*"
    + re.escape(EXE_SUFFIX)
    + r"\b"
    + LINE_REST
    + r"?\s"
    + re.escape(SHORT_LEAD)
    + plain_words.either(TEST_EXE_SELECTORS)
    + r"\s|\b"
    + re.escape(INSPECTCODE)
    + r"\b"
    + LINE_REST
    + r"?\s"
    + re.escape(LONG_LEAD)
    + plain_words.either(INSPECT_NARROWINGS)
    + r"\b",
    re.IGNORECASE,
)
RE_HARNESS_NARROWED = deferred_pattern.deferred(r"\s" + plain_words.either(HARNESS_SELECTORS) + r"\b", re.IGNORECASE)
SELECTION_REST = "rest"
RE_HARNESS_SELECTION = deferred_pattern.deferred(
    r"\s" + plain_words.either(HARNESS_SELECTORS) + r"\s+(?P<" + SELECTION_REST + r">.*)$",
    re.IGNORECASE | re.DOTALL,
)
NPM_RUN = r"\b" + plain_words.phrase_pattern((command_history.NPM, command_history.RUN_WORD)) + r"\s+"
SCRIPT_SUFFIX = r"(?::\w+)?\b"
RE_FULL_TEST_RUN = deferred_pattern.deferred(
    re.escape(FILTER_OPTION + TRAIT_KIND)
    + WORD_OR_WORD
    + plain_words.phrase_pattern((command_history.DOTNET, TEST_WORD))
    + r"\b(?!"
    + LINE_REST
    + FILTERED
    + r")|"
    + NPM_RUN
    + re.escape(TEST_WORD)
    + SCRIPT_SUFFIX
    + r"(?!"
    + LINE_REST
    + SPEC_FILE
    + r")|"
    + NPM_RUN
    + re.escape(E2E_SCRIPT)
    + SCRIPT_SUFFIX
    + r"(?!"
    + LINE_REST
    + r"(?:"
    + re.escape(GREP_OPTION)
    + r"|"
    + SPEC_FILE
    + r"))|"
    + VITEST_RUN
    + r"(?!"
    + LINE_REST
    + r"(?:"
    + NAMED_TEST
    + r"|"
    + SPEC_FILE
    + r"))|"
    + PLAYWRIGHT_TEST
    + r"(?!"
    + LINE_REST
    + r"(?:"
    + re.escape(GREP_OPTION)
    + r"|"
    + SPEC_FILE
    + r"))",
    re.IGNORECASE,
)
RE_TEST_FILE = deferred_pattern.deferred(
    r"(?:^|[\\/])(?:"
    + re.escape(pytest_args.TEST_PREFIX)
    + r"\w+"
    + re.escape(workspace_names.PYTHON_SUFFIX)
    + r"|[\w.-]*"
    + re.escape(TEST_CLASS_WORD)
    + r"s?"
    + re.escape(CSHARP_SUFFIX)
    + r"|"
    + SPEC_FILE
    + r")$",
    re.IGNORECASE,
)
RE_GATE_DELTA = deferred_pattern.deferred(
    r"(?:\b"
    + re.escape(GATE_DELTA_NAME)
    + r"\s*=\s*\[|"
    + re.escape(GATE_DELTA_VARIABLE)
    + r"\s*=\s*@\()(?P<body>.*?)[\]\)]",
    re.DOTALL,
)
RE_QUOTED = deferred_pattern.deferred(r"\"([^\"]+)\"|'([^']+)'")
PLANT_PREFIX = "plant:"
VARIABLE_MARK = "$"
RE_VARIABLE_STEP = deferred_pattern.deferred(
    plain_words.WORD_GROUP
    + re.escape(command_history.NPM)
    + r"\s+"
    + command_history.RUN_WORD
    + r"|"
    + re.escape(command_history.DOTNET)
    + r")\s+"
    + re.escape(VARIABLE_MARK),
    re.IGNORECASE,
)
GATE_LIBRARY_FILE = "GateCommon.ps1"
GATE_LIBRARY_NAMES = plain_words.either((GATE_LIBRARY_FILE, gates_checkout.GATE_LIBRARY))
DOT_SOURCE = "."
IMPORT_MODULE = "Import-Module"
RE_GATE_LIBRARY = deferred_pattern.deferred(GATE_LIBRARY_NAMES, re.IGNORECASE)
RE_GATE_LIBRARY_VARIABLE = deferred_pattern.deferred(r"\$([\w:]+)\s*=[^=\n][^\n]*" + GATE_LIBRARY_NAMES, re.IGNORECASE)
RE_SCRIPT_LOAD = deferred_pattern.deferred(
    r"^\s*" + plain_words.either((DOT_SOURCE, IMPORT_MODULE)) + r"\s+(?P<target>[^\n]+)", re.IGNORECASE | re.M
)
RUNNER_NAMES = plain_words.either((PYTHON, PWSH, POWERSHELL_EXE, PY_LAUNCHER))
RUN_TARGET_SEPARATOR = r"[\"']?(?:\s*,\s*|\s+)"
RUN_TARGET_FLAGS = r"(?:[\"']?-[^\s,\"']+[\"']?(?:\s*,\s*|\s+))*"
RUN_TARGET_TEMPLATE = (
    r"(?:"
    + re.escape(CALL_OPERATOR)
    + r"\s*(?:[\"']?[^\s\"']*"
    + RUNNER_NAMES
    + r"[\w.]*"
    + RUN_TARGET_SEPARATOR
    + RUN_TARGET_FLAGS
    + r")?|(?<![\w$-])"
    + RUNNER_NAMES
    + r"[\w.]*"
    + RUN_TARGET_SEPARATOR
    + RUN_TARGET_FLAGS
    + r"|"
    + re.escape(SYS_EXECUTABLE)
    + r"\s*,\s*"
    + RUN_TARGET_FLAGS
    + r"|"
    + plain_words.either((FILE_PATH_OPTION, FILE_OPTION))
    + r"\s+)[\"'(]*\$?{name}\b"
)
COMMENT_BLOCK_OPEN = "<#"
COMMENT_BLOCK_CLOSE = "#>"
LINE_COMMENT_MARKS = ("#", "//")
BATCH_REMARK = "REM"
RE_BLOCK_COMMENT = deferred_pattern.deferred(
    re.escape(COMMENT_BLOCK_OPEN) + r".*?" + re.escape(COMMENT_BLOCK_CLOSE), re.DOTALL
)
RE_LINE_COMMENT = deferred_pattern.deferred(
    LINE_START_GROUP + plain_words.either(LINE_COMMENT_MARKS) + r"|" + BATCH_REMARK + r"\s)", re.IGNORECASE
)


def workspace_repo_names(code: str, workspace: str) -> list[str]:
    folder = os.path.basename(os.path.normpath(workspace))
    if not folder:
        return []
    return re.findall(FOLDER_CHILD.format(folder=re.escape(folder)), code, re.IGNORECASE)


PULL_REQUEST = "pull_request"
PUSH = "push"
DISPATCH = "workflow_dispatch"
SCHEDULE = "schedule"
GITHUB_REF = "github.ref"
TRIGGER_INDENT = "  "
NOT_EQUAL = "!="
EQUAL = "=="
YAML_KEY_END = ":"
EVENT_QUOTE = "'"


def trigger_line(event: str) -> re.Pattern[str]:
    return re.compile(r"^" + re.escape(TRIGGER_INDENT) + re.escape(event + YAML_KEY_END), re.MULTILINE)


def compared(operator: str, event: str) -> str:
    return COMPARED_EVENT.format(operator=re.escape(operator), event=re.escape(EVENT_QUOTE + event + EVENT_QUOTE))


RE_PULL_REQUEST_TRIGGER = trigger_line(PULL_REQUEST)
RE_PUSH_TRIGGER = trigger_line(PUSH)
RE_OFF_PULL_REQUEST = deferred_pattern.deferred(
    plain_words.either((DISPATCH, SCHEDULE))
    + r"|"
    + compared(NOT_EQUAL, PULL_REQUEST)
    + r"|"
    + compared(EQUAL, PUSH)
    + r"|"
    + re.escape(GITHUB_REF)
    + r"\s*"
    + re.escape(EQUAL),
    re.IGNORECASE,
)
RE_OFF_PUSH = deferred_pattern.deferred(
    plain_words.either((DISPATCH, SCHEDULE)) + r"|" + compared(NOT_EQUAL, PUSH) + r"|" + compared(EQUAL, PULL_REQUEST),
    re.IGNORECASE,
)
TESTS_PART = "Tests"
CATEGORY_FILTER = "Category="
STRYKER = "stryker"
RE_TEST_PROJECT = deferred_pattern.deferred(r"(?<![\w.])([A-Za-z]\w*(?:\.\w+)*?\." + re.escape(TESTS_PART) + r"\.\w+)")
RE_TRAIT = deferred_pattern.deferred(re.escape(CATEGORY_FILTER) + r"(\w+)")
RE_NPM_SCRIPT = deferred_pattern.deferred(
    r"\b"
    + re.escape(command_history.NPM)
    + r"\s+"
    + re.escape(command_history.RUN_WORD)
    + r"(?:"
    + re.escape(command_history.RUN_SCRIPT_SUFFIX)
    + r")?\s+([\w:.-]+)",
    re.IGNORECASE,
)
RE_NPM_TEST = deferred_pattern.deferred(
    r"\b" + re.escape(command_history.NPM) + r"\s+" + plain_words.either(NPM_TEST_WORDS) + r"(?:\s|$)",
    re.IGNORECASE,
)
NPM_TEST_IDENTITY = (
    r"\b" + re.escape(command_history.NPM) + r"\s+" + plain_words.either(NPM_TEST_WORDS) + r"\b(?![\w:.-])"
)


def tool_identity(*parts: str) -> str:
    return r"\b" + plain_words.phrase_pattern(parts) + r"\b"


TOOL_IDENTITIES = [
    (
        re.compile(tool_identity(command_history.RUFF, command_history.CHECK_WORD), re.IGNORECASE),
        tool_identity(command_history.RUFF, command_history.CHECK_WORD),
    ),
    (
        re.compile(tool_identity(command_history.RUFF, command_history.FORMAT_WORD), re.IGNORECASE),
        tool_identity(command_history.RUFF, command_history.FORMAT_WORD),
    ),
    (re.compile(POETRY_CHECK, re.IGNORECASE), POETRY_CHECK),
    (re.compile(tool_identity(MYPY), re.IGNORECASE), tool_identity(MYPY)),
    (re.compile(tool_identity(PYTEST), re.IGNORECASE), tool_identity(PYTEST)),
    (re.compile(tool_identity(VITEST), re.IGNORECASE), tool_identity(VITEST)),
    (re.compile(tool_identity(PLAYWRIGHT, TEST_WORD), re.IGNORECASE), tool_identity(PLAYWRIGHT)),
    (re.compile(tool_identity(STRYKER), re.IGNORECASE), tool_identity(STRYKER)),
    (
        re.compile(tool_identity(command_history.DOTNET, command_history.BUILD_WORD), re.IGNORECASE),
        tool_identity(command_history.DOTNET, command_history.BUILD_WORD),
    ),
    (
        re.compile(tool_identity(command_history.DOTNET, command_history.FORMAT_WORD), re.IGNORECASE),
        tool_identity(command_history.DOTNET, command_history.FORMAT_WORD),
    ),
    (re.compile(JB_INSPECTCODE, re.IGNORECASE), JB_INSPECTCODE),
]
RE_TOKEN_PUNCTUATION = deferred_pattern.deferred(r"[\"',\[\]]")


def hook_state_root(*, cadence: Cadence) -> str:
    return cadence.state_root


class CadenceFiles(FileChecks, PathChecks, FirstLines, RealPaths, FolderListing, FolderEntries, LogAppends, Protocol):
    def read_text(self, path: str, *, errors: str = ...) -> str: ...

    def stamp(self, path: str) -> tuple[int, int] | None: ...

    def modified(self, path: str) -> float: ...

    def read_first_byte(self, path: str) -> bytes: ...


type Reviewed = Callable[[str, str], bool]
type CommittedText = Callable[[str, str], str | None]
type GitRun = Callable[[str, list[str]], Ran]


type HistoryScan = Callable[
    [handle.Session, command_history.Judges, command_history.HistoryAsk],
    dict[str, Any] | session.Unavailable,
]
type KeepJudged = Callable[
    [handle.Session, command_history.Judges, command_history.HistoryAsk, Sequence[session.EditJudging]], None
]
type CommandWrites = Callable[[str], Mapping[str, Mapping[str, float]]]
type EditsNamed = Callable[[handle.Session, str], list[Edit] | session.Unavailable]
type EditsSince = Callable[[handle.Session, float], list[Edit] | session.Unavailable]
type OpenScan = Callable[[handle.Session, command_history.Judges, bool], dict[str, Any] | session.Unavailable]
type TaskScan = Callable[[handle.Session, str, command_history.Judges], dict[str, Any] | session.Unavailable]
type KnownLaunches = Callable[[handle.Session, set[str]], set[str] | session.Unavailable]
type EditedFiles = Callable[[handle.Session, Collection[str]], dict[str, session.EditedFile]]
type EditedNamed = Callable[[handle.Session, Collection[str], Collection[str]], dict[str, session.EditedFile]]
type EditedPaths = Callable[[handle.Session, Collection[str]], list[str]]
type EditsPast = Callable[[handle.Session, Collection[str], Mapping[str, session.EditMark]], session.EditsPast]
type JudgedTargets = Callable[[handle.Session, session.EditJudging], dict[str, session.EditedFile]]
type RecentCalls = Callable[[handle.Session], list[session.CalledWith]]
type RunningWork = Callable[[handle.Session], dict[str, str]]
type ParkedDocument = tuple[str | None, Mapping[str, Any] | None]
type ParkedWrites = Callable[[handle.Session, Collection[str]], list[ParkedDocument]]


def live_edited(
    transcript: handle.Session, names: Collection[str], *, adapters: Adapters
) -> dict[str, session.EditedFile]:
    return session.known_unless_missing(session.edited_files(transcript, names, transcripts=adapters), {})


def live_edited_named(
    transcript: handle.Session, names: Collection[str], files: Collection[str], *, adapters: Adapters
) -> dict[str, session.EditedFile]:
    return session.known_unless_missing(session.edited_files_named(transcript, names, files, transcripts=adapters), {})


def live_edited_paths(transcript: handle.Session, names: Collection[str], *, adapters: Adapters) -> list[str]:
    return session.known_unless_missing(session.edited_paths(transcript, names, transcripts=adapters), [])


def live_edited_at(
    transcript: handle.Session, names: Collection[str], targets: Collection[str], *, adapters: Adapters
) -> dict[str, session.EditedFile]:
    return session.known_unless_missing(session.edited_files_at(transcript, names, targets, transcripts=adapters), {})


def live_edits_past(
    transcript: handle.Session, names: Collection[str], marks: Mapping[str, session.EditMark], *, adapters: Adapters
) -> session.EditsPast:
    found = session.edits_past(transcript, names, marks, transcripts=adapters)
    return session.known_unless_missing(found, session.EditsPast({}, {}, dict(marks)))


def live_judged(
    transcript: handle.Session, judging: session.EditJudging, *, adapters: Adapters
) -> dict[str, session.EditedFile]:
    return session.known_unless_missing(session.judged_targets(transcript, judging, transcripts=adapters), {})


def live_recent(transcript: handle.Session, *, adapters: Adapters) -> list[session.CalledWith]:
    return session.known(session.calls_since_input(transcript, transcripts=adapters))


def live_running(transcript: handle.Session, *, adapters: Adapters) -> dict[str, str]:
    running = session.known(session.running_tasks(transcript, transcripts=adapters))
    return {task: written for task, written in running.items() if written}


def live_parked_writes(
    transcript: handle.Session, prefixes: Collection[str], *, adapters: Adapters
) -> list[ParkedDocument]:
    from harness.hooks import recorded_questions

    recorded = recorded_questions.of_transcript(transcript, adapters=adapters) or []
    return [
        (doc[parking_lot_fields.ROW_ID], doc)
        for doc in recorded
        if doc[parking_lot_fields.ROW_ID].startswith(tuple(prefixes))
    ]


def live_command_writes(session_id: str, *, adapters: Adapters) -> Mapping[str, Mapping[str, float]]:
    from harness.hooks import invoke_command_writes

    return invoke_command_writes.write_times(session_id, writes=adapters)


def live_commit_problems(
    workspace: str, session: str, repo: str, checkout: str, *, adapters: Adapters
) -> list[messages.Text]:
    from harness.hooks import parking_lot_commits

    return parking_lot_commits.launch_problems(workspace, session, repo, checkout, commits=adapters)


class DeclarationReads(NamedTuple):
    path: Callable[[str], str]
    load: Callable[[str], dict[str, Any] | None]
    events: Callable[[str], list[dict[str, Any]]]
    view: Callable[[str], dict[str, Any] | None]
    in_flight: Callable[[str], dict[str, list[str]]]
    error: type[Exception]


class OperatorReads(NamedTuple):
    texts: Callable[[handle.Session, session.Says, str, float | None, bool], list[str] | session.Unavailable]
    wrote: Callable[[handle.Session, float], bool]


def live_declaration_reads(adapters: Adapters) -> DeclarationReads:
    from harness.hooks import declaration, parking_lot_commits

    return DeclarationReads(
        path=functools.partial(session_home.declaration_path, adapters=adapters),
        load=lambda path: declaration.load(path, adapters),
        events=lambda path: declaration.events(path, adapters),
        view=lambda path: declaration.read_view(path, adapters),
        in_flight=lambda session: parking_lot_commits.items_in_flight(session, commits=adapters),
        error=declaration.DeclarationError,
    )


def live_operator_reads(adapters: Adapters) -> OperatorReads:
    return OperatorReads(
        texts=lambda transcript, says, key, since, goals: operator_texts(
            transcript, says, key, since=since, goals=goals, words=adapters
        ),
        wrote=lambda transcript, at: wrote_since(transcript, at, words=adapters),
    )


class DecisionReadings:
    def __init__(self) -> None:
        self.memo: dict[object, Any] | None = None


class Cadence(NamedTuple):
    files: CadenceFiles
    git: GitRun
    reviewed: Reviewed
    committed_text: CommittedText
    record: ErrorRecorder
    workspace: str
    checkout: str
    slot_root: Callable[[], str]
    record_file: Callable[[str], str]
    checkouts: Callable[[str, str], list[str]]
    history_scan: HistoryScan
    keep_judged: KeepJudged
    edits_named: EditsNamed
    edits_since: EditsSince
    open_scan: OpenScan
    task_scan: TaskScan
    known_launches: KnownLaunches
    declarations: DeclarationReads
    spoken: OperatorReads
    edited: EditedFiles
    edited_named: EditedNamed
    edited_paths: EditedPaths
    edited_at: EditedNamed
    edits_past: EditsPast
    judged: JudgedTargets
    recent: RecentCalls
    running: RunningWork
    parked_writes: ParkedWrites
    command_writes: CommandWrites
    commit_problems: Callable[[str, str, str, str], Sequence[str]]
    records: RecordReads
    state_root: str
    environ: Mapping[str, str]
    readings: DecisionReadings
    scripts: dict[str, tuple[bool, str, bool]]
    real_paths: dict[str, str]
    history_judge: Classifier | None = None

    def resolved(self, path: str) -> str:
        if path not in self.real_paths:
            self.real_paths[path] = os.path.normcase(self.files.real_path(path))
        return self.real_paths[path]


CADENCES: dict[int, tuple[Adapters, Cadence]] = {}


def process_cadence(adapters: Adapters) -> Cadence:
    held = CADENCES.get(id(adapters))
    if held is not None:
        held_adapters, held_cadence = held
        if held_adapters is adapters:
            return held_cadence
    cadence = Cadence(
        files=adapters.files,
        git=lambda checkout, arguments: adapters.git.git(checkout, *arguments),
        reviewed=lambda path, workspace: reviewed_code.remembered(
            path,
            workspace,
            os.path.join(
                claude_temp.account_root_of(adapters), reviewed_code.VERDICTS_FOLDER, reviewed_code.VERDICTS_FILE
            ),
            adapters.files,
            adapters.run,
        ),
        committed_text=lambda path, workspace: reviewed_code.committed_text(
            path, workspace, adapters.files, adapters.run
        ),
        record=adapters.record,
        workspace=session_home.workspace_root(adapters.environ),
        state_root=claude_temp.account_root_of(adapters),
        checkout=harness_root.ROOT,
        slot_root=functools.partial(claude_temp.gate_slot_root_of, adapters),
        record_file=lambda checkout: gate_status_module().record_path(
            os.path.basename(checkout),
            gate_status_module().checkout_state_dir(checkout, statuses=adapters),
            statuses=adapters,
        ),
        checkouts=lambda repo, workspace: gate_status_module().checkouts(repo, workspace, statuses=adapters),
        history_scan=functools.partial(command_history.history_scan, transcripts=adapters),
        keep_judged=functools.partial(command_history.keep_judged, transcripts=adapters),
        edits_named=functools.partial(command_history.edits_named, transcripts=adapters),
        edits_since=functools.partial(command_history.edits_since, transcripts=adapters),
        open_scan=functools.partial(command_history.open_gate_scan, transcripts=adapters),
        task_scan=functools.partial(command_history.task_gate_scan, transcripts=adapters),
        known_launches=functools.partial(command_history.known_launches, transcripts=adapters),
        declarations=live_declaration_reads(adapters),
        spoken=live_operator_reads(adapters),
        edited=functools.partial(live_edited, adapters=adapters),
        edited_named=functools.partial(live_edited_named, adapters=adapters),
        edited_paths=functools.partial(live_edited_paths, adapters=adapters),
        edited_at=functools.partial(live_edited_at, adapters=adapters),
        edits_past=functools.partial(live_edits_past, adapters=adapters),
        judged=functools.partial(live_judged, adapters=adapters),
        recent=functools.partial(live_recent, adapters=adapters),
        running=functools.partial(live_running, adapters=adapters),
        parked_writes=functools.partial(live_parked_writes, adapters=adapters),
        command_writes=functools.partial(live_command_writes, adapters=adapters),
        commit_problems=functools.partial(live_commit_problems, adapters=adapters),
        records=live_record_reads(adapters),
        environ=adapters.environ,
        readings=DecisionReadings(),
        scripts={},
        real_paths={},
    )
    CADENCES[id(adapters)] = (adapters, cadence)
    return cadence


CADENCE_PORT = "cadence"
CADENCE_TAKERS: dict[FunctionType, bool] = {}


def takes_cadence(found: FunctionType) -> bool:
    if found not in CADENCE_TAKERS:
        CADENCE_TAKERS[found] = CADENCE_PORT in signatures.parameters(found)
    return CADENCE_TAKERS[found]


class BoundCadence:
    def __init__(self, module: ModuleType, cadence: Cadence) -> None:
        self.module, self.cadence = module, cadence

    def __getattr__(self, name: str) -> Any:
        found = getattr(self.module, name)
        if isinstance(found, FunctionType) and takes_cadence(found):
            return functools.partial(found, cadence=self.cadence)
        return found


def bound_view(module: ModuleType, adapters: Adapters) -> BoundCadence:
    return BoundCadence(module, module.process_cadence(adapters))


FOREGROUND_LIMIT_SECONDS = 660
BACKGROUND_STALE_SECONDS = 3600
PEER_WINDOW_SECONDS = 6 * 3600


DATA_LISTING = messages.Message(
    "gate_cadence_check.DATA_LISTING", "its workspace-relative path in the {variable} setting"
)
OPT_OUT = messages.Message(
    "gate_cadence_check.OPT_OUT",
    "A script that runs no gate step and only quotes runner strings as data is taken out of this check by {listing}.",
)

GATE_PROTOCOL_HEAD = "Blocked by the gate protocol"
GATE_PROTOCOL_ASK_HEAD = "Gate protocol"

INLINE_REASON = messages.Message(
    "gate_cadence_check.INLINE_REASON",
    " (PRETOOLUSE-HOOK.md): this command is a gate step run on its own. "
    "Before the work product is finished the number of checks is zero. A targeted, cheap or single-spec run is "
    "still a gate step, and so is a run to exercise test "
    "code you just wrote. When every edit in the work product is made, run the repo's checked-in gate as one bare "
    'command: pwsh -File "<workspace>/<Repo>/gate.ps1". Do not write a '
    "script of gate steps instead: one that names a repo with its own gate.ps1 is refused too. If you ran this to "
    "find what your change broke, that is a search done with a compiler: find references with Grep across every "
    "project, test projects included, and the gate reports whatever the search missed. If this command runs no "
    "check and only names a step as data (a step name quoted in a probe, or a harness path it reads), put it in a "
    "script, give that script {listing} and run it with pwsh -File or python: the listing takes it out of this "
    "check.",
)

MISSING_REASON = messages.Message(
    "gate_cadence_check.MISSING_REASON",
    " (PRETOOLUSE-HOOK.md): this gate script leaves out steps its repo's CI runs. "
    "Missing: {missing}. A gate is the whole CI step list in one script; a script running part of it is a "
    "check before the work product is finished, whatever an earlier run reported. A step the machine cannot "
    "fit stays in the script and is reported NOT RUN, so the gate reads INCOMPLETE: it is never finished "
    "later by a script of its own, and its skip threshold is never lowered so that it runs. Name every step "
    "in the script's code, not only in a comment. A script that runs no gate step and only quotes runner "
    "strings as data is taken out of this check by {listing}.",
)


LISTING_SLOT = "listing"
OPT_OUT_SLOT = "opt_out"
APPROVAL_ROUTE_SLOT = "approval_route"
UNTIL_WORDS_SLOT = "until_words"
PLANT_SLOT = "plant"


def data_listing() -> messages.Text:
    return messages.text(DATA_LISTING, variable=env_names.HARNESS_GATE_STEP_DATA)


def standing_slots(message: messages.Message) -> dict[str, object]:
    builders: dict[str, Callable[[], object]] = {
        LISTING_SLOT: data_listing,
        OPT_OUT_SLOT: lambda: messages.text(OPT_OUT, listing=data_listing()),
        APPROVAL_ROUTE_SLOT: lambda: messages.text(APPROVAL_ROUTE),
        UNTIL_WORDS_SLOT: lambda: UNTIL_MIN_WORDS,
        PLANT_SLOT: lambda: PLANT_MARKER,
    }
    wanted = messages.placeholders(message)
    return {slot: build() for slot, build in builders.items() if slot in wanted}


def headed(head: str, message: messages.Message, values: Mapping[str, object]) -> messages.Text:
    return messages.concatenated(messages.Text(head), messages.text(message, **values))


def protocol_reason(message: messages.Message, /, **values: object) -> messages.Text:
    return headed(GATE_PROTOCOL_HEAD, message, {**standing_slots(message), **values})


def asked_reason(message: messages.Message, /, **values: object) -> messages.Text:
    return headed(GATE_PROTOCOL_ASK_HEAD, message, values)


def inline_reason() -> messages.Text:
    return protocol_reason(INLINE_REASON)


def missing_reason(missing: messages.Text) -> messages.Text:
    return protocol_reason(MISSING_REASON, missing=missing)


CLEAN_REASON = messages.Message(
    "gate_cadence_check.CLEAN_REASON",
    " (PRETOOLUSE-HOOK.md): {checkout} has no uncommitted changes and its HEAD is not "
    "origin's HEAD. A clean repo is gated only once it is checked in and pushed (CURRENT-IMPLICIT): push it or "
    'fast-forward it first. For its verdict, run python "{cli}" <Repo>.',
)

CLEAN_PROBE_REASON = messages.Message(
    "gate_cadence_check.CLEAN_PROBE_REASON",
    " (PRETOOLUSE-HOOK.md): {checkout} has no uncommitted changes, "
    "so a probe has nothing to check: the edits this session's transcript shows have been committed. Run git status "
    "--porcelain in the checkout before any probe or gate, and read the landed change's verdict with python "
    '"{cli}" <Repo> instead.',
)

CHECKED_IN_REASON = messages.Message(
    "gate_cadence_check.CHECKED_IN_REASON",
    " (PRETOOLUSE-HOOK.md): this "
    "script gates a repo that has its own gate.ps1, which is the single definition of that repo's step list. "
    "Run the checked-in gate instead: {commands}. Absence from git "
    "status is not absence of the file: a committed gate.ps1 never shows there. {opt_out} That listing "
    "is the only way past this denial: making the same change through another tool is working around the "
    "gate, and a denial believed to be a misfire is reported to the operator.",
)

WRAPPER_REASON = messages.Message(
    "gate_cadence_check.WRAPPER_REASON",
    " (PRETOOLUSE-HOOK.md): {script} "
    "runs a gate or a harness ({target}) from inside a script. A wrapper hides the gate from the peers and "
    "hooks that coordinate gates by its command line, and from the transcript. Run the repo's checked-in gate "
    'as one bare command: pwsh -File "<workspace>/<Repo>/gate.ps1", announced to peers. No listing exempts a '
    "script that invokes a gate.",
)

TEST_SCRIPT_REASON = messages.Message(
    "gate_cadence_check.TEST_SCRIPT_REASON",
    " (PRETOOLUSE-HOOK.md): {script} runs a test ({call}) from "
    "a script of this session's own, outside the gate: around the gate slot, the worker budget and the gate record "
    "that keep tests from running all at once, and with nothing any other session can see or carry. A test runs only "
    "as a gate step: put the check in a test file of a folder the repo's gate manifest runs, beside the tests of the "
    "module it tests, and the repo's gate runs it.",
)

WAIT_REASON = messages.Message(
    "gate_cadence_check.WAIT_REASON",
    "Blocked: {script} waits ({call}). A script that sleeps or blocks on a process, a file, a CI run or a peer's gate "
    "exists to pass time, and waiting is never work: it outlasts the Stop hook. "
    "Delete the wait from the script and do the next piece of real work instead. A background task you started "
    "notifies this session when it ends, and a peer's gate is reported to you by its FINISHED message. The one "
    "sleep a script may keep is a settle pause for a restarted service: a single literal Start-Sleep -Seconds N "
    "(or time.sleep(N)) with N at most {settle_seconds}, on a line of its own, outside any loop, in a script that "
    "does other work and reads no gate state.",
)

BROWSER_WAIT_REASON = messages.Message(
    "gate_cadence_check.BROWSER_WAIT_REASON",
    "Blocked: {script} waits ({call}). A browser script that loops until a deadline, or pauses for a fixed time, "
    "exists to pass time, and waiting is never work: it outlasts the Stop hook. To see what a page does over time, "
    "open it with one script that leaves a recorder on the page (a MutationObserver writing to sessionStorage), do "
    "the next piece of real work, and read the record with a second script. A script may wait for an element or a "
    "page state for up to {page_seconds} seconds, and may pause for up to {settle_seconds} seconds outside any loop.",
)

COMMAND_WAIT_REASON = messages.Message(
    "gate_cadence_check.COMMAND_WAIT_REASON",
    "Blocked: {call} blocks until a CI run or a deployment finishes (gh run watch, gh pr checks --watch, az ... "
    "wait), so the command exists to pass time, and waiting is never work: it outlasts the Stop hook, "
    "in the foreground or the background alike. Read the state once (gh run view <id> "
    "--json status,conclusion, gh run list, gh pr checks without --watch, or the az show command) and do the next "
    "piece of real work; read it again only when you have something to act on.",
)

REPEATED_POLL_REASON = messages.Message(
    "gate_cadence_check.REPEATED_POLL_REASON",
    "Blocked: this status command already ran, and nothing it reports could have changed since: no edit, no other "
    "command, no operator message, peer message or task notification came in between. Polling a status script "
    "passes time the same way a sleep loop does, and every poll burns context. A background task you started "
    "notifies this session when it ends, and a peer's gate is reported by its FINISHED message, so end the turn on "
    "a WAITING: line naming what runs, or do the next piece of real work, and read the status again only once "
    "something has happened.",
)

IN_TURN_POLL_LIMIT = 2
RESOURCE_SAMPLERS = ("Get-Process", "Get-Counter")
RE_RESOURCE_SAMPLE = deferred_pattern.deferred(
    LINE_START_GROUP
    + "|".join(map(re.escape, RESOURCE_SAMPLERS))
    + r"|Get-CimInstance\s+(?:-ClassName\s+)?Win32_(?:Process|OperatingSystem|PerfFormatted\w*))\b",
    re.IGNORECASE,
)
MONITOR_WORD = "monitor"
MONITORED_RESOURCES = ("memory", "cpu")
RESOURCE_WORDS = ("performance", *MONITORED_RESOURCES)
RE_MONITOR = r"\b" + MONITOR_WORD + r"\w*\b"
RE_MONITORING_ASK = deferred_pattern.deferred(
    RE_MONITOR
    + r"[^.?!]*\b(?:"
    + "|".join(RESOURCE_WORDS)
    + r")\b|\b(?:"
    + "|".join(MONITORED_RESOURCES)
    + r")\b[^.?!]*"
    + RE_MONITOR,
    re.IGNORECASE,
)
IN_TURN_POLL_REASON = messages.Message(
    "gate_cadence_check.IN_TURN_POLL_REASON",
    "Blocked: {count} measuring calls in a row already ran while your own background run is going, with no working "
    "call between them: a Get- cmdlet, a slot or queue readout, a read of a running task's output, or a script of "
    "yours that only measures. Watching a run you started passes the time the same way a sleep loop does, and its "
    "completion notice wakes this session when it ends. {work}",
)
IN_TURN_POLL_WORK = messages.Message(
    "gate_cadence_check.IN_TURN_POLL_WORK",
    'Work your next open item instead, with a tool call: "{item}".',
)
IN_TURN_POLL_NO_WORK = messages.Message(
    "gate_cadence_check.IN_TURN_POLL_NO_WORK",
    "No declared item is left to work on now: end the turn on a WAITING: line naming the run, and the session any "
    "open standing item waits on.",
)
GET_VERB = "Get-"
MEASURE_VERB = "Measure-"
DATE_NOUN = "Date"
TEST_PATH = "Test-Path"
TASKLIST = "tasklist"
RE_MEASURING_COMMAND = deferred_pattern.deferred(
    LINE_START_GROUP
    + re.escape(GET_VERB)
    + r"(?!"
    + DATE_NOUN
    + r"\b)[A-Za-z]+\b|"
    + re.escape(MEASURE_VERB)
    + r"[A-Za-z]+\b|"
    + re.escape(TEST_PATH)
    + r"\b|"
    + TASKLIST
    + r"(?:\.exe)?\b|"
    + RE_PWSH_FILE
    + "(?:"
    + RE_QUEUE_SHOW
    + "|"
    + RE_SLOT_STATUS
    + r")\b|"
    + RE_PYTHON_STATUS
    + ")",
    re.IGNORECASE,
)
RE_MEASURING_CALL = deferred_pattern.deferred(
    plain_words.WORD_GROUP
    + re.escape(GET_VERB)
    + "|"
    + re.escape(MEASURE_VERB)
    + r")[A-Z]+\b|\b"
    + re.escape(TEST_PATH)
    + r"\b",
    re.IGNORECASE,
)
ACTING_VERBS = (
    "Set",
    "New",
    "Remove",
    "Add",
    "Invoke",
    "Start",
    "Stop",
    "Copy",
    "Move",
    "Rename",
    "Clear",
    "Export",
    "Import",
    "Install",
    "Uninstall",
    "Register",
    "Unregister",
    "Restart",
    "Update",
    "Enable",
    "Disable",
    "Send",
    "Out",
    "Tee",
    "Write",
)
QUIET_NOUNS = ("Output", "Host")
ACTING_PROGRAMS = ("git", "python", "dotnet", "npm", "npx", "gh", "az", "pwsh", "powershell", "node", "claude")
RE_ACTING_CALL = deferred_pattern.deferred(
    plain_words.WORD_GROUP
    + "|".join(ACTING_VERBS)
    + r")-(?!"
    + "|".join(noun + r"\b" for noun in QUIET_NOUNS)
    + r")[A-Za-z]+\b|(?<![\w.-])(?:"
    + "|".join(ACTING_PROGRAMS)
    + r")(?:\.exe|\.cmd)?\b|^\s*&|\.(?:Kill|Start|WriteAll\w*)\s*\(",
    re.IGNORECASE | re.MULTILINE,
)
READ_TOOLS = (claude_code_protocol.READ, claude_code_protocol.GREP, claude_code_protocol.GLOB)
RE_TASK_OUTPUT_PATH = deferred_pattern.deferred(
    re.escape(claude_code_protocol.OUTPUT_SUFFIX) + r"\b|[\\/]" + claude_code_protocol.TASKS_FOLDER + r"(?:[\\/]|$)",
    re.IGNORECASE,
)

GREEN_REASON = messages.Message(
    "gate_cadence_check.GREEN_REASON",
    " (PRETOOLUSE-HOOK.md): {repo}'s most recent gate PASSED at "
    '{at} on {machine}, on exactly the current inputs: `python "{cli}" {repo}` reports '
    "GREEN-CURRENT. Nothing a gate reads has changed since, so a re-run can only repeat that result. Cite the "
    "record instead of re-running it.",
)


IN_FLIGHT_REASON = messages.Message(
    "gate_cadence_check.IN_FLIGHT_REASON",
    " (PRETOOLUSE-HOOK.md): this session already has a gate in flight "
    "({command}). While a gate runs the tree is frozen: no second gate, and no edit "
    "to what it is checking. Wait for its completion notification; if it is wedged, stop it with TaskStop "
    "first (in the master session, which may not stop a gate, report the wedged gate to the operator instead).",
)

MASTER_GATE_STOP_REASON = messages.Message(
    "gate_cadence_check.MASTER_GATE_STOP_REASON",
    " (PRETOOLUSE-HOOK.md): the master session never stops a running gate or probe "
    "({command}). A relaunch after a stopped gate asks for the operator's approval, and the master's asks become "
    "refusals, so a stop here leaves that checkout ungateable from this session. Let it finish: a verdict on a "
    "superseded tree costs only time, and a gate whose repo lands while it runs ends itself as GATE: SUPERSEDED. A "
    "wedged gate is reported to the operator, never stopped.",
)

NARROWED_REASON = messages.Message(
    "gate_cadence_check.NARROWED_REASON",
    " (PRETOOLUSE-HOOK.md): this gate narrows a test run to a name or a file "
    "({match}) and its code declares no delta. A narrowed run is a gate step, not a gate, unless the "
    "script's code names the delta it is narrowed to: GATE_DELTA = [...] (or $GateDelta = @(...)) listing "
    "every file this session edited since its previous gate, or plant:<file> for a file the script itself "
    "plants and restores. Every test the delta can reach still runs in full. Before the work product is "
    "finished the number of checks is zero, narrowed or not. {opt_out}",
)

HARNESS_SELECTION_REASON = messages.Message(
    "gate_cadence_check.HARNESS_SELECTION_REASON",
    " (PRETOOLUSE-HOOK.md): this harness run "
    "is narrowed ({match}) but {problem}. A harness narrows to the cases this session wrote or changed: the "
    "session must have edited the harness, and every selection term must name a case in it. Otherwise run "
    'the harness whole as a step of its repo\'s gate: pwsh -File "<checkout or worktree>/gate.ps1".',
)

DELTA_REASON = messages.Message(
    "gate_cadence_check.DELTA_REASON",
    " (PRETOOLUSE-HOOK.md): this gate narrows a test run ({match}) to a declared "
    "delta, but {problem}. A delta entry is a file this session's transcript shows edited after its "
    "previous gate launch, or plant:<file> for a file the script's own code writes and restores; "
    "anything else is a narrowed run with no delta behind it.",
)

PROBE_PARAMETER_REASON = messages.Message(
    "gate_cadence_check.PROBE_PARAMETER_REASON",
    " (PRETOOLUSE-HOOK.md): gate.ps1 takes no -Probe. A probe "
    'runs one test definition, named by the file it lives in: pwsh -File "<checkout>/gate.ps1" -Only '
    "'<file>::<test>', the file one this session edited that names the test; the gate finds what runs that file.",
)

UNDECLARED_PARAMETER_REASON = messages.Message(
    "gate_cadence_check.UNDECLARED_PARAMETER_REASON",
    " (PRETOOLUSE-HOOK.md): this gate.ps1 "
    "declares no {parameters}, so pwsh would pass it to $args and run the whole gate. Check the param block of the "
    "gate you named: to run one test, pass -Only '<file>::<test>' (\"Probing one test\"); to gate, pass nothing.",
)

UNPARKED_COMMIT_REASON = messages.Message(
    "gate_cadence_check.UNPARKED_COMMIT_REASON",
    ' (skills/parking-lot/SKILL.md, "Commit messages"): this session wrote files '
    "in {checkout} and no commit card holds a current message for them: {problems}. Write the message, run "
    "parking_lot.py commit with it, then run this again.",
)

AUDIT_IN_FLIGHT_REASON = messages.Message(
    "gate_cadence_check.AUDIT_IN_FLIGHT_REASON",
    " (PRETOOLUSE-HOOK.md): a session audit judges "
    "finished work, and this session still has item(s) being edited: {items}. Finish every edit first (docs "
    "included) and mark each item done, or pending on a parked question; the audit then runs once on the finished "
    "work. If the operator asked for the audit, it runs once their message naming it is newer than the "
    "declaration's last change.",
)

BLAST_RADIUS_REASON = messages.Message(
    "gate_cadence_check.BLAST_RADIUS_REASON",
    " (PRETOOLUSE-HOOK.md)"
    ": this is a RE-RUN, every file in its declared delta is a test file, and it still runs a "
    "whole test tier ({match}). When the edit was in a failing test file, run ONLY the tests that "
    "failed: a test's own fixture or assertions cannot change what a different test observes, so every "
    'other test already has its verdict from the baseline run. "It only takes a few seconds" is the '
    "excuse this rule removes, not a justification - a step that runs tests the edit cannot reach "
    "reports a verdict it did not earn, and a cheap step is the easiest place to hide a full re-run. "
    "Narrow the step and assert a floor on the executed count so a filter matching nothing cannot read "
    "as green. {opt_out}",
)

STOPPED_REASON = messages.Message(
    "gate_cadence_check.STOPPED_REASON",
    " (PRETOOLUSE-HOOK.md): this session stopped its previous gate before it finished "
    "({command}). Stopping a gate to fold in another fix means the work product was not finished when that "
    "gate started, and while findings are still arriving it stays open. Approve only if that gate was the "
    "wrong script or had hung.",
)

PEER_REASON = messages.Message(
    "gate_cadence_check.PEER_REASON",
    " (PRETOOLUSE-HOOK.md): another session on this machine has a gate in flight "
    "({command}, session {session}). Two gates at once starve this machine and collide in obj/ and "
    "bin/. Run ListAgents and find the peer with that session id, SendMessage it "
    "that you are queued behind its gate, then do work that runs no gate; this clears on its own once that gate "
    "exits, and its FINISHED message tells you when. If its process is gone and this still blocks, tell the "
    "operator: the operator, not this session, decides whether the record is stale.",
)

SLOT_REASON = messages.Message(
    "gate_cadence_check.SLOT_REASON",
    " (PRETOOLUSE-HOOK.md): this account's gate slot is held by {owner} (pid {pid}, "
    "since {since}). One gate at a time per account, and the slot is the only record of a gate launched outside "
    "a Claude Code session. This clears on its own once that process exits; "
    "the gate library's GateSlot.ps1 owns the slot. Do work that runs no gate and launch yours after it is free; while "
    "every declared item is done, a QUEUED: line naming this slot earns the stop.",
)


FAILED_REASON = messages.Message(
    "gate_cadence_check.FAILED_REASON",
    " (PRETOOLUSE-HOOK.md): the gate-cadence check failed ({error}) before it judged "
    "this gate, so nothing about a peer gate in flight, a stopped gate or an unchanged tree was checked, and a gate "
    "nothing judged does not launch. Do not retry: report it, since the failure is a defect in "
    "harness/hooks/gate_cadence_check.py.",
)

PLANT_MARKER = "PLANTED"


APPROVAL_ROUTE = messages.Message(
    "gate_cadence_check.APPROVAL_ROUTE",
    "To ask: park a question (session_record_cli.py park), read the answer (session_record_cli.py answers), and "
    'copy at least three consecutive words of their answer or chat message into "approval".',
)

WORK_PRODUCT_MISSING_REASON = messages.Message(
    "gate_cadence_check.WORK_PRODUCT_MISSING_REASON",
    " (PRETOOLUSE-HOOK.md): this session has no "
    "readable work-product declaration for {repo}, so nothing records what this gate is the gate OF. Its only "
    "writer is python harness/entries/declaration_cli.py --path {path} --transcript <this session's transcript>: run "
    "declare, then add each deliverable the operator's ask puts in {repo}, in the operator's words and naming no file, "
    "not the part you have finished, and done for each one finished. A gate runs once every item is done. A session "
    "whose ask changes no file in any repo and gates nothing (a review, an audit, a report) declares no item, and "
    "the hook checks that it edited none. An item added once the operator has written again carries their approval. "
    "{approval_route}",
)

WORK_PRODUCT_OPEN_REASON = messages.Message(
    "gate_cadence_check.WORK_PRODUCT_OPEN_REASON",
    " (PRETOOLUSE-HOOK.md): {repo}'s declared work "
    "product still has {count} open item(s): {items}. A gate before the last edit is a check mid-batch. Finish "
    "them, then mark each done: true in {path}.",
)


UNTIL_MIN_WORDS = 4

UNTIL_UNRESOLVED_REASON = messages.Message(
    "gate_cadence_check.UNTIL_UNRESOLVED_REASON",
    " (PRETOOLUSE-HOOK.md): {repo}'s item(s) {items} "
    'carry an "until" that names no other item declared for {repo}. An "until" quotes at least {until_words}'
    " consecutive words of the item it waits on, and holds this item open while that one "
    "is open. Work that exists only to serve an investigation is linked to the investigation's own item; an "
    "investigation that is not declared is invisible to every hook, so declare it as its own item first.",
)

EMPTY_DECLARATION_EDITED_REASON = messages.Message(
    "gate_cadence_check.EMPTY_DECLARATION_EDITED_REASON",
    " (PRETOOLUSE-HOOK.md): {path} declares no work in any "
    "repo, yet this session edited {repo} ({edited}). A declaration with no items belongs to a read-only session, "
    "whose ask changes no file in any repo and gates nothing (a review, an audit, a report). A session that changed "
    "a repo lists every deliverable there as an item naming the file it changes, then gates that repo. Adding an "
    "item to a declaration already written needs the operator's approval. {approval_route}",
)

REPO_WRITE_TOOLS = (
    claude_code_protocol.EDIT,
    claude_code_protocol.WRITE,
    claude_code_protocol.MULTI_EDIT,
    claude_code_protocol.NOTEBOOK_EDIT,
)

ITEMS_SHOWN = 2
ITEM_CLIP = 120

PLANT_CLAIMED_DONE_REASON = messages.Message(
    "gate_cadence_check.PLANT_CLAIMED_DONE_REASON",
    " (PRETOOLUSE-HOOK.md): {repo}'s item(s) {items} "
    "are marked done: true while the planted file still holds the {plant} marker. A planted proof "
    "is finished only once its plant is removed: remove it, then gate the clean tree.",
)


DECLARATION_COMMAND_REASON = messages.Message(
    "gate_cadence_check.DECLARATION_COMMAND_REASON",
    " (PRETOOLUSE-HOOK.md): this command writes a "
    "work-product declaration, which only the declaration CLI (harness/entries/declaration_cli.py) changes: "
    "it binds every item added after the first declaration to the operator's approval. Make the change with the CLI.",
)

WORK_PRODUCT_ADDED_REASON = messages.Message(
    "gate_cadence_check.WORK_PRODUCT_ADDED_REASON",
    " (PRETOOLUSE-HOOK.md): {path} holds item(s) "
    "that were not in this session's first declaration and carry no approval the operator gave: {items}. The "
    "work product is fixed when it is first declared from the operator's GOAL:, and widening or rewording it "
    'is the operator\'s decision. If they agree, give the item an "approval" holding their words '
    'verbatim (at least three, or a shorter message naming the question and approving it, such as "approve '
    "q44\"), and this hook checks those words against their messages sent after the declaration's change just "
    "before the item first appeared: words they gave earlier, for other work, approve nothing new. Otherwise remove "
    "it and revert whatever it changed. {approval_route}",
)

UNCHANGED_REASON = messages.Message(
    "gate_cadence_check.UNCHANGED_REASON",
    " (PRETOOLUSE-HOOK.md): no file other than markdown has been edited in this session since "
    "its previous gate ({timestamp}), and no package install in its checkout has succeeded since, so a "
    "re-run can only repeat that result. Wanting a stronger claim "
    '("against the final tree") is not a change; narrow the claim instead. Approve only if the tree '
    "changed outside this session (an operator edit, a pull, a merge) or that run never finished.",
)


def is_gate_step(text: object) -> bool:
    if not isinstance(text, str) or not text:
        return False
    text = RE_PACKAGE_INSTALL.sub(" ", text)
    return bool(RE_GATE_STEP.search(text) or RE_GATE_STEP.search(RE_TOKEN_PUNCTUATION.sub(" ", text)))


def read_text(path: str, *, cadence: Cadence) -> str | None:
    try:
        return cadence.files.read_text(path, errors=text_lines.REPLACE)
    except OSError as hook_error:
        cadence.record(hook_error)
        return None


LAUNCHER_MODULES = frozenset({SUBPROCESS, RUNPY})
LAUNCHER_OS_PREFIXES = ("system", "popen", "exec", "spawn", "startfile")


def launcher_call(node: ast.Call) -> bool:
    function = node.func
    if not isinstance(function, ast.Attribute) or not isinstance(function.value, ast.Name):
        return False
    module = function.value.id
    return module in LAUNCHER_MODULES or (module == OS_MODULE and function.attr.startswith(LAUNCHER_OS_PREFIXES))


def launched_nodes(tree: ast.AST) -> set[int]:
    launches = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and launcher_call(node)]
    names = {found.id for call in launches for found in ast.walk(call) if isinstance(found, ast.Name)}
    called = {
        found.func.id
        for call in launches
        for found in ast.walk(call)
        if isinstance(found, ast.Call) and isinstance(found.func, ast.Name)
    }
    launched: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and launcher_call(node):
            launched.update(id(found) for found in ast.walk(node))
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            assigned = {found.id for target in targets for found in ast.walk(target) if isinstance(found, ast.Name)}
            if assigned & names:
                launched.update(id(found) for found in ast.walk(node))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in called:
            launched.update(id(found) for found in ast.walk(node))
    return launched


def launched_text(text: str) -> str:
    try:
        tree = ast.parse(text)
    except SyntaxError, ValueError:
        return text
    launched = launched_nodes(tree)
    data = bytearray(text.encode(text_lines.UTF8))
    starts = [text_lines.FILE_START]
    for line in text.encode(text_lines.UTF8).splitlines(keepends=True):
        starts.append(next(reversed(starts)) + len(line))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in launched
            and node.end_lineno is not None
            and node.end_col_offset is not None
        ):
            start = starts[node.lineno - text_lines.FIRST_LINE] + node.col_offset
            end = min(starts[node.end_lineno - text_lines.FIRST_LINE] + node.end_col_offset, len(data))
            for index in range(start, end):
                if data[index] not in b"\r\n":
                    data[index] = ord(" ")
    return data.decode(text_lines.UTF8, errors=text_lines.REPLACE)


def code_text(body: str) -> str:
    uncommented = RE_BLOCK_COMMENT.sub("", body)
    return "\n".join(line for line in uncommented.splitlines() if not RE_LINE_COMMENT.match(line))


def read_code(path: str, *, cadence: Cadence) -> str | None:
    text = read_text(path, cadence=cadence)
    return None if text is None else code_text(text)


def loads_gate_library(code: str) -> bool:
    variables = {name.lower() for name in RE_GATE_LIBRARY_VARIABLE.findall(code)}
    for load in RE_SCRIPT_LOAD.finditer(code):
        target = load.group(TARGET_GROUP)
        if RE_GATE_LIBRARY.search(target):
            return True
        if any(re.search(VARIABLE_USE.format(name=re.escape(name)), target, re.IGNORECASE) for name in variables):
            return True
    return False


KEY_SEPARATOR = "|"
UNREAD_SCRIPT: tuple[bool, str | None, bool] = (False, None, False)


def script_judgment(path: str, body: str, *, data: bool) -> tuple[bool, str, bool]:
    python = path.lower().endswith(workspace_names.PYTHON_SUFFIX)
    exempt = bool(body) and data
    code = code_text(launched_text(body) if python else body)
    gate = not exempt and bool(
        os.path.basename(path).lower() == workspace_names.GATE_PS1
        or is_gate_step(code)
        or invoked_gate_target(code, python=python)
        or loads_gate_library(code)
        or RE_VARIABLE_STEP.search(code)
    )
    return exempt, code, gate


def script_entry(path: str, *, cadence: Cadence) -> tuple[bool, str | None, bool]:
    body = read_text(path, cadence=cadence)
    if body is None:
        return UNREAD_SCRIPT
    data = data_scripts.holds(cadence.environ, env_names.HARNESS_GATE_STEP_DATA, path)
    key = KEY_SEPARATOR.join(
        (
            os.path.basename(path).lower(),
            sha256_digest.hex_of(body.encode(text_lines.UTF8, errors=text_lines.REPLACE)),
            str(data),
        )
    )
    if key not in cadence.scripts:
        cadence.scripts[key] = script_judgment(path, body, data=data)
    return cadence.scripts[key]


def is_harness(path: str) -> bool:
    return bool(RE_HARNESS_NAME.search(path))


RE_ARGUMENT_HARNESS = deferred_pattern.deferred(
    r"(?:^|[\s\"'=,])(?:[^\s\"']*[\\/])?" + HARNESS_NAMES + r"(?=[\s\"',]|$)", re.IGNORECASE
)
RE_PY_ARGV = deferred_pattern.deferred(r"\b" + re.escape(SYS_ARGV) + r"\b", re.IGNORECASE)
RE_PS_ARGS = deferred_pattern.deferred(re.escape(PS_ARGS) + r"\b", re.IGNORECASE)


def python_launches(text: str) -> bool:
    return any(pattern.search(text) for pattern in RE_PY_LAUNCHES)


def runs_its_arguments(code: str | None, python: bool) -> bool:
    if code is None:
        return False
    if python:
        return any(python_launches(line) and RE_PY_ARGV.search(line) for line in code.splitlines())
    return any(RE_PS_RUNNER.search(line) and RE_PS_ARGS.search(line) for line in code.splitlines())


def runs_a_named_harness(command: str, path: str, *, cadence: Cadence) -> bool:
    call = script_call(command)
    if call is None:
        return False
    arguments = command[call.end() :]
    if not RE_ARGUMENT_HARNESS.search(arguments):
        return False
    _, entry, _ = script_entry(path, cadence=cadence)
    return runs_its_arguments(entry, python=path.lower().endswith(workspace_names.PYTHON_SUFFIX))


def mapped_kind(command: str, match: re.Match[str], *, cadence: Cadence) -> str | None:
    mapped = skill_commands.mapped_command(
        script_path(match), plain_words.command_words(command[match.end() :]), cadence.environ, cadence.files
    )
    return classify(mapped, cadence=cadence, mapping=False) if mapped is not None else None


def classify(command: str | None, *, cadence: Cadence, mapping: bool = True) -> str | None:
    if not isinstance(command, str) or not command.strip():
        return None
    if RE_READ_ONLY_HEAD.match(command) and not RE_INVOKES_WHAT_IT_READS.search(command):
        return None
    match = script_call(command)
    mapped = mapped_kind(command, match, cadence=cadence) if match and mapping else None
    if mapped is not None:
        return mapped
    kind = called_script_kind(command, script_path(match), cadence=cadence) if match else UNJUDGED
    if kind is not UNJUDGED:
        return kind
    if RE_EDITING_COMMAND.search(command) and not is_gate_step(RE_EDITING_COMMAND.sub(" ", command)):
        return None
    if plain_build_target(command):
        return None
    return INLINE if is_gate_step(command) or RE_DOTNET_BUILD.search(command) else None


UNJUDGED = "unjudged"


def called_script_kind(command: str, path: str, *, cadence: Cadence) -> str | None:
    if is_harness(path):
        return SCRIPT
    if is_gate_step(os.path.basename(path)):
        return INLINE
    if cadence.files.is_file(path):
        _, _, runs_harness = script_entry(path, cadence=cadence)
        return SCRIPT if runs_harness or runs_a_named_harness(command, path, cadence=cadence) else None
    call = script_call(command)
    if (
        call is not None
        and path.lower().endswith(workspace_names.SCRIPT_SUFFIXES)
        and not is_gate_step(command[: call.end()])
    ):
        return None
    return UNJUDGED


def narrowing(command: str | None, *, cadence: Cadence) -> str | None:
    match = script_call(command) if command else None
    if not match or command is None:
        return None
    path = script_path(match)
    if is_harness(path):
        found = RE_HARNESS_NARROWED.search(command)
        return found.group().strip() if found else None
    if not cadence.files.is_file(path):
        return None
    return narrowed_run(read_code(path, cadence=cadence))


IF_WORD = "if"
ONLY_NAME = "Only"
ONLY_PARAMETER = "$" + ONLY_NAME
CONDITION_OPEN = "("
CONDITION_CLOSE = ")"
BLOCK_OPEN = "{"
BLOCK_CLOSE = "}"
RE_ONLY_BRANCH = deferred_pattern.deferred(
    r"\b" + IF_WORD + r"\s*(?=" + re.escape(CONDITION_OPEN) + r"\s*" + re.escape(ONLY_PARAMETER) + r"\b)",
    re.IGNORECASE,
)
RE_BLOCK_START = deferred_pattern.deferred(r"\s*" + re.escape(BLOCK_OPEN))


def closing_index(code: str, start: int, opener: str, closer: str) -> int:
    depth = OUTSIDE
    for index, char in code_characters(code, start):
        if char == opener:
            depth += ONE_LEVEL
        elif char == closer:
            depth -= ONE_LEVEL
            if depth == OUTSIDE:
                return index + ONE_CHARACTER
    return len(code)


def code_characters(code: str, start: int) -> Iterator[tuple[int, str]]:
    index, quote = start, None
    while index < len(code):
        char = code[index]
        if quote == '"' and char == "`":
            index += ESCAPE_AND_CHARACTER
            continue
        if quote is not None:
            quote = None if char == quote else quote
        elif char == "#":
            newline = code.find(text_lines.LINE_END, index)
            index = len(code) if newline == NOT_FOUND else newline
            continue
        elif char in "'\"":
            quote = char
        else:
            yield index, char
        index += ONE_CHARACTER


def only_branches(code: str) -> list[tuple[int, int]]:
    spans = []
    for found in RE_ONLY_BRANCH.finditer(code):
        condition_end = closing_index(code, found.end(), CONDITION_OPEN, CONDITION_CLOSE)
        body = RE_BLOCK_START.match(code, condition_end)
        if body:
            body_start = body.end() - ONE_CHARACTER
            spans.append((body_start, closing_index(code, body_start, BLOCK_OPEN, BLOCK_CLOSE)))
    return spans


def narrowed_run(code: str | None) -> str | None:
    if not code:
        return None
    branches = only_branches(code)
    for found in RE_NARROWED_RUN.finditer(code):
        if not any(start <= found.start() < end for start, end in branches):
            return found.group().strip()
    return None


def harness_selection(command: str | None) -> list[str] | None:
    match = script_call(command) if command else None
    if not match or command is None or not is_harness(script_path(match)):
        return None
    found = RE_HARNESS_SELECTION.search(command)
    if not found:
        return None
    try:
        tokens = shlex.split(found.group(SELECTION_REST))
    except ValueError:
        return []
    terms = []
    for token in tokens:
        if token.startswith(SHORT_LEAD):
            break
        terms.append(token)
    return terms


RUNS_NO_HARNESS = messages.Message("gate_cadence_check.RUNS_NO_HARNESS", "it runs no harness")
SELECTS_NOTHING = messages.Message("gate_cadence_check.SELECTS_NOTHING", "it selects nothing")
HARNESS_NOT_EDITED = messages.Message(
    "gate_cadence_check.HARNESS_NOT_EDITED",
    "this session's transcript shows no edit to the harness",
)
NO_CASE_NAMED = messages.Message("gate_cadence_check.NO_CASE_NAMED", "no case in the harness names {term!r}")


type NamedEdits = Callable[[str], list[Edit] | session.Unavailable]


def unverified_harness_selection(
    command: str, terms: list[str], named: NamedEdits, *, cadence: Cadence
) -> messages.Text | session.Unavailable | None:
    call = script_call(command)
    if call is None:
        return messages.text(RUNS_NO_HARNESS)
    path = script_path(call)
    if not terms:
        return messages.text(SELECTS_NOTHING)
    harness = normalised_path(os.path.abspath(path))
    edits = named(os.path.abspath(path))
    if isinstance(edits, session.Unavailable):
        return edits
    if not any(edited is not None and normalised_path(edited) == harness for _, edited in edits):
        return messages.text(HARNESS_NOT_EDITED)
    text = read_text(path, cadence=cadence)
    body = text.lower() if text else None
    for term in terms:
        if body is None or term.lower() not in body:
            return messages.text(NO_CASE_NAMED, term=term)
    return None


def declared_delta(command: str | None, *, cadence: Cadence) -> list[str] | None:
    path = called_script(command)
    if not path or is_harness(path) or not cadence.files.is_file(path):
        return None
    code = read_code(path, cadence=cadence)
    delta = RE_GATE_DELTA.search(code) if code else None
    if not delta:
        return None
    return [first or second for first, second in RE_QUOTED.findall(delta.group(BODY_GROUP))]


def normalised_path(value: str) -> str:
    return value.replace(BACKSLASH, SLASH).strip(SLASH).lower()


def edited_path_matches(edited: str, entry: str) -> bool:
    edited = normalised_path(edited)
    entry = normalised_path(entry)
    return edited == entry or edited.endswith(SLASH + entry)


def planted_by_script(command: str, entry: str, *, cadence: Cadence) -> bool:
    body = script_body(command, cadence=cadence)
    if body is None:
        return False
    code = code_text(body)
    name = os.path.basename(entry.replace(BACKSLASH, SLASH))
    return bool(name) and name.lower() in code.lower() and bool(RE_FILE_WRITE.search(code))


BACKSLASH = "\\"
SLASH = "/"
EMPTY_DELTA = messages.Message("gate_cadence_check.EMPTY_DELTA", "the declaration is empty")
PLANT_NOT_WRITTEN = messages.Message(
    "gate_cadence_check.PLANT_NOT_WRITTEN",
    "the script's code never writes the planted file {planted!r}",
)
DELTA_NOT_EDITED = messages.Message(
    "gate_cadence_check.DELTA_NOT_EDITED",
    "this session's transcript shows no edit to {entry!r} after its previous gate",
)


def unverified_delta(
    command: str, entries: list[str] | None, named: NamedEdits, since: float | None, *, cadence: Cadence
) -> messages.Text | session.Unavailable | None:
    if not entries:
        return messages.text(EMPTY_DELTA)
    for entry in entries:
        if entry.lower().startswith(PLANT_PREFIX):
            planted = entry[len(PLANT_PREFIX) :].strip()
            if not planted_by_script(command, planted, cadence=cadence):
                return messages.text(PLANT_NOT_WRITTEN, planted=planted)
            continue
        edits = named(entry)
        if isinstance(edits, session.Unavailable):
            return edits
        if not any(
            path is not None and edited_path_matches(path, entry) and (since is None or stamp > since)
            for stamp, path in edits
        ):
            return messages.text(DELTA_NOT_EDITED, entry=entry)
    return None


def test_files_only(entries: list[str] | None) -> bool:
    if not entries:
        return False
    return all(not entry.startswith(PLANT_PREFIX) and RE_TEST_FILE.search(normalised_path(entry)) for entry in entries)


def full_test_run(command: str | None, *, cadence: Cadence) -> str | None:
    path = called_script(command)
    if not path or not cadence.files.is_file(path):
        return None
    code = read_code(path, cadence=cadence)
    found = RE_FULL_TEST_RUN.search(code) if code else None
    return found.group().strip() if found else None


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip())


BLOCK_SCALAR_MARKS = "|>"
PS_CONTINUATION = "`"
POSIX_CONTINUATION = " \\"
YAML_COMMENT = "#"
LIST_ITEM = "- "
JOB_INDENT = len(TRIGGER_INDENT)
IF_KEY = "if"
RUN_KEY = "run"
STEP_INDENT = "indent"
STEP_JOB_IF = "job_if"
STEP_COMMANDS = "commands"


def scalar(lines: list[str], index: int, key_indent: int, value: str) -> tuple[list[str], int]:
    value = value.strip()
    if value and next(iter(value)) not in BLOCK_SCALAR_MARKS:
        return [value], index
    body = []
    while index < len(lines) and (not lines[index].strip() or indent_of(lines[index]) > key_indent):
        if lines[index].strip():
            body.append(lines[index].strip())
        index += NEXT_LINE
    return body, index


def joined_commands(lines: Iterable[str]) -> list[str]:
    commands = []
    pending: list[str] = []
    for line in lines:
        if line.endswith((PS_CONTINUATION, POSIX_CONTINUATION)):
            pending.append(line[:WITHOUT_LAST_CHARACTER])
            continue
        commands.append(plain_words.SPACE.join([*pending, line]))
        pending = []
    rest = plain_words.SPACE.join(pending).strip()
    if rest:
        commands.append(rest)
    return commands


def workflow_steps(text: str) -> list[dict[str, Any]]:
    lines = text.splitlines()
    steps: list[dict[str, Any]] = []
    job_if: str | None = None
    step: dict[str, Any] | None = None
    index = FIRST_INDEX
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        indent = indent_of(line)
        index += NEXT_LINE
        if not stripped or stripped.startswith(YAML_COMMENT):
            continue
        if indent <= JOB_INDENT and stripped.endswith(YAML_KEY_END):
            job_if, step = None, None
            continue
        if step is not None and indent <= step[STEP_INDENT]:
            step = None
        key_indent = indent
        if stripped.startswith(LIST_ITEM):
            step = {STEP_INDENT: indent, IF_KEY: None, STEP_JOB_IF: job_if, STEP_COMMANDS: []}
            steps.append(step)
            stripped = stripped[len(LIST_ITEM) :].strip()
            key_indent = indent + len(LIST_ITEM)
        job_if, index = read_step_key(lines, index, key_indent, stripped, step, job_if)
    return steps


def read_step_key(
    lines: list[str], index: int, key_indent: int, stripped: str, step: dict[str, Any] | None, job_if: str | None
) -> tuple[str | None, int]:
    key, _, value = stripped.partition(YAML_KEY_END)
    if key == IF_KEY:
        condition, index = scalar(lines, index, key_indent, value)
        if step is None:
            return plain_words.SPACE.join(condition), index
        step[IF_KEY] = plain_words.SPACE.join(condition)
    elif key == RUN_KEY and step is not None:
        body, index = scalar(lines, index, key_indent, value)
        step[STEP_COMMANDS] = joined_commands(body)
    return job_if, index


WORD_CHARACTER = r"\w"


def token_pattern(name: str, trailing: str = TOKEN_CHARACTER) -> str:
    return TOKEN.format(name=re.escape(name), trailing=trailing)


def step_identity(command: str) -> frozenset[str]:
    projects = set(RE_TEST_PROJECT.findall(command))
    if projects:
        return frozenset(
            {token_pattern(project, WORD_CHARACTER) for project in projects}
            | {re.escape(CATEGORY_FILTER + trait) for trait in RE_TRAIT.findall(command)}
        )
    script = RE_NPM_SCRIPT.search(command)
    if script:
        return frozenset({token_pattern(script.group(SCRIPT_NAME_GROUP))})
    if RE_NPM_TEST.search(command):
        return frozenset({NPM_TEST_IDENTITY})
    for probe, wanted in TOOL_IDENTITIES:
        if probe.search(command):
            return frozenset({wanted})
    return frozenset()


WORKFLOW_SUFFIXES = (".yml", ".yaml")


def workflow_files(folder: str, *, cadence: Cadence) -> list[str]:
    if not cadence.files.is_dir(folder):
        return []
    return sorted(
        os.path.join(folder, name)
        for name in cadence.files.list_dir(folder)
        if name.lower().endswith(WORKFLOW_SUFFIXES) and cadence.files.is_file(os.path.join(folder, name))
    )


def required_steps(workspace: str, repo: str, *, cadence: Cadence) -> list[tuple[str, frozenset[str], str]]:
    found: list[tuple[str, frozenset[str], str]] = []
    for path in workflow_files(
        os.path.join(workspace, repo, workspace_names.GITHUB_FOLDER, workspace_names.WORKFLOWS_FOLDER), cadence=cadence
    ):
        text = read_text(path, cadence=cadence)
        for command in on_trigger_commands(text) if text else []:
            identity = (
                step_identity(command) if is_gate_step(command) or RE_DOTNET_BUILD.search(command) else frozenset()
            )
            if identity and all(identity != known for _, known, _ in found):
                found.append((command.strip(), identity, os.path.basename(path)))
    return found


def on_trigger_commands(text: str) -> list[str]:
    if RE_PULL_REQUEST_TRIGGER.search(text):
        off_trigger = RE_OFF_PULL_REQUEST
    elif RE_PUSH_TRIGGER.search(text):
        off_trigger = RE_OFF_PUSH
    else:
        return []
    return [
        command
        for step in workflow_steps(text)
        if not off_trigger.search(plain_words.SPACE.join(held for held in (step[STEP_JOB_IF], step[IF_KEY]) if held))
        for command in step[STEP_COMMANDS]
    ]


MISSING_STEP = messages.Message("gate_cadence_check.MISSING_STEP", "{repo} `{command}` ({workflow})")
MISSING_STEP_WIDTH = 90
PROBLEM_SEPARATOR = "; "


def missing_steps(command: str | None, workspace: str, *, cadence: Cadence) -> list[messages.Text]:
    path = called_script(command)
    if not path or is_harness(path) or not cadence.files.is_file(path):
        return []
    code = read_code(path, cadence=cadence)
    if not code:
        return []
    repos: list[str] = []
    for name in workspace_repo_names(code, workspace):
        if name.lower() not in (repo.lower() for repo in repos) and cadence.files.is_dir(
            os.path.join(workspace, name, workspace_names.GITHUB_FOLDER, workspace_names.WORKFLOWS_FOLDER)
        ):
            repos.append(name)
    missing = []
    for repo in repos:
        for step_command, identity, workflow in required_steps(workspace, repo, cadence=cadence):
            if not all(re.search(pattern, code, re.IGNORECASE) for pattern in identity):
                missing.append(
                    messages.text(MISSING_STEP, repo=repo, command=step_command[:MISSING_STEP_WIDTH], workflow=workflow)
                )
    return missing


def bypassed_gates(command: str | None, workspace: str, *, cadence: Cadence) -> list[str]:
    path = called_script(command)
    if not path or is_harness(path) or not cadence.files.is_file(path):
        return []
    own = os.path.normcase(os.path.abspath(path))
    gates = []
    code = read_code(path, cadence=cadence)
    for name in workspace_repo_names(code, workspace) if code else []:
        checked_in = os.path.join(workspace, name, workspace_names.GATE_PS1)
        if (
            cadence.files.is_file(checked_in)
            and os.path.normcase(os.path.abspath(checked_in)) != own
            and checked_in not in gates
        ):
            gates.append(checked_in)
    return gates


def uncommitted_in_repo(path: str, workspace: str, *, cadence: Cadence) -> bool:
    return not cadence.reviewed(path, workspace)


def committed_code(path: str, workspace: str, *, cadence: Cadence) -> str | None:
    text = cadence.committed_text(path, workspace)
    return None if text is None else code_text(text)


def session_added_code(code: str, committed: str) -> str:
    reviewed = set(committed.splitlines())
    return "\n".join(
        line
        for line in code.splitlines()
        if line not in reviewed
        or RE_PY_PATH_MUTATION.search(line)
        or (RE_PACKAGE_NAMED.search(line) and not RE_PY_IMPORTED.match(line))
    )


def launches(line: str, python: bool) -> bool:
    if python:
        return python_launches(line) and not RE_GIT_LAUNCH.search(line)
    return bool(RE_PS_RUNNER.search(RE_QUOTED_ARGUMENT.sub(QUOTED_OPERAND, line)))


def invoked_gate_target(code: str, python: bool = False) -> str | None:
    holders = {}
    file_launches = python and python_launches(code)
    for line in code.splitlines():
        if RE_COMPILE_ONLY.search(line):
            continue
        target = RE_GATE_TARGET.search(line)
        runs = launches(line, python)
        direct = launched_target(line, target, runs, file_launches)
        if direct:
            return direct
        held = target_assignment(line, target)
        if held:
            holder, value = held
            holders[holder] = value
            continue
        found = held_target_run(line, holders) if runs else None
        if found:
            return found
    return None


def launched_target(line: str, target: re.Match[str] | None, runs: bool, file_launches: bool) -> str | None:
    if target and (runs or (file_launches and RE_PY_ARGV_RUNNER.search(line))):
        return target.group().strip(" \"'\\/=(,")
    return None


def target_assignment(line: str, target: re.Match[str] | None) -> tuple[str, str] | None:
    assigned = RE_ASSIGNED_NAME.match(line) if target else None
    if assigned is None or target is None:
        return None
    return assigned.group(NAME_GROUP).lower(), target.group().strip(" \"'\\/=(,")


def held_target_run(line: str, holders: dict[str, str]) -> str | None:
    return next(
        (
            held
            for name, held in holders.items()
            if re.search(RUN_TARGET_TEMPLATE.format(name=re.escape(name)), line, re.IGNORECASE)
        ),
        None,
    )


UNITTEST_MAIN = UNITTEST + ".main"
TEST_FRAMEWORK_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE | re.MULTILINE)
    for pattern in (
        r"\b" + plain_words.either(PESTER_RUNS) + r"\b",
        r"\b" + re.escape(UNITTEST_MAIN) + CALL_OPEN_SPACED,
        re.escape(python_args.MODULE_OPTION) + r"\s+" + plain_words.either((PYTEST, UNITTEST)) + r"\b",
        r"^\s*" + plain_words.either((IMPORT, FROM)) + r"\s+" + plain_words.either((PYTEST, UNITTEST)) + r"\b",
        LINE_START_GROUP + re.escape(CALL_OPERATOR) + r"\s*)?" + re.escape(PYTEST) + OPTIONAL_EXE + r"\b(?!\s*[=(\[])",
        r"['\"]" + re.escape(PYTEST) + r"['\"]\s*[,\]]",
    )
)
RE_ARGV_FRAMEWORK = deferred_pattern.deferred(
    re.escape(python_args.MODULE_OPTION)
    + r"\s+"
    + plain_words.either((PYTEST, UNITTEST))
    + r"|['\"]"
    + re.escape(PYTEST)
    + r"['\"]\s*[,\]]",
    re.IGNORECASE,
)
RE_PACKAGE_NAMED = deferred_pattern.deferred(HYPHENATED_WORD_START + re.escape(PACKAGE_NAME) + r"(?=[\\/.])")
RE_PY_PATH_MUTATION = deferred_pattern.deferred(
    r"\b"
    + re.escape(SYS_PATH)
    + r"\."
    + plain_words.either(PATH_MUTATIONS)
    + CALL_OR_WORD
    + re.escape(SYS_PATH)
    + r"\s*\+?=",
    re.IGNORECASE,
)
PY_FILE_LOADERS = ("spec_from_file_location", RUNPY + ".run_path", "importlib.import_module")
RE_PY_FILE_LOAD = deferred_pattern.deferred(
    r"\b" + plain_words.either(PY_FILE_LOADERS) + CALL_OPEN_SPACED, re.IGNORECASE
)
RE_PY_IMPORTED = deferred_pattern.deferred(
    r"^[ \t]*(?:"
    + re.escape(IMPORT)
    + r"[ \t]+(?P<modules>[\w., \t]+)|"
    + re.escape(FROM)
    + r"[ \t]+(?P<package>[\w.]+)[ \t]+"
    + re.escape(IMPORT)
    + r"[ \t]+\(?(?P<names>[\w., \t]+))[^\r\n]*",
    re.MULTILINE,
)
POWERSHELL_MODULE_SUFFIX = ".psm1"
PATH_ONLY_MODULES = frozenset({claude_temp.__name__, session_home.__name__})


def library_load_pattern(folder: str) -> re.Pattern[str]:
    return re.compile(
        LIBRARY_LOAD.format(
            line_start=LINE_START_GROUP,
            dot_source=re.escape(DOT_SOURCE),
            import_module=re.escape(IMPORT_MODULE),
            folder=re.escape(folder),
            suffixes=plain_words.either((POWERSHELL_MODULE_SUFFIX, workspace_names.POWERSHELL_SUFFIX)),
        ),
        re.IGNORECASE | re.MULTILINE,
    )


RE_TEST_MODULE = deferred_pattern.deferred(
    r"\b"
    + re.escape(pytest_args.TEST_PREFIX)
    + r"\w+|\b"
    + re.escape(HARNESS_PS_PREFIX)
    + r"[\w-]+|"
    + re.escape(TESTS_SUFFIX)
    + r"\b",
    re.IGNORECASE,
)


def script_test_call(
    code: str, python: bool = False, program: bool | str = False, library: str | None = None
) -> str | None:
    framework = framework_run(code, python)
    if framework:
        return framework
    if python:
        return package_load(code, program)
    return library_load(code, program, library)


def framework_run(code: str, python: bool) -> str | None:
    launches_process = python and any(launches(line, True) for line in code.splitlines())
    found = [match for pattern in TEST_FRAMEWORK_PATTERNS for match in pattern.finditer(code)]
    for framework in sorted(found, key=lambda match: match.start()):
        if not (python and RE_ARGV_FRAMEWORK.fullmatch(framework.group().strip()) and not launches_process):
            return framework.group().strip()
    return None


def import_names(listed: str) -> list[str]:
    return [next(iter(part.split())) for part in listed.split(LIST_COMMA) if part.strip()]


def imported_modules(imported: re.Match[str]) -> list[str]:
    package = imported.group(PACKAGE_GROUP)
    if package:
        return [package + MODULE_SEPARATOR + name for name in import_names(imported.group(NAMES_GROUP))]
    return import_names(imported.group(MODULES_GROUP))


def package_module(name: str, program: bool | str) -> bool:
    package, *_ = name.split(MODULE_SEPARATOR)
    path_only = any(name == owner or name.startswith(owner + MODULE_SEPARATOR) for owner in PATH_ONLY_MODULES)
    leaf = plain_words.after_last(name, MODULE_SEPARATOR)
    return package == PACKAGE_NAME and not path_only and (not program or bool(RE_TEST_MODULE.match(leaf)))


def package_load(code: str, program: bool | str) -> str | None:
    named = RE_PACKAGE_NAMED.search(code) is not None
    for line in code.splitlines():
        loader = RE_PY_FILE_LOAD.search(line)
        if loader and named and (not program or RE_TEST_MODULE.search(line)):
            return loader.group().strip()
    if not RE_PY_PATH_MUTATION.search(code):
        return None
    return next(
        (
            imported.group().strip()
            for imported in RE_PY_IMPORTED.finditer(code)
            if any(package_module(name, program) for name in imported_modules(imported))
        ),
        None,
    )


def library_load(code: str, program: bool | str, library: str | None) -> str | None:
    if not library:
        return None
    return next(
        (
            load.group().strip()
            for load in library_load_pattern(library).finditer(code)
            if not sibling_load(program, library) or RE_TEST_MODULE.search(load.group())
        ),
        None,
    )


def sibling_load(program: bool | str, folder: str) -> bool:
    if program is True:
        return True
    return bool(program) and str(program).lower() == folder.lower()


def browser_script_wait(path: str, workspace: str, *, cadence: Cadence) -> messages.Text | None:
    if not cadence.files.is_file(path):
        return None
    if not uncommitted_in_repo(cadence.files.real_path(path), workspace, cadence=cadence):
        return None
    text = read_text(path, cadence=cadence)
    wait = browser_wait.wait_call(text) if text else None
    if wait is None:
        return None
    return messages.text(
        BROWSER_WAIT_REASON,
        script=os.path.basename(path),
        call=wait,
        page_seconds=browser_wait.LONGEST_PAGE_WAIT_SECONDS,
        settle_seconds=browser_wait.SETTLE_PAUSE_SECONDS,
    )


def script_abuse(command: str | None, workspace: str, *, cadence: Cadence) -> messages.Text | None:
    if not command:
        return None
    if writes_declaration(command):
        return protocol_reason(DECLARATION_COMMAND_REASON)
    blocking = RE_CLI_WAIT_COMMAND.match(command)
    if blocking:
        return messages.text(COMMAND_WAIT_REASON, call=blocking.group().strip())
    browser = browser_wait.script_path(command)
    if browser:
        return browser_script_wait(browser, workspace, cadence=cadence)
    path = called_script(command)
    if not path or not cadence.files.is_file(path) or is_harness(path):
        return None
    if checked_in_gate_repo(command, workspace, cadence=cadence) is not None:
        return None
    real = cadence.files.real_path(path)
    with timed(SCRIPT_ABUSE_REVIEWED):
        reviewed = not uncommitted_in_repo(real, workspace, cadence=cadence)
    if reviewed:
        return None
    return script_body_abuse(path, real, workspace, bool(RE_DECLARATION_NAME.search(command)), cadence=cadence)


SCRIPT_ABUSE_REVIEWED = "script_abuse.reviewed"


def script_body_abuse(
    path: str, resolved: str, workspace: str, folder_from_arguments: bool = False, *, cadence: Cadence
) -> messages.Text | None:
    code = read_code(path, cadence=cadence)
    if code is None:
        return None
    python = path.lower().endswith(workspace_names.PYTHON_SUFFIX)
    target = invoked_gate_target(code, python=python)
    if target:
        return protocol_reason(WRAPPER_REASON, script=os.path.basename(path), target=target)
    committed = committed_code(resolved, workspace, cadence=cadence)
    gates = gates_checkout.root(cadence.environ)
    library = os.path.basename(gates) if gates else None
    if loads_gate_library(code):
        test = None
    elif committed is None:
        test = script_test_call(code, python=python, library=library)
    else:
        program = os.path.basename(os.path.dirname(resolved))
        test = script_test_call(code, python=python, program=program, library=library) or script_test_call(
            session_added_code(code, committed), python=python, library=library
        )
    if test:
        return protocol_reason(TEST_SCRIPT_REASON, script=os.path.basename(path), call=test)
    wait = wait_call(code)
    if wait:
        return messages.text(
            WAIT_REASON,
            script=os.path.basename(path),
            call=wait.group().strip(),
            settle_seconds=browser_wait.SETTLE_PAUSE_SECONDS,
        )
    if writes_a_declaration(code, folder_from_arguments):
        return protocol_reason(DECLARATION_SCRIPT_REASON, script=os.path.basename(path))
    return None


SEARCH_PATH = "path"
SEARCH_PATTERN = "pattern"


RECENT_ACTIVITY_LIMIT = 400


def recent_activity(transcript: handle.Session, *, cadence: Cadence) -> list[session.CalledWith]:
    return cadence.recent(transcript)[:RECENT_ACTIVITY_LIMIT]


def poll_key(command: str) -> str:
    return plain_words.spaced(command).lower()


def repeated_poll(
    command: str | None, transcript: handle.Session, tool_use_id: str | None = None, *, cadence: Cadence
) -> bool:
    if not command or not RE_STATUS_POLL.search(command) or not transcript:
        return False
    wanted = poll_key(command)
    for call in recent_activity(transcript, cadence=cadence):
        if call.id == tool_use_id:
            continue
        verdict = poll_verdict(call.name, call.input, wanted)
        if verdict is not None:
            return verdict
    return False


def poll_verdict(name: str, given: Mapping[str, Any], wanted: str) -> bool | None:
    if name in EDIT_TOOLS:
        return False
    if name != claude_code_protocol.POWERSHELL:
        return None
    earlier = json_fields.text(given, claude_code_protocol.COMMAND)
    if not earlier or not RE_STATUS_POLL.search(earlier):
        return False
    return True if poll_key(earlier) == wanted else None


def measuring_script(command: str | None, workspace: str | None = None, *, cadence: Cadence) -> bool:
    workspace = cadence.workspace if workspace is None else workspace
    path = called_script(command)
    if not path or not cadence.files.is_file(path) or is_harness(path):
        return False
    code = read_code(path, cadence=cadence)
    return (
        code is not None
        and only_measures(code)
        and uncommitted_in_repo(cadence.files.real_path(path), workspace, cadence=cadence)
    )


def only_measures(code: str) -> bool:
    return bool(RE_MEASURING_CALL.search(code)) and not RE_ACTING_CALL.search(code) and not RE_FILE_WRITE.search(code)


NAMED_PATH_KEYS = (claude_code_protocol.FILE_PATH, SEARCH_PATH, SEARCH_PATTERN)
ELLIPSIS = "..."
NEXT_ITEM_WIDTH = 160
DOUBLE_QUOTE = '"'
SINGLE_QUOTE = "'"


def named_paths(tool_input: Mapping[str, Any] | None) -> str:
    return plain_words.SPACE.join(named for key in NAMED_PATH_KEYS if (named := json_fields.text(tool_input, key)))


def measuring_call(
    tool_name: str | None,
    tool_input: object,
    outputs: list[str],
    workspace: str | None = None,
    *,
    cadence: Cadence,
) -> bool:
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name in tool_work.SHELL_TOOLS:
        command = json_fields.text(tool_input, claude_code_protocol.COMMAND)
        if command is None:
            return False
        if RE_MEASURING_COMMAND.match(command):
            return True
        return measuring_script(command, cadence.workspace if workspace is None else workspace, cadence=cadence)
    if tool_name in READ_TOOLS:
        named = named_paths(tool_input)
        folded = os.path.normcase(named.replace("/", "\\"))
        return any(
            os.path.normcase(output) in folded or os.path.normcase(os.path.dirname(output)) in folded
            for output in outputs
        )
    return False


def declaration_call(tool_name: str | None, tool_input: object) -> bool:
    from harness.hooks import declaration

    if tool_name not in tool_work.SHELL_TOOLS or not isinstance(tool_input, dict):
        return False
    command = json_fields.text(tool_input, claude_code_protocol.COMMAND)
    path = called_script(command)
    if path is None or command is None or os.path.basename(path) != declaration.PROG:
        return False
    return not set(command.split()) & {declaration.SHOW, declaration.OPEN}


def poll_streak(
    calls: Iterable[session.CalledWith],
    outputs: list[str],
    tool_use_id: str | None = None,
    workspace: str | None = None,
    *,
    cadence: Cadence,
) -> int:
    count = NO_CALLS
    for call in calls:
        if call.id == tool_use_id or declaration_call(call.name, call.input):
            continue
        if not measuring_call(call.name, call.input, outputs, workspace, cadence=cadence):
            return count
        count += ONE_CALL
    return count


def output_live(written: str, now: float, *, cadence: Cadence) -> bool:
    age = file_age(written, now, cadence=cadence)
    return age is not None and age <= BACKGROUND_STALE_SECONDS


def running_outputs(transcript: handle.Session, now: float | None = None, *, cadence: Cadence) -> list[str]:
    now = time.time() if now is None else now
    running = cadence.running(transcript)
    return [written for written in running.values() if output_live(written, now, cadence=cadence)]


def one_line_item(item: str) -> str:
    flat = plain_words.SPACE.join(item.replace(DOUBLE_QUOTE, SINGLE_QUOTE).split())
    return flat if len(flat) <= NEXT_ITEM_WIDTH else flat[: NEXT_ITEM_WIDTH - len(ELLIPSIS)] + ELLIPSIS


def next_open_item(transcript: handle.Session, *, cadence: Cadence) -> str | None:
    path = work_product_path(transcript, cadence=cadence)
    try:
        parsed = read_work_product(path, cadence=cadence)
    except cadence.declarations.error:
        return None
    if parsed is None:
        return None
    repos, _ = parsed
    for entries in repos.values():
        for item, done, _ in entries:
            if not done:
                return one_line_item(str(item))
    return next(map(one_line_item, workable_standing(declaration_view(path, cadence=cadence))), None)


def workable_standing(data: dict[str, Any]) -> list[str]:
    from harness.hooks import work_product_closure

    return [
        entry[declaration_fields.ITEM]
        for entry in work_product_closure.standing_entries(data)
        if entry.get(declaration_fields.DONE) is not True
        and entry.get(declaration_fields.PEER) == work_product_closure.OPERATOR_PEER
        and not entry.get(declaration_fields.AFTER)
        and not entry.get(declaration_fields.PENDING)
    ]


def in_turn_poll(
    tool_name: str,
    tool_input: dict[str, Any] | None,
    transcript: handle.Session,
    tool_use_id: str | None = None,
    workspace: str | None = None,
    outputs: list[str] | None = None,
    *,
    cadence: Cadence,
) -> messages.Text | None:
    if not transcript or (tool_name not in tool_work.SHELL_TOOLS and tool_name not in READ_TOOLS):
        return None
    if tool_name in READ_TOOLS and not RE_TASK_OUTPUT_PATH.search(named_paths(tool_input)):
        return None
    if tool_name in tool_work.SHELL_TOOLS and not measuring_call(tool_name, tool_input, [], workspace, cadence=cadence):
        return None
    if outputs is None:
        with timed(SPAN_IN_TURN_POLL_RUNNING_OUTPUTS):
            outputs = running_outputs(transcript, cadence=cadence)
    if not outputs or not measuring_call(tool_name, tool_input, outputs, workspace, cadence=cadence):
        return None
    with timed(SPAN_IN_TURN_POLL_STREAK):
        count = poll_streak(
            recent_activity(transcript, cadence=cadence), outputs, tool_use_id, workspace, cadence=cadence
        )
    if count < IN_TURN_POLL_LIMIT or asked_resource_sample(tool_name, tool_input, transcript, cadence=cadence):
        return None
    item = next_open_item(transcript, cadence=cadence)
    work = messages.text(IN_TURN_POLL_WORK, item=item) if item else IN_TURN_POLL_NO_WORK
    return messages.text(IN_TURN_POLL_REASON, count=count, work=work)


def asked_resource_sample(
    tool_name: str, tool_input: dict[str, Any] | None, transcript: handle.Session, *, cadence: Cadence
) -> bool:
    command = json_fields.text(tool_input, claude_code_protocol.COMMAND) if tool_name in tool_work.SHELL_TOOLS else None
    if not command or not RE_RESOURCE_SAMPLE.match(command):
        return False
    return bool(session.otherwise(cadence.spoken.texts(transcript, monitoring_asked, MONITOR_WORD, None, False), []))


def monitoring_asked(text: str, _key: str) -> bool:
    return RE_MONITORING_ASK.search(text) is not None


def looked_up_process_wait(code: str) -> re.Match[str] | None:
    for name in {match.group(NAME_GROUP) for match in RE_PROCESS_LOOKUP.finditer(code)}:
        wait = re.search(PROCESS_EXIT_WAIT.format(name=re.escape(name), wait=RE_EXIT_WAIT), code, re.IGNORECASE)
        if wait:
            return wait
    return None


def wait_call(code: str) -> re.Match[str] | None:
    wait = RE_PROCESS_WAIT.search(code) or RE_CLI_WAIT.search(code) or looked_up_process_wait(code)
    if wait:
        return wait
    sleeps = list(RE_SLEEP_CALL.finditer(code))
    if not sleeps:
        return None
    first = next(iter(sleeps))
    if (
        len(sleeps) > ONE_SLEEP
        or RE_WATCHED_STATE.search(code)
        or any(pattern.search(code) for pattern in LOOP_PATTERNS)
    ):
        return first
    return None if is_settle_pause(code, first) else first


def is_settle_pause(code: str, sleep: re.Match[str]) -> bool:
    start = code.rfind(text_lines.LINE_END, text_lines.FILE_START, sleep.start()) + len(text_lines.LINE_END)
    end = code.find(text_lines.LINE_END, sleep.end())
    line_end = len(code) if end == NOT_FOUND else end
    pause = RE_LITERAL_PAUSE.match(code[sleep.end() : line_end])
    if not pause or code[start : sleep.start()].strip():
        return False
    seconds = float(pause.group(AMOUNT_GROUP))
    written = pause.group(UNIT_GROUP)
    if written and written.lower() in (unit.lower() for unit in MILLISECOND_UNITS):
        seconds /= utc_marks.MILLISECONDS_PER_SECOND
    work = [
        line
        for line in (code[:start] + code[line_end:]).splitlines()
        if line.strip() and not RE_IMPORT_LINE.match(line)
    ]
    return seconds <= browser_wait.SETTLE_PAUSE_SECONDS and bool(work)


RE_DECLARATION_NAME = deferred_pattern.deferred(re.escape(claude_temp.WORK_PRODUCTS), re.IGNORECASE)
OPEN_CALL = "open("
WRITE_MODES = "wax"
PATH_WRITES = (".write_text(", ".write_bytes(")
JSON_DUMP = "json.dump("
SHUTIL_WRITES = ("shutil.copy", "shutil.move")
COPY_ITEM = "Copy-Item"
TARGET_FIRST_WRITES = ("Set-Content", "Add-Content", "Out-File", "Move-Item", "New-Item")
CMDLET_WRITES = (*TARGET_FIRST_WRITES, COPY_ITEM)
DOTNET_WRITES = ("WriteAllText", "WriteAllBytes", "WriteAllLines")
DESTINATION_OPTION = "-Destination"
RE_FILE_WRITE = deferred_pattern.deferred(
    re.escape(OPEN_CALL)
    + r"[^)]*['\"]["
    + WRITE_MODES
    + r"]b?\+?['\"]|"
    + plain_words.either((*PATH_WRITES, JSON_DUMP))
    + r"|"
    + plain_words.either(SHUTIL_WRITES)
    + r"\w*\(|\b"
    + plain_words.either(CMDLET_WRITES)
    + r"\b|"
    + plain_words.either(DOTNET_WRITES),
    re.IGNORECASE,
)
RE_COPY_ITEM = deferred_pattern.deferred(r"^\s*" + re.escape(COPY_ITEM) + r"\b", re.IGNORECASE)
RE_COPY_DESTINATION = deferred_pattern.deferred(
    re.escape(DESTINATION_OPTION) + r"\s+(\"[^\"]*\"|'[^']*'|\S+)", re.IGNORECASE
)


def last_argument(command: str) -> str | None:
    text = command.rstrip()
    closing = text[LAST_CHARACTER:]
    if closing in ARGUMENT_QUOTES:
        opening = text.rfind(closing, text_lines.FILE_START, len(text) - len(closing))
        if opening != NOT_FOUND:
            return text[opening:]
    return next(reversed(text.split()), None)


def copy_destination(command: str) -> str | None:
    if not RE_COPY_ITEM.match(command):
        return None
    found = RE_COPY_DESTINATION.search(command)
    return found.group(DESTINATION_GROUP) if found else last_argument(command)


def writes_declaration(command: str) -> bool:
    if not (RE_DECLARATION_NAME.search(command) and RE_FILE_WRITE.search(command)):
        return False
    destination = copy_destination(command)
    return destination is None or bool(RE_DECLARATION_NAME.search(destination))


DECLARATION_SCRIPT_REASON = messages.Message(
    "gate_cadence_check.DECLARATION_SCRIPT_REASON",
    " (PRETOOLUSE-HOOK.md): {script} writes a work-product "
    "declaration, which only the declaration CLI (harness/entries/declaration_cli.py) changes: "
    "it binds every item added after the first declaration to the operator's approval. Make the change with the CLI.",
)
SHUTIL_COPY = SHUTIL_WRITES[0]
RE_COPY_CALL = deferred_pattern.deferred(
    re.escape(SHUTIL_COPY) + r"\w*\(|\b" + re.escape(COPY_ITEM) + r"\b", re.IGNORECASE
)
RE_DESTINATION_PARAMETER = deferred_pattern.deferred(re.escape(DESTINATION_OPTION) + r"\s+(?P<rest>.*)", re.IGNORECASE)
RE_ASSIGNED_NAME = deferred_pattern.deferred(r"^\s*(?P<name>\$?[A-Za-z_][\w:]*)\s*=(?!=)(?P<value>.+)$")
PS_BOUND_PARAMETERS = "$PSBoundParameters"
PARAM_BLOCK = "param"
RE_ARGUMENT_READ = deferred_pattern.deferred(
    re.escape(SYS_ARGV)
    + "|"
    + re.escape(PS_ARGS)
    + r"\b|"
    + re.escape(PS_BOUND_PARAMETERS)
    + "|"
    + PARAM_BLOCK
    + CALL_OPEN_SPACED,
    re.IGNORECASE,
)
RE_NAME_TOKEN = deferred_pattern.deferred(r"\$?[A-Za-z_][\w:]*")
ARGUMENT_SEPARATOR = ","
CALL_OPEN = "("


def after_first_argument(rest: str) -> str | None:
    return plain_words.after(rest, ARGUMENT_SEPARATOR) if ARGUMENT_SEPARATOR in rest else None


def write_target_text(line: str, write: re.Match[str]) -> str | None:
    called = write.group().lower()
    rest = line[write.end() :]
    if called.startswith(OPEN_CALL):
        return write.group()
    if called in PATH_WRITES:
        return line[: write.start()]
    if called == JSON_DUMP:
        return after_first_argument(rest)
    if not RE_COPY_CALL.match(write.group()):
        return line
    destination = RE_DESTINATION_PARAMETER.search(rest)
    if destination:
        return destination.group(REST_GROUP)
    if write.group().endswith(CALL_OPEN):
        return after_first_argument(rest)
    tokens = rest.split()
    return next(reversed(tokens)) if len(tokens) > ONE_TOKEN else None


def declaration_tainted_names(lines: list[str], folder_from_arguments: bool) -> set[str]:
    tainted: set[str] = set()
    for line in lines:
        assigned = RE_ASSIGNED_NAME.match(line)
        if not assigned:
            continue
        value = assigned.group(VALUE_GROUP)
        if (
            RE_DECLARATION_NAME.search(value)
            or (folder_from_arguments and RE_ARGUMENT_READ.search(value))
            or tainted & set(RE_NAME_TOKEN.findall(value))
        ):
            tainted.add(assigned.group(NAME_GROUP))
    return tainted


def writes_a_declaration(code: str, folder_from_arguments: bool = False) -> bool:
    lines = code.splitlines()
    tainted = declaration_tainted_names(lines, folder_from_arguments)
    for line in lines:
        for write in RE_FILE_WRITE.finditer(line):
            target = write_target_text(line, write)
            if target is not None and (
                RE_DECLARATION_NAME.search(target) or tainted & set(RE_NAME_TOKEN.findall(target))
            ):
                return True
    return False


RE_PATH_SEPARATOR = deferred_pattern.deferred(r"[\\/]")


def worktree_main(gitfile_text: str) -> str | None:
    if gitfile_text[: len(git_args.GITDIR_PREFIX)].lower() != git_args.GITDIR_PREFIX:
        return None
    rest = gitfile_text[len(git_args.GITDIR_PREFIX) :].lstrip()
    parts = RE_PATH_SEPARATOR.split(rest)
    if len(parts) < WORKTREE_GITDIR_PARTS:
        return None
    *_, dot_git, worktrees, name = parts
    if not name or worktrees.lower() != session_home.WORKTREES or dot_git.lower() != session_home.DOT_GIT:
        return None
    main = rest[: len(rest) - len(name) - len(worktrees) - len(dot_git) - SEPARATORS_AFTER_MAIN]
    return main if main and text_lines.LINE_END not in main else None


def same_path(first: str, second: str, *, cadence: Cadence) -> bool:
    return cadence.resolved(first) == cadence.resolved(second)


def gate_checkout(command: str | None, workspace: str, *, cadence: Cadence) -> tuple[str, str] | None:
    path = called_script(command)
    if not path or os.path.basename(path).lower() != workspace_names.GATE_PS1:
        return None
    checkout = os.path.dirname(os.path.abspath(path))
    if same_path(os.path.dirname(checkout), workspace, cadence=cadence):
        return os.path.basename(checkout), checkout
    gitfile = os.path.join(checkout, session_home.DOT_GIT)
    if not cadence.files.is_file(gitfile):
        return None
    text = read_text(gitfile, cadence=cadence)
    named = worktree_main(text) if text else None
    main = os.path.abspath(named) if named else None
    if main is None or not same_path(os.path.dirname(main), workspace, cadence=cadence):
        return None
    return os.path.basename(main), checkout


def gated_checkout(command: str | None, workspace: str, *, cadence: Cadence) -> str | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None:
        return None
    _, checkout = found
    return checkout


STARTED_AT = "startedAt"
COMPLETED_AT = "completedAt"


def json_record(path: str, *, cadence: Cadence) -> Any:
    try:
        return json.loads(cadence.files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except OSError, ValueError:
        return None


def ran_checkout(command: str | None) -> str | None:
    match = script_call(command) if command else None
    path = match.group(PATH_GROUP).strip(PATH_QUOTE) if match else None
    if not path or os.path.basename(path).lower() != workspace_names.GATE_PS1:
        return None
    return os.path.dirname(os.path.abspath(path))


def gate_record(command: str | None, *, cadence: Cadence) -> dict[str, Any] | None:
    checkout = ran_checkout(command)
    if checkout is None:
        return None
    record = json_record(cadence.record_file(checkout), cadence=cadence)
    return record if isinstance(record, dict) else None


def gate_started_at(command: str | None, *, cadence: Cadence) -> float | None:
    record = gate_record(command, cadence=cadence)
    return parse_timestamp(record.get(STARTED_AT)) if record is not None else None


def gate_never_finished(command: str | None, *, cadence: Cadence) -> bool:
    record = gate_record(command, cadence=cadence)
    return record is not None and not record.get(COMPLETED_AT)


def checked_in_gate_repo(command: str | None, workspace: str, *, cadence: Cadence) -> str | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None:
        return None
    repo, _ = found
    return repo


def work_products_directories(adapters: Adapters) -> list[str]:
    return [session_home.work_products_dir(claude_temp.account_root_of(adapters))]


def work_product_path(transcript: handle.Session, *, cadence: Cadence) -> str:
    return cadence.declarations.path(session.owner_id(transcript))


def read_work_product(
    path: str, *, cadence: Cadence
) -> tuple[dict[str, list[DeclaredItem]], dict[str, list[tuple[str, str]]]] | None:
    data = cadence.declarations.view(path)
    repos = data.get(declaration_fields.REPOS) if isinstance(data, dict) else None
    dropped = data.get(declaration_fields.DROPPED, {}) if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not isinstance(dropped, dict):
        return None
    declared: dict[str, list[DeclaredItem]] = {}
    for repo, entries in repos.items():
        triples = declared_triples(entries)
        if triples is None:
            return None
        declared[repo] = triples
    removals: dict[str, list[tuple[str, str]]] = {}
    for repo, entries in dropped.items():
        pairs = dropped_pairs(entries)
        if pairs is None:
            return None
        removals[repo] = pairs
    return declared, removals


def declared_triples(entries: object) -> list[DeclaredItem] | None:
    if not isinstance(entries, list):
        return None
    triples: list[tuple[str, bool, str | None]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        item, done, plant = (
            entry.get(declaration_fields.ITEM),
            entry.get(declaration_fields.DONE),
            entry.get(declaration_fields.PLANT),
        )
        if not isinstance(item, str) or not item.strip() or not isinstance(done, bool):
            return None
        if plant is not None and (not isinstance(plant, str) or not plant.strip()):
            return None
        triples.append((item.strip(), done, plant))
    return triples


def dropped_pairs(entries: object) -> list[tuple[str, str]] | None:
    if not isinstance(entries, list):
        return None
    pairs: list[tuple[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        item, approval = entry.get(declaration_fields.ITEM), entry.get(declaration_fields.APPROVAL)
        if not isinstance(item, str) or not isinstance(approval, str):
            return None
        pairs.append((item.strip(), approval))
    return pairs


QUESTION_SLUG_SEPARATOR = "-"
RE_PENDING_QUESTION = deferred_pattern.deferred(
    "^" + parking_lot_fields.QUESTION_LETTER + r"\d+" + QUESTION_SLUG_SEPARATOR + "[a-z0-9-]+$"
)


def declared_entries(path: str, *, cadence: Cadence) -> dict[str, list[dict[str, Any]]]:
    repos = declaration_view(path, cadence=cadence).get(declaration_fields.REPOS)
    if not isinstance(repos, dict):
        return {}
    return {
        repo: [
            entry
            for entry in entries
            if isinstance(entry, dict) and isinstance(entry.get(declaration_fields.ITEM), str)
        ]
        for repo, entries in repos.items()
        if isinstance(entries, list)
    }


def pending_approvals(path: str, *, cadence: Cadence) -> dict[str, set[str]]:
    return {
        repo: {
            entry[declaration_fields.ITEM].strip()
            for entry in entries
            if entry.get(declaration_fields.DONE) is True
            and isinstance(entry.get(declaration_fields.PENDING), str)
            and RE_PENDING_QUESTION.match(entry[declaration_fields.PENDING])
        }
        for repo, entries in declared_entries(path, cadence=cadence).items()
    }


def item_approvals(path: str, *, cadence: Cadence) -> dict[str, dict[str, str]]:
    return {
        repo: {
            entry[declaration_fields.ITEM]: entry[declaration_fields.APPROVAL]
            for entry in entries
            if isinstance(entry.get(declaration_fields.APPROVAL), str)
        }
        for repo, entries in declared_entries(path, cadence=cadence).items()
    }


def item_approvers(path: str, *, cadence: Cadence) -> dict[str, dict[str, str]]:
    return {
        repo: {
            entry[declaration_fields.ITEM].strip(): entry[declaration_fields.APPROVED_BY]
            for entry in entries
            if isinstance(entry.get(declaration_fields.APPROVED_BY), str)
        }
        for repo, entries in declared_entries(path, cadence=cadence).items()
    }


DECLINING_OPENINGS = (("no",), ("reject",), ("rejected",), ("do", "not"), ("don't",), ("dont",))
NAMES_NO_CHANGE = "something else"


def refuses(answer: str, options: Iterable[str] = ()) -> bool:
    said = normalised_words(answer).strip()
    if said == NAMES_NO_CHANGE and any(normalised_words(option).strip() == NAMES_NO_CHANGE for option in options or ()):
        return True
    words = tuple(said.split())
    return any(words[: len(opening)] == opening for opening in DECLINING_OPENINGS)


def item_links(path: str, *, cadence: Cadence) -> dict[str, dict[str, Any]]:
    return {
        repo: {
            entry[declaration_fields.ITEM].strip(): entry[declaration_fields.UNTIL]
            for entry in entries
            if declaration_fields.UNTIL in entry
        }
        for repo, entries in declared_entries(path, cadence=cadence).items()
    }


def held_text(entry: Mapping[str, Any], key: str) -> bool:
    value = entry.get(key)
    return value is not None and bool(str(value).strip())


def waiting_items(path: str, *, cadence: Cadence) -> dict[str, set[str]]:
    return {
        repo: {
            entry[declaration_fields.ITEM].strip()
            for entry in entries
            if held_text(entry, declaration_fields.PENDING) or entry.get(declaration_fields.WAITS_ON)
        }
        for repo, entries in declared_entries(path, cadence=cadence).items()
    }


def until_targets(until: object, item: str, items: list[str]) -> list[str]:
    if not isinstance(until, str):
        return []
    quoted = normalised_words(until)
    if len(quoted.split()) < UNTIL_MIN_WORDS:
        return []
    padded = plain_words.SPACE + quoted + plain_words.SPACE
    return [
        other
        for other in items
        if other != item and padded in plain_words.SPACE + normalised_words(other) + plain_words.SPACE
    ]


def until_held(entries: list[DeclaredItem], links: dict[str, Any]) -> set[str]:
    items = [item for item, _, _ in entries]
    open_items = {item for item, done, _ in entries if not done}
    changed = True
    while changed:
        changed = False
        for item, until in links.items():
            if item in items and item not in open_items and open_items & set(until_targets(until, item, items)):
                open_items.add(item)
                changed = True
    return {item for item, done, _ in entries if done and item in open_items}


def declaration_key(path: str) -> str:
    return os.sep.join(os.path.normcase(os.path.normpath(path)).split(os.sep)[KEY_PARTS:])


def declaration_baseline(path: str, *, cadence: Cadence) -> dict[str, set[str]] | None:
    if not cadence.declarations.view(path):
        return None
    return {
        repo: {entry[declaration_fields.ITEM] for entry in entries if entry.get(declaration_fields.BASELINE)}
        for repo, entries in declared_entries(path, cadence=cadence).items()
    }


def declaration_changes(
    path: str, standing: bool = False, *, cadence: Cadence
) -> list[tuple[float | None, set[tuple[str, str]]]]:
    reads = cadence.declarations
    try:
        doc = reads.load(path)
    except OSError, ValueError:
        return []
    if doc is None:
        return []
    everything = {**doc[declaration_fields.ITEMS], **doc[declaration_fields.DROPPED]}
    states, present = [], set()
    for event in reads.events(path):
        found = everything.get(event.get(declaration_fields.ID))
        if found is not None and (found.get(declaration_fields.PEER) is not None) == standing:
            entry = (
                declaration_fields.STANDING if standing else found[declaration_fields.REPO],
                found[declaration_fields.TEXT],
            )
            if event.get(declaration_fields.EVENT_COMMAND) == declaration_fields.ADD:
                present.add(entry)
            elif event.get(declaration_fields.EVENT_COMMAND) == declaration_fields.DROP:
                present.discard(entry)
        states.append((parse_timestamp(event.get(declaration_fields.EVENT_AT)), set(present)))
    return states


def item_first_seen(
    repo: str, item: str, changes: Iterable[tuple[float | None, set[tuple[str, str]] | None]]
) -> float | None:
    for at, items in changes:
        if items is None:
            return None
        if (repo, item) in items:
            return at
    return None


def run_git(checkout: str, arguments: Iterable[str], *, cadence: Cadence) -> Ran:
    listed = list(arguments)
    readings = cadence.readings.memo
    key = None
    if readings is not None and git_subcommand(listed) in READ_ONLY_GIT:
        key = READING_SEPARATOR.join([GIT_READING, checkout_key(checkout), *listed])
        if key in readings:
            return cast(Ran, readings[key])
    done = cadence.git(checkout, listed)
    if readings is not None and key is not None:
        readings[key] = done
    return done


GIT_READING = "git"
READING_SEPARATOR = "\0"
DIFF = "diff"
LOG = "log"
LS_FILES = "ls-files"
SHOW = "show"
READ_ONLY_GIT = frozenset(
    {
        git_args.CAT_FILE,
        DIFF,
        LOG,
        LS_FILES,
        git_args.MERGE_BASE,
        git_args.REV_LIST,
        git_args.REV_PARSE,
        SHOW,
    }
)
EXISTS_OPTION = "-e"
REVISION_PATH_SEPARATOR = ":"


def checkout_key(checkout: str) -> str:
    return os.path.normcase(os.path.abspath(checkout))


def begin_decision(*, cadence: Cadence) -> None:
    cadence.readings.memo = {}
    checkout_status.begin_decision()


def end_decision(*, cadence: Cadence) -> None:
    cadence.readings.memo = None
    checkout_status.end_decision()


def git_subcommand(arguments: list[str]) -> str | None:
    index = FIRST_INDEX
    while index < len(arguments) and arguments[index] == git_args.CONFIG_OPTION:
        index += OPTION_AND_VALUE
    return arguments[index] if index < len(arguments) else None


def uncommitted_paths(repo_root: str, *, cadence: Cadence) -> frozenset[str]:
    return uncommitted_in([repo_root], cadence=cadence)[repo_root]


def uncommitted_in(repo_roots: Iterable[str], *, cadence: Cadence) -> dict[str, frozenset[str]]:
    return {
        root: frozenset(status_files(status)) for root, status in read_statuses(repo_roots, cadence=cadence).items()
    }


def read_statuses(repo_roots: Iterable[str], *, cadence: Cadence) -> dict[str, Ran]:
    return checkout_status.read_all(repo_roots, lambda root: cadence.git(root, list(checkout_status.ARGUMENTS)))


def read_status(checkout: str, *, cadence: Cadence) -> Ran:
    return read_statuses([checkout], cadence=cadence)[checkout]


def status_files(status: Ran) -> list[str]:
    return checkout_status.changed_paths(status) or []


def holds_work(status: Ran, *, cadence: Cadence) -> bool:
    return any(not cadence.records.leftover(name) for name in status_files(status))


def gate_checkouts(repo: str, workspace: str, *, cadence: Cadence) -> list[str]:
    return cadence.checkouts(repo, workspace)


def listed_checkouts(repo: str, workspace: str, *, cadence: Cadence) -> list[str]:
    main = os.path.join(workspace, repo)
    try:
        return cadence.checkouts(repo, workspace) or [main]
    except Exception as hook_error:
        cadence.record(hook_error)
        return [main]


def tracked_at_head(checkout: str, path: str, *, cadence: Cadence) -> bool:
    arguments = [
        git_args.CONFIG_OPTION,
        git_args.NO_FSMONITOR,
        git_args.CAT_FILE,
        EXISTS_OPTION,
        git_args.HEAD + REVISION_PATH_SEPARATOR + path,
    ]
    return run_git(checkout, arguments, cadence=cadence).returncode == exit_codes.SUCCEEDED


def workspace_repo(name: object, workspace: str | None = None, *, cadence: Cadence) -> bool:
    if (
        not isinstance(name, str)
        or not name.strip()
        or name in (os.curdir, os.pardir)
        or os.path.basename(name) != name
    ):
        return False
    own = cadence.checkout
    in_workspace = os.path.join(os.path.abspath(workspace or cadence.workspace), name, session_home.DOT_GIT)
    return cadence.files.is_dir(in_workspace) or (
        os.path.normcase(name) == os.path.normcase(os.path.basename(own))
        and cadence.files.is_dir(os.path.join(own, session_home.DOT_GIT))
    )


DECLARATION_CLI_REASON = messages.Message(
    "gate_cadence_check.DECLARATION_CLI_REASON",
    "{path} is a work-product declaration, and harness/hooks/declaration.py is its only writer: "
    "an Edit or Write of it, or of its event log, is refused. "
    "Run python harness/entries/declaration_cli.py --path {path} --transcript <this transcript> "
    "with declare, add, reword, files, done, pending, link, accept or drop; "
    "each binds its approval to the operator's words when it is written (PRETOOLUSE-HOOK.md).",
)


def work_product_edit_problem(file_path: object, *, products: Callable[[], list[str]]) -> messages.Text | None:
    if not isinstance(file_path, str):
        return None
    events = claude_temp.EVENTS_SUFFIX
    declaration_file = file_path[: -len(events)] if file_path.endswith(events) else file_path
    if not is_declaration_path(declaration_file, products()):
        return None
    return messages.text(DECLARATION_CLI_REASON, path=declaration_file)


def is_declaration_path(file_path: str, products: Iterable[str]) -> bool:
    folders = {os.path.normcase(os.path.normpath(directory)) for directory in products}
    target = os.path.normcase(os.path.normpath(file_path))
    return os.path.dirname(target) in folders and target.endswith(session_home.JSON_SUFFIX)


def declaration_module() -> ModuleType:
    from harness.hooks import declaration

    return declaration


def declaration_view(path: str, *, cadence: Cadence) -> dict[str, Any]:
    return cadence.declarations.view(path) or {}


def bare_question_approval(wanted: str) -> bool:
    tokens = wanted.split()
    return operator_approval.question_approval(tokens) and len(tokens) <= BARE_APPROVAL_WORDS


type SaidWith = Callable[[str], list[str]]


def operator_approved(approval: str, said_with: SaidWith) -> bool:
    wanted = normalised_words(approval)
    if not bare_question_approval(wanted):
        return (
            len(wanted.split()) >= operator_approval.MIN_QUOTED_WORDS
            and directive_problem(approval, approval, said_with(wanted), {}, False) is None
        )
    return any(
        operator_approval.question_approval(normalised_words(text).split())
        and plain_words.SPACE + wanted + plain_words.SPACE
        in plain_words.SPACE + normalised_words(text) + plain_words.SPACE
        for text in said_with(wanted)
    )


RE_SENTENCE_END = deferred_pattern.deferred(r"[.!?](?=\s|$)|\n")
RE_QUESTION_ID = deferred_pattern.deferred(r"\b" + parking_lot_fields.QUESTION_LETTER + r"(\d+)\b", re.IGNORECASE)


def operator_sentences(message: str | None) -> list[str]:
    if not message:
        return []
    pieces: list[str] = []
    start = text_lines.FILE_START
    for match in RE_SENTENCE_END.finditer(message):
        pieces.append(message[start : match.end()])
        start = match.end()
    pieces.append(message[start:])
    return [piece for piece in pieces if piece.strip()]


PARKED_ID = deferred_pattern.deferred(
    "^(" + parking_lot_fields.QUESTION_LETTER + r"\d+)" + re.escape(QUESTION_SLUG_SEPARATOR), re.IGNORECASE
)
PARKED_PARTS = (parking_lot_fields.QUESTION, parking_lot_fields.RECOMMENDATION)
SHARED_RUN = 4
BARE_APPROVAL_WORDS = 3
SENTENCE_ASKS = messages.Message(
    "gate_cadence_check.SENTENCE_ASKS",
    "that sentence asks, and an ask approves only adding the change it asks for: "
    "quote a sentence that directs this one",
)
NO_SENTENCE = messages.Message(
    "gate_cadence_check.NO_SENTENCE",
    "no single sentence of an operator message holds those words",
)
NEVER_PARKED = messages.Message(
    "gate_cadence_check.NEVER_PARKED",
    "it approves a question this session never parked",
)
ASKS_ELSE = messages.Message(
    "gate_cadence_check.ASKS_ELSE",
    "it approves {question}, whose question asks for something else",
)


def approved_question(approval: str) -> str | None:
    number = RE_QUESTION_ID.search(normalised_words(approval))
    return parking_lot_fields.QUESTION_LETTER + number.group(QUESTION_NUMBER_GROUP) if number else None


def parked_question_texts(transcript: handle.Session, approval: str, *, cadence: Cadence) -> dict[str, str]:
    question = approved_question(approval)
    if not transcript or question is None:
        return {}
    prefix = question + QUESTION_SLUG_SEPARATOR
    found: dict[str, str] = {}
    for doc_id, data in cadence.parked_writes(transcript, {prefix, prefix.upper()}):
        if entry := parked_entry(doc_id, data):
            found.update([entry])
    return found


def parked_entry(doc_id: object, data: object) -> tuple[str, str] | None:
    match = PARKED_ID.match(doc_id) if isinstance(doc_id, str) else None
    if not match or not isinstance(data, dict):
        return None
    options = data.get(parking_lot_fields.OPTIONS)
    listed = options if isinstance(options, list) else []
    parts = [data.get(part) for part in PARKED_PARTS]
    return match.group(PARKED_NUMBER_GROUP).lower(), plain_words.SPACE.join(
        str(part) for part in [*parts, *listed] if part
    )


def shares_four_words(first: str, second: str) -> bool:
    words = normalised_words(first).split()
    other = plain_words.SPACE + normalised_words(second) + plain_words.SPACE
    return any(
        plain_words.SPACE + plain_words.SPACE.join(words[at : at + SHARED_RUN]) + plain_words.SPACE in other
        for at in range(len(words) - SHARED_RUN + INCLUSIVE_END)
    )


def directive_problem(
    item: str, approval: str, said: list[str], questions: dict[str, str], adding: bool
) -> messages.Text | None:
    wanted = normalised_words(approval)
    if bare_question_approval(wanted):
        return question_id_problem(wanted, item, questions)
    sentences = [
        sentence
        for text in said
        for sentence in operator_sentences(text)
        if wanted
        and plain_words.SPACE + wanted + plain_words.SPACE
        in plain_words.SPACE + normalised_words(sentence) + plain_words.SPACE
    ]
    if sentences and adding:
        return None
    if any(not sentence.rstrip().endswith(stop_tokens.QUESTION_MARK) for sentence in sentences):
        return None
    return messages.text(SENTENCE_ASKS) if sentences else messages.text(NO_SENTENCE)


def question_id_problem(wanted: str, item: str, questions: dict[str, str]) -> messages.Text | None:
    question = approved_question(wanted)
    parked = questions.get(question) if question else None
    if not question or not parked:
        return messages.text(NEVER_PARKED)
    if not shares_four_words(item, parked):
        return messages.text(ASKS_ELSE, question=question)
    return None


def plant_in_place(workspace: str, repo: str, plant: str | None, *, cadence: Cadence) -> bool:
    if not plant:
        return False
    text = read_text(os.path.join(workspace, repo, plant), cadence=cadence)
    return text is not None and PLANT_MARKER in text


def once_a_decision[T](asked: tuple[object, ...], read: Callable[[], T], *, cadence: Cadence) -> T:
    readings = cadence.readings.memo
    if readings is None:
        return read()
    if asked not in readings:
        readings[asked] = read()
    return cast(T, readings[asked])


CHECKOUTS_READING = "checkouts"
COMMAND_CHECKOUTS_READING = "command-checkouts"


def workspace_checkouts(workspace: str, *, cadence: Cadence) -> list[tuple[str, str]]:
    read = functools.partial(read_workspace_checkouts, workspace, cadence=cadence)
    return list(once_a_decision((CHECKOUTS_READING, workspace), read, cadence=cadence))


def read_workspace_checkouts(workspace: str, *, cadence: Cadence) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    try:
        names = sorted(cadence.files.list_dir(workspace))
    except OSError:
        return found
    for name in names:
        main = os.path.join(workspace, name)
        if not cadence.files.is_dir(main) or not cadence.files.exists(os.path.join(main, session_home.DOT_GIT)):
            continue
        for checkout in listed_checkouts(name, workspace, cadence=cadence):
            found.append((os.path.normcase(os.path.abspath(checkout)), name))
    return found


def session_repo_edits(transcript: handle.Session, workspace: str, *, cadence: Cadence) -> list[tuple[str, str]]:
    checkouts = workspace_checkouts(workspace, cadence=cadence)
    if not checkouts:
        return []
    edits: list[tuple[str, str]] = []
    for file_path in session_file_edits(transcript, cadence=cadence):
        absolute = os.path.normcase(os.path.abspath(file_path))
        for checkout, repo in checkouts:
            if allowed_paths.beneath(absolute, checkout):
                edits.append((repo, file_path))
                break
    return edits


def session_edited_files(transcript: handle.Session, *, cadence: Cadence) -> list[session.EditedFile]:
    return list(cadence.edited(transcript, REPO_WRITE_TOOLS).values())


def session_file_edits(transcript: handle.Session, *, cadence: Cadence) -> list[str]:
    return [edited.path for edited in session_edited_files(transcript, cadence=cadence)]


def edit_times(edits: Iterable[session.EditedFile]) -> dict[str, float]:
    latest: dict[str, float] = {}
    for edited in edits:
        if edited.at is not None:
            key, at = os.path.normcase(os.path.abspath(edited.path)), edited.at.timestamp()
            latest[key] = max(at, latest.get(key, at))
    return latest


def session_edits_past(
    transcript: handle.Session, marks: Mapping[str, session.EditMark], *, cadence: Cadence
) -> session.EditsPast:
    return cadence.edits_past(transcript, REPO_WRITE_TOOLS, marks)


def item_edit_times(transcript: handle.Session, items: Iterable[str | None], *, cadence: Cadence) -> dict[str, float]:
    files = {path for item in items for path in work_product_items.item_paths(item)}
    if not files:
        return {}
    return edit_times(cadence.edited_named(transcript, REPO_WRITE_TOOLS, files).values())


GIT_CHANGING_VERBS = ("apply", "checkout", "restore", "merge", "pull", "reset", "am", "cherry-pick", "revert", "stash")
NPM_CHANGING_VERBS = ("ci", "install", "i", "update", "uninstall")
DRY_RUN_OPTIONS = ("--check", "--dry-run", "--stat", "--numstat", "--summary", "-n")
QUOTED_GROUP = "quoted"
REST_GROUP = "rest"
CHANGED_PATH = r"(?:\"(?P<" + QUOTED_GROUP + r">[^\"]+)\"|(?P<" + BARE_GROUP + r">\S+))"
RE_GIT_CHANGING = deferred_pattern.deferred(
    r"\b"
    + re.escape(git_args.GIT)
    + OPTIONAL_EXE
    + r"\s+"
    + re.escape(GIT_DIRECTORY_OPTION)
    + r"\s+"
    + CHANGED_PATH
    + r"\s+(?P<verb>"
    + plain_words.either(GIT_CHANGING_VERBS)
    + r")(?![\w-])(?P<"
    + REST_GROUP
    + r">[^\r\n]*)",
    re.IGNORECASE,
)
RE_NPM_CHANGING = deferred_pattern.deferred(
    r"\b"
    + re.escape(command_history.NPM)
    + OPTIONAL_CMD
    + r"\s+"
    + plain_words.either(NPM_CHANGING_VERBS)
    + r"\b[^\r\n]*?"
    + re.escape(command_history.PREFIX_OPTION)
    + r"\s+"
    + CHANGED_PATH,
    re.IGNORECASE,
)
RE_DRY_RUN = deferred_pattern.deferred(
    HYPHENATED_WORD_START + plain_words.either(DRY_RUN_OPTIONS) + r"\b", re.IGNORECASE
)


def command_changed_checkout(command: str | None) -> str | None:
    if not command:
        return None
    for match in RE_GIT_CHANGING.finditer(command):
        rest = match.group(REST_GROUP)
        if rest and RE_DRY_RUN.search(rest):
            continue
        return match.group(QUOTED_GROUP) or match.group(BARE_GROUP)
    npm = RE_NPM_CHANGING.search(command)
    if npm:
        return npm.group(QUOTED_GROUP) or npm.group(BARE_GROUP)
    return None


def written_targets(command: str | None) -> list[str]:
    changed = command_changed_checkout(command)
    if command is None or changed is not None:
        return [] if changed is None else [changed]
    script = script_call(command)
    if script is None and not command_history.is_editing_command(command):
        return []
    given = command if script is None else command[script.end() :]
    return [word for word in plain_words.command_words(given) if os.path.isabs(word)]


def changed_checkouts(call: session.ToolCall) -> list[str | None] | None:
    changed = command_changed_checkout(json_fields.text(call.input, claude_code_protocol.COMMAND))
    return None if changed is None else [changed]


def shell_judging(targets_of: session.EditTargets) -> session.EditJudging:
    return session.EditJudging((), tuple(sorted(tool_work.SHELL_TOOLS)), targets_of, judge_names.judge_name(targets_of))


CHECKOUT_CHANGES = shell_judging(changed_checkouts)

NPM_INSTALL_VERBS = ("ci", "install", "i")
NO_INSTALL_OPTIONS = ("--dry-run", "--package-lock-only")
RE_LONE_INSTALL = deferred_pattern.deferred(
    r"^(?=[^\r\n;|&]*$)\s*"
    + re.escape(command_history.NPM)
    + OPTIONAL_CMD
    + r"\s+"
    + plain_words.either(NPM_INSTALL_VERBS)
    + r"\s(?:[^\r\n]*?\s)?"
    + re.escape(command_history.PREFIX_OPTION)
    + r"\s+"
    + CHANGED_PATH,
    re.IGNORECASE,
)
RE_NO_INSTALL = deferred_pattern.deferred(
    HYPHENATED_WORD_START + plain_words.either(NO_INSTALL_OPTIONS) + r"(?![\w-])", re.IGNORECASE
)


def installed_checkouts(call: session.ToolCall) -> list[str | None] | None:
    command = json_fields.text(call.input, claude_code_protocol.COMMAND)
    found = RE_LONE_INSTALL.search(command) if command else None
    if command is None or found is None or RE_NO_INSTALL.search(command):
        return None
    return [found.group(QUOTED_GROUP) or found.group(BARE_GROUP)]


PACKAGE_INSTALLS = shell_judging(installed_checkouts)


def packages_installed_since(
    command: str, workspace: str, transcript: handle.Session, since: float, *, cadence: Cadence
) -> bool:
    checkout = gated_checkout(command, workspace, cadence=cadence)
    if checkout is None:
        return False
    return any(
        installed.finished
        and installed.at is not None
        and installed.at.timestamp() > since
        and os.path.isabs(installed.path)
        and is_under(installed.path, checkout, cadence=cadence)
        for installed in cadence.judged(transcript, PACKAGE_INSTALLS).values()
    )


def session_command_checkouts(transcript: handle.Session, workspace: str, *, cadence: Cadence) -> set[str]:
    read = functools.partial(read_command_checkouts, transcript, workspace, cadence=cadence)
    return set(once_a_decision((COMMAND_CHECKOUTS_READING, transcript, workspace), read, cadence=cadence))


def read_command_checkouts(transcript: handle.Session, workspace: str, *, cadence: Cadence) -> set[str]:
    checkouts = workspace_checkouts(workspace, cadence=cadence)
    if not checkouts:
        return set()
    found: set[str] = set()
    for target in cadence.judged(transcript, CHECKOUT_CHANGES):
        absolute = os.path.normcase(os.path.abspath(target))
        found.update(checkout for checkout, _ in checkouts if allowed_paths.within(absolute, checkout))
    return found


GATE_MANIFEST = "gate.steps.psd1"
MANIFEST_QUOTE = "['\"]"
RE_MANIFEST_RUFF = deferred_pattern.deferred(
    MANIFEST_QUOTE
    + re.escape(python_args.MODULE_OPTION)
    + MANIFEST_QUOTE
    + r"\s*,\s*"
    + MANIFEST_QUOTE
    + re.escape(command_history.RUFF)
    + MANIFEST_QUOTE,
    re.IGNORECASE,
)
LISTED_FILES = 10
FILE_JOIN = ", "
MORE_FILES = messages.Message("gate_cadence_check.MORE_FILES", " and {more} more file(s)")
UNRUFFED_REASON = messages.Message(
    "gate_cadence_check.UNRUFFED_REASON",
    " (PRETOOLUSE-HOOK.md): {checkout}'s manifest runs ruff, and ruff format and ruff check --fix --select "
    "I,F401 have not both run over each Python file this session changed there since its last edit: {files}. Run "
    "both over them, then launch: the gate's ruff steps would otherwise fail its fast tier.",
)


def listed_files(paths: Sequence[str], checkout: str) -> messages.Text:
    shown = [os.path.relpath(path, checkout) for path in paths[:LISTED_FILES]]
    more = len(paths) - len(shown)
    return messages.concatenated(
        messages.Text(FILE_JOIN.join(shown)), messages.text(MORE_FILES, more=more) if more else None
    )


def checkout_file(checkout: str, relative: str) -> str:
    return os.path.normcase(os.path.abspath(os.path.join(checkout, relative)))


def manifest_runs_ruff(checkout: str, *, cadence: Cadence) -> bool:
    manifest = os.path.join(checkout, GATE_MANIFEST)
    text = read_text(manifest, cadence=cadence) if cadence.files.is_file(manifest) else None
    return text is not None and bool(RE_MANIFEST_RUFF.search(text))


def ruff_targets(call: session.ToolCall, kind: str) -> list[str | None] | None:
    command = json_fields.text(call.input, claude_code_protocol.COMMAND)
    if command is None or command_history.ruff_run_kind(command) != kind:
        return None
    return command_history.editing_targets(command)


def format_targets(call: session.ToolCall) -> list[str | None] | None:
    return ruff_targets(call, command_history.FORMAT_WORD)


def import_fix_targets(call: session.ToolCall) -> list[str | None] | None:
    return ruff_targets(call, command_history.CHECK_WORD)


RUFF_RUNS = (shell_judging(format_targets), shell_judging(import_fix_targets))


def ruffed(path: str, edited_at: float, runs: Mapping[str, float], *, cadence: Cadence) -> bool:
    later = [target for target, at in runs.items() if at >= edited_at]
    return any(spelled_under(path, target) for target in later) or any(
        is_under(path, target, cadence=cadence) for target in later
    )


def unruffed_files(checkout: str, transcript: handle.Session, *, cadence: Cadence) -> list[str]:
    uncommitted = {checkout_file(checkout, relative) for relative in uncommitted_paths(checkout, cadence=cadence)}
    dirty = [path for path in uncommitted if path.endswith(workspace_names.PYTHON_SUFFIX)]
    if not dirty:
        return []
    edited = edit_times(cadence.edited_at(transcript, REPO_WRITE_TOOLS, dirty).values())
    if not edited:
        return []
    runs = [edit_times(cadence.judged(transcript, judging).values()) for judging in RUFF_RUNS]
    return sorted(
        path for path, at in edited.items() if not all(ruffed(path, at, times, cadence=cadence) for times in runs)
    )


def ruff_refusal(command: str, transcript: handle.Session, workspace: str, *, cadence: Cadence) -> Decision | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None:
        return None
    _, checkout = found
    if not manifest_runs_ruff(checkout, cadence=cadence):
        return None
    unruffed = unruffed_files(checkout, transcript, cadence=cadence)
    if not unruffed:
        return None
    return DENY, protocol_reason(UNRUFFED_REASON, checkout=checkout, files=listed_files(unruffed, checkout))


def work_product_problem(
    transcript: handle.Session,
    workspace: str,
    repos: list[str] | None = None,
    allow_plants: bool = False,
    allow_open: bool = False,
    allow_pending_approval: bool = False,
    allow_waiting: bool = True,
    include_unattached: bool = False,
    *,
    cadence: Cadence,
) -> tuple[str, messages.Text] | None:
    path = work_product_path(transcript, cadence=cadence)
    first_repo = next(iter(repos), None) if repos else None
    named = first_repo if first_repo is not None else messages.text(EACH_REPO)
    missing = protocol_reason(WORK_PRODUCT_MISSING_REASON, repo=named, path=path)
    whose = first_repo if first_repo is not None else THIS_SESSION
    try:
        parsed = read_work_product(path, cadence=cadence)
    except cadence.declarations.error as error:
        return whose, messages.joined(plain_words.SPACE, [missing, messages.Text(str(error))])
    if parsed is None:
        return whose, missing
    declared, _ = parsed
    judge = DeclarationJudge(path, allow_pending_approval, cadence)
    judged = repos if repos is not None else sorted(declared)
    unattached = declaration_module().ASK_REPO
    if include_unattached and declared.get(unattached) and unattached not in judged:
        judged = [*judged, unattached]
    if not judged:
        return empty_declaration_problem(transcript, workspace, path, cadence=cadence)
    for repo in judged:
        problem = judge.change_problem(repo) or completion_problem(
            path, workspace, repo, declared.get(repo), allow_plants, allow_open, allow_waiting, cadence=cadence
        )
        if problem:
            return repo, problem
    widened_standing = standing_additions_problem(path, cadence=cadence)
    if widened_standing:
        return declaration_fields.STANDING, widened_standing
    return None


EACH_REPO = messages.Message("gate_cadence_check.EACH_REPO", "each repo")
THIS_SESSION = "this session"
MORE_EDITS = messages.Message("gate_cadence_check.MORE_EDITS", " and {more} more edit(s)")


def empty_declaration_problem(
    transcript: handle.Session, workspace: str, path: str, *, cadence: Cadence
) -> tuple[str, messages.Text] | None:
    edited = session_repo_edits(transcript, workspace, cadence=cadence)
    names = dict(workspace_checkouts(workspace, cadence=cadence))
    edited += [
        (names[checkout], checkout)
        for checkout in sorted(session_command_checkouts(transcript, workspace, cadence=cadence))
    ]
    if not edited:
        return None
    (repo, file_path), *rest = edited
    more = len(rest)
    return repo, protocol_reason(
        EMPTY_DECLARATION_EDITED_REASON,
        path=path,
        repo=repo,
        edited=messages.concatenated(messages.Text(file_path), messages.text(MORE_EDITS, more=more) if more else None),
    )


class DeclarationJudge:
    def __init__(self, path: str, allow_pending_approval: bool, cadence: Cadence) -> None:
        self.path = path
        self.cadence = cadence
        self.items = {
            repo: {entry[declaration_fields.ITEM] for entry in entries}
            for repo, entries in declared_entries(path, cadence=cadence).items()
        }
        self.baseline = declaration_baseline(path, cadence=cadence) or {}
        self.added_approvals = item_approvals(path, cadence=cadence)
        self.awaiting = pending_approvals(path, cadence=cadence) if allow_pending_approval else {}
        self.approvers = item_approvers(path, cadence=cadence)

    def change_problem(self, repo: str) -> messages.Text | None:
        approvals, approvers = self.added_approvals.get(repo, {}), self.approvers.get(repo, {})
        widened = [
            item
            for item in sorted(self.items.get(repo, set()))
            if item not in self.baseline.get(repo, set())
            and item not in self.awaiting.get(repo, set())
            and not approvals.get(item)
            and not approvers.get(item)
        ]
        if widened:
            return protocol_reason(
                WORK_PRODUCT_ADDED_REASON,
                path=self.path,
                items=item_summary(widened, self.path),
            )
        return None


def completion_problem(
    path: str,
    workspace: str,
    repo: str,
    entries: list[DeclaredItem] | None,
    allow_plants: bool,
    allow_open: bool,
    allow_waiting: bool = True,
    *,
    cadence: Cadence,
) -> messages.Text | None:
    if not entries:
        return protocol_reason(WORK_PRODUCT_MISSING_REASON, repo=repo, path=path)
    links = item_links(path, cadence=cadence).get(repo, {})
    items = [item for item, *_ in entries]
    unresolved = [item for item, until in links.items() if item in items and not until_targets(until, item, items)]
    if unresolved:
        return protocol_reason(UNTIL_UNRESOLVED_REASON, repo=repo, items=item_summary(unresolved, path))
    held = until_held(entries, links)
    planted = {item for item, _, plant in entries if plant_in_place(workspace, repo, plant, cadence=cadence)}
    claimed_done = [item for item, done, _ in entries if done and item in planted]
    if claimed_done:
        return protocol_reason(PLANT_CLAIMED_DONE_REASON, repo=repo, items=item_summary(claimed_done, path))
    waiting = waiting_items(path, cadence=cadence).get(repo, set()) if allow_waiting else set()
    still_open = [
        item
        for item, done, _ in entries
        if (not done or item in held) and not (allow_plants and item in planted) and item not in waiting
    ]
    if still_open and not allow_open:
        return protocol_reason(
            WORK_PRODUCT_OPEN_REASON,
            repo=repo,
            count=len(still_open),
            items=item_summary(still_open, path),
            path=path,
        )
    return None


def standing_additions_problem(path: str, *, cadence: Cadence) -> messages.Text | None:
    standing = declaration_view(path, cadence=cadence).get(declaration_fields.STANDING)
    widened = [
        entry[declaration_fields.ITEM]
        for entry in standing or []
        if not entry.get(declaration_fields.BASELINE)
        and not entry.get(declaration_fields.APPROVAL)
        and not entry.get(declaration_fields.APPROVED_BY)
    ]
    if widened:
        return protocol_reason(WORK_PRODUCT_ADDED_REASON, path=path, items=item_summary(widened, path))
    return None


CLIPPED = "..."
MORE_ITEMS = messages.Message("gate_cadence_check.MORE_ITEMS", " (and {more} more in {path})")


def item_summary(items: list[str], path: str) -> messages.Text:
    shown = [
        item if len(item) <= ITEM_CLIP else item[: ITEM_CLIP - len(CLIPPED)] + CLIPPED for item in items[:ITEMS_SHOWN]
    ]
    more = len(items) - len(shown)
    tail = messages.text(MORE_ITEMS, more=more, path=path) if more else None
    return messages.concatenated(messages.Text(PROBLEM_SEPARATOR.join(shown)), tail)


def is_full_gate_launch(command: object) -> bool:
    return isinstance(command, str) and bool(RE_GATE_PS1.search(command)) and not is_probe_command(command)


def is_probe_command(command: object) -> bool:
    return (
        isinstance(command, str)
        and bool(RE_GATE_PS1.search(command))
        and bool(RE_PROBE_ARGUMENT.search(command) or RE_PROBE_ONLY_ARGUMENT.search(command))
    )


def live_peer_gate(
    transcript: handle.Session,
    now: float | None = None,
    temp_root: str | None = None,
    classifier: Classifier | None = None,
    *,
    cadence: Cadence,
) -> tuple[str, handle.Session] | None:
    now = time.time() if now is None else now
    temp_root = cadence.state_root if temp_root is None else temp_root
    classifier = functools.partial(classify, cadence=cadence) if classifier is None else classifier
    for peer in peer_files(transcript, now, cadence=cadence):
        peer_gates = open_gates(peer, classifier, cadence=cadence, alone=True)
        if isinstance(peer_gates, session.Unavailable):
            continue
        live = [
            gate
            for gate in peer_gates
            if not is_probe_command(gate.get(command_history.GATE_COMMAND))
            and is_live(gate, now, session.temp_folder(peer, temp_root), cadence=cadence)
        ]
        theirs = launched_elsewhere(live, transcript, cadence=cadence)
        if theirs:
            return next(reversed(theirs))[command_history.GATE_COMMAND], peer
    return None


def launched_elsewhere(
    gates: list[dict[str, Any]], transcript: handle.Session, *, cadence: Cadence
) -> list[dict[str, Any]]:
    if not gates:
        return []
    ids = {gate[command_history.GATE_ID] for gate in gates}
    own = session.otherwise(cadence.known_launches(transcript, ids), set())
    return [gate for gate in gates if gate[command_history.GATE_ID] not in own]


def probe_parameter_launch(command: str | None, workspace: str, *, cadence: Cadence) -> bool:
    return (
        command is not None
        and checked_in_gate_repo(command, workspace, cadence=cadence) is not None
        and bool(RE_PROBE_ARGUMENT.search(command))
    )


NAME_GROUP = "name"
PARAMETER_DASH = "-"
PARAMETER_SEPARATOR = ", "
OPEN_PAREN = "("
CLOSE_PAREN = ")"
PAREN_DEPTH = {OPEN_PAREN: 1, CLOSE_PAREN: -1}
RE_QUOTED_ARGUMENT = deferred_pattern.deferred(r"'[^']*'|\"[^\"]*\"")
RE_NAMED_PARAMETER = deferred_pattern.deferred(rf"(?:^|\s){re.escape(PARAMETER_DASH)}(?P<{NAME_GROUP}>[A-Za-z]\w*)")
PARAM_KEYWORD = "param"
PARAMETER_SIGIL = "$"
RE_PARAM_KEYWORD = deferred_pattern.deferred(rf"\b{PARAM_KEYWORD}\s*{re.escape(OPEN_PAREN)}", re.IGNORECASE)
RE_PARAMETER_VARIABLE = deferred_pattern.deferred(rf"{re.escape(PARAMETER_SIGIL)}(?P<{NAME_GROUP}>\w+)")


def declared_gate_parameters(code: str) -> set[str]:
    start = RE_PARAM_KEYWORD.search(code)
    if not start:
        return set()
    depth, index = ONE_LEVEL, start.end()
    while index < len(code) and depth:
        depth += PAREN_DEPTH.get(code[index], OUTSIDE)
        index += ONE_CHARACTER
    return {match.group(NAME_GROUP).lower() for match in RE_PARAMETER_VARIABLE.finditer(code[start.end() : index])}


def undeclared_gate_parameters(command: str | None, workspace: str, *, cadence: Cadence) -> list[str]:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None or command is None:
        return []
    call = script_call(command)
    if call is None:
        return []
    _, checkout = found
    code = read_code(os.path.join(checkout, workspace_names.GATE_PS1), cadence=cadence)
    declared = declared_gate_parameters(code) if code else set()
    arguments = RE_QUOTED_ARGUMENT.sub(plain_words.SPACE, command[call.end() :])
    return [
        match.group(NAME_GROUP)
        for match in RE_NAMED_PARAMETER.finditer(arguments)
        if not any(name.startswith(match.group(NAME_GROUP).lower()) for name in declared)
    ]


def undeclared_reason(parameters: list[str]) -> messages.Text:
    return protocol_reason(
        UNDECLARED_PARAMETER_REASON,
        parameters=PARAMETER_SEPARATOR.join(PARAMETER_DASH + name for name in parameters),
    )


ONLY_OPTION = PARAMETER_DASH + ONLY_NAME
RE_PROBE_ONLY_ARGUMENT = deferred_pattern.deferred(r"\s" + re.escape(ONLY_OPTION) + OPTION_VALUE, re.IGNORECASE)


RE_ADJACENT_LITERAL_BREAK = deferred_pattern.deferred(r"([\"'])[ \t]*\r?\n[ \t]*\1")

ONLY_PROBE_REASON = messages.Message(
    "gate_cadence_check.ONLY_PROBE_REASON",
    " (PRETOOLUSE-HOOK.md): this probe cannot be verified: "
    '{problem}. A probe runs one test definition and holds no gate slot: pwsh -File "<checkout>/gate.ps1" -Only '
    "'<file>::<test>', the file one this session edited that names the test. It writes no gate record and no verdict. "
    "More than one test definition is the full gate's work, which holds the slot.",
)


def only_probe_test(command: str | None, workspace: str, *, cadence: Cadence) -> str | None:
    if gate_checkout(command, workspace, cadence=cadence) is None:
        return None
    match = RE_PROBE_ONLY_ARGUMENT.search(command) if command else None
    if not match:
        return None
    groups = (match.group(SINGLE_GROUP), match.group(DOUBLE_GROUP), match.group(BARE_GROUP))
    named = next((group for group in groups if group is not None), None)
    return named.strip() if named is not None else None


TEST_SEPARATOR = "::"
NO_TEST_NAMED = messages.Message(
    "gate_cadence_check.NO_TEST_NAMED",
    "a probe runs one test, so -Only names the test to run, as '<file>::<test>'",
)
NO_FILE_NAMED = messages.Message(
    "gate_cadence_check.NO_FILE_NAMED",
    "-Only names its test by the file it lives in, as '<file>::<test>'",
)
NOT_A_FILE = messages.Message("gate_cadence_check.NOT_A_FILE", "{file!r} is not a file in {checkout}")
INTEGRATION_SUITE = messages.Message(
    "gate_cadence_check.INTEGRATION_SUITE",
    "{relative} is an integration suite, which runs in the full gate only",
)
NEVER_EDITED = messages.Message(
    "gate_cadence_check.NEVER_EDITED",
    "this session never edited {relative}, so a probe of it checks no change of this session's",
)
NAMES_NO_TEST = messages.Message("gate_cadence_check.NAMES_NO_TEST", "{relative} names no test {name!r}")
DOUBLED_APOSTROPHE = "''"


def changes_named(transcript: handle.Session, path: str, *, cadence: Cadence) -> list[Edit] | session.Unavailable:
    edits = cadence.edits_named(transcript, path)
    if isinstance(edits, session.Unavailable):
        return edits
    by_command: list[Edit] = [
        (at, os.path.join(checkout, relative))
        for checkout, times in cadence.command_writes(session.session_id(transcript)).items()
        for relative, at in times.items()
    ]
    return edits + by_command


def unverified_file_probe(
    test: str, checkout: str, named: NamedEdits, *, cadence: Cadence
) -> messages.Text | session.Unavailable | None:
    if not test.strip():
        return messages.text(NO_TEST_NAMED)
    file, separator, name = test.partition(TEST_SEPARATOR)
    file, name = file.strip(), name.strip()
    if not separator or not file or not name:
        return messages.text(NO_FILE_NAMED)
    path = os.path.normpath(os.path.join(checkout, file))
    if not is_under(path, checkout, cadence=cadence) or not cadence.files.is_file(path):
        return messages.text(NOT_A_FILE, file=file, checkout=checkout)
    relative = os.path.relpath(path, checkout).replace(os.sep, SLASH)
    if relative.lower().startswith(pytest_args.INTEGRATION_FOLDER):
        return messages.text(INTEGRATION_SUITE, relative=relative)
    wanted, name_of_file = os.path.normcase(cadence.files.real_path(path)), os.path.normcase(os.path.basename(path))
    edits = named(path)
    if isinstance(edits, session.Unavailable):
        return edits
    candidates = {
        target
        for _, target in edits
        if isinstance(target, str) and os.path.normcase(os.path.basename(target)) == name_of_file
    }
    if not any(os.path.normcase(cadence.files.real_path(target)) == wanted for target in candidates):
        return messages.text(NEVER_EDITED, relative=relative)
    return (
        None
        if file_names_test(path, relative, name, cadence=cadence)
        else messages.text(NAMES_NO_TEST, relative=relative, name=name)
    )


def file_names_test(path: str, relative: str, name: str, *, cadence: Cadence) -> bool:
    source = read_text(path, cadence=cadence)
    if source is None:
        return False
    if TEST_SEPARATOR in name and relative.lower().endswith(workspace_names.PYTHON_SUFFIX):
        return class_defines_method(source, name)
    body = source.lower()
    joined = RE_ADJACENT_LITERAL_BREAK.sub("", body)
    powershell = relative.lower().endswith(workspace_names.POWERSHELL_SUFFIX)
    unescaped = body.replace(DOUBLED_APOSTROPHE, plain_words.APOSTROPHE) if powershell else body
    wanted = name.lower()
    return wanted in body or wanted in joined or wanted in unescaped


def class_defines_method(source: str, name: str) -> bool:
    import ast

    owner, _, method = name.partition("::")
    try:
        tree = ast.parse(source)
    except SyntaxError, ValueError:
        return False
    return any(
        isinstance(node, ast.ClassDef)
        and node.name == owner.strip()
        and any(
            isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == method.strip()
            for child in node.body
        )
        for node in tree.body
    )


TRANSCRIPT_UNREADABLE = "this session's transcript is unreadable"
NO_CHECKED_IN_GATE = "it launches no checked-in gate.ps1"


def evaluate_probe(
    command: str,
    test: str,
    workspace: str,
    transcript: handle.Session,
    tool_use_id: str | None,
    now: float,
    temp_root: str,
    classifier: Classifier,
    slot_directory: str | None = None,
    *,
    cadence: Cadence,
) -> Decision:
    if not transcript:
        return ASK, protocol_reason(ONLY_PROBE_REASON, problem=TRANSCRIPT_UNREADABLE)
    with timed(SPAN_PROBE_CLEAN_CHECKOUT):
        clean = clean_checkout(command, workspace, cadence=cadence)
    if clean:
        return DENY, protocol_reason(CLEAN_PROBE_REASON, checkout=clean, cli=cadence.records.cli())
    with timed(SPAN_PROBE_COLLECT):
        own_gates = open_gates(transcript, classifier, cadence=cadence)
    if isinstance(own_gates, session.Unavailable):
        return ASK, protocol_reason(ONLY_PROBE_REASON, problem=TRANSCRIPT_UNREADABLE)
    checkout = gated_checkout(command, workspace, cadence=cadence)
    if checkout is None:
        return DENY, protocol_reason(ONLY_PROBE_REASON, problem=NO_CHECKED_IN_GATE)
    with timed(SPAN_PROBE_FILE):
        named = functools.partial(changes_named, transcript, cadence=cadence)
        problem = unverified_file_probe(test, checkout, named, cadence=cadence)
    if isinstance(problem, session.Unavailable):
        return ASK, protocol_reason(ONLY_PROBE_REASON, problem=TRANSCRIPT_UNREADABLE)
    if problem:
        return DENY, protocol_reason(ONLY_PROBE_REASON, problem=problem)
    with timed(SPAN_PROBE_CALL_ID):
        current = current_call_id(own_gates, command, tool_use_id)
    with timed(SPAN_PROBE_MACHINE_BUSY):
        busy = machine_busy(
            gates_freezing_checkout(
                [gate for gate in own_gates if gate[command_history.GATE_ID] != current],
                checkout,
                workspace,
                cadence=cadence,
            ),
            transcript,
            now,
            temp_root,
            classifier,
            slot_directory,
            probe=True,
            cadence=cadence,
        )
    return busy or (DEFER, None)


def gates_freezing_checkout(
    gates: list[dict[str, Any]], checkout: str, workspace: str, *, cadence: Cadence
) -> list[dict[str, Any]]:
    return [
        gate
        for gate in gates
        for gated in [gated_checkout(gate.get(command_history.GATE_COMMAND), workspace, cadence=cadence)]
        if gated is None or same_path(gated, checkout, cadence=cadence)
    ]


def gate_status_module() -> ModuleType:
    from harness.shared import gate_status

    return gate_status


class RecordReads(NamedTuple):
    leftover: Callable[[str], bool]
    pushed: Callable[[str], bool]
    read: Callable[[str, str], object]
    green: Callable[[str, str, str], dict[str, Any] | None]
    cli: Callable[[], str]
    committed: Callable[[str, str], tuple[str, str] | None]


def live_record_reads(adapters: Adapters) -> RecordReads:
    def read(repo: str, checkout: str) -> object:
        statuses = gate_status_module()
        return statuses.read_record(repo, statuses.checkout_state_dir(checkout, statuses=adapters), statuses=adapters)

    def green(repo: str, workspace: str, checkout: str) -> dict[str, Any] | None:
        statuses = gate_status_module()
        entry: dict[str, Any] = statuses.status(
            repo,
            workspace=workspace,
            state_dir=statuses.checkout_state_dir(checkout, statuses=adapters),
            statuses=adapters,
        )
        return entry if entry.get(RECORD_STATE) == statuses.GREEN_CURRENT else None

    return RecordReads(
        leftover=lambda path: bool(gate_status_module().LEFTOVER.search(path)),
        pushed=lambda checkout: bool(gate_status_module().pushed_and_clean(checkout, statuses=adapters)),
        read=read,
        green=green,
        cli=lambda: str(gate_status_module().CLI),
        committed=lambda checkout, name: gate_status_module().commit_moment(checkout, name, statuses=adapters),
    )


RECORD_STATE = "state"
RECORD_REPO = "repo"
RECORD_COMPLETED_AT = "completed_at"


def clean_checkout(command: str | None, workspace: str, *, cadence: Cadence) -> str | None:
    checkout = gated_checkout(command, workspace, cadence=cadence)
    if checkout is None:
        return None
    listed = read_status(checkout, cadence=cadence)
    if listed.returncode != exit_codes.SUCCEEDED:
        return None
    return None if holds_work(listed, cadence=cadence) else checkout


def unpushed_clean_checkout(command: str | None, workspace: str, *, cadence: Cadence) -> str | None:
    found = clean_checkout(command, workspace, cadence=cadence)
    return None if found is None or cadence.records.pushed(found) else found


def green_record(command: str | None, workspace: str, *, cadence: Cadence) -> dict[str, Any] | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None:
        return None
    repo, checkout = found
    record = cadence.records.read(repo, checkout)
    recorded = record.get(REPOPATH) if isinstance(record, dict) else None
    if isinstance(recorded, str) and recorded and not same_path(recorded, checkout, cadence=cadence):
        return None
    return cadence.records.green(repo, workspace, checkout)


ORIGIN_REFS = (git_args.ORIGIN_HEAD, git_args.ORIGIN_MAIN)
IS_ANCESTOR = "--is-ancestor"


def origin_head(checkout: str, *, cadence: Cadence) -> tuple[str, float | None, str] | None:
    for ref in ORIGIN_REFS:
        known = cadence.records.committed(checkout, ref)
        if known is not None:
            commit, moment = known
            return commit, parse_timestamp(moment), moment
        done = run_git(checkout, [LOG, LAST_COMMIT, FORMAT_H_CI, ref], cadence=cadence)
        line = run_output.succeeded_stripped(done)
        if line is not None and plain_words.SPACE in line:
            sha, _, committed = line.partition(plain_words.SPACE)
            return sha, parse_timestamp(committed), committed
    return None


def landed(checkout: str, head: str, *, cadence: Cadence) -> bool:
    listed = read_status(checkout, cadence=cadence)
    if listed.returncode != exit_codes.SUCCEEDED:
        return True
    if holds_work(listed, cadence=cadence):
        return False
    at_head = cadence.records.committed(checkout, git_args.HEAD)
    if at_head is not None and head in at_head:
        return True
    return (
        run_git(checkout, [git_args.MERGE_BASE, IS_ANCESTOR, git_args.HEAD, head], cadence=cadence).returncode
        == exit_codes.SUCCEEDED
    )


def peer_green_unlanded(
    command: str | None, workspace: str, *, cadence: Cadence
) -> tuple[str, dict[str, Any], tuple[str, float | None, str]] | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None:
        return None
    repo, checkout = found
    peers = [
        peer
        for peer in listed_checkouts(repo, workspace, cadence=cadence)
        if not same_path(peer, checkout, cadence=cadence)
    ]
    if not peers:
        return None
    head = origin_head(checkout, cadence=cadence)
    if head is None:
        return None
    head_sha, head_time, _ = head
    if head_time is None:
        return None
    for peer in peers:
        record = green_after(repo, workspace, peer, head_time, cadence=cadence)
        if record is not None and not landed(peer, head_sha, cadence=cadence):
            return peer, record, head
    return None


def green_after(repo: str, workspace: str, peer: str, origin_time: float, *, cadence: Cadence) -> dict[str, Any] | None:
    try:
        record = cadence.records.read(repo, peer)
    except OSError, ValueError, RuntimeError:
        return None
    if not isinstance(record, dict) or record.get(VERDICT) != PASSED:
        return None
    recorded = record.get(REPOPATH)
    completed = parse_timestamp(record.get(COMPLETEDAT))
    if (
        (recorded and not same_path(str(recorded), peer, cadence=cadence))
        or completed is None
        or completed <= origin_time
    ):
        return None
    try:
        green = cadence.records.green(repo, workspace, peer)
    except OSError, ValueError, RuntimeError:
        return None
    return record if green is not None else None


def script_body(command: str | None, *, cadence: Cadence) -> str | None:
    path = called_script(command)
    return read_text(path, cadence=cadence) if path and cadence.files.is_file(path) else None


def file_age(path: str, now: float, *, cadence: Cadence) -> float | None:
    try:
        return now - cadence.files.modified(path)
    except OSError:
        return None


def history_judge(cadence: Cadence) -> Classifier:
    return cadence.history_judge or functools.partial(classify, cadence=cadence)


def scan_judges(classifier: Classifier, cadence: Cadence) -> command_history.Judges:
    history = history_judge(cadence)
    return command_history.Judges(
        gate=classifier,
        history=history,
        gate_name=judge_names.judge_name(classifier),
        history_name=judge_names.judge_name(history),
    )


def mark_gate_states(
    gates: dict[Any, dict[str, Any]], results: dict[Any, Any], finished_tasks: set[str], stopped_tasks: set[str]
) -> None:
    for gate_id, gate in gates.items():
        if gate_id not in results:
            gate[STATE] = declaration_fields.PENDING
            continue
        task_id, output_file = results[gate_id]
        gate[OUTPUT_FILE] = output_file
        gate[GATE_TASK_ID] = task_id
        gate[command_history.STOPPED] = bool(task_id) and task_id in stopped_tasks
        running = task_id and task_id not in finished_tasks and not gate[command_history.STOPPED]
        gate[STATE] = BACKGROUND if running else FINISHED


OPEN_LAUNCHES_READING = "open-launches"


def open_gates(
    transcript: handle.Session, classifier: Classifier, *, cadence: Cadence, alone: bool = False
) -> list[dict[str, Any]] | session.Unavailable:
    judges = scan_judges(classifier, cadence)
    asked = (OPEN_LAUNCHES_READING, transcript, judges.gate_name, judges.history_name, alone)
    read = functools.partial(cadence.open_scan, transcript, judges, alone)
    scan = once_a_decision(asked, read, cadence=cadence)
    if isinstance(scan, session.Unavailable):
        return scan
    gates = {gate_id: dict(gate) for gate_id, gate in scan[command_history.GATES].items()}
    mark_gate_states(gates, scan[command_history.RESULTS], set(scan[command_history.FINISHED]), set())
    return [gate for gate in gates.values() if gate[STATE] != FINISHED]


def history_gates(
    transcript: handle.Session, classifier: Classifier, ask: command_history.HistoryAsk, *, cadence: Cadence
) -> list[dict[str, Any]] | session.Unavailable:
    with timed(SPAN_HISTORY_READ):
        scan = cadence.history_scan(transcript, scan_judges(classifier, cadence), ask)
    if isinstance(scan, session.Unavailable):
        return scan
    gates = {gate_id: dict(gate) for gate_id, gate in scan[command_history.GATES].items()}
    finished, stopped = set(scan[command_history.FINISHED]), set(scan[command_history.STOPPED])
    mark_gate_states(gates, scan[command_history.RESULTS], finished, stopped)
    return list(gates.values())


def history_checkout(command: str | None, workspace: str, *, cadence: Cadence) -> str | None:
    found = gated_checkout(command, workspace, cadence=cadence)
    return None if not found else cadence.resolved(found)


def every_history(workspace: str, *, cadence: Cadence) -> command_history.HistoryAsk:
    checkout_of = functools.partial(history_checkout, workspace=workspace, cadence=cadence)
    return command_history.HistoryAsk(checkout_of, is_probe_command, None, None)


def history_ask(command: str, workspace: str, started: float | None, *, cadence: Cadence) -> command_history.HistoryAsk:
    checkout = history_checkout(command, workspace, cadence=cadence)
    return copy.replace(every_history(workspace, cadence=cadence), checkout=checkout, before=started)


def is_live(gate: dict[str, Any], now: float, local_session_dir: str | None = None, *, cadence: Cadence) -> bool:
    if gate[STATE] == declaration_fields.PENDING:
        started = parse_timestamp(gate[command_history.LAUNCHED_AT])
        if started is None or now - started > FOREGROUND_LIMIT_SECONDS:
            return False
        return local_session_dir is None or cadence.files.is_dir(local_session_dir)
    if gate[STATE] == BACKGROUND:
        output_file = json_fields.text(gate, OUTPUT_FILE)
        return output_file is not None and output_live(output_file, now, cadence=cadence)
    return False


def peer_files(transcript: handle.Session, now: float, *, cadence: Cadence) -> list[handle.Session]:
    return session.recent_peers(transcript, now, PEER_WINDOW_SECONDS, files=cadence.files)


def launch_order(gate: dict[str, Any]) -> tuple[Any, ...]:
    stamp = gate[command_history.LAUNCHED_AT]
    return (True, stamp) if stamp else (False,)


def current_call_id(gates: list[dict[str, Any]], command: str, tool_use_id: str | None) -> str | None:
    ids = {gate[command_history.GATE_ID] for gate in gates}
    if tool_use_id in ids:
        return tool_use_id
    matching = [
        gate
        for gate in gates
        if gate[STATE] == declaration_fields.PENDING and gate[command_history.GATE_COMMAND] == command
    ]
    return max(matching, key=launch_order)[command_history.GATE_ID] if matching else None


def evaluate(
    command: str,
    transcript: handle.Session,
    tool_use_id: str | None = None,
    now: float | None = None,
    temp_root: str | None = None,
    workspace: str | None = None,
    slot_directory: str | None = None,
    *,
    cadence: Cadence,
) -> Decision:
    now = time.time() if now is None else now
    temp_root = cadence.state_root if temp_root is None else temp_root
    workspace = cadence.workspace if workspace is None else workspace
    classifier = caching_classifier(cadence=cadence)
    with timed(SPAN_COMMAND_REFUSAL):
        refusal = command_refusal(command, transcript, tool_use_id, workspace, cadence=cadence)
    if refusal:
        return refusal
    kind = classifier(command)
    if kind is None:
        return DEFER, None
    if kind == INLINE:
        return DENY, inline_reason()
    if probe_parameter_launch(command, workspace, cadence=cadence):
        return DENY, protocol_reason(PROBE_PARAMETER_REASON)
    undeclared = undeclared_gate_parameters(command, workspace, cadence=cadence)
    if undeclared:
        return DENY, undeclared_reason(undeclared)
    test = only_probe_test(command, workspace, cadence=cadence)
    if test is not None:
        with timed(EVALUATE_PROBE):
            return evaluate_probe(
                command,
                test,
                workspace,
                transcript,
                tool_use_id,
                now,
                temp_root,
                classifier,
                slot_directory,
                cadence=cadence,
            )
    shape = GateShape(command, cadence)
    with timed(SPAN_SCRIPT_AND_CHECKOUT_REFUSAL):
        refusal = gate_script_refusal(command, workspace, transcript, shape) or checkout_state_refusal(
            command, workspace, cadence=cadence
        )
    if refusal:
        return refusal
    if not transcript:
        return DEFER, None
    with timed(SESSION_HISTORY):
        return session_history_decision(
            command, transcript, tool_use_id, now, temp_root, workspace, slot_directory, classifier, shape
        )


def cached_classification(cache: dict[str, str | None], text: object, *, cadence: Cadence) -> str | None:
    if not isinstance(text, str):
        return None
    if text not in cache:
        cache[text] = classify(text, cadence=cadence)
    return cache[text]


def caching_classifier(*, cadence: Cadence) -> Callable[[object], str | None]:
    return functools.partial(cached_classification, {}, cadence=cadence)


def command_refusal(
    command: str,
    transcript: handle.Session,
    tool_use_id: str | None,
    workspace: str,
    *,
    cadence: Cadence,
) -> Decision | None:
    abuse = script_abuse(command, workspace, cadence=cadence)
    if abuse:
        return DENY, abuse
    if repeated_poll(command, transcript, tool_use_id, cadence=cadence):
        return DENY, messages.text(REPEATED_POLL_REASON)
    audit = audit_in_flight(command, transcript, cadence=cadence)
    return (DENY, audit) if audit else None


class GateShape:
    def __init__(self, command: str, cadence: Cadence) -> None:
        self.command = command
        self.cadence = cadence

    @functools.cached_property
    def narrowed(self) -> str | None:
        return narrowing(self.command, cadence=self.cadence)

    @functools.cached_property
    def delta(self) -> list[str] | None:
        return declared_delta(self.command, cadence=self.cadence)

    @functools.cached_property
    def selection(self) -> list[str] | None:
        return harness_selection(self.command)

    @property
    def targeted(self) -> bool:
        return bool(self.narrowed) and self.delta is not None


def gate_script_refusal(command: str, workspace: str, transcript: handle.Session, shape: GateShape) -> Decision | None:
    with timed(SPAN_SCRIPT_UNPARKED_MESSAGE):
        unparked = unparked_commit_message(command, workspace, transcript, cadence=shape.cadence)
    if unparked:
        return DENY, unparked
    if shape.narrowed and shape.delta is None and shape.selection is None:
        return DENY, protocol_reason(NARROWED_REASON, match=shape.narrowed)
    with timed(SPAN_SCRIPT_BYPASSED):
        bypassed = [] if shape.targeted else bypassed_gates(command, workspace, cadence=shape.cadence)
    if bypassed:
        return DENY, protocol_reason(
            CHECKED_IN_REASON,
            commands=PROBLEM_SEPARATOR.join(pwsh_args.FILE_COMMAND.format(gate) for gate in bypassed),
        )
    with timed(SPAN_SCRIPT_MISSING_STEPS):
        missing = [] if shape.targeted else missing_steps(command, workspace, cadence=shape.cadence)
    if missing:
        return DENY, missing_reason(messages.joined(PROBLEM_SEPARATOR, missing))
    return None


def checkout_state_refusal(command: str, workspace: str, *, cadence: Cadence) -> Decision | None:
    with timed(SPAN_CHECKOUT_CLEAN):
        clean = unpushed_clean_checkout(command, workspace, cadence=cadence)
    if clean:
        return DENY, protocol_reason(CLEAN_REASON, checkout=clean, cli=cadence.records.cli())
    with timed(SPAN_CHECKOUT_GREEN):
        green = green_record(command, workspace, cadence=cadence)
    if green:
        return DENY, protocol_reason(
            GREEN_REASON,
            repo=green.get(RECORD_REPO),
            at=green.get(RECORD_COMPLETED_AT),
            machine=green.get(MACHINE),
            cli=cadence.records.cli(),
        )
    return None


def session_history_decision(
    command: str,
    transcript: handle.Session,
    tool_use_id: str | None,
    now: float,
    temp_root: str,
    workspace: str,
    slot_directory: str | None,
    classifier: Classifier,
    shape: GateShape,
) -> Decision:
    cadence = shape.cadence
    with timed(SPAN_HISTORY_COLLECT):
        own_gates = open_gates(transcript, classifier, cadence=cadence)
    if isinstance(own_gates, session.Unavailable):
        return DEFER, None
    with timed(SPAN_HISTORY_DECLARATION):
        refusal = declaration_refusal(command, transcript, workspace, cadence=shape.cadence)
    if refusal:
        return refusal
    with timed(SPAN_HISTORY_READINESS):
        refusal = ruff_refusal(command, transcript, workspace, cadence=shape.cadence)
    if refusal:
        return refusal
    current = current_call_id(own_gates, command, tool_use_id)
    running_anything = [gate for gate in own_gates if gate[command_history.GATE_ID] != current]
    started = gate_started_at(command, cadence=cadence) if gate_checkout(command, workspace, cadence=cadence) else None
    history = history_gates(
        transcript, classifier, history_ask(command, workspace, started, cadence=cadence), cadence=cadence
    )
    if isinstance(history, session.Unavailable):
        return DEFER, None
    merged = {gate[command_history.GATE_ID]: gate for gate in [*history, *running_anything]}
    merged.pop(current, None)
    prior = [gate for gate in merged.values() if not is_probe_command(gate[command_history.GATE_COMMAND])]
    launched = [
        stamp for stamp in (parse_timestamp(gate[command_history.LAUNCHED_AT]) for gate in prior) if stamp is not None
    ]
    with timed(SPAN_HISTORY_NARROWING):
        refusal = narrowing_refusal(command, shape, transcript, launched, cadence=cadence)
    if refusal:
        return refusal
    with timed(SPAN_HISTORY_MACHINE_BUSY):
        busy = machine_busy(running_anything, transcript, now, temp_root, classifier, slot_directory, cadence=cadence)
    if busy:
        return busy
    with timed(SPAN_HISTORY_RERUN):
        wrote = functools.cache(functools.partial(timed_operator_wrote, transcript, cadence))
        return rerun_decision(command, workspace, prior, transcript, wrote, cadence=cadence)


def timed_operator_wrote(transcript: handle.Session, cadence: Cadence, at: float) -> bool:
    with timed(SPAN_HISTORY_RERUN_OPERATOR_TIMES):
        return cadence.spoken.wrote(transcript, at)


def never_wrote(_at: float) -> bool:
    return False


def operator_wrote_after(gate: dict[str, Any], wrote: Callable[[float], bool]) -> bool:
    launched = parse_timestamp(gate[command_history.LAUNCHED_AT])
    return launched is not None and wrote(launched)


def declaration_refusal(
    command: str, transcript: handle.Session, workspace: str, *, cadence: Cadence
) -> Decision | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if not found:
        return None
    gated_repo, _ = found
    with timed(SPAN_HISTORY_DECLARATION_WORK_PRODUCT):
        unfinished = work_product_problem(
            transcript,
            workspace,
            repos=[gated_repo],
            allow_plants=True,
            allow_waiting=False,
            include_unattached=True,
            cadence=cadence,
        )
    if unfinished:
        _, reason = unfinished
        return DENY, reason
    return None


def narrowing_refusal(
    command: str, shape: GateShape, transcript: handle.Session, launched: list[float], *, cadence: Cadence
) -> Decision | None:
    named = functools.partial(cadence.edits_named, transcript)
    if shape.narrowed and shape.selection is not None:
        problem = unverified_harness_selection(command, shape.selection, named, cadence=cadence)
        if isinstance(problem, session.Unavailable):
            return DEFER, None
        if problem:
            return DENY, protocol_reason(HARNESS_SELECTION_REASON, match=shape.narrowed, problem=problem)
    elif shape.narrowed:
        problem = unverified_delta(command, shape.delta, named, max(launched, default=None), cadence=cadence)
        if isinstance(problem, session.Unavailable):
            return DEFER, None
        if problem:
            return DENY, protocol_reason(DELTA_REASON, match=shape.narrowed, problem=problem)
    whole_tier = full_test_run(command, cadence=cadence) if launched and test_files_only(shape.delta) else None
    return (DENY, protocol_reason(BLAST_RADIUS_REASON, match=whole_tier)) if whole_tier else None


def launch_stamp(pair: tuple[float, dict[str, Any]]) -> float:
    stamp, _ = pair
    return stamp


def launch_moment(stamp: float) -> str:
    return datetime.fromtimestamp(stamp).isoformat(timespec=utc_marks.SECONDS)


def rerun_decision(
    command: str,
    workspace: str,
    prior: list[dict[str, Any]],
    transcript: handle.Session,
    wrote: Callable[[float], bool] = never_wrote,
    *,
    cadence: Cadence,
) -> Decision:
    timed = [
        (stamp, gate) for gate in prior if (stamp := parse_timestamp(gate[command_history.LAUNCHED_AT])) is not None
    ]
    ordered = [gate for _, gate in sorted(timed, key=launch_stamp)]
    relaunched = newest_gate_relaunched(command, workspace, ordered, cadence=cadence)
    if (
        relaunched is not None
        and relaunched.get(command_history.STOPPED)
        and not operator_wrote_after(relaunched, wrote)
    ):
        return ASK, asked_reason(STOPPED_REASON, command=relaunched[command_history.GATE_COMMAND])
    checkout_launched = same_checkout_history(command, workspace, prior, cadence=cadence)
    started = gate_started_at(command, cadence=cadence) if gate_checkout(command, workspace, cadence=cadence) else None
    if started is not None:
        checkout_launched = [stamp for stamp in checkout_launched if stamp <= started]
    if not checkout_launched or (started is not None and gate_never_finished(command, cadence=cadence)):
        return DEFER, None
    last_gate = max(checkout_launched)
    if checkout_changed_since(command, last_gate, cadence=cadence):
        return DEFER, None
    edits = cadence.edits_since(transcript, last_gate)
    if isinstance(edits, session.Unavailable) or inside_checkout(command, workspace, edits, cadence=cadence):
        return DEFER, None
    if packages_installed_since(command, workspace, transcript, last_gate, cadence=cadence):
        return DEFER, None
    if wrote(last_gate):
        return DEFER, None
    return ASK, asked_reason(UNCHANGED_REASON, timestamp=launch_moment(last_gate))


def newest_gate_relaunched(
    command: str, workspace: str, ordered: list[dict[str, Any]], *, cadence: Cadence
) -> dict[str, Any] | None:
    checkout = gated_checkout(command, workspace, cadence=cadence)
    if checkout is None:
        return next(reversed(ordered), None)
    same = [
        gate
        for gate in ordered
        if (found := gated_checkout(gate.get(command_history.GATE_COMMAND), workspace, cadence=cadence))
        and same_path(found, checkout, cadence=cadence)
    ]
    return next(reversed(same), None)


def same_checkout_history(
    command: str, workspace: str, prior: list[dict[str, Any]], *, cadence: Cadence
) -> list[float]:

    def stamps(gates: Iterable[dict[str, Any]]) -> list[float]:
        return [s for s in (parse_timestamp(gate[command_history.LAUNCHED_AT]) for gate in gates) if s is not None]

    checkout = gated_checkout(command, workspace, cadence=cadence)
    if checkout is None:
        return stamps(prior)
    earlier = [
        (gate, gated_checkout(gate.get(command_history.GATE_COMMAND), workspace, cadence=cadence)) for gate in prior
    ]
    return stamps(gate for gate, found in earlier if found and same_path(found, checkout, cadence=cadence))


def inside_checkout(command: str, workspace: str, edits: list[Edit], *, cadence: Cadence) -> bool:
    checkout = gated_checkout(command, workspace, cadence=cadence)
    targets = {target for _, target in edits}
    placed = [target for target in targets if isinstance(target, str) and os.path.isabs(target)]
    if checkout is None or len(placed) < len(targets):
        return bool(targets)
    return any(spelled_under(target, checkout) for target in placed) or any(
        is_under(target, checkout, cadence=cadence) for target in placed
    )


SESSION_AUDIT_SCRIPT = "session_audit"
AUDIT_WORD = "audit"
AUDIT_ITEM_WIDTH = 120
AUDIT_ITEM = messages.Message("gate_cadence_check.AUDIT_ITEM", "{repo}: {item}")
RE_SESSION_AUDIT = deferred_pattern.deferred(SESSION_AUDIT_SCRIPT + r"(?:_cli)?\.py[\"']?\s+[a-z]", re.IGNORECASE)
RE_AUDIT_ASK = deferred_pattern.deferred(r"\b" + AUDIT_WORD, re.IGNORECASE)


def audit_asked(text: str, _key: str) -> bool:
    return RE_AUDIT_ASK.search(text) is not None


def audit_in_flight(command: str | None, transcript: handle.Session, *, cadence: Cadence) -> messages.Text | None:
    if not isinstance(command, str) or not RE_SESSION_AUDIT.search(command) or not transcript:
        return None
    editing = cadence.declarations.in_flight(session.owner_id(transcript))
    if not editing:
        return None
    changes = declaration_changes(work_product_path(transcript, cadence=cadence), cadence=cadence)
    changed = [at for at, _ in changes if at is not None]
    said = cadence.spoken.texts(transcript, audit_asked, AUDIT_WORD, max(changed) if changed else None, False)
    if said is session.Unavailable.MISSING or session.otherwise(said, []):
        return None
    items = messages.joined(
        PROBLEM_SEPARATOR,
        [
            messages.text(AUDIT_ITEM, repo=repo, item=item[:AUDIT_ITEM_WIDTH])
            for repo, entries in sorted(editing.items())
            for item in entries
        ],
    )
    return protocol_reason(AUDIT_IN_FLIGHT_REASON, items=items)


UNRUN_PARKING_CHECK = messages.Message(
    "gate_cadence_check.UNRUN_PARKING_CHECK",
    "{repo}: the commit card check could not run: {error}",
)
PROBLEM_KEY_END = ":"
WORKTREE_KEY_MARK = "@"


def unparked_commit_message(
    command: str, workspace: str, transcript: handle.Session, *, cadence: Cadence
) -> messages.Text | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None or not transcript:
        return None
    repo, checkout = found
    try:
        with timed(SPAN_SCRIPT_UNPARKED_MESSAGE_PROBLEMS):
            found_problems = [
                problem if isinstance(problem, messages.Text) else messages.Text(problem)
                for problem in cadence.commit_problems(workspace, session.owner_id(transcript), repo, checkout)
            ]
    except Exception as error:
        found_problems = [messages.text(UNRUN_PARKING_CHECK, repo=repo, error=error)]
    mine = [
        problem
        for problem in found_problems
        if plain_words.before(plain_words.before(problem, PROBLEM_KEY_END), WORKTREE_KEY_MARK) == repo
    ]
    if not mine:
        return None
    with timed(SPAN_SCRIPT_UNPARKED_MESSAGE_EDITED):
        edited = edited_under(transcript, checkout, cadence=cadence)
    if not edited:
        return None
    return protocol_reason(UNPARKED_COMMIT_REASON, checkout=checkout, problems=messages.joined(PROBLEM_SEPARATOR, mine))


def spelled_under(path: str, folder: str) -> bool:
    return allowed_paths.within(os.path.normcase(path), os.path.normcase(folder))


def edited_under(transcript: handle.Session, checkout: str, *, cadence: Cadence) -> bool:
    paths = cadence.edited_paths(transcript, REPO_WRITE_TOOLS)
    return any(
        edited.at is not None
        for path in sorted(paths, key=lambda path: not spelled_under(path, checkout))
        if is_under(path, checkout, cadence=cadence)
        for edited in cadence.edited_at(transcript, REPO_WRITE_TOOLS, [path]).values()
    )


def is_under(path: str, folder: str, *, cadence: Cadence) -> bool:
    return allowed_paths.within(cadence.resolved(path), cadence.resolved(folder))


LAST_COMMIT = "-1"
HEAD_TIME_ARGUMENTS = (LOG, LAST_COMMIT, FORMAT_CT)


def head_committed(checkout: str, *, cadence: Cadence) -> float | None:
    known = cadence.records.committed(checkout, git_args.HEAD)
    if known is not None:
        _, moment = known
        return parse_timestamp(moment)
    head = run_output.succeeded_stripped(run_git(checkout, HEAD_TIME_ARGUMENTS, cadence=cadence))
    return float(head) if head is not None and head.isdigit() else None


def checkout_changed_since(command: str | None, since: float, *, cadence: Cadence) -> bool:
    match = script_call(command) if command else None
    path = match.group(PATH_GROUP).strip(PATH_QUOTE) if match else None
    if not path:
        return False
    checkout = os.path.dirname(os.path.abspath(path))
    if not cadence.files.exists(os.path.join(checkout, session_home.DOT_GIT)):
        return False
    if (committed := head_committed(checkout, cadence=cadence)) is not None and committed > since:
        return True
    names = status_files(read_status(checkout, cadence=cadence))
    return any(written_after(os.path.join(checkout, name), since, cadence=cadence) for name in names)


def written_after(path: str, since: float, *, cadence: Cadence) -> bool:
    try:
        return cadence.files.modified(path) > since
    except OSError:
        return False


def gate_slot_directory(*, cadence: Cadence) -> str:
    return cadence.slot_root()


def gate_slot_locked(directory: str, lock: str = claude_temp.GATE_SLOT_LOCK, *, cadence: Cadence) -> bool:
    try:
        cadence.files.read_first_byte(os.path.join(directory, lock))
        return False
    except FileNotFoundError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


SLOT_PID = "pid"
NO_RECORD_OWNER = messages.Message("gate_cadence_check.NO_RECORD_OWNER", "a holder that left no record")
UNKNOWN = "unknown"
UNRECORDED_HOLDER = {
    claude_temp.GATE_SLOT_OWNER: messages.text(NO_RECORD_OWNER),
    SLOT_PID: UNKNOWN,
    claude_temp.GATE_SLOT_ACQUIRED_AT: UNKNOWN,
}


def gate_slot_holder(
    directory: str | None = None,
    lock: str = claude_temp.GATE_SLOT_LOCK,
    record: str = claude_temp.GATE_SLOT_RECORD,
    *,
    cadence: Cadence,
) -> dict[str, Any] | None:
    directory = gate_slot_directory(cadence=cadence) if directory is None else directory
    if not gate_slot_locked(directory, lock, cadence=cadence):
        return None
    holder = json_record(os.path.join(directory, record), cadence=cadence)
    return holder if isinstance(holder, dict) else dict(UNRECORDED_HOLDER)


def machine_busy(
    own_prior: list[dict[str, Any]],
    transcript: handle.Session,
    now: float,
    temp_root: str,
    classifier: Classifier,
    slot_directory: str | None = None,
    probe: bool = False,
    *,
    cadence: Cadence,
) -> Decision | None:
    in_flight = [
        gate
        for gate in own_prior
        if is_live(gate, now, cadence=cadence) and not (probe and is_probe_command(gate[command_history.GATE_COMMAND]))
    ]
    if in_flight:
        return DENY, protocol_reason(IN_FLIGHT_REASON, command=next(reversed(in_flight))[command_history.GATE_COMMAND])
    if probe:
        return None
    holder = gate_slot_holder(slot_directory, cadence=cadence)
    if holder:
        return DENY, protocol_reason(
            SLOT_REASON,
            owner=holder.get(claude_temp.GATE_SLOT_OWNER),
            pid=holder.get(SLOT_PID),
            since=holder.get(claude_temp.GATE_SLOT_ACQUIRED_AT),
        )
    peer = live_peer_gate(transcript, now, temp_root, classifier, cadence=cadence)
    if peer:
        peer_command, peer_transcript = peer
        return DENY, protocol_reason(PEER_REASON, command=peer_command, session=session.owner_id(peer_transcript))
    return None


def decide(
    command: str | None,
    transcript: handle.Session,
    tool_use_id: str | None = None,
    evaluator: Evaluator | None = None,
    tool_name: str = claude_code_protocol.POWERSHELL,
    tool_input: dict[str, Any] | None = None,
    workspace: str | None = None,
    *,
    cadence: Cadence,
) -> Decision:
    evaluator = functools.partial(evaluate, cadence=cadence) if evaluator is None else evaluator
    try:
        return timed_decision(
            command,
            transcript,
            tool_use_id,
            evaluator,
            tool_name,
            tool_input,
            cadence.workspace if workspace is None else workspace,
            cadence=cadence,
        )
    except Exception as error:
        return DENY, protocol_reason(FAILED_REASON, error=failure_text(error))


def timed_decide(
    command: str | None,
    transcript: handle.Session,
    tool_use_id: str | None = None,
    tool_name: str = claude_code_protocol.POWERSHELL,
    tool_input: dict[str, Any] | None = None,
    *,
    cadence: Cadence,
    deciding: Callable[..., Decision] | None = None,
) -> Decision:
    clock = hook_timings.Clock()
    TIMING.clock = clock
    statuses = gate_status_module()
    statuses.begin_decision()
    begin_decision(cadence=cadence)
    decision: Decision = DEFER, None
    try:
        decided = (deciding or decide)(
            command, transcript, tool_use_id, tool_name=tool_name, tool_input=tool_input, cadence=cadence
        )
        decision = unattended_decision(*decided, cadence.environ)
    finally:
        TIMING.clock = None
        statuses.end_decision()
        end_decision(cadence=cadence)
        hook_timings.write(
            TIMING_HOOK,
            clock,
            [(TIMING_TOOL, tool_name), (TIMING_DECISION, decision_verdict(decision))],
            root=cadence.state_root,
            files=cadence.files,
            record=cadence.record,
        )
    return decision


TIMING_HOOK = "cadence"
TIMING_TOOL = "tool"
TIMING_DECISION = "decision"
TIMING = threading.local()
FAILURE_TEXT = "{kind}: {error}"
FAILURE_AT = "{said} at {file}:{line} in {function}"


def decision_verdict(decision: Decision) -> str:
    verdict, _ = decision
    return verdict


def timed(name: str) -> contextlib.AbstractContextManager[object]:
    clock = getattr(TIMING, "clock", None)
    return clock.span(name) if clock is not None else contextlib.nullcontext()


def timed_decision(
    command: str | None,
    transcript: handle.Session,
    tool_use_id: str | None,
    evaluator: Evaluator,
    tool_name: str,
    tool_input: dict[str, Any] | None,
    workspace: str,
    *,
    cadence: Cadence,
) -> Decision:
    if tool_name == claude_code_protocol.TASK_STOP:
        return master_gate_stop_decision(tool_input, transcript, cadence.environ, cadence=cadence)
    with timed(SCRIPT_ABUSE):
        abuse = script_abuse(command, workspace, cadence=cadence)
    if abuse:
        return DENY, abuse
    with timed(IN_TURN_POLL):
        polled = in_turn_poll(
            tool_name,
            tool_input if isinstance(tool_input, dict) else {claude_code_protocol.COMMAND: command},
            transcript,
            tool_use_id,
            workspace,
            cadence=cadence,
        )
    if polled:
        return DENY, polled
    with timed(CLASSIFY):
        kind = classify(command, cadence=cadence)
    if kind is None or command is None:
        keep_commands_judged(tool_name, command, transcript, workspace, cadence=cadence)
        return DEFER, None
    with timed(SPAN_EVALUATE):
        return evaluator(command, transcript, tool_use_id)


COMMANDS_JUDGED = "commands_judged"
KEPT_EDITS = (command_history.EDIT_JUDGING, CHECKOUT_CHANGES, PACKAGE_INSTALLS, *RUFF_RUNS)


def keep_commands_judged(
    tool_name: str, command: str | None, transcript: handle.Session, workspace: str, *, cadence: Cadence
) -> None:
    if tool_name not in tool_work.SHELL_TOOLS or command is None or not transcript:
        return
    judges = scan_judges(caching_classifier(cadence=cadence), cadence)
    try:
        with timed(COMMANDS_JUDGED):
            cadence.keep_judged(transcript, judges, every_history(workspace, cadence=cadence), KEPT_EDITS)
    except Exception as hook_error:
        cadence.record(hook_error)


def failure_text(error: BaseException) -> str:
    import traceback

    frames = traceback.extract_tb(error.__traceback__)
    said = FAILURE_TEXT.format(kind=type(error).__name__, error=error)
    if not frames:
        return said
    frame = next(reversed(frames))
    return FAILURE_AT.format(said=said, file=os.path.basename(frame.filename), line=frame.lineno, function=frame.name)


UNATTENDED_ASK_REASON = messages.Message(
    "gate_cadence_check.UNATTENDED_ASK_REASON",
    " This is an unattended session, whose permission prompts nobody answers, so the call is refused instead of "
    "asked: a prompt here holds the work until the operator returns.",
)


def master_gate_stop_decision(
    tool_input: dict[str, Any] | None,
    transcript: handle.Session,
    environ: Mapping[str, str],
    *,
    cadence: Cadence,
) -> Decision:
    if not master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, environ):
        return DEFER, None
    given = tool_input if isinstance(tool_input, dict) else {}
    task_id = given.get(claude_code_protocol.TASK_ID) or given.get(SHELL_ID)
    if not isinstance(task_id, str) or not transcript:
        return DEFER, None
    judges = scan_judges(caching_classifier(cadence=cadence), cadence)
    scan = cadence.task_scan(transcript, task_id, judges)
    if isinstance(scan, session.Unavailable):
        return DEFER, None
    gates = {gate_id: dict(gate) for gate_id, gate in scan[command_history.GATES].items()}
    mark_gate_states(
        gates, scan[command_history.RESULTS], set(scan[command_history.FINISHED]), set(scan[command_history.STOPPED])
    )
    running = [gate for gate in gates.values() if gate.get(GATE_TASK_ID) == task_id and still_running(gate)]
    if running:
        return DENY, protocol_reason(MASTER_GATE_STOP_REASON, command=next(iter(running))[command_history.GATE_COMMAND])
    return DEFER, None


def still_running(gate: dict[str, Any]) -> bool:
    return gate[STATE] == BACKGROUND or (
        bool(gate.get(command_history.STOPPED)) and gate[STATE] != declaration_fields.PENDING
    )


OPERATOR_WRITES_EXIT = messages.Message(
    "gate_cadence_check.OPERATOR_WRITES_EXIT",
    " The way past it without a prompt: any message from the operator after that gate launched clears this rule, "
    "so say what was stopped or repeated and why, and relaunch once they have written.",
)
UNREADABLE_EXIT = messages.Message(
    "gate_cadence_check.UNREADABLE_EXIT",
    " The way past it without a prompt: the transcript is read again on the next call, so retry it once.",
)
ASK_EXITS = (
    (STOPPED_REASON, OPERATOR_WRITES_EXIT),
    (UNCHANGED_REASON, OPERATOR_WRITES_EXIT),
    (ONLY_PROBE_REASON, UNREADABLE_EXIT),
)


def ask_exit(reason: messages.Text) -> messages.Text | None:
    return next(
        (messages.text(exit_text) for message, exit_text in ASK_EXITS if messages.holds(reason, message)),
        None,
    )


def unattended_decision(decision: str, reason: messages.Text | None, environ: Mapping[str, str]) -> Decision:
    if decision == ASK and reason is not None and master_session.unattended(environ):
        return DENY, messages.concatenated(reason, messages.text(UNATTENDED_ASK_REASON), ask_exit(reason))
    return decision, reason
