import ast
import contextlib
import dataclasses
import functools
import hashlib
import json
import os
import re
import shlex
import threading
import time
import traceback
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import datetime
from types import FunctionType, ModuleType
from typing import Any, Protocol, cast

from harness.hooks import (
    declaration_fields,
    hook_timings,
    master_session,
    parking_lot_fields,
    reviewed_code,
    stop_tokens,
    transcript_scan,
)
from harness.hooks.operator_words import (
    operator_texts,
    parse_timestamp,
    record_time,
    timed_operator_texts,
)
from harness.hooks.transcript_scan import (
    EDIT_TOOLS,
    RE_EDITING_COMMAND,
    SHELL_TOOLS,
    message_blocks,
    plain_build_target,
    read_scan,
    result_text,
    save_scan,
)
from harness.ports import ErrorRecorder, FileChecks, FirstLines, FolderListing, LogAppends, PathChecks, Ran, RealPaths
from harness.shared import (
    artifact_db_calls,
    claude_code_protocol,
    claude_temp,
    data_scripts,
    env_names,
    exit_codes,
    gate_status,
    gates_checkout,
    git_args,
    harness_root,
    json_fields,
    messages,
    path_parts,
    plain_words,
    pwsh_args,
    pytest_args,
    python_args,
    run_output,
    safe_names,
    session_home,
    skill_commands,
    text_lines,
    utc_marks,
    workspace_names,
)
from harness.shared.adapter_set import Adapters
from harness.shared.plain_words import normalised_words

SPAN_CHECKOUT_CLEAN = "checkout.clean"
SPAN_CHECKOUT_GREEN = "checkout.green"
SPAN_COLLECT_CLASSIFY = "collect.classify"
SPAN_COLLECT_PRUNE = "collect.prune"
SPAN_COLLECT_READ = "collect.read"
SPAN_COLLECT_SAVE = "collect.save"
SPAN_COMMAND_REFUSAL = "command_refusal"
SPAN_DOCS_READ = "docs_read"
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
APPROVED = "approved"
REPOPATH = "repoPath"
MACHINE = "machine"
COMPLETEDAT = "completedAt"
GIT_PATH = "--git-path"
FORMAT_H_CI = "--format=%H %cI"
FORMAT_CT = "--format=%ct"
NAME_ONLY = "--name-only"
OFFSET = "offset"
PRODUCER = "producer"
SLOTRELEASED = "slotReleased"
IN_TURN_POLL = "in_turn_poll"
EVALUATE_PROBE = "evaluate_probe"
CLASSIFY = "classify"
SCRIPT_ABUSE = "script_abuse"
OUTPUT_FILE = "output_file"
PASSED = "PASSED"
HAS_NO_GATE_RECORD = "has no gate record"
TRANSCRIPT = "transcript"
VERDICT = "verdict"
RUNNING = "RUNNING"
HARNESS = "harness"
INPUTS = "inputs"
SHELL_ID = "shell_id"
GATE_TASK_ID = "taskId"

type Decision = tuple[str, messages.Text | None]
type Edit = tuple[float, str | None]
type DeclaredItem = tuple[str, bool, str | None]
type Classifier = Callable[[str], object]
type Evaluator = Callable[[str, str | None, str | None], Decision]

DENY = "deny"
ASK = "ask"
DEFER = "defer"

INLINE = "inline"
SCRIPT = "script"

BACKGROUND = "background"
STATE = "state"
FINISHED = "finished"

TOOL_USE_REJECTED = "doesn't want to proceed with this tool use"
TOOL_USE_ID_KEY = b'"tool_use_id"'
ALL_UNTRACKED = "--untracked-files=all"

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
PROCESS_EXIT_WAIT = r"(?<![\w$])\$?{name}{wait}"
LIBRARY_LOAD = (
    r"{line_start}{dot_source}\s*[('\"$]|{import_module}\b)[^\r\n]*?(?<![\w-]){folder}[\\/](?P<module>[\w-]+){suffixes}"
)


def words(*parts: str) -> str:
    return plain_words.WHITESPACE_RUN.join(re.escape(part) for part in parts)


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
DOTNET_STEP_VERBS = (TEST_WORD, transcript_scan.FORMAT_WORD, "coverlet", DOTNET_COVERAGE, "stryker", "sonarscanner")
TARGET_OPTIONS = ("target", "t")
OPTION_LEADS = "-/"
NPM_TEST_WORDS = (TEST_WORD, "t")
E2E_SCRIPT = "e2e"
SYNTHETIC_SCRIPT = E2E_SCRIPT + ":synthetic"
NPM_STEP_SCRIPTS = ("lint", "typecheck", TEST_WORD, E2E_SCRIPT, transcript_scan.BUILD_WORD, transcript_scan.CHECK_WORD)
NG_STEPS = ("lint", TEST_WORD, transcript_scan.BUILD_WORD)
NPX_STEPS = (
    (VITEST,),
    ("tsc",),
    ("eslint",),
    ("stylelint",),
    (PLAYWRIGHT, TEST_WORD),
    *((NG, step) for step in NG_STEPS),
    (ASTRO, transcript_scan.CHECK_WORD),
)
RUFF_STEPS = (transcript_scan.CHECK_WORD, transcript_scan.FORMAT_WORD)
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
POETRY_CHECK = r"\b" + words(POETRY, transcript_scan.CHECK_WORD) + r"\b"
JB_INSPECTCODE = r"\b" + re.escape(transcript_scan.JB) + OPTIONAL_EXE + r"\s+" + re.escape(INSPECTCODE) + r"\b"
CALL_OPEN_SPACED = r"\s*\("
GATE_STEP_PATTERNS = [
    re.compile(
        r"\b" + re.escape(transcript_scan.DOTNET) + r"\s+" + plain_words.either(DOTNET_STEP_VERBS) + r"\b(?!-)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b"
        + words(transcript_scan.DOTNET, transcript_scan.BUILD_WORD)
        + r"\b(?!-)[^\r\n]*\s["
        + re.escape(OPTION_LEADS)
        + r"]"
        + plain_words.either(TARGET_OPTIONS)
        + r":",
        re.IGNORECASE,
    ),
    re.compile(r"\b" + words(DOTNET_COVERAGE, COLLECT_WORD) + r"\b", re.IGNORECASE),
    re.compile(
        r"\b" + re.escape(transcript_scan.NPM) + r"\s+" + plain_words.either(NPM_TEST_WORDS) + r"(\s|$)", re.IGNORECASE
    ),
    re.compile(
        r"\b"
        + re.escape(transcript_scan.NPM)
        + r"\s+"
        + transcript_scan.RUN_WORD
        + r"(?:"
        + re.escape(transcript_scan.RUN_SCRIPT_SUFFIX)
        + r")?\s+(?!"
        + re.escape(SYNTHETIC_SCRIPT)
        + r"\b)"
        + plain_words.either(NPM_STEP_SCRIPTS)
        + r"[\w:.-]*",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b" + re.escape(NPX) + r"\s+(?:" + "|".join(words(*step) for step in NPX_STEPS) + r")\b", re.IGNORECASE
    ),
    re.compile(r"\b" + re.escape(VITEST) + OPTIONAL_CMD + r"\s+" + transcript_scan.RUN_WORD + r"\b", re.IGNORECASE),
    re.compile(r"(^|\s)" + re.escape(NG) + r"\s+" + plain_words.either(NG_STEPS) + r"\b", re.IGNORECASE),
    re.compile(
        r"(?:(?m:^)|[;&|(=]|"
        + re.escape(python_args.MODULE_OPTION)
        + r"|\b"
        + re.escape(START_PROCESS)
        + r"(?:\s+"
        + re.escape(FILE_PATH_OPTION)
        + r")?|\b"
        + transcript_scan.RUN_WORD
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
        r"\b" + re.escape(transcript_scan.RUFF) + r"\s+" + plain_words.either(RUFF_STEPS) + r"\b", re.IGNORECASE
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
RE_GATE_STEP = re.compile("|".join(f"(?:{pattern.pattern})" for pattern in GATE_STEP_PATTERNS), re.IGNORECASE)
RE_DOTNET_BUILD = re.compile(
    r"\b" + words(transcript_scan.DOTNET, transcript_scan.BUILD_WORD) + r"\b(?!-)", re.IGNORECASE
)

PIP = "pip"
INSTALL_WORD = "install"
PY_LAUNCHER = "py"
PYTHON_LAUNCHERS = (PY_LAUNCHER, PYTHON)
VERSION_THREE = "3"
OPTIONAL_THREE = r"(?:" + re.escape(VERSION_THREE) + r")?"
RE_PACKAGE_INSTALL = re.compile(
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
RE_READ_ONLY_HEAD = re.compile(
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
RE_INVOKES_WHAT_IT_READS = re.compile(
    r"[" + re.escape(COMMAND_JOINERS) + r"]|\b" + plain_words.either(EVALUATORS) + r"\b", re.IGNORECASE
)
RE_HARNESS_NAME = re.compile(r"(?:^|[\\/])" + HARNESS_NAMES + "$", re.IGNORECASE)
RE_PWSH_SCRIPT_CALL = re.compile(
    r"^\s*" + re.escape(PWSH) + r"\s+" + re.escape(FILE_OPTION) + r"\s+(?P<path>\"[^\"]+\"|[^\s\"]+)", re.IGNORECASE
)
RE_PYTHON_SCRIPT_CALL = re.compile(
    r"^\s*" + re.escape(PYTHON) + r"(?:\s+-[A-Za-z]\S*)*\s+(?P<path>\"[^\"]+\"|[^\s\"]+)", re.IGNORECASE
)


def script_call(command: str) -> re.Match[str] | None:
    return RE_PWSH_SCRIPT_CALL.match(command) or RE_PYTHON_SCRIPT_CALL.match(command)


PATH_GROUP = "path"
PATH_QUOTE = '"'


def script_path(match: re.Match[str]) -> str:
    return match.group(PATH_GROUP).strip(PATH_QUOTE)


def called_script(command: str | None) -> str | None:
    match = script_call(command) if command else None
    return script_path(match) if match else None


RE_GATE_TARGET = re.compile(
    r"(?:^|[\\/\"'\s=(,])(?:" + re.escape(workspace_names.GATE_PS1) + "|" + HARNESS_NAMES + r")\b", re.IGNORECASE
)
RE_PS_RUNNER = re.compile(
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
RE_PY_ARGV_RUNNER = re.compile(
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
RE_COMPILE_ONLY = re.compile(r"\b" + plain_words.either((PY_COMPILE, COMPILEALL)) + r"\b", re.IGNORECASE)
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
RE_PROCESS_WAIT = re.compile(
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
RE_PROCESS_LOOKUP = re.compile(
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
RE_CLI_WAIT = re.compile(
    r"\b"
    + GH_CLI
    + OPTIONAL_EXE
    + CLI_ARGUMENT_GAP
    + transcript_scan.RUN_WORD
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
RE_CLI_WAIT_COMMAND = re.compile(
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
    + transcript_scan.RUN_WORD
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
RE_STATUS_POLL = re.compile(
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
INPUT_ATTACHMENTS = (claude_code_protocol.QUEUED_COMMAND,)
NO_INPUT_ORIGINS = (None, claude_code_protocol.AUTO_CONTINUATION)
PYTHON_SLEEPS = ("time.sleep", "asyncio.sleep", "Event().wait")
POWERSHELL_SLEEPS = ("Start-Sleep", "Wait-Job", "Wait-Event")
STATIC_SLEEPS = (("Thread", "Sleep"), ("Task", "Delay"))
THREAD_SLEEP = "Thread.Sleep"
SHELL_SLEEP = "sleep"
TIMEOUT_COMMAND = "timeout"
TIMEOUT_SWITCH = "/t"
PING_COMMAND = "ping"
PING_COUNTS = ("-n", "/n")
RE_SLEEP_CALL = re.compile(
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
RE_LITERAL_PAUSE = re.compile(
    r"^\s*(?:\(\s*)?(?:"
    + re.escape(UNIT_OPTION)
    + r"(?P<unit>"
    + "|".join((*MILLISECOND_UNITS, *SECOND_UNITS))
    + r")\s+)?(?P<amount>\d+(?:\.\d+)?)\s*(?:\)\s*)?$",
    re.IGNORECASE,
)
RE_IMPORT_LINE = re.compile(LINE_START_GROUP + IMPORT + r"\s|" + FROM + r"\s+\S+\s+" + IMPORT + r"\s)", re.IGNORECASE)
SETTLE_PAUSE_SECONDS = 5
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
    claude_temp.CLAUDE_STOPGATE,
    "gateresults",
    "gatejobs",
    ".gate.log",
)
RE_WATCHED_STATE = re.compile(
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
RE_LOOP_STATEMENT = re.compile(r"^\s*" + plain_words.either(LOOP_STATEMENTS) + r"\b", re.IGNORECASE | re.MULTILINE)
RE_LOOP_HEAD = re.compile(r"\b" + plain_words.either(LOOP_HEADS) + CALL_OPEN_SPACED, re.IGNORECASE)
RE_DO_BLOCK = re.compile(r"\b" + DO_WORD + r"\s*\{", re.IGNORECASE)
LOOP_PATTERNS = (RE_LOOP_STATEMENT, RE_LOOP_HEAD, RE_DO_BLOCK)
RE_GIT_LAUNCH = re.compile(r"[\[(]\s*[\"']" + re.escape(git_args.GIT) + r"(?:\.exe)?[\"']", re.IGNORECASE)
RE_GATE_PS1 = re.compile(r"(?:^|[\\/\"'\s])" + re.escape(workspace_names.GATE_PS1) + r"\b", re.IGNORECASE)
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
RE_PROBE_ARGUMENT = re.compile(r"\s" + re.escape(PROBE_OPTION) + OPTION_VALUE, re.IGNORECASE)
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
VITEST_RUN = r"\b" + re.escape(VITEST) + OPTIONAL_CMD + QUOTE_MARKS + r"?\s+" + transcript_scan.RUN_WORD + r"\b"
PLAYWRIGHT_TEST = r"\b" + words(PLAYWRIGHT, TEST_WORD) + r"\b"
NAMED_TEST = r"\s" + re.escape(TEST_NAME_OPTION) + r"\s"
RE_NARROWED_RUN = re.compile(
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
RE_HARNESS_NARROWED = re.compile(r"\s" + plain_words.either(HARNESS_SELECTORS) + r"\b", re.IGNORECASE)
SELECTION_REST = "rest"
RE_HARNESS_SELECTION = re.compile(
    r"\s" + plain_words.either(HARNESS_SELECTORS) + r"\s+(?P<" + SELECTION_REST + r">.*)$", re.IGNORECASE | re.DOTALL
)
NPM_RUN = r"\b" + words(transcript_scan.NPM, transcript_scan.RUN_WORD) + r"\s+"
SCRIPT_SUFFIX = r"(?::\w+)?\b"
RE_FULL_TEST_RUN = re.compile(
    re.escape(FILTER_OPTION + TRAIT_KIND)
    + WORD_OR_WORD
    + words(transcript_scan.DOTNET, TEST_WORD)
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
RE_TEST_FILE = re.compile(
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
RE_GATE_DELTA = re.compile(
    r"(?:\b"
    + re.escape(GATE_DELTA_NAME)
    + r"\s*=\s*\[|"
    + re.escape(GATE_DELTA_VARIABLE)
    + r"\s*=\s*@\()(?P<body>.*?)[\]\)]",
    re.DOTALL,
)
RE_QUOTED = re.compile(r"\"([^\"]+)\"|'([^']+)'")
PLANT_PREFIX = "plant:"
VARIABLE_MARK = "$"
RE_VARIABLE_STEP = re.compile(
    plain_words.WORD_GROUP
    + re.escape(transcript_scan.NPM)
    + r"\s+"
    + transcript_scan.RUN_WORD
    + r"|"
    + re.escape(transcript_scan.DOTNET)
    + r")\s+"
    + re.escape(VARIABLE_MARK),
    re.IGNORECASE,
)
GATE_LIBRARY_FILE = "GateCommon.ps1"
GATE_LIBRARY_NAMES = plain_words.either((GATE_LIBRARY_FILE, gates_checkout.GATE_LIBRARY))
DOT_SOURCE = "."
IMPORT_MODULE = "Import-Module"
RE_GATE_LIBRARY = re.compile(GATE_LIBRARY_NAMES, re.IGNORECASE)
RE_GATE_LIBRARY_VARIABLE = re.compile(r"\$([\w:]+)\s*=[^=\n][^\n]*" + GATE_LIBRARY_NAMES, re.IGNORECASE)
RE_SCRIPT_LOAD = re.compile(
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
RE_BLOCK_COMMENT = re.compile(re.escape(COMMENT_BLOCK_OPEN) + r".*?" + re.escape(COMMENT_BLOCK_CLOSE), re.DOTALL)
RE_LINE_COMMENT = re.compile(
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
RE_OFF_PULL_REQUEST = re.compile(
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
RE_OFF_PUSH = re.compile(
    plain_words.either((DISPATCH, SCHEDULE)) + r"|" + compared(NOT_EQUAL, PUSH) + r"|" + compared(EQUAL, PULL_REQUEST),
    re.IGNORECASE,
)
TESTS_PART = "Tests"
CATEGORY_FILTER = "Category="
STRYKER = "stryker"
RE_TEST_PROJECT = re.compile(r"(?<![\w.])([A-Za-z]\w*(?:\.\w+)*?\." + re.escape(TESTS_PART) + r"\.\w+)")
RE_TRAIT = re.compile(re.escape(CATEGORY_FILTER) + r"(\w+)")
RE_NPM_SCRIPT = re.compile(
    r"\b"
    + re.escape(transcript_scan.NPM)
    + r"\s+"
    + re.escape(transcript_scan.RUN_WORD)
    + r"(?:"
    + re.escape(transcript_scan.RUN_SCRIPT_SUFFIX)
    + r")?\s+([\w:.-]+)",
    re.IGNORECASE,
)
RE_NPM_TEST = re.compile(
    r"\b" + re.escape(transcript_scan.NPM) + r"\s+" + plain_words.either(NPM_TEST_WORDS) + r"(?:\s|$)", re.IGNORECASE
)
NPM_TEST_IDENTITY = (
    r"\b" + re.escape(transcript_scan.NPM) + r"\s+" + plain_words.either(NPM_TEST_WORDS) + r"\b(?![\w:.-])"
)


def tool_identity(*parts: str) -> str:
    return r"\b" + words(*parts) + r"\b"


TOOL_IDENTITIES = [
    (
        re.compile(tool_identity(transcript_scan.RUFF, transcript_scan.CHECK_WORD), re.IGNORECASE),
        tool_identity(transcript_scan.RUFF, transcript_scan.CHECK_WORD),
    ),
    (
        re.compile(tool_identity(transcript_scan.RUFF, transcript_scan.FORMAT_WORD), re.IGNORECASE),
        tool_identity(transcript_scan.RUFF, transcript_scan.FORMAT_WORD),
    ),
    (re.compile(POETRY_CHECK, re.IGNORECASE), POETRY_CHECK),
    (re.compile(tool_identity(MYPY), re.IGNORECASE), tool_identity(MYPY)),
    (re.compile(tool_identity(PYTEST), re.IGNORECASE), tool_identity(PYTEST)),
    (re.compile(tool_identity(VITEST), re.IGNORECASE), tool_identity(VITEST)),
    (re.compile(tool_identity(PLAYWRIGHT, TEST_WORD), re.IGNORECASE), tool_identity(PLAYWRIGHT)),
    (re.compile(tool_identity(STRYKER), re.IGNORECASE), tool_identity(STRYKER)),
    (
        re.compile(tool_identity(transcript_scan.DOTNET, transcript_scan.BUILD_WORD), re.IGNORECASE),
        tool_identity(transcript_scan.DOTNET, transcript_scan.BUILD_WORD),
    ),
    (
        re.compile(tool_identity(transcript_scan.DOTNET, transcript_scan.FORMAT_WORD), re.IGNORECASE),
        tool_identity(transcript_scan.DOTNET, transcript_scan.FORMAT_WORD),
    ),
    (re.compile(JB_INSPECTCODE, re.IGNORECASE), JB_INSPECTCODE),
]
RE_TOKEN_PUNCTUATION = re.compile(r"[\"',\[\]]")


def hook_state_root(*, cadence: Cadence) -> str:
    return cadence.state_root


class CadenceFiles(FileChecks, PathChecks, FirstLines, RealPaths, FolderListing, LogAppends, Protocol):
    def read_text(self, path: str, *, errors: str = ...) -> str: ...

    def stamp(self, path: str) -> tuple[int, int] | None: ...

    def modified(self, path: str) -> float: ...

    def read_first_byte(self, path: str) -> bytes: ...


type Reviewed = Callable[[str, str], bool]
type CommittedText = Callable[[str, str], str | None]
type GitRun = Callable[[str, list[str]], Ran]


class ScanRead(Protocol):
    def __call__(self, path: str, cache_root: str, *, fresh: bool = False) -> tuple[dict[str, Any], bool]: ...


type ScanSave = Callable[[str, str, dict[str, Any]], None]
type FoldStep = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
type TranscriptFold = Callable[
    [str, str, Sequence[Any], Callable[[], dict[str, Any]], FoldStep, Sequence[Callable[..., Any]]], dict[str, Any]
]
type ResultRecords = Callable[[str, Collection[str]], list[dict[str, Any]]]


def live_fold(
    path: str,
    kind: str,
    needles: Sequence[Any],
    initial: Callable[[], dict[str, Any]],
    step: FoldStep,
    readers: Sequence[Callable[..., Any]],
    *,
    adapters: Adapters,
) -> dict[str, Any]:
    from harness.hooks import transcript_fold

    folded: dict[str, Any] = transcript_fold.fold(
        path, kind, tuple(needles), initial, step, transcript_fold.reader_digest(*readers), folds=adapters
    )
    return folded


def live_commit_problems(
    workspace: str, session: str, repo: str, checkout: str, *, adapters: Adapters
) -> list[messages.Text]:
    from harness.hooks import parking_lot_commits

    return parking_lot_commits.problems(
        workspace, session, worked={repo: [checkout]}, readiness=False, only={repo}, commits=adapters
    )


def live_result_records(transcript: str, ids: Collection[str], *, adapters: Adapters) -> list[dict[str, Any]]:
    from harness.hooks import transcript_index

    return transcript_index.result_records(transcript, ids, indexes=adapters)


@dataclasses.dataclass(frozen=True)
class DeclarationReads:
    path: Callable[[str], str]
    load: Callable[[str], dict[str, Any] | None]
    events: Callable[[str], list[dict[str, Any]]]
    view: Callable[[str], dict[str, Any] | None]
    in_flight: Callable[[str], dict[str, list[str]]]
    error: type[Exception]


@dataclasses.dataclass(frozen=True)
class OperatorReads:
    texts: Callable[[str, float | None, bool], list[str]]
    timed: Callable[[str], tuple[list[tuple[float | None, str]], ...]]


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
        texts=lambda transcript, since, goals: operator_texts(transcript, since=since, goals=goals, words=adapters),
        timed=lambda transcript: timed_operator_texts(transcript, words=adapters),
    )


class DecisionReadings:
    def __init__(self) -> None:
        self.memo: dict[str, Any] | None = None


@dataclasses.dataclass(frozen=True, eq=False)
class Cadence:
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
    own_code: Callable[[], bytes]
    read_scan: ScanRead
    save_scan: ScanSave
    full_read: Callable[[str, str], bool]
    declarations: DeclarationReads
    spoken: OperatorReads
    fold: TranscriptFold
    results: ResultRecords
    commit_problems: Callable[[str, str, str, str], Sequence[str]]
    records: RecordReads
    state_root: str
    environ: Mapping[str, str]
    history_judge: Classifier | None = None
    readings: DecisionReadings = dataclasses.field(default_factory=DecisionReadings)
    scripts: dict[str, tuple[bool, str, bool]] = dataclasses.field(default_factory=dict)
    real_paths: dict[str, str] = dataclasses.field(default_factory=dict)

    @functools.cached_property
    def own_digest(self) -> str:
        return hashlib.sha256(self.own_code()).hexdigest()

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
    scans = transcript_scan.Scans(
        files=adapters.files,
        producer=transcript_scan.own_digest(),
        record=adapters.record,
    )
    cadence = Cadence(
        files=adapters.files,
        git=lambda checkout, arguments: adapters.git.git(checkout, *arguments),
        reviewed=lambda path, workspace: reviewed_code.reviewed(path, workspace, adapters.files, adapters.run),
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
        own_code=lambda: adapters.files.read_bytes(__file__),
        read_scan=functools.partial(read_scan, scans=scans),
        save_scan=functools.partial(save_scan, scans=scans),
        full_read=functools.partial(live_full_read, adapters=adapters),
        declarations=live_declaration_reads(adapters),
        spoken=live_operator_reads(adapters),
        fold=functools.partial(live_fold, adapters=adapters),
        results=functools.partial(live_result_records, adapters=adapters),
        commit_problems=functools.partial(live_commit_problems, adapters=adapters),
        records=live_record_reads(adapters),
        environ=adapters.environ,
    )
    CADENCES[id(adapters)] = (adapters, cadence)
    return cadence


CADENCE_PORT = "cadence"
CADENCE_TAKERS: dict[FunctionType, bool] = {}


def takes_cadence(found: FunctionType) -> bool:
    import inspect

    if found not in CADENCE_TAKERS:
        CADENCE_TAKERS[found] = CADENCE_PORT in inspect.signature(found).parameters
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

SCAN_CACHE_DIRECTORY = "gate-cadence-cache"

DATA_LISTING = messages.Message(
    "gate_cadence_check.DATA_LISTING", "its workspace-relative path in the {variable} setting"
)
OPT_OUT = messages.Message(
    "gate_cadence_check.OPT_OUT",
    "A script that runs no gate step and only quotes runner strings as data is taken out of this gate by {listing}.",
)

GATE_PROTOCOL_HEAD = "Blocked by the gate protocol"
GATE_PROTOCOL_ASK_HEAD = "Gate protocol"

INLINE_REASON = messages.Message(
    "gate_cadence_check.INLINE_REASON",
    " (PRETOOLUSE-HOOK.md): this command is a gate step run on its own. "
    "Before the work product is finished the number of checks is zero. A targeted, cheap or single-spec run is "
    "still a gate step, and so is a run to exercise test "
    "code you just wrote. When every edit in the work product is made, run the repo's checked-in gate as one bare "
    'command: pwsh -File "<workspace>\\<Repo>\\gate.ps1". Do not write a '
    "script of gate steps instead: one that names a repo with its own gate.ps1 is refused too. If you ran this to "
    "find what your change broke, that is a search done with a compiler: find references with Grep across every "
    "project, test projects included, and the gate reports whatever the search missed. If this command runs no "
    "check and only names a step as data (a step name quoted in a probe, or a harness path it reads), put it in a "
    "script, give that script {listing} and run it with pwsh -File or python: the listing takes it out of this "
    "gate.",
)

MISSING_REASON = messages.Message(
    "gate_cadence_check.MISSING_REASON",
    " (PRETOOLUSE-HOOK.md): this gate script leaves out steps its repo's CI runs. "
    "Missing: {missing}. A gate is the whole CI step list in one script; a script running part of it is a "
    "check before the work product is finished, whatever an earlier run reported. A step the machine cannot "
    "fit stays in the script and is reported NOT RUN, so the gate reads INCOMPLETE: it is never finished "
    "later by a script of its own, and its skip threshold is never lowered so that it runs. Name every step "
    "in the script's code, not only in a comment. A script that runs no gate step and only quotes runner "
    "strings as data is taken out of this gate by {listing}.",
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
    'as one bare command: pwsh -File "<workspace>\\<Repo>\\gate.ps1", announced to peers. No listing exempts a '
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
    "exists to pass time, and waiting is never work: it outlasts the Stop hook and the coordination protocol. "
    "Delete the wait from the script and do the next piece of real work instead. A background task you started "
    "notifies this session when it ends, and a peer's gate is reported to you by its FINISHED message. The one "
    "sleep a script may keep is a settle pause for a restarted service: a single literal Start-Sleep -Seconds N "
    "(or time.sleep(N)) with N at most {settle_seconds}, on a line of its own, outside any loop, in a script that "
    "does other work and reads no gate state.",
)

COMMAND_WAIT_REASON = messages.Message(
    "gate_cadence_check.COMMAND_WAIT_REASON",
    "Blocked: {call} blocks until a CI run or a deployment finishes (gh run watch, gh pr checks --watch, az ... "
    "wait), so the command exists to pass time, and waiting is never work: it outlasts the Stop hook and the "
    "coordination protocol, in the foreground or the background alike. Read the state once (gh run view <id> "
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
RE_RESOURCE_SAMPLE = re.compile(
    LINE_START_GROUP
    + "|".join(map(re.escape, RESOURCE_SAMPLERS))
    + r"|Get-CimInstance\s+(?:-ClassName\s+)?Win32_(?:Process|OperatingSystem|PerfFormatted\w*))\b",
    re.IGNORECASE,
)
MONITOR_WORD = "monitor"
MONITORED_RESOURCES = ("memory", "cpu")
RESOURCE_WORDS = ("performance", *MONITORED_RESOURCES)
RE_MONITOR = r"\b" + MONITOR_WORD + r"\w*\b"
RE_MONITORING_ASK = re.compile(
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
    "No declared item is open: end the turn on a WAITING: line naming the run.",
)
GET_VERB = "Get-"
MEASURE_VERB = "Measure-"
DATE_NOUN = "Date"
TEST_PATH = "Test-Path"
TASKLIST = "tasklist"
RE_MEASURING_COMMAND = re.compile(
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
RE_MEASURING_CALL = re.compile(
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
RE_ACTING_CALL = re.compile(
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
RE_TASK_OUTPUT_PATH = re.compile(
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
    'the harness whole as a step of its repo\'s gate: pwsh -File "<checkout or worktree>\\gate.ps1".',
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
    'runs one test definition, named by the file it lives in: pwsh -File "<checkout>\\gate.ps1" -Only '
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
    "in {checkout} and its parking lot holds no current commit message for them: {problems}. Write the message, run "
    "parking_lot.py commit with it, db_write set the object it prints on the page's commits collection, then run "
    "this again.",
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
    "({command}, transcript {transcript}). Two gates at once starve this machine and collide in obj/ and "
    "bin/. Run ListAgents and find the peer whose session id is that transcript's file name, SendMessage it "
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

PARKED_QUESTION_NEEDLES = (
    json.dumps(claude_code_protocol.ARTIFACT_DATA).encode(),
    claude_code_protocol.ARTIFACTS_SERVER_NEEDLE,
)

PLANT_MARKER = "PLANTED"


APPROVAL_ROUTE = messages.Message(
    "gate_cadence_check.APPROVAL_ROUTE",
    "To ask: park a question on your parking-lot page (db_write set on path questions/qN-slug), read the "
    "page once the operator answers (a db_query on questions where status == answered), and copy at least three "
    'consecutive words of their answer or chat message into "approval".',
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

BLOCK_NAME = "name"
BLOCK_INPUT = "input"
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
    "its previous gate ({timestamp}), so a re-run can only repeat that result. Wanting a stronger claim "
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
            hashlib.sha256(body.encode(text_lines.UTF8, errors=text_lines.REPLACE)).hexdigest(),
            str(data),
        )
    )
    if key not in cadence.scripts:
        cadence.scripts[key] = script_judgment(path, body, data=data)
    return cadence.scripts[key]


def is_harness(path: str) -> bool:
    return bool(RE_HARNESS_NAME.search(path))


RE_ARGUMENT_HARNESS = re.compile(
    r"(?:^|[\s\"'=,])(?:[^\s\"']*[\\/])?" + HARNESS_NAMES + r"(?=[\s\"',]|$)", re.IGNORECASE
)
RE_PY_ARGV = re.compile(r"\b" + re.escape(SYS_ARGV) + r"\b", re.IGNORECASE)
RE_PS_ARGS = re.compile(re.escape(PS_ARGS) + r"\b", re.IGNORECASE)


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
RE_ONLY_BRANCH = re.compile(
    r"\b" + IF_WORD + r"\s*(?=" + re.escape(CONDITION_OPEN) + r"\s*" + re.escape(ONLY_PARAMETER) + r"\b)", re.IGNORECASE
)
RE_BLOCK_START = re.compile(r"\s*" + re.escape(BLOCK_OPEN))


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


def unverified_harness_selection(
    command: str, terms: list[str], edits: Iterable[Edit], *, cadence: Cadence
) -> messages.Text | None:
    call = script_call(command)
    if call is None:
        return messages.text(RUNS_NO_HARNESS)
    path = script_path(call)
    if not terms:
        return messages.text(SELECTS_NOTHING)
    harness = normalised_path(os.path.abspath(path))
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
    command: str, entries: list[str] | None, edits: list[Edit], since: float | None, *, cadence: Cadence
) -> messages.Text | None:
    if not entries:
        return messages.text(EMPTY_DELTA)
    for entry in entries:
        if entry.lower().startswith(PLANT_PREFIX):
            planted = entry[len(PLANT_PREFIX) :].strip()
            if not planted_by_script(command, planted, cadence=cadence):
                return messages.text(PLANT_NOT_WRITTEN, planted=planted)
            continue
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
WORD_SPACE = " "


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
        commands.append(WORD_SPACE.join([*pending, line]))
        pending = []
    rest = WORD_SPACE.join(pending).strip()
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
            return WORD_SPACE.join(condition), index
        step[IF_KEY] = WORD_SPACE.join(condition)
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
        if not off_trigger.search(WORD_SPACE.join(held for held in (step[STEP_JOB_IF], step[IF_KEY]) if held))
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
RE_ARGV_FRAMEWORK = re.compile(
    re.escape(python_args.MODULE_OPTION)
    + r"\s+"
    + plain_words.either((PYTEST, UNITTEST))
    + r"|['\"]"
    + re.escape(PYTEST)
    + r"['\"]\s*[,\]]",
    re.IGNORECASE,
)
RE_PACKAGE_NAMED = re.compile(r"(?<![\w-])" + re.escape(PACKAGE_NAME) + r"(?=[\\/.])")
RE_PY_PATH_MUTATION = re.compile(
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
RE_PY_FILE_LOAD = re.compile(r"\b" + plain_words.either(PY_FILE_LOADERS) + CALL_OPEN_SPACED, re.IGNORECASE)
RE_PY_IMPORTED = re.compile(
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


RE_TEST_MODULE = re.compile(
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


def script_abuse(command: str | None, workspace: str, *, cadence: Cadence) -> messages.Text | None:
    if not command:
        return None
    if writes_declaration(command):
        return protocol_reason(DECLARATION_COMMAND_REASON)
    blocking = RE_CLI_WAIT_COMMAND.match(command)
    if blocking:
        return messages.text(COMMAND_WAIT_REASON, call=blocking.group().strip())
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
            settle_seconds=SETTLE_PAUSE_SECONDS,
        )
    if writes_a_declaration(code, folder_from_arguments):
        return protocol_reason(DECLARATION_SCRIPT_REASON, script=os.path.basename(path))
    return None


RECENT_ACTIVITY_LIMIT = 400
SEARCH_PATH = "path"
SEARCH_PATTERN = "pattern"
RECENT_INPUT_KEYS = (
    claude_code_protocol.COMMAND,
    claude_code_protocol.FILE_PATH,
    claude_code_protocol.NOTEBOOK_PATH,
    SEARCH_PATH,
    SEARCH_PATTERN,
)
QUEUE_OPERATION = "queue-operation"
RECENT_RECORDS = "records"
RECENT_KIND = "recent activity"
RECENT_NEEDLES = (b'"' + claude_code_protocol.TYPE.encode("ascii") + b'"',)


def fold_recent_activity(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    if took_input(record):
        entry: dict[str, Any] = {claude_code_protocol.TYPE: QUEUE_OPERATION}
    else:
        blocks = [
            {
                claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
                claude_code_protocol.BLOCK_ID: block.get(claude_code_protocol.BLOCK_ID),
                BLOCK_NAME: block.get(BLOCK_NAME),
                BLOCK_INPUT: {
                    key: value for key, value in (block.get(BLOCK_INPUT) or {}).items() if key in RECENT_INPUT_KEYS
                },
            }
            for block in reversed(other_tool_uses(record, None))
        ]
        if not blocks:
            return state
        entry = {
            claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: blocks},
        }
    state[RECENT_RECORDS] = [*state[RECENT_RECORDS], entry][-RECENT_ACTIVITY_LIMIT:]
    return state


def recent_activity(transcript_path: str, *, cadence: Cadence) -> list[dict[str, Any]]:
    state = cadence.fold(
        transcript_path,
        RECENT_KIND,
        RECENT_NEEDLES,
        lambda: {RECENT_RECORDS: []},
        fold_recent_activity,
        (recent_activity, fold_recent_activity),
    )
    return list(reversed(state[RECENT_RECORDS]))


def poll_key(command: str) -> str:
    return re.sub(plain_words.WHITESPACE_RUN, WORD_SPACE, command).strip().lower()


def repeated_poll(
    command: str | None, transcript_path: str | None, tool_use_id: str | None = None, *, cadence: Cadence
) -> bool:
    if not command or not RE_STATUS_POLL.search(command) or not isinstance(transcript_path, str):
        return False
    wanted = poll_key(command)
    for record in recent_activity(transcript_path, cadence=cadence):
        if took_input(record):
            return False
        for block in other_tool_uses(record, tool_use_id):
            verdict = poll_verdict(block, wanted)
            if verdict is not None:
                return verdict
    return False


def took_input(record: dict[str, Any]) -> bool:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == QUEUE_OPERATION:
        return True
    if kind == claude_code_protocol.ATTACHMENT:
        return (record.get(claude_code_protocol.ATTACHMENT) or {}).get(claude_code_protocol.TYPE) in INPUT_ATTACHMENTS
    if kind != claude_code_protocol.USER:
        return False
    origin = json_fields.mapping(record, claude_code_protocol.ORIGIN)
    if (
        record.get(claude_code_protocol.IS_META) is True
        and origin.get(claude_code_protocol.ORIGIN_KIND) in NO_INPUT_ORIGINS
    ):
        return False
    content = (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
    blocks = content if isinstance(content, list) else [content]
    return any(
        not (isinstance(block, dict) and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT)
        for block in blocks
    )


def other_tool_uses(record: dict[str, Any], tool_use_id: str | None) -> list[dict[str, Any]]:
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.ASSISTANT:
        return []
    content = (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
    return [
        block
        for block in reversed(content if isinstance(content, list) else [])
        if isinstance(block, dict)
        and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE
        and block.get(claude_code_protocol.BLOCK_ID) != tool_use_id
    ]


def poll_verdict(block: dict[str, Any], wanted: str) -> bool | None:
    name = block.get(claude_code_protocol.TOOL_NAME_FIELD)
    if name in EDIT_TOOLS:
        return False
    if name != claude_code_protocol.POWERSHELL:
        return None
    earlier = json_fields.text(json_fields.mapping(block, BLOCK_INPUT), claude_code_protocol.COMMAND)
    if not earlier or not RE_STATUS_POLL.search(earlier):
        return False
    return True if poll_key(earlier) == wanted else None


def measuring_script(command: str | None, workspace: str | None = None, *, cadence: Cadence) -> bool:
    workspace = cadence.workspace if workspace is None else workspace
    path = called_script(command)
    if (
        not path
        or not cadence.files.is_file(path)
        or is_harness(path)
        or not uncommitted_in_repo(cadence.files.real_path(path), workspace, cadence=cadence)
    ):
        return False
    code = read_code(path, cadence=cadence)
    if code is None:
        return False
    return bool(RE_MEASURING_CALL.search(code)) and not RE_ACTING_CALL.search(code) and not RE_FILE_WRITE.search(code)


NAMED_PATH_KEYS = (claude_code_protocol.FILE_PATH, SEARCH_PATH, SEARCH_PATTERN)
SPACE = " "
ELLIPSIS = "..."
NEXT_ITEM_WIDTH = 160
DOUBLE_QUOTE = '"'
SINGLE_QUOTE = "'"


def named_paths(tool_input: Mapping[str, Any] | None) -> str:
    return SPACE.join(named for key in NAMED_PATH_KEYS if (named := json_fields.text(tool_input, key)))


def measuring_call(
    tool_name: str | None,
    tool_input: object,
    outputs: list[str],
    workspace: str | None = None,
    *,
    cadence: Cadence,
) -> bool:
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name in SHELL_TOOLS:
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


def poll_streak(
    records: Iterable[dict[str, Any]],
    outputs: list[str],
    tool_use_id: str | None = None,
    workspace: str | None = None,
    *,
    cadence: Cadence,
) -> int:
    count = NO_CALLS
    for record in records:
        if took_input(record):
            return count
        for block in other_tool_uses(record, tool_use_id):
            if not measuring_call(block.get(BLOCK_NAME), block.get(BLOCK_INPUT), outputs, workspace, cadence=cadence):
                return count
            count += ONE_CALL
    return count


def running_outputs(transcript_path: str, temp_root: str | None = None, *, cadence: Cadence) -> list[str]:
    cache_root = os.path.join(cadence.state_root if temp_root is None else temp_root, SCAN_CACHE_DIRECTORY)
    gates, _ = collect(
        session_files(transcript_path, cadence=cadence),
        lambda command: True,
        unfinished_only=True,
        cache_root=cache_root,
        cadence=cadence,
    )
    return [gate[OUTPUT_FILE] for gate in gates if gate.get(STATE) == BACKGROUND and gate.get(OUTPUT_FILE)]


def one_line_item(item: str) -> str:
    flat = SPACE.join(item.replace(DOUBLE_QUOTE, SINGLE_QUOTE).split())
    return flat if len(flat) <= NEXT_ITEM_WIDTH else flat[: NEXT_ITEM_WIDTH - len(ELLIPSIS)] + ELLIPSIS


def next_open_item(transcript_path: str, *, cadence: Cadence) -> str | None:
    try:
        parsed = read_work_product(work_product_path(transcript_path, cadence=cadence), cadence=cadence)
    except cadence.declarations.error:
        return None
    if parsed is None:
        return None
    repos, _ = parsed
    for entries in repos.values():
        for item, done, _ in entries:
            if not done:
                return one_line_item(str(item))
    return None


def in_turn_poll(
    tool_name: str,
    tool_input: dict[str, Any] | None,
    transcript_path: str | None,
    tool_use_id: str | None = None,
    workspace: str | None = None,
    temp_root: str | None = None,
    outputs: list[str] | None = None,
    *,
    cadence: Cadence,
) -> messages.Text | None:
    if not isinstance(transcript_path, str) or (tool_name not in SHELL_TOOLS and tool_name not in READ_TOOLS):
        return None
    if tool_name in READ_TOOLS and not RE_TASK_OUTPUT_PATH.search(named_paths(tool_input)):
        return None
    if tool_name in SHELL_TOOLS and not measuring_call(tool_name, tool_input, [], workspace, cadence=cadence):
        return None
    if outputs is None:
        with timed(SPAN_IN_TURN_POLL_RUNNING_OUTPUTS):
            outputs = running_outputs(transcript_path, temp_root, cadence=cadence)
    if not outputs or not measuring_call(tool_name, tool_input, outputs, workspace, cadence=cadence):
        return None
    with timed(SPAN_IN_TURN_POLL_STREAK):
        count = poll_streak(
            recent_activity(transcript_path, cadence=cadence), outputs, tool_use_id, workspace, cadence=cadence
        )
    if count < IN_TURN_POLL_LIMIT or asked_resource_sample(tool_name, tool_input, transcript_path, cadence=cadence):
        return None
    item = next_open_item(transcript_path, cadence=cadence)
    work = messages.text(IN_TURN_POLL_WORK, item=item) if item else IN_TURN_POLL_NO_WORK
    return messages.text(IN_TURN_POLL_REASON, count=count, work=work)


def asked_resource_sample(
    tool_name: str, tool_input: dict[str, Any] | None, transcript_path: str, *, cadence: Cadence
) -> bool:
    command = json_fields.text(tool_input, claude_code_protocol.COMMAND) if tool_name in SHELL_TOOLS else None
    if not command or not RE_RESOURCE_SAMPLE.match(command):
        return False
    texts = cadence.spoken.texts(transcript_path, None, False)
    return any(RE_MONITORING_ASK.search(text) for text in texts)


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
    return seconds <= SETTLE_PAUSE_SECONDS and bool(work)


RE_DECLARATION_NAME = re.compile(re.escape(claude_temp.WORK_PRODUCTS), re.IGNORECASE)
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
RE_FILE_WRITE = re.compile(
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
RE_COPY_ITEM = re.compile(r"^\s*" + re.escape(COPY_ITEM) + r"\b", re.IGNORECASE)
RE_COPY_DESTINATION = re.compile(re.escape(DESTINATION_OPTION) + r"\s+(\"[^\"]*\"|'[^']*'|\S+)", re.IGNORECASE)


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
RE_COPY_CALL = re.compile(re.escape(SHUTIL_COPY) + r"\w*\(|\b" + re.escape(COPY_ITEM) + r"\b", re.IGNORECASE)
RE_DESTINATION_PARAMETER = re.compile(re.escape(DESTINATION_OPTION) + r"\s+(?P<rest>.*)", re.IGNORECASE)
RE_ASSIGNED_NAME = re.compile(r"^\s*(?P<name>\$?[A-Za-z_][\w:]*)\s*=(?!=)(?P<value>.+)$")
PS_BOUND_PARAMETERS = "$PSBoundParameters"
PARAM_BLOCK = "param"
RE_ARGUMENT_READ = re.compile(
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
RE_NAME_TOKEN = re.compile(r"\$?[A-Za-z_][\w:]*")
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


RE_PATH_SEPARATOR = re.compile(r"[\\/]")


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


def resolved(path: str, *, cadence: Cadence) -> str:
    return cadence.resolved(path)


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


def slot_released(command: str | None, *, cadence: Cadence) -> bool:
    record = gate_record(command, cadence=cadence)
    return record is not None and record.get(VERDICT) == RUNNING and record.get(SLOTRELEASED) is True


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


def session_stem(transcript_path: str) -> str:
    absolute = os.path.abspath(transcript_path)
    parent = os.path.dirname(absolute)
    if os.path.basename(parent).lower() == claude_code_protocol.SUBAGENTS:
        return os.path.basename(os.path.dirname(parent))
    return path_parts.stem(absolute)


def work_products_directories(adapters: Adapters) -> list[str]:
    return [session_home.work_products_dir(claude_temp.account_root_of(adapters))]


def work_product_path(transcript_path: str, *, cadence: Cadence) -> str:
    return cadence.declarations.path(session_stem(transcript_path))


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
RE_PENDING_QUESTION = re.compile(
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


WORD_PAD = " "


def until_targets(until: object, item: str, items: list[str]) -> list[str]:
    if not isinstance(until, str):
        return []
    quoted = normalised_words(until)
    if len(quoted.split()) < UNTIL_MIN_WORDS:
        return []
    padded = WORD_PAD + quoted + WORD_PAD
    return [other for other in items if other != item and padded in WORD_PAD + normalised_words(other) + WORD_PAD]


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


def result_records(transcript: str, ids: Collection[str], *, cadence: Cadence) -> list[dict[str, Any]]:
    return cadence.results(transcript, ids)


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
NUL_TERMINATED = "-z"
PORCELAIN_V1 = "--porcelain=v1"
STATUS_ARGUMENTS = (
    git_args.CONFIG_OPTION,
    git_args.NO_FSMONITOR,
    git_args.CONFIG_OPTION,
    git_args.QUOTE_PATH_OFF,
    git_args.STATUS,
    NUL_TERMINATED,
    PORCELAIN_V1,
    git_args.NO_RENAMES,
    ALL_UNTRACKED,
)
EXISTS_OPTION = "-e"
REVISION_PATH_SEPARATOR = ":"


def checkout_key(checkout: str) -> str:
    return os.path.normcase(os.path.abspath(checkout))


def begin_decision(*, cadence: Cadence) -> None:
    cadence.readings.memo = {}


def end_decision(*, cadence: Cadence) -> None:
    cadence.readings.memo = None


def git_subcommand(arguments: list[str]) -> str | None:
    index = FIRST_INDEX
    while index < len(arguments) and arguments[index] == git_args.CONFIG_OPTION:
        index += OPTION_AND_VALUE
    return arguments[index] if index < len(arguments) else None


def uncommitted_paths(repo_root: str, *, cadence: Cadence) -> frozenset[str]:
    readings = cadence.readings.memo
    key = checkout_key(repo_root)
    if readings is not None and key in readings:
        kept: frozenset[str] = readings[key]
        return kept
    status = run_git(repo_root, list(STATUS_ARGUMENTS), cadence=cadence)
    printed = run_output.succeeded_output(status)
    paths = (
        frozenset(
            entry[git_args.STATUS_PATH_START :]
            for entry in printed.split(READING_SEPARATOR)
            if len(entry) > git_args.STATUS_PATH_START
        )
        if printed is not None
        else frozenset()
    )
    if readings is not None:
        readings[key] = paths
    return paths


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
    events = declaration_module().EVENTS_SUFFIX
    declaration_file = file_path[: -len(events)] if file_path.endswith(events) else file_path
    if not is_declaration_path(declaration_file, products()):
        return None
    return messages.text(DECLARATION_CLI_REASON, path=declaration_file)


def is_declaration_path(file_path: str, products: Iterable[str]) -> bool:
    folders = {os.path.normcase(os.path.normpath(directory)) for directory in products}
    target = os.path.normcase(os.path.normpath(file_path))
    return os.path.dirname(target) in folders and target.endswith(session_home.JSON_SUFFIX)


def operator_message_times(transcript_path: str, *, cadence: Cadence) -> list[float]:
    said, _, answered = cadence.spoken.timed(transcript_path)
    return sorted(at for at, _ in said + answered if at is not None)


def declaration_module() -> ModuleType:
    from harness.hooks import declaration

    return declaration


def declaration_view(path: str, *, cadence: Cadence) -> dict[str, Any]:
    return cadence.declarations.view(path) or {}


RE_QUESTION_ID_WORD = re.compile("^" + parking_lot_fields.QUESTION_LETTER + r"\d+$")
APPROVE = "approve"
APPROVE_WORDS = frozenset({APPROVE, APPROVED})
NOT = "not"
NEGATION_WORDS = frozenset({NOT, "no", "never", "don't", "dont", "didn't", "didnt"})
OPERATOR_QUOTE_MIN_WORDS = 3


def question_approval(words: Iterable[str]) -> bool:
    tokens = set(words)
    return (
        any(RE_QUESTION_ID_WORD.match(token) for token in tokens)
        and bool(tokens & APPROVE_WORDS)
        and not tokens & NEGATION_WORDS
    )


def operator_approved(approval: str, said: list[str]) -> bool:
    wanted = normalised_words(approval)
    if len(wanted.split()) >= OPERATOR_QUOTE_MIN_WORDS and any(wanted in normalised_words(text) for text in said):
        return True
    if not question_approval(wanted.split()):
        return False
    return any(
        question_approval(normalised_words(text).split())
        and WORD_PAD + wanted + WORD_PAD in WORD_PAD + normalised_words(text) + WORD_PAD
        for text in said
    )


RE_SENTENCE_END = re.compile(r"[.!?](?=\s|$)|\n")
RE_QUESTION_ID = re.compile(r"\b" + parking_lot_fields.QUESTION_LETTER + r"(\d+)\b", re.IGNORECASE)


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


PARKED_KIND = "parked-questions"
PARKED_ID = re.compile(
    "^(" + parking_lot_fields.QUESTION_LETTER + r"\d+)" + re.escape(QUESTION_SLUG_SEPARATOR), re.IGNORECASE
)
PARKED_PARTS = (parking_lot_fields.QUESTION, parking_lot_fields.RECOMMENDATION)
SHARED_RUN = 4
BARE_APPROVAL_WORDS = 3
SENTENCE_ASKS = messages.Message(
    "gate_cadence_check.SENTENCE_ASKS",
    "that sentence asks; quote a sentence that directs, or park the question",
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


def parked_question_texts(transcript_path: str | None, *, cadence: Cadence) -> dict[str, str]:
    if not isinstance(transcript_path, str) or not cadence.files.is_file(transcript_path):
        return {}
    return cadence.fold(
        transcript_path,
        PARKED_KIND,
        PARKED_QUESTION_NEEDLES,
        dict,
        parked_step,
        (parked_question_texts, parked_step, block_question_entries),
    )


def block_question_entries(block: dict[str, Any]) -> list[tuple[str, str]]:
    if (
        block.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_USE
        or block.get(BLOCK_NAME) != claude_code_protocol.ARTIFACT_DATA
    ):
        return []
    entries = (parked_entry(doc_id, data) for doc_id, data in question_sets(block.get(BLOCK_INPUT)))
    return [entry for entry in entries if entry]


def parked_step(found: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    for block in map(artifact_db_calls.translated_part, message_blocks(record)):
        found.update(block_question_entries(block))
    return found


def question_sets(given: object) -> list[tuple[Any, Any]]:
    given = given if isinstance(given, dict) else {}
    if (
        given.get(claude_code_protocol.ACTION) == claude_code_protocol.ARTIFACT_SET
        and given.get(claude_code_protocol.COLLECTION) == parking_lot_fields.QUESTIONS
    ):
        return [(given.get(claude_code_protocol.DOC_ID), given.get(claude_code_protocol.DOCUMENT_DATA))]
    writes = (
        given.get(claude_code_protocol.WRITES) or []
        if given.get(claude_code_protocol.ACTION) == claude_code_protocol.ARTIFACT_BATCH
        else []
    )
    return [
        (write.get(claude_code_protocol.DOC_ID), write.get(claude_code_protocol.DOCUMENT_DATA))
        for write in writes
        if isinstance(write, dict)
        and write.get(claude_code_protocol.WRITE_OP) == claude_code_protocol.ARTIFACT_SET
        and write.get(claude_code_protocol.COLLECTION) == parking_lot_fields.QUESTIONS
    ]


def parked_entry(doc_id: object, data: object) -> tuple[str, str] | None:
    match = PARKED_ID.match(doc_id) if isinstance(doc_id, str) else None
    if not match or not isinstance(data, dict):
        return None
    options = data.get(parking_lot_fields.OPTIONS)
    listed = options if isinstance(options, list) else []
    parts = [data.get(part) for part in PARKED_PARTS]
    return match.group(PARKED_NUMBER_GROUP).lower(), WORD_PAD.join(str(part) for part in [*parts, *listed] if part)


def shares_four_words(first: str, second: str) -> bool:
    words = normalised_words(first).split()
    other = WORD_PAD + normalised_words(second) + WORD_PAD
    return any(
        WORD_PAD + WORD_PAD.join(words[at : at + SHARED_RUN]) + WORD_PAD in other
        for at in range(len(words) - SHARED_RUN + INCLUSIVE_END)
    )


def directive_problem(item: str, approval: str, said: list[str], questions: dict[str, str]) -> messages.Text | None:
    wanted = normalised_words(approval)
    if question_approval(wanted.split()) and len(wanted.split()) <= BARE_APPROVAL_WORDS:
        return question_id_problem(wanted, item, questions)
    sentences = [
        sentence
        for text in said
        for sentence in operator_sentences(text)
        if wanted and WORD_PAD + wanted + WORD_PAD in WORD_PAD + normalised_words(sentence) + WORD_PAD
    ]
    if any(not sentence.rstrip().endswith(stop_tokens.QUESTION_MARK) for sentence in sentences):
        return None
    return messages.text(SENTENCE_ASKS) if sentences else messages.text(NO_SENTENCE)


def question_id_problem(wanted: str, item: str, questions: dict[str, str]) -> messages.Text | None:
    number = RE_QUESTION_ID.search(wanted)
    question = parking_lot_fields.QUESTION_LETTER + number.group(QUESTION_NUMBER_GROUP) if number else None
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


def workspace_checkouts(workspace: str, *, cadence: Cadence) -> list[tuple[str, str]]:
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


def session_repo_edits(transcript_path: str, workspace: str, *, cadence: Cadence) -> list[tuple[str, str]]:
    checkouts = workspace_checkouts(workspace, cadence=cadence)
    if not checkouts:
        return []
    edits: list[tuple[str, str]] = []
    for file_path in session_file_edits(transcript_path, cadence=cadence):
        absolute = os.path.normcase(os.path.abspath(file_path))
        for checkout, repo in checkouts:
            if absolute.startswith(checkout + os.sep):
                edits.append((repo, file_path))
                break
    return edits


TOOL_USE_NEEDLE = f'"{claude_code_protocol.TOOL_USE}"'.encode("ascii")
REPO_WRITE_NEEDLES = tuple((TOOL_USE_NEEDLE, f'"{name}"'.encode("ascii")) for name in REPO_WRITE_TOOLS)
LANDED_KIND = "landed calls"
KIND_SEPARATOR = "\0"
LANDED_CALLS = "calls"
FAILED_CALLS = "failed"


def landed_tool_calls[T](
    transcript_path: str,
    needles: tuple[tuple[bytes, bytes], ...],
    pick: Callable[[dict[str, Any], dict[str, Any]], T | None],
    *,
    cadence: Cadence,
) -> dict[str, T]:
    calls: dict[str, Any] = {}
    failed: set[str] = set()
    kind = LANDED_KIND + KIND_SEPARATOR + pick.__qualname__ + KIND_SEPARATOR + repr(needles)

    def step(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
        timed = call_record(state, record)
        for block in unlanded_blocks(state, timed):
            fold_call_block(state, block, timed, pick)
        return state

    for transcript in session_files(transcript_path, cadence=cadence):
        state = cadence.fold(
            transcript,
            kind,
            (*needles, *FAILED_RESULT_NEEDLES, *REQUEST_NEEDLES),
            lambda: {LANDED_CALLS: {}, FAILED_CALLS: {}},
            step,
            (landed_tool_calls, pick, call_record, unlanded_blocks),
        )
        calls.update(state[LANDED_CALLS])
        failed.update(state[FAILED_CALLS])
    return {tool_id: picked for tool_id, picked in calls.items() if tool_id not in failed}


def fold_call_block[T](
    state: dict[str, Any],
    block: dict[str, Any],
    record: dict[str, Any],
    pick: Callable[[dict[str, Any], dict[str, Any]], T | None],
) -> None:
    kind = block.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.TOOL_USE and isinstance(block.get(claude_code_protocol.BLOCK_ID), str):
        picked = pick(block, record)
        if picked is not None:
            state[LANDED_CALLS][block[claude_code_protocol.BLOCK_ID]] = picked
    elif kind == claude_code_protocol.TOOL_RESULT and isinstance(block.get(claude_code_protocol.TOOL_USE_ID), str):
        said = result_text(block)
        if block.get(claude_code_protocol.IS_ERROR) or (said is not None and TOOL_USE_REJECTED in said):
            state[FAILED_CALLS][block[claude_code_protocol.TOOL_USE_ID]] = True


FAILED_RESULT_NEEDLES = (
    (TOOL_USE_ID_KEY, b'"is_error":true'),
    (TOOL_USE_ID_KEY, b'"is_error": true'),
    (TOOL_USE_ID_KEY, TOOL_USE_REJECTED.encode(text_lines.UTF8)),
)
REQUEST_NEEDLES = ((transcript_scan.REQUEST_NEEDLE.encode(text_lines.UTF8),),)


def call_record(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.API_REQUEST:
        if record.get(claude_code_protocol.QUERY_SOURCE) == claude_code_protocol.MAIN_THREAD_QUERY:
            state[transcript_scan.REQUEST_AT] = record.get(claude_code_protocol.TIMESTAMP)
        return record
    if kind != claude_code_protocol.API_REQUEST_BLOB or claude_code_protocol.TIMESTAMP in record:
        return record
    return {**record, claude_code_protocol.TIMESTAMP: state.get(transcript_scan.REQUEST_AT)}


def unlanded_blocks(state: dict[str, Any], record: dict[str, Any]) -> list[dict[str, Any]]:
    blocks = message_blocks(record)
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.API_REQUEST_BLOB:
        return blocks
    return [block for block in blocks if block.get(claude_code_protocol.BLOCK_ID) not in state[LANDED_CALLS]]


def repo_write_target(block: dict[str, Any], record: dict[str, Any]) -> str | None:
    if block.get(BLOCK_NAME) not in REPO_WRITE_TOOLS:
        return None
    tool_input = json_fields.mapping(block, BLOCK_INPUT)
    file_path = tool_input.get(claude_code_protocol.FILE_PATH) or tool_input.get(claude_code_protocol.NOTEBOOK_PATH)
    return file_path if isinstance(file_path, str) and file_path.strip() else None


def session_file_edits(transcript_path: str, *, cadence: Cadence) -> list[str]:
    return list(landed_tool_calls(transcript_path, REPO_WRITE_NEEDLES, repo_write_target, cadence=cadence).values())


def session_file_edit_times(transcript_path: str, *, cadence: Cadence) -> dict[str, float]:
    def timed(block: dict[str, Any], record: dict[str, Any]) -> tuple[str, float] | None:
        file_path = repo_write_target(block, record)
        at = record_time(record) if isinstance(record, dict) else None
        return (file_path, at) if file_path is not None and at is not None else None

    latest: dict[str, float] = {}
    for file_path, at in landed_tool_calls(transcript_path, REPO_WRITE_NEEDLES, timed, cadence=cadence).values():
        key = os.path.normcase(os.path.abspath(file_path))
        latest[key] = max(at, latest.get(key, at))
    return latest


COMMAND_TOOLS = (claude_code_protocol.POWERSHELL, claude_code_protocol.BASH)
COMMAND_NEEDLES = tuple((TOOL_USE_NEEDLE, f'"{name}"'.encode("ascii")) for name in COMMAND_TOOLS)
GIT_CHANGING_VERBS = ("apply", "checkout", "restore", "merge", "pull", "reset", "am", "cherry-pick", "revert", "stash")
NPM_CHANGING_VERBS = ("ci", "install", "i", "update", "uninstall")
DRY_RUN_OPTIONS = ("--check", "--dry-run", "--stat", "--numstat", "--summary", "-n")
QUOTED_GROUP = "quoted"
REST_GROUP = "rest"
CHANGED_PATH = r"(?:\"(?P<" + QUOTED_GROUP + r">[^\"]+)\"|(?P<" + BARE_GROUP + r">\S+))"
RE_GIT_CHANGING = re.compile(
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
RE_NPM_CHANGING = re.compile(
    r"\b"
    + re.escape(transcript_scan.NPM)
    + OPTIONAL_CMD
    + r"\s+"
    + plain_words.either(NPM_CHANGING_VERBS)
    + r"\b[^\r\n]*?"
    + re.escape(transcript_scan.PREFIX_OPTION)
    + r"\s+"
    + CHANGED_PATH,
    re.IGNORECASE,
)
RE_DRY_RUN = re.compile(r"(?<![\w-])" + plain_words.either(DRY_RUN_OPTIONS) + r"\b", re.IGNORECASE)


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


def session_command_checkouts(transcript_path: str, workspace: str, *, cadence: Cadence) -> set[str]:
    checkouts = workspace_checkouts(workspace, cadence=cadence)
    if not checkouts:
        return set()

    def changed_checkout(block: dict[str, Any], record: dict[str, Any]) -> str | None:
        if block.get(BLOCK_NAME) not in COMMAND_TOOLS:
            return None
        tool_input = json_fields.mapping(block, BLOCK_INPUT)
        return command_changed_checkout(json_fields.text(tool_input, claude_code_protocol.COMMAND))

    found = set()
    for target in landed_tool_calls(transcript_path, COMMAND_NEEDLES, changed_checkout, cadence=cadence).values():
        absolute = os.path.normcase(os.path.abspath(target))
        for checkout, _ in checkouts:
            if absolute == checkout or absolute.startswith(checkout + os.sep):
                found.add(checkout)
    return found


RUFF_NEEDLES = ((TOOL_USE_NEEDLE, transcript_scan.RUFF.encode("ascii")),)
GATE_MANIFEST = "gate.steps.psd1"
MANIFEST_QUOTE = "['\"]"
RE_MANIFEST_RUFF = re.compile(
    MANIFEST_QUOTE
    + re.escape(python_args.MODULE_OPTION)
    + MANIFEST_QUOTE
    + r"\s*,\s*"
    + MANIFEST_QUOTE
    + re.escape(transcript_scan.RUFF)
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
VERDICT_LOG_FOLDER = "gate-verdicts"
VERDICT_LOG_SUFFIX = ".jsonl"
LOGGED_CHECKOUT = "checkout"
OBSERVED_VERDICTS = (PASSED, gate_status.VERDICT_FAILED)
REDS_BEFORE_BRAKE = 2
READ_NEEDLES = ((TOOL_USE_NEEDLE, f'"{claude_code_protocol.READ}"'.encode("ascii")),)
DIFF_NEEDLES = ((TOOL_USE_NEEDLE, DIFF.encode("ascii")),)
PERSISTED_NEEDLES = ((TOOL_USE_ID_KEY, claude_code_protocol.PERSISTED_OPEN.encode("ascii")),)
DIFF_KIND = "diff reads"
PATHSPEC_SEPARATOR = "--"
OPTION_VALUE_MARK = "="
DIFF_SUMMARY_OPTIONS = (
    "--stat",
    "--numstat",
    "--shortstat",
    "--dirstat",
    "--name-only",
    "--name-status",
    "--summary",
    "--quiet",
    "--exit-code",
)
RE_DIFF_TOKEN = re.compile(r'"[^"]*"|\S+')
RE_GIT_DIFF = re.compile(
    r"\b"
    + re.escape(git_args.GIT)
    + OPTIONAL_EXE
    + r"\s+"
    + re.escape(GIT_DIRECTORY_OPTION)
    + r"\s+"
    + CHANGED_PATH
    + r"\s+"
    + re.escape(DIFF)
    + r"(?![\w-])(?P<"
    + REST_GROUP
    + r">[^\r\n]*)",
    re.IGNORECASE,
)
UNTRACKED_ARGUMENTS = (LS_FILES, "--others", "--exclude-standard", NUL_TERMINATED)
LS_TREE = "ls-tree"
RECURSIVE = "-r"
TREE_ENTRY_SEPARATOR = "\t"
TREE_META_SEPARATOR = " "
BRAKE_REASON = messages.Message(
    "gate_cadence_check.BRAKE_REASON",
    " (PRETOOLUSE-HOOK.md): this session's last {reds} gates of {checkout} each ended FAILED, the newest at {at}. "
    "Before another launch, read each file the gate covers that changed since that red's tree: a git -C diff of the "
    "checkout whose output was shown whole, not saved to a file (name paths after -- to read it in parts), for each "
    'tracked file, and a Read of each untracked one. A diff against that red\'s tree, git -C "{checkout}" diff '
    "{tree} -- <path>, shows only what changed since it, so it fits whole where a diff of the file's every "
    "uncommitted change would be saved to a file. Not read since: {files}.",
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


def ruff_run(block: dict[str, Any], record: dict[str, Any]) -> tuple[str, list[str], float] | None:
    if block.get(BLOCK_NAME) not in COMMAND_TOOLS:
        return None
    command = json_fields.text(json_fields.mapping(block, BLOCK_INPUT), claude_code_protocol.COMMAND)
    kind = transcript_scan.ruff_run_kind(command) if command else None
    at = record_time(record)
    targets = [target for target in transcript_scan.editing_targets(command) if target] if command else []
    if kind is None or at is None or not targets:
        return None
    return kind, targets, at


def ruffed(path: str, edited_at: float, kind: str, runs: Sequence[Sequence[Any]], *, cadence: Cadence) -> bool:
    return any(
        run_kind == kind and at >= edited_at and any(is_under(path, target, cadence=cadence) for target in targets)
        for run_kind, targets, at in runs
    )


def unruffed_files(checkout: str, transcript_path: str, *, cadence: Cadence) -> list[str]:
    dirty = {checkout_file(checkout, relative) for relative in uncommitted_paths(checkout, cadence=cadence)}
    edited = {
        path: at
        for path, at in session_file_edit_times(transcript_path, cadence=cadence).items()
        if path.endswith(workspace_names.PYTHON_SUFFIX) and path in dirty
    }
    if not edited:
        return []
    runs = list(landed_tool_calls(transcript_path, RUFF_NEEDLES, ruff_run, cadence=cadence).values())
    return sorted(
        path
        for path, at in edited.items()
        if not all(ruffed(path, at, kind, runs, cadence=cadence) for kind in RUFF_STEPS)
    )


def ruff_refusal(command: str, transcript_path: str, workspace: str, *, cadence: Cadence) -> Decision | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None:
        return None
    _, checkout = found
    if not manifest_runs_ruff(checkout, cadence=cadence):
        return None
    unruffed = unruffed_files(checkout, transcript_path, cadence=cadence)
    if not unruffed:
        return None
    return DENY, protocol_reason(UNRUFFED_REASON, checkout=checkout, files=listed_files(unruffed, checkout))


def verdict_log(transcript_path: str, *, cadence: Cadence) -> str:
    session = path_parts.stem(transcript_path)
    return os.path.join(cadence.state_root, VERDICT_LOG_FOLDER, safe_names.safe_name(session) + VERDICT_LOG_SUFFIX)


def logged_entry(line: str) -> dict[str, Any] | None:
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    return entry if isinstance(entry, dict) else None


def logged_verdicts(log: str, *, cadence: Cadence) -> list[dict[str, Any]]:
    text = read_text(log, cadence=cadence) if cadence.files.is_file(log) else None
    lines = text.splitlines() if text is not None else []
    return [entry for entry in map(logged_entry, lines) if entry is not None]


def observed_entry(record: object, key: str, session: str, entries: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    if (
        not isinstance(record, dict)
        or record.get(gate_status.SESSION) != session
        or record.get(VERDICT) not in OBSERVED_VERDICTS
    ):
        return None
    started = record.get(STARTED_AT)
    if any(entry.get(STARTED_AT) == started for entry in entries):
        return None
    return {
        LOGGED_CHECKOUT: key,
        STARTED_AT: started,
        COMPLETED_AT: record.get(COMPLETED_AT),
        VERDICT: record[VERDICT],
        gate_status.FIELD_TREE: record.get(gate_status.FIELD_TREE),
    }


def log_verdict(log: str, entry: dict[str, Any], *, cadence: Cadence) -> None:
    try:
        cadence.files.make_dirs(os.path.dirname(log))
        cadence.files.append_text(log, json.dumps(entry) + text_lines.LINE_END)
    except OSError as hook_error:
        cadence.record(hook_error)


def observed_reds(repo: str, checkout: str, transcript_path: str, *, cadence: Cadence) -> list[dict[str, Any]]:
    log = verdict_log(transcript_path, cadence=cadence)
    key = checkout_key(checkout)
    entries = [entry for entry in logged_verdicts(log, cadence=cadence) if entry.get(LOGGED_CHECKOUT) == key]
    session = path_parts.stem(transcript_path)
    fresh = observed_entry(cadence.records.read(repo, checkout), key, session, entries)
    if fresh is not None:
        log_verdict(log, fresh, cadence=cadence)
        entries.append(fresh)
    reds: list[dict[str, Any]] = []
    for entry in sorted(entries, key=lambda logged: str(logged.get(STARTED_AT)), reverse=True):
        if entry.get(VERDICT) != gate_status.VERDICT_FAILED:
            break
        reds.append(entry)
    return reds


def timed_read(block: dict[str, Any], record: dict[str, Any]) -> tuple[str, float] | None:
    if block.get(BLOCK_NAME) != claude_code_protocol.READ:
        return None
    file_path = json_fields.text(json_fields.mapping(block, BLOCK_INPUT), claude_code_protocol.FILE_PATH)
    at = record_time(record)
    return (os.path.normcase(os.path.abspath(file_path)), at) if file_path and at is not None else None


def diff_read(block: dict[str, Any], record: dict[str, Any]) -> tuple[str, list[str], float] | None:
    if block.get(BLOCK_NAME) not in COMMAND_TOOLS:
        return None
    command = json_fields.text(json_fields.mapping(block, BLOCK_INPUT), claude_code_protocol.COMMAND)
    match = RE_GIT_DIFF.search(command) if command else None
    at = record_time(record)
    if match is None or at is None:
        return None
    tokens = [token.strip(PATH_QUOTE) for token in RE_DIFF_TOKEN.findall(match.group(REST_GROUP))]
    if any(plain_words.before(token, OPTION_VALUE_MARK) in DIFF_SUMMARY_OPTIONS for token in tokens):
        return None
    paths = tokens[tokens.index(PATHSPEC_SEPARATOR) + ONE_TOKEN :] if PATHSPEC_SEPARATOR in tokens else []
    return match.group(QUOTED_GROUP) or match.group(BARE_GROUP), paths, at


def fold_diff_block(state: dict[str, Any], block: dict[str, Any], record: dict[str, Any]) -> None:
    fold_call_block(state, block, record, diff_read)
    call = block.get(claude_code_protocol.TOOL_USE_ID)
    if block.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_RESULT or not isinstance(call, str):
        return
    said = result_text(block)
    if said is not None and claude_code_protocol.PERSISTED_OPEN in said:
        state[FAILED_CALLS][call] = True


def diff_reads(transcript_path: str, *, cadence: Cadence) -> list[Sequence[Any]]:
    def step(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
        timed = call_record(state, record)
        for block in unlanded_blocks(state, timed):
            fold_diff_block(state, block, timed)
        return state

    found: list[Sequence[Any]] = []
    for transcript in session_files(transcript_path, cadence=cadence):
        state = cadence.fold(
            transcript,
            DIFF_KIND,
            (*DIFF_NEEDLES, *FAILED_RESULT_NEEDLES, *PERSISTED_NEEDLES, *REQUEST_NEEDLES),
            lambda: {LANDED_CALLS: {}, FAILED_CALLS: {}},
            step,
            (diff_reads, diff_read, fold_diff_block, call_record, unlanded_blocks),
        )
        found.extend(read for call, read in state[LANDED_CALLS].items() if call not in state[FAILED_CALLS])
    return found


def untracked_files(checkout: str, *, cadence: Cadence) -> set[str]:
    printed = run_output.succeeded_output(run_git(checkout, UNTRACKED_ARGUMENTS, cadence=cadence))
    listed = printed.split(READING_SEPARATOR) if printed is not None else []
    return {checkout_file(checkout, relative) for relative in listed if relative}


def diffed(path: str, checkout: str, diffs: Sequence[Sequence[Any]], *, cadence: Cadence) -> bool:
    return any(
        same_path(target, checkout, cadence=cadence)
        and (not paths or any(is_under(path, checkout_file(checkout, named), cadence=cadence) for named in paths))
        for target, paths, _ in diffs
    )


def gate_covered(relative: str, *, cadence: Cadence) -> bool:
    try:
        return cadence.records.covered(relative)
    except (OSError, ValueError) as hook_error:
        cadence.record(hook_error)
        return True


def red_tree_blobs(checkout: str, tree: str, *, cadence: Cadence) -> dict[str, str] | None:
    listed = run_git(checkout, [LS_TREE, RECURSIVE, NUL_TERMINATED, tree], cadence=cadence)
    printed = run_output.succeeded_output(listed)
    if printed is None:
        return None
    blobs: dict[str, str] = {}
    for entry in printed.split(READING_SEPARATOR):
        meta, separated, name = entry.partition(TREE_ENTRY_SEPARATOR)
        if separated:
            _, _, blob = meta.rpartition(TREE_META_SEPARATOR)
            blobs[name] = blob
    return blobs


def working_blobs(checkout: str, names: Sequence[str], *, cadence: Cadence) -> dict[str, str] | None:
    present = [name for name in names if cadence.files.is_file(os.path.join(checkout, name))]
    if not present:
        return {}
    hashed = run_git(checkout, [git_args.HASH_OBJECT, PATHSPEC_SEPARATOR, *present], cadence=cadence)
    printed = run_output.output_lines(hashed) if hashed.returncode == exit_codes.SUCCEEDED else []
    return dict(zip(present, printed, strict=True)) if len(printed) == len(present) else None


def changed_since_red(checkout: str, names: Sequence[str], tree: str | None, *, cadence: Cadence) -> list[str]:
    blobs = red_tree_blobs(checkout, tree, cadence=cadence) if tree else None
    hashes = working_blobs(checkout, names, cadence=cadence) if blobs is not None else None
    if blobs is None or hashes is None:
        return list(names)
    return [name for name in names if hashes.get(name) != blobs.get(name)]


def unread_changes(
    checkout: str, transcript_path: str, since: float, tree: str | None, *, cadence: Cadence
) -> list[str]:
    untracked = untracked_files(checkout, cadence=cadence)
    covered = sorted(
        relative for relative in uncommitted_paths(checkout, cadence=cadence) if gate_covered(relative, cadence=cadence)
    )
    changed = {
        checkout_file(checkout, relative) for relative in changed_since_red(checkout, covered, tree, cadence=cadence)
    }
    read_calls = landed_tool_calls(transcript_path, READ_NEEDLES, timed_read, cadence=cadence).values()
    reads = {path for path, at in read_calls if at > since}
    diffs = [(target, paths, at) for target, paths, at in diff_reads(transcript_path, cadence=cadence) if at > since]
    return sorted(
        path
        for path in changed
        if not (path in reads if path in untracked else diffed(path, checkout, diffs, cadence=cadence))
    )


def brake_refusal(command: str, transcript_path: str, workspace: str, *, cadence: Cadence) -> Decision | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None:
        return None
    repo, checkout = found
    reds = observed_reds(repo, checkout, transcript_path, cadence=cadence)
    newest = next(iter(reds)) if len(reds) >= REDS_BEFORE_BRAKE else None
    since = parse_timestamp(newest.get(COMPLETED_AT)) if newest is not None else None
    if newest is None or since is None:
        return None
    tree = newest.get(gate_status.FIELD_TREE)
    unread = unread_changes(checkout, transcript_path, since, tree if isinstance(tree, str) else None, cadence=cadence)
    if not unread:
        return None
    return DENY, protocol_reason(
        BRAKE_REASON,
        reds=len(reds),
        checkout=checkout,
        at=newest.get(COMPLETED_AT),
        tree=tree if isinstance(tree, str) and tree else git_args.HEAD,
        files=listed_files(unread, checkout),
    )


def work_product_problem(
    transcript_path: str,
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
    path = work_product_path(transcript_path, cadence=cadence)
    first_repo = next(iter(repos), None) if repos else None
    named = first_repo if first_repo is not None else messages.text(EACH_REPO)
    missing = protocol_reason(WORK_PRODUCT_MISSING_REASON, repo=named, path=path)
    whose = first_repo if first_repo is not None else THIS_SESSION
    try:
        parsed = read_work_product(path, cadence=cadence)
    except cadence.declarations.error as error:
        return whose, messages.joined(SPACE, [missing, messages.Text(str(error))])
    if parsed is None:
        return whose, missing
    declared, _ = parsed
    judge = DeclarationJudge(path, allow_pending_approval, cadence)
    judged = repos if repos is not None else sorted(declared)
    unattached = declaration_module().ASK_REPO
    if include_unattached and declared.get(unattached) and unattached not in judged:
        judged = [*judged, unattached]
    if not judged:
        return empty_declaration_problem(transcript_path, workspace, path, cadence=cadence)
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
    transcript_path: str, workspace: str, path: str, *, cadence: Cadence
) -> tuple[str, messages.Text] | None:
    edited = session_repo_edits(transcript_path, workspace, cadence=cadence)
    names = dict(workspace_checkouts(workspace, cadence=cadence))
    edited += [
        (names[checkout], checkout)
        for checkout in sorted(session_command_checkouts(transcript_path, workspace, cadence=cadence))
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


def is_probe_command(command: object) -> bool:
    return (
        isinstance(command, str)
        and bool(RE_GATE_PS1.search(command))
        and bool(RE_PROBE_ARGUMENT.search(command) or RE_PROBE_ONLY_ARGUMENT.search(command))
    )


def live_peer_gate(
    transcript_path: str,
    now: float | None = None,
    temp_root: str | None = None,
    classifier: Classifier | None = None,
    *,
    cadence: Cadence,
) -> tuple[str, str] | None:
    now = time.time() if now is None else now
    temp_root = cadence.state_root if temp_root is None else temp_root
    classifier = functools.partial(classify, cadence=cadence) if classifier is None else classifier
    cache_root = os.path.join(temp_root, SCAN_CACHE_DIRECTORY)
    own_ids = set()
    if isinstance(transcript_path, str) and cadence.files.is_file(transcript_path):
        for path in session_files(transcript_path, cadence=cadence):
            own_ids.update(scanned(path, cache_root, cadence=cadence)[transcript_scan.GATES])
    for path in peer_files(transcript_path, now, cadence=cadence):
        peer_gates, _ = collect([path], classifier, unfinished_only=True, cache_root=cache_root, cadence=cadence)
        live = [
            gate
            for gate in peer_gates
            if gate[claude_code_protocol.BLOCK_ID] not in own_ids
            and not is_probe_command(gate.get(claude_code_protocol.COMMAND))
            and is_live(gate, now, session_temp_dir(path, temp_root), cadence=cadence)
            and not slot_released(gate.get(claude_code_protocol.COMMAND), cadence=cadence)
        ]
        if live:
            return next(reversed(live))[claude_code_protocol.COMMAND], path
    return None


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
RE_QUOTED_ARGUMENT = re.compile(r"'[^']*'|\"[^\"]*\"")
RE_NAMED_PARAMETER = re.compile(rf"(?:^|\s){re.escape(PARAMETER_DASH)}(?P<{NAME_GROUP}>[A-Za-z]\w*)")
PARAM_KEYWORD = "param"
PARAMETER_SIGIL = "$"
RE_PARAM_KEYWORD = re.compile(rf"\b{PARAM_KEYWORD}\s*{re.escape(OPEN_PAREN)}", re.IGNORECASE)
RE_PARAMETER_VARIABLE = re.compile(rf"{re.escape(PARAMETER_SIGIL)}(?P<{NAME_GROUP}>\w+)")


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
    arguments = RE_QUOTED_ARGUMENT.sub(SPACE, command[call.end() :])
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
RE_PROBE_ONLY_ARGUMENT = re.compile(r"\s" + re.escape(ONLY_OPTION) + OPTION_VALUE, re.IGNORECASE)


RE_ADJACENT_LITERAL_BREAK = re.compile(r"([\"'])[ \t]*\r?\n[ \t]*\1")

ONLY_PROBE_REASON = messages.Message(
    "gate_cadence_check.ONLY_PROBE_REASON",
    " (PRETOOLUSE-HOOK.md): this probe cannot be verified: "
    '{problem}. A probe runs one test definition and holds no gate slot: pwsh -File "<checkout>\\gate.ps1" -Only '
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


def unverified_file_probe(test: str, checkout: str, edits: Iterable[Edit], *, cadence: Cadence) -> messages.Text | None:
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
    transcript_path: str | None,
    tool_use_id: str | None,
    now: float,
    temp_root: str,
    classifier: Classifier,
    slot_directory: str | None = None,
    *,
    cadence: Cadence,
) -> Decision:
    if not isinstance(transcript_path, str) or not cadence.files.is_file(transcript_path):
        return ASK, protocol_reason(ONLY_PROBE_REASON, problem=TRANSCRIPT_UNREADABLE)
    with timed(SPAN_PROBE_CLEAN_CHECKOUT):
        clean = clean_checkout(command, workspace, cadence=cadence)
    if clean:
        return DENY, protocol_reason(CLEAN_PROBE_REASON, checkout=clean, cli=cadence.records.cli())
    cache_root = os.path.join(temp_root, SCAN_CACHE_DIRECTORY)
    with timed(SPAN_PROBE_COLLECT):
        own_gates, own_edits = collect(
            session_files(transcript_path, cadence=cadence),
            classifier,
            unfinished_only=True,
            cache_root=cache_root,
            cadence=cadence,
        )
    checkout = gated_checkout(command, workspace, cadence=cadence)
    if checkout is None:
        return DENY, protocol_reason(ONLY_PROBE_REASON, problem=NO_CHECKED_IN_GATE)
    with timed(SPAN_PROBE_FILE):
        problem = unverified_file_probe(test, checkout, own_edits, cadence=cadence)
    if problem:
        return DENY, protocol_reason(ONLY_PROBE_REASON, problem=problem)
    with timed(SPAN_PROBE_CALL_ID):
        current = current_call_id(own_gates, command, tool_use_id)
    with timed(SPAN_PROBE_MACHINE_BUSY):
        busy = machine_busy(
            gates_freezing_checkout(
                [gate for gate in own_gates if gate[claude_code_protocol.BLOCK_ID] != current],
                checkout,
                workspace,
                cadence=cadence,
            ),
            transcript_path,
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
        for gated in [gated_checkout(gate.get(claude_code_protocol.COMMAND), workspace, cadence=cadence)]
        if gated is None or same_path(gated, checkout, cadence=cadence)
    ]


def gate_status_module() -> ModuleType:
    from harness.shared import gate_status

    return gate_status


@dataclasses.dataclass(frozen=True)
class RecordReads:
    leftover: Callable[[str], bool]
    pushed: Callable[[str], bool]
    read: Callable[[str, str], object]
    green: Callable[[str, str, str], dict[str, Any] | None]
    cli: Callable[[], str]
    covered: Callable[[str], bool]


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
        covered=lambda name: bool(gate_status_module().fingerprinted(name, statuses=adapters)),
    )


RECORD_STATE = "state"
RECORD_REPO = "repo"
RECORD_COMPLETED_AT = "completed_at"


def clean_checkout(command: str | None, workspace: str, *, cadence: Cadence) -> str | None:
    checkout = gated_checkout(command, workspace, cadence=cadence)
    if checkout is None:
        return None
    listed = run_git(checkout, CHANGED_FILE_ARGUMENTS, cadence=cadence)
    if listed.returncode != exit_codes.SUCCEEDED:
        return None
    pending = [
        line
        for line in run_output.output_lines(listed)
        if not cadence.records.leftover(line[git_args.STATUS_PATH_START :].strip(PATH_QUOTE))
    ]
    return None if pending else checkout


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
        done = run_git(checkout, [LOG, LAST_COMMIT, FORMAT_H_CI, ref], cadence=cadence)
        line = run_output.succeeded_stripped(done)
        if line is not None and SPACE in line:
            sha, _, committed = line.partition(SPACE)
            return sha, parse_timestamp(committed), committed
    return None


def landed(checkout: str, head: str, *, cadence: Cadence) -> bool:
    listed = run_git(checkout, CHANGED_FILE_ARGUMENTS, cadence=cadence)
    if listed.returncode != exit_codes.SUCCEEDED:
        return True
    if any(
        not cadence.records.leftover(line[git_args.STATUS_PATH_START :].strip(PATH_QUOTE))
        for line in run_output.output_lines(listed)
    ):
        return False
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


GATES_DOC_UNREAD_REASON = messages.Message(
    "gate_cadence_check.GATES_DOC_UNREAD_REASON",
    ": this session has not read {doc} in full since its last compaction. Every gate and "
    "probe runs under its rules (the slot and queue, the work-product declaration, dropped and corrected items, "
    "approvals), and a gate launched without them is trial and error against these refusals. Read the whole file "
    "(no limit and no offset, or ranges that cover it end to end), then retry this command.",
)


def agents_doc_gate_module() -> ModuleType:
    from harness.hooks import agents_doc_check

    return agents_doc_check


def gates_doc_paths(workspace: str, *, cadence: Cadence) -> list[str]:
    named = cadence.environ.get(env_names.HARNESS_GATE_PROTOCOL_DOC)
    if not named:
        return []
    found = session_home.workspace_path(named, workspace)
    return [os.path.normpath(found)] if found and cadence.files.is_file(found) else []


def gates_doc_unread(transcript_path: str | None, docs: list[str], *, cadence: Cadence) -> messages.Text | None:
    if not docs or not isinstance(transcript_path, str) or not cadence.files.is_file(transcript_path):
        return None
    if any(cadence.full_read(transcript_path, doc) for doc in docs):
        return None
    return protocol_reason(GATES_DOC_UNREAD_REASON, doc=next(iter(docs)))


def live_full_read(transcript_path: str, doc: str, *, adapters: Adapters) -> bool:
    reader = agents_doc_gate_module()
    return bool(reader.has_full_read(transcript_path, doc, reader.process_reads(adapters)))


def file_age(path: str, now: float, *, cadence: Cadence) -> float | None:
    try:
        return now - cadence.files.modified(path)
    except OSError:
        return None


CLASSIFIED_KEY = "classified"
CLASSIFIERS_KEPT = 8


CODE_ATTRIBUTE = "__code__"


def classifier_digest(classifier: Classifier, own_digest: str) -> str:
    from harness.hooks import transcript_fold

    code = getattr(transcript_fold.unwrapped(classifier), CODE_ATTRIBUTE, None)
    body = (
        code.co_code + repr(code.co_consts).encode(text_lines.UTF8)
        if code is not None
        else repr(classifier).encode(text_lines.UTF8)
    )
    return hashlib.sha256(own_digest.encode(text_lines.UTF8) + body).hexdigest()


class ClassifiedCalls:
    def __init__(self, scans: dict[str, dict[str, Any]], classifier: Classifier, cadence: Cadence) -> None:
        self.scans, self.classifier = scans, classifier
        self.cadence = cadence
        self.by = classifier_digest(classifier, self.cadence.own_digest)
        self.changed: set[str] = set()

    def verdicts(self, path: str) -> dict[str, bool]:
        held = self.scans[path].get(CLASSIFIED_KEY)
        if not isinstance(held, dict):
            held = self.scans[path][CLASSIFIED_KEY] = {}
        mine = held.get(self.by)
        if not isinstance(mine, dict):
            mine = held[self.by] = {}
            while len(held) > CLASSIFIERS_KEPT:
                del held[next(iter(held))]
        verdicts: dict[str, bool] = mine
        return verdicts

    def verdict(self, gate_id: str, gate: dict[str, Any]) -> bool:
        path = gate[TRANSCRIPT]
        verdicts = self.verdicts(path)
        if gate_id not in verdicts:
            verdicts[gate_id] = bool(self.classifier(gate[claude_code_protocol.COMMAND]))
            self.changed.add(path)
        return verdicts[gate_id]

    def drop_finished(self, gates: dict[Any, dict[str, Any]]) -> set[Any]:
        dropped = {
            gate_id for gate_id, gate in gates.items() if gate[STATE] == FINISHED and not self.verdict(gate_id, gate)
        }
        for gate_id in dropped:
            path = gates[gate_id][TRANSCRIPT]
            scan = self.scans[path]
            transcript_scan.drop_calls(scan, [gate_id], self.by)
            for verdicts in scan.get(CLASSIFIED_KEY, {}).values():
                verdicts.pop(gate_id, None)
            self.changed.add(path)
        return dropped

    def save(self, cache_root: str, advanced: Iterable[str] = ()) -> None:
        for path in sorted(self.changed | set(advanced)):
            self.cadence.save_scan(cache_root, path, self.scans[path])


def history_judge(cadence: Cadence) -> Classifier:
    return cadence.history_judge or functools.partial(classify, cadence=cadence)


def scanned(path: str, cache_root: str, *, cadence: Cadence) -> dict[str, Any]:
    scan, advanced = cadence.read_scan(path, cache_root)
    if advanced:
        cadence.save_scan(cache_root, path, scan)
    return scan


def pruned_scan(path: str, cache_root: str, pruned_by: str, cadence: Cadence) -> tuple[dict[str, Any], bool]:
    scan, read_new = cadence.read_scan(path, cache_root)
    if scan.get(transcript_scan.PRUNED_UNDER) in (None, pruned_by):
        return scan, read_new
    return cadence.read_scan(path, cache_root, fresh=True)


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
        gate[transcript_scan.STOPPED] = bool(task_id) and task_id in stopped_tasks
        running = task_id and task_id not in finished_tasks and not gate[transcript_scan.STOPPED]
        gate[STATE] = BACKGROUND if running else FINISHED


def collect(
    paths: Iterable[str],
    classifier: Classifier,
    unfinished_only: bool = False,
    *,
    cache_root: str,
    cadence: Cadence,
) -> tuple[list[dict[str, Any]], list[Edit]]:
    gates: dict[Any, dict[str, Any]] = {}
    edits: list[tuple[Any, Any]] = []
    results: dict[Any, Any] = {}
    finished_tasks: set[str] = set()
    stopped_tasks: set[str] = set()
    scans: dict[str, dict[str, Any]] = {}
    advanced: set[str] = set()
    kept = ClassifiedCalls(scans, history_judge(cadence), cadence)
    for path in paths:
        with timed(SPAN_COLLECT_READ):
            scan, read_new = pruned_scan(path, cache_root, kept.by, cadence)
        scans[path] = scan
        if read_new:
            advanced.add(path)
        for gate_id, gate in scan[transcript_scan.GATES].items():
            gates[gate_id] = {**gate, TRANSCRIPT: path}
        results.update(scan[transcript_scan.RESULTS])
        finished_tasks.update(scan[transcript_scan.FINISHED])
        stopped_tasks.update(scan[transcript_scan.STOPPED])
        edits.extend((timestamp, target) for timestamp, target in scan[transcript_scan.EDITS])

    mark_gate_states(gates, results, finished_tasks, stopped_tasks)
    with timed(SPAN_COLLECT_PRUNE):
        dropped = kept.drop_finished(gates)
    judged = ClassifiedCalls(scans, classifier, cadence)
    with timed(SPAN_COLLECT_CLASSIFY):
        gates = {
            gate_id: gate
            for gate_id, gate in gates.items()
            if gate_id not in dropped
            and not (unfinished_only and gate[STATE] == FINISHED)
            and judged.verdict(gate_id, gate)
        }
    with timed(SPAN_COLLECT_SAVE):
        judged.save(cache_root, advanced | kept.changed)
    stamped_edits = [
        (stamp, path) for stamp, path in ((parse_timestamp(value), path) for value, path in edits) if stamp is not None
    ]
    return list(gates.values()), stamped_edits


def session_temp_dir(transcript_path: str, temp_root: str) -> str:
    absolute = os.path.abspath(transcript_path)
    parent = os.path.dirname(absolute)
    if os.path.basename(parent).lower() == claude_code_protocol.SUBAGENTS:
        session_dir = os.path.dirname(parent)
        return os.path.join(temp_root, os.path.basename(os.path.dirname(session_dir)), os.path.basename(session_dir))
    return os.path.join(temp_root, os.path.basename(parent), path_parts.stem(absolute))


def is_live(gate: dict[str, Any], now: float, local_session_dir: str | None = None, *, cadence: Cadence) -> bool:
    if gate[STATE] == declaration_fields.PENDING:
        started = parse_timestamp(gate[claude_code_protocol.TIMESTAMP])
        if started is None or now - started > FOREGROUND_LIMIT_SECONDS:
            return False
        return local_session_dir is None or cadence.files.is_dir(local_session_dir)
    if gate[STATE] == BACKGROUND:
        output_file = gate.get(OUTPUT_FILE)
        age = file_age(output_file, now, cadence=cadence) if output_file else None
        return age is not None and age <= BACKGROUND_STALE_SECONDS
    return False


def entries(folder: str, *, cadence: Cadence) -> list[str]:
    try:
        return [os.path.join(folder, name) for name in sorted(cadence.files.list_dir(folder))]
    except OSError:
        return []


def transcripts_in(folder: str, *, cadence: Cadence) -> list[str]:
    return [
        path
        for path in entries(folder, cadence=cadence)
        if path.lower().endswith(claude_code_protocol.TRANSCRIPT_SUFFIX) and cadence.files.is_file(path)
    ]


def subfolders(folder: str, *, cadence: Cadence) -> list[str]:
    return [path for path in entries(folder, cadence=cadence) if cadence.files.is_dir(path)]


def session_files(transcript_path: str, *, cadence: Cadence) -> list[str]:
    stem = path_parts.without_extension(transcript_path)
    return [transcript_path, *transcripts_in(os.path.join(stem, claude_code_protocol.SUBAGENTS), cadence=cadence)]


def peer_files(transcript_path: str, now: float, *, cadence: Cadence) -> Iterator[str]:
    projects_root = os.path.dirname(os.path.dirname(os.path.abspath(transcript_path)))
    own_stems = (os.path.normcase(path_parts.without_extension(os.path.abspath(transcript_path))),)
    projects = subfolders(projects_root, cadence=cadence)
    candidates = [path for project in projects for path in transcripts_in(project, cadence=cadence)]
    candidates += [
        path
        for project in projects
        for session in subfolders(project, cadence=cadence)
        for path in transcripts_in(os.path.join(session, claude_code_protocol.SUBAGENTS), cadence=cadence)
    ]
    for path in candidates:
        if os.path.normcase(os.path.abspath(path)).startswith(own_stems):
            continue
        age = file_age(path, now, cadence=cadence)
        if age is not None and age <= PEER_WINDOW_SECONDS:
            yield path


def launch_order(gate: dict[str, Any]) -> tuple[Any, ...]:
    stamp = gate[claude_code_protocol.TIMESTAMP]
    return (True, stamp) if stamp else (False,)


def current_call_id(gates: list[dict[str, Any]], command: str, tool_use_id: str | None) -> str | None:
    ids = {gate[claude_code_protocol.BLOCK_ID] for gate in gates}
    if tool_use_id in ids:
        return tool_use_id
    matching = [
        gate
        for gate in gates
        if gate[STATE] == declaration_fields.PENDING and gate[claude_code_protocol.COMMAND] == command
    ]
    return max(matching, key=launch_order)[claude_code_protocol.BLOCK_ID] if matching else None


def evaluate(
    command: str,
    transcript_path: str | None,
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
        refusal = command_refusal(command, transcript_path, tool_use_id, workspace, cadence=cadence)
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
                transcript_path,
                tool_use_id,
                now,
                temp_root,
                classifier,
                slot_directory,
                cadence=cadence,
            )
    shape = GateShape(command, cadence)
    with timed(SPAN_SCRIPT_AND_CHECKOUT_REFUSAL):
        refusal = gate_script_refusal(command, workspace, transcript_path, shape) or checkout_state_refusal(
            command, workspace, cadence=cadence
        )
    if refusal:
        return refusal
    if not isinstance(transcript_path, str) or not cadence.files.is_file(transcript_path):
        return DEFER, None
    with timed(SESSION_HISTORY):
        return session_history_decision(
            command, transcript_path, tool_use_id, now, temp_root, workspace, slot_directory, classifier, shape
        )


def caching_classifier(*, cadence: Cadence) -> Callable[[object], str | None]:
    cache: dict[str, str | None] = {}

    def classifier(text: object) -> str | None:
        if not isinstance(text, str):
            return None
        if text not in cache:
            cache[text] = classify(text, cadence=cadence)
        return cache[text]

    return classifier


def command_refusal(
    command: str,
    transcript_path: str | None,
    tool_use_id: str | None,
    workspace: str,
    *,
    cadence: Cadence,
) -> Decision | None:
    abuse = script_abuse(command, workspace, cadence=cadence)
    if abuse:
        return DENY, abuse
    if repeated_poll(command, transcript_path, tool_use_id, cadence=cadence):
        return DENY, messages.text(REPEATED_POLL_REASON)
    audit = audit_in_flight(command, transcript_path, cadence=cadence)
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


def gate_script_refusal(command: str, workspace: str, transcript_path: str | None, shape: GateShape) -> Decision | None:
    with timed(SPAN_SCRIPT_UNPARKED_MESSAGE):
        unparked = unparked_commit_message(command, workspace, transcript_path, cadence=shape.cadence)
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
    transcript_path: str,
    tool_use_id: str | None,
    now: float,
    temp_root: str,
    workspace: str,
    slot_directory: str | None,
    classifier: Classifier,
    shape: GateShape,
) -> Decision:
    cache_root = os.path.join(temp_root, SCAN_CACHE_DIRECTORY)
    with timed(SPAN_HISTORY_DECLARATION):
        refusal = declaration_refusal(command, transcript_path, workspace, cadence=shape.cadence)
    if refusal:
        return refusal
    with timed(SPAN_HISTORY_READINESS):
        refusal = ruff_refusal(command, transcript_path, workspace, cadence=shape.cadence) or brake_refusal(
            command, transcript_path, workspace, cadence=shape.cadence
        )
    if refusal:
        return refusal
    with timed(SPAN_HISTORY_COLLECT):
        own_gates, own_edits = collect(
            session_files(transcript_path, cadence=shape.cadence),
            classifier,
            cache_root=cache_root,
            cadence=shape.cadence,
        )
    current = current_call_id(own_gates, command, tool_use_id)
    running_anything = [gate for gate in own_gates if gate[claude_code_protocol.BLOCK_ID] != current]
    prior = [gate for gate in running_anything if not is_probe_command(gate[claude_code_protocol.COMMAND])]
    launched = [
        stamp
        for stamp in (parse_timestamp(gate[claude_code_protocol.TIMESTAMP]) for gate in prior)
        if stamp is not None
    ]
    with timed(SPAN_HISTORY_NARROWING):
        refusal = narrowing_refusal(command, shape, own_edits, launched, cadence=shape.cadence)
    if refusal:
        return refusal
    with timed(SPAN_HISTORY_MACHINE_BUSY):
        busy = machine_busy(
            running_anything, transcript_path, now, temp_root, classifier, slot_directory, cadence=shape.cadence
        )
    if busy:
        return busy
    with timed(SPAN_HISTORY_RERUN):
        times = functools.cache(functools.partial(timed_operator_times, transcript_path, shape.cadence))
        return rerun_decision(command, workspace, prior, own_edits, times, cadence=shape.cadence)


def timed_operator_times(transcript_path: str, cadence: Cadence) -> list[float]:
    with timed(SPAN_HISTORY_RERUN_OPERATOR_TIMES):
        return operator_message_times(transcript_path, cadence=cadence)


def no_operator_times() -> list[float]:
    return []


def operator_wrote_after(gate: dict[str, Any], operator_times: Callable[[], list[float]]) -> bool:
    launched = parse_timestamp(gate[claude_code_protocol.TIMESTAMP])
    return launched is not None and any(at > launched for at in operator_times())


def declaration_refusal(command: str, transcript_path: str, workspace: str, *, cadence: Cadence) -> Decision | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if not found:
        return None
    gated_repo, _ = found
    with timed(SPAN_HISTORY_DECLARATION_WORK_PRODUCT):
        unfinished = work_product_problem(
            transcript_path,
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
    command: str, shape: GateShape, own_edits: list[Edit], launched: list[float], *, cadence: Cadence
) -> Decision | None:
    if shape.narrowed and shape.selection is not None:
        problem = unverified_harness_selection(command, shape.selection, own_edits, cadence=cadence)
        if problem:
            return DENY, protocol_reason(HARNESS_SELECTION_REASON, match=shape.narrowed, problem=problem)
    elif shape.narrowed:
        problem = unverified_delta(
            command, shape.delta, own_edits, max(launched) if launched else None, cadence=cadence
        )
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
    own_edits: list[Edit],
    operator_times: Callable[[], list[float]] = no_operator_times,
    *,
    cadence: Cadence,
) -> Decision:
    timed = [
        (stamp, gate) for gate in prior if (stamp := parse_timestamp(gate[claude_code_protocol.TIMESTAMP])) is not None
    ]
    ordered = [gate for _, gate in sorted(timed, key=launch_stamp)]
    relaunched = newest_gate_relaunched(command, workspace, ordered, cadence=cadence)
    if (
        relaunched is not None
        and relaunched.get(transcript_scan.STOPPED)
        and not operator_wrote_after(relaunched, operator_times)
    ):
        return ASK, asked_reason(STOPPED_REASON, command=relaunched[claude_code_protocol.COMMAND])
    checkout_launched, checkout_edits = same_checkout_history(command, workspace, prior, own_edits, cadence=cadence)
    started = gate_started_at(command, cadence=cadence) if gate_checkout(command, workspace, cadence=cadence) else None
    if started is not None:
        checkout_launched = [stamp for stamp in checkout_launched if stamp <= started]
    if not checkout_launched or (started is not None and gate_never_finished(command, cadence=cadence)):
        return DEFER, None
    last_gate = max(checkout_launched)
    if any(stamp > last_gate for stamp, _ in checkout_edits) or checkout_changed_since(
        command, last_gate, cadence=cadence
    ):
        return DEFER, None
    if any(at > last_gate for at in operator_times()):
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
        if (found := gated_checkout(gate.get(claude_code_protocol.COMMAND), workspace, cadence=cadence))
        and same_path(found, checkout, cadence=cadence)
    ]
    return next(reversed(same), None)


def same_checkout_history(
    command: str,
    workspace: str,
    prior: list[dict[str, Any]],
    own_edits: list[Edit],
    *,
    cadence: Cadence,
) -> tuple[list[float], list[Edit]]:

    def stamps(gates: Iterable[dict[str, Any]]) -> list[float]:
        return [s for s in (parse_timestamp(gate[claude_code_protocol.TIMESTAMP]) for gate in gates) if s is not None]

    checkout = gated_checkout(command, workspace, cadence=cadence)
    if checkout is None:
        return stamps(prior), own_edits
    earlier = [
        (gate, gated_checkout(gate.get(claude_code_protocol.COMMAND), workspace, cadence=cadence)) for gate in prior
    ]
    same = [gate for gate, found in earlier if found and same_path(found, checkout, cadence=cadence)]
    inside = [
        (stamp, target)
        for stamp, target in own_edits
        if not (isinstance(target, str) and os.path.isabs(target)) or is_under(target, checkout, cadence=cadence)
    ]
    return stamps(same), inside


SESSION_AUDIT_SCRIPT = "session_audit"
AUDIT_WORD = "audit"
AUDIT_ITEM_WIDTH = 120
AUDIT_ITEM = messages.Message("gate_cadence_check.AUDIT_ITEM", "{repo}: {item}")
RE_SESSION_AUDIT = re.compile(SESSION_AUDIT_SCRIPT + r"(?:_cli)?\.py[\"']?\s+[a-z]", re.IGNORECASE)
RE_AUDIT_ASK = re.compile(r"\b" + AUDIT_WORD, re.IGNORECASE)


def audit_in_flight(command: str | None, transcript_path: str | None, *, cadence: Cadence) -> messages.Text | None:
    if (
        not isinstance(command, str)
        or not RE_SESSION_AUDIT.search(command)
        or not isinstance(transcript_path, str)
        or not cadence.files.is_file(transcript_path)
    ):
        return None
    editing = cadence.declarations.in_flight(session_stem(transcript_path))
    if not editing:
        return None
    changes = declaration_changes(work_product_path(transcript_path, cadence=cadence), cadence=cadence)
    changed = [at for at, _ in changes if at is not None]
    if any(
        RE_AUDIT_ASK.search(text)
        for text in cadence.spoken.texts(transcript_path, max(changed) if changed else None, False)
    ):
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
    "{repo}: the parking-lot check could not run: {error}",
)
PROBLEM_KEY_END = ":"
WORKTREE_KEY_MARK = "@"


def unparked_commit_message(
    command: str, workspace: str, transcript_path: str | None, *, cadence: Cadence
) -> messages.Text | None:
    found = gate_checkout(command, workspace, cadence=cadence)
    if found is None or not isinstance(transcript_path, str) or not cadence.files.is_file(transcript_path):
        return None
    repo, checkout = found
    if not any(
        is_under(path, checkout, cadence=cadence) for path in session_file_edit_times(transcript_path, cadence=cadence)
    ):
        return None
    try:
        found_problems = [
            problem if isinstance(problem, messages.Text) else messages.Text(problem)
            for problem in cadence.commit_problems(workspace, session_stem(transcript_path), repo, checkout)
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
    return protocol_reason(UNPARKED_COMMIT_REASON, checkout=checkout, problems=messages.joined(PROBLEM_SEPARATOR, mine))


def is_under(path: str, folder: str, *, cadence: Cadence) -> bool:
    child = resolved(path, cadence=cadence)
    parent = resolved(folder, cadence=cadence)
    return child == parent or child.startswith(parent.rstrip("\\/") + os.sep)


LAST_COMMIT = "-1"
RENAME_ARROW = " -> "
HEAD_TIME_ARGUMENTS = (LOG, LAST_COMMIT, FORMAT_CT)
CHANGED_FILE_ARGUMENTS = (git_args.STATUS, git_args.PORCELAIN, ALL_UNTRACKED)


def status_names(status: str | None) -> list[str]:
    lines = status.splitlines() if status is not None else []
    return [
        plain_words.after_last(line[git_args.STATUS_PATH_START :], RENAME_ARROW).strip().strip(PATH_QUOTE)
        for line in lines
    ]


def checkout_changed_since(command: str | None, since: float, *, cadence: Cadence) -> bool:
    match = script_call(command) if command else None
    path = match.group(PATH_GROUP).strip(PATH_QUOTE) if match else None
    if not path:
        return False
    checkout = os.path.dirname(os.path.abspath(path))
    if not cadence.files.exists(os.path.join(checkout, session_home.DOT_GIT)):
        return False
    head = run_output.succeeded_stripped(run_git(checkout, HEAD_TIME_ARGUMENTS, cadence=cadence))
    if head is not None and head.isdigit() and int(head) > since:
        return True
    names = status_names(run_output.succeeded_output(run_git(checkout, CHANGED_FILE_ARGUMENTS, cadence=cadence)))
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
    transcript_path: str,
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
        if is_live(gate, now, cadence=cadence) and not (probe and is_probe_command(gate[claude_code_protocol.COMMAND]))
    ]
    if in_flight:
        return DENY, protocol_reason(IN_FLIGHT_REASON, command=next(reversed(in_flight))[claude_code_protocol.COMMAND])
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
    peer = live_peer_gate(transcript_path, now, temp_root, classifier, cadence=cadence)
    if peer:
        peer_command, peer_transcript = peer
        return DENY, protocol_reason(PEER_REASON, command=peer_command, transcript=peer_transcript)
    return None


def decide(
    command: str | None,
    transcript_path: str | None,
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
            transcript_path,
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
    transcript_path: str | None,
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
            command, transcript_path, tool_use_id, tool_name=tool_name, tool_input=tool_input, cadence=cadence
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
    transcript_path: str | None,
    tool_use_id: str | None,
    evaluator: Evaluator,
    tool_name: str,
    tool_input: dict[str, Any] | None,
    workspace: str,
    *,
    cadence: Cadence,
) -> Decision:
    if tool_name == claude_code_protocol.TASK_STOP:
        return master_gate_stop_decision(tool_input, transcript_path, cadence.environ, cadence=cadence)
    with timed(SCRIPT_ABUSE):
        abuse = script_abuse(command, workspace, cadence=cadence)
    if abuse:
        return DENY, abuse
    with timed(IN_TURN_POLL):
        polled = in_turn_poll(
            tool_name,
            tool_input if isinstance(tool_input, dict) else {claude_code_protocol.COMMAND: command},
            transcript_path,
            tool_use_id,
            workspace,
            cadence=cadence,
        )
    if polled:
        return DENY, polled
    with timed(CLASSIFY):
        kind = classify(command, cadence=cadence)
    if kind is None or command is None:
        return DEFER, None
    with timed(SPAN_DOCS_READ):
        unread = (
            None
            if kind == INLINE
            else gates_doc_unread(transcript_path, gates_doc_paths(workspace, cadence=cadence), cadence=cadence)
        )
    if unread:
        return DENY, unread
    with timed(SPAN_EVALUATE):
        return evaluator(command, transcript_path, tool_use_id)


def failure_text(error: BaseException) -> str:
    frames = traceback.extract_tb(error.__traceback__)
    said = FAILURE_TEXT.format(kind=type(error).__name__, error=error)
    if not frames:
        return said
    frame = next(reversed(frames))
    return FAILURE_AT.format(said=said, file=os.path.basename(frame.filename), line=frame.lineno, function=frame.name)


UNATTENDED_ASK_REASON = messages.Message(
    "gate_cadence_check.UNATTENDED_ASK_REASON",
    " This is the master session, whose permission prompts nobody answers, so the call is refused instead of "
    "asked: a prompt here holds every queued wake until the operator returns.",
)


def master_gate_stop_decision(
    tool_input: dict[str, Any] | None,
    transcript_path: str | None,
    environ: Mapping[str, str],
    *,
    cadence: Cadence,
) -> Decision:
    if not master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, environ):
        return DEFER, None
    given = tool_input if isinstance(tool_input, dict) else {}
    task_id = given.get(claude_code_protocol.TASK_ID) or given.get(SHELL_ID)
    if (
        not isinstance(task_id, str)
        or not isinstance(transcript_path, str)
        or not cadence.files.is_file(transcript_path)
    ):
        return DEFER, None
    gates, _ = collect(
        session_files(transcript_path, cadence=cadence),
        caching_classifier(cadence=cadence),
        cache_root=os.path.join(cadence.state_root, SCAN_CACHE_DIRECTORY),
        cadence=cadence,
    )
    running = [gate for gate in gates if gate.get(GATE_TASK_ID) == task_id and still_running(gate)]
    if running:
        return DENY, protocol_reason(MASTER_GATE_STOP_REASON, command=next(iter(running))[claude_code_protocol.COMMAND])
    return DEFER, None


def still_running(gate: dict[str, Any]) -> bool:
    return gate[STATE] == BACKGROUND or (
        bool(gate.get(transcript_scan.STOPPED)) and gate[STATE] != declaration_fields.PENDING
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
    if (
        decision == ASK
        and reason is not None
        and master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, environ)
    ):
        return DENY, messages.concatenated(reason, messages.text(UNATTENDED_ASK_REASON), ask_exit(reason))
    return decision, reason
