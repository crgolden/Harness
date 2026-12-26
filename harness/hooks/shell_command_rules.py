import functools
import json
import os
import re
import shlex
import string
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import user_settings
from harness.ports import ErrorRecorder
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    claude_temp,
    data_scripts,
    deferred_pattern,
    env_names,
    exit_codes,
    git_args,
    messages,
    plain_words,
    python_args,
    run_output,
    safe_names,
    skill_commands,
    text_lines,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built

WORKTREES_FOLDER = "worktrees"
SESSION_AUDIT_FOLDER = "session-audit"
ROW_TS = "ts"
ROW_EVIDENCE = "evidence"

EXE = ".exe"
COMMIT = "commit"
PUSH = "push"
MESSAGE = "--message"
DIRECTORY_OPTION = "-C"
GIT_DIR_OPTION = "--git-dir"
REMOVE = "remove"
WORKTREE = "worktree"
ADD = "add"
CHECKOUT = "checkout"
SWITCH = "switch"
STASH = "stash"
BRANCH = "branch"
REV_PARSE = "rev-parse"
AUTOSTASH = "--autostash"
DETACH_FLAGS = ("--detach", "-d")
BRANCH_FLAGS = (*git_args.CHECKOUT_BRANCH_FLAGS, git_args.ORPHAN)
SWITCH_CREATE_FLAGS = (*git_args.SWITCH_BRANCH_FLAGS, git_args.CREATE, git_args.FORCE_CREATE, git_args.ORPHAN)
WORKTREE_ADD_OPTIONS_WITH_VALUE = (git_args.REASON,)
OPTION_VALUE_MARK = "="
GIT_GLOBAL_OPTIONS_WITH_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path")
READONLY_SUBCOMMANDS = (
    "status",
    "log",
    "diff",
    "show",
    "rev-parse",
    "describe",
    "blame",
    "shortlog",
    "ls-files",
    "ls-tree",
    "cat-file",
    "for-each-ref",
)
DANGEROUS_GIT_FLAGS = (git_args.CONFIG_OPTION, "--exec-path", "--upload-pack", "--output")
STASH_CREATE = "create"
STASH_READS = ("list", "show", STASH_CREATE)
STASH_BY_COMMIT = ("apply", "branch")
STASH_POSITION_ACTIONS = ("pop", "drop")
STASH_DEFAULT_ACTION = "push"
SESSION_REF_ROOT = "refs/sessions"
SESSION_STASH_REF = SESSION_REF_ROOT + "/{session}/stash"
STASH_LIST = (STASH, "list", "--format=%H%x00%gs")
STASH_SUBJECT_SEPARATOR = ": "
VERIFY_REF = (REV_PARSE, "--verify", "--quiet")
NUL = "\0"
HASH_SHORTEST = 7
HASH_LONGEST = 40

PWSH = "pwsh"
POWERSHELL = "powershell"
FILE_FLAG = "-File"
PWSH_FILE = PWSH + " " + FILE_FLAG
PYTHON = "python"
MESSAGE_PROGRAMS = (PYTHON, PWSH_FILE)
RE_MESSAGE_COMMAND = deferred_pattern.deferred(
    lambda: re.compile(r"`((?:" + "|".join(re.escape(program) for program in MESSAGE_PROGRAMS) + r") [^`]*)`")
)
MESSAGE_COMMAND_GROUP = 1
RE_TEMPLATE_SLOT = deferred_pattern.deferred(lambda: re.compile(r"\{[^{}]*\}"))
FILLED_SLOT = "slot"
PYTHONW = "pythonw"
PY_LAUNCHER = "py"
NODE = "node"
NODE_EVAL_LETTERS = ("e", "p")
NODE_EVAL_SHORT_FLAGS = tuple(python_args.SHORT_OPTION_MARK + letter for letter in NODE_EVAL_LETTERS)
NODE_EVAL_LONG_FLAGS = ("--eval", "--print")
NODE_EVAL_FLAGS = (*NODE_EVAL_SHORT_FLAGS, *NODE_EVAL_LONG_FLAGS)
END_OF_OPTIONS = "--"
PYTHON_SHORT_OPTIONS_WITH_VALUE = ("-W", "-X")
PYTHON_LONG_OPTIONS_WITH_VALUE = ("--check-hash-based-pycs",)
PYTHON_OPTIONS_WITH_VALUE = (*PYTHON_SHORT_OPTIONS_WITH_VALUE, *PYTHON_LONG_OPTIONS_WITH_VALUE)
CD = "cd"
SET_LOCATION = "Set-Location"
LOCATION_PUSHES = ("Push-Location", "Pop-Location", "pushd", "popd")
PIP = "pip"
INSTALL = "install"
CALL_OPERATOR = "&"
INSTALL_CMDLETS = ("Install-Module", "Install-Package", "Install-Script", "Install-PSResource")
PACKAGE_MANAGERS = ("winget", "choco", "scoop")
NPM = "npm"
NPM_INSTALLS = ("install", "i")
NPM_GLOBAL_FLAGS = ("-g", "--global")
REMOVE_COMMANDS = ("Remove-Item", "rm", "rmdir", "rd", "del", "ri")
WORKTREE_DEPTH = 2

PATH_SEPARATOR = r"[\\/]"


EXE_SUFFIX = rf"(?:{re.escape(EXE)})?"
GIT_NAME = re.escape(git_args.GIT) + EXE_SUFFIX

GIT_OPTION_VALUE = r"(\"[^\"]*\"\S*|\"[^\s\"]*(?=\s|$)(?![^\"]*\")|[^\s\"]\S*)"
GIT_WRITE_PATTERN = deferred_pattern.deferred(
    lambda: re.compile(
        rf"\b{re.escape(git_args.GIT)}\b(\s+((?-i:{re.escape(DIRECTORY_OPTION)})\s+"
        + GIT_OPTION_VALUE
        + rf"|(?-i:{re.escape(git_args.CONFIG_OPTION)})\s+\S+|--[\w-]+(="
        + GIT_OPTION_VALUE
        + rf")?))*\s+({plain_words.alternation((COMMIT, PUSH))})\b",
        re.IGNORECASE,
    )
)
COMMIT_REASON = messages.Message(
    "shell_command_rules.COMMIT_REASON",
    "Blocked: git writes are the operator's to run, always. This is UNCONDITIONAL - being told to commit, push or "
    "merge does NOT lift it, and asking again will not change the answer. It covers every spelling - git commit, "
    "git push, git -C <path> commit, git -c k=v push - and a git commit or git push found INSIDE a .ps1 or .py you "
    "are about to run; moving the write into a script is not a way around this check. Do this instead: stage the "
    "work, run the gate, then give the operator the finished command AND the full commit message inline in your "
    "reply - not a file path they have to open, and not a reference to something earlier in the conversation.",
)
STOP_HOOK_STATE_PATTERN = deferred_pattern.deferred(
    lambda: re.compile(re.escape(claude_temp.CLAUDE_STOP_HOOK), re.IGNORECASE)
)
STOP_HOOK_STATE_REASON = messages.Message(
    "shell_command_rules.STOP_HOOK_STATE_REASON",
    "Blocked: this command names the Stop hook's state directory (claude-stop-hook), which holds the block count, "
    "the delivered asks and the decision log the hook judges every stop from. No session's shell touches it, "
    "because text cannot tell a read from a write. Read its logs with the Read tool, or run "
    "`python skills/hook-status/scripts/hook_status.py`.",
)
NAME_START = r"(?<![\w-])"
NAME_END = r"(?![\w-])"
TRANSCRIPT_STORE_PATTERN = deferred_pattern.deferred(
    lambda: re.compile(NAME_START + re.escape(claude_temp.INDEX_STORES) + NAME_END, re.IGNORECASE)
)
TRANSCRIPT_STORE_REASON = messages.Message(
    "shell_command_rules.TRANSCRIPT_STORE_REASON",
    "Blocked: this command names the hooks' transcript store (transcript-store), the one index of the transcript "
    "lines every hook reads the operator's messages, refused writes and /goal from; a store edited to drop a row "
    "hides that line from them. No session's shell touches it, because text cannot tell a read from a write.",
)
INTENT_RULES = [
    (GIT_WRITE_PATTERN, COMMIT_REASON),
    (STOP_HOOK_STATE_PATTERN, STOP_HOOK_STATE_REASON),
    (TRANSCRIPT_STORE_PATTERN, TRANSCRIPT_STORE_REASON),
]

SCRIPT_FOUND = messages.Message("shell_command_rules.SCRIPT_FOUND", " Found in the script body: {script}.")
EXEMPT_ADVICE = messages.Message(
    "shell_command_rules.EXEMPT_ADVICE",
    " If this file holds the string as test data rather than running it, its workspace-relative path belongs in "
    "the {variable} setting.",
)

SHORT_VALUE_OPTIONS = tuple(option for option in PYTHON_OPTIONS_WITH_VALUE if not option.startswith(END_OF_OPTIONS))
LONG_VALUE_OPTIONS = tuple(option for option in PYTHON_OPTIONS_WITH_VALUE if option.startswith(END_OF_OPTIONS))
RE_SCRIPT_CALL = deferred_pattern.deferred(
    lambda: re.compile(
        rf"^\s*(?:{re.escape(PWSH)}\s+{re.escape(FILE_FLAG)}|{re.escape(PYTHON)}(?:\s+(?:"
        rf"(?:{plain_words.alternation(SHORT_VALUE_OPTIONS)})\s*(?:\"[^\"]*\"|[^\s\"]+)|(?:{plain_words.alternation(LONG_VALUE_OPTIONS)})\s+\S+|-[A-Za-z]+))*)"
        r"\s+(?P<path>\"[^\"]+\"|(?!-)[^\s\"]+)",
        re.IGNORECASE,
    )
)
RE_CD_CHAIN = deferred_pattern.deferred(
    lambda: re.compile(rf"^\s*({plain_words.alternation((CD, SET_LOCATION))})\s+\S.*(&&|;)", re.IGNORECASE)
)
RE_PUSHD = deferred_pattern.deferred(
    lambda: re.compile(rf"\b({plain_words.alternation(LOCATION_PUSHES)})\b", re.IGNORECASE)
)
RE_SHELL_OPERATOR = deferred_pattern.deferred(
    lambda: re.compile(r"[;|`]|&&|\$\(|[\r\n]|(?<!^)(?<=\s)&(\s|$)", re.IGNORECASE)
)
RE_DOUBLED_BACKSLASH = deferred_pattern.deferred(lambda: re.compile(r"\\\\"))
RE_POWERSHELL_CALL = deferred_pattern.deferred(
    lambda: re.compile(rf"^({plain_words.alternation((PWSH, POWERSHELL))}){EXE_SUFFIX}\s", re.IGNORECASE)
)
RE_REDIRECT = deferred_pattern.deferred(lambda: re.compile(r">(?!\s*&)"))
RE_PIP_INSTALL = deferred_pattern.deferred(
    lambda: re.compile(rf"\b{re.escape(PIP)}\s+{re.escape(INSTALL)}\b", re.IGNORECASE)
)
RE_QUOTED_ARGUMENT = deferred_pattern.deferred(lambda: re.compile(r"'[^']*'|\"[^\"]*\""))

RE_GIT_READONLY = deferred_pattern.deferred(
    lambda: re.compile(
        rf"^{re.escape(git_args.GIT)}\s+({re.escape(DIRECTORY_OPTION)}\s+(\"[^\"]+\"|[^\s\"]+)\s+)?"
        rf"({plain_words.alternation(READONLY_SUBCOMMANDS)})(\s|$)"
    )
)
FLAGS_BESIDE_CONFIG = [flag for flag in DANGEROUS_GIT_FLAGS if flag != git_args.CONFIG_OPTION]
RE_GIT_DANGEROUS_FLAG = deferred_pattern.deferred(
    lambda: re.compile(rf"(^|\s)({re.escape(git_args.CONFIG_OPTION)}\s|{plain_words.alternation(FLAGS_BESIDE_CONFIG)})")
)

SHELL_OPERATOR_REASON = messages.Message(
    "shell_command_rules.SHELL_OPERATOR_REASON",
    "Blocked: this command contains a shell operator or command separator - semicolon, pipe, &&, ||, a bare &, a "
    "backtick, $( ), or a newline. Two separate problems, both serious. (1) APPROVAL SPAM: Claude Code splits a "
    "command on these and requires EVERY resulting segment to match a permissions.allow rule. Quoting does NOT "
    "protect you - an operator inside a quoted argument still breaks the match and forces an approval prompt even "
    "for whitelisted commands like playwright-cli, python, dotnet, gh and az. (2) ALLOW-LIST BYPASS: newline, $( ) "
    "and bare & chaining let a SECOND, non-whitelisted command execute with no approval at all - this is a security "
    "hole, not a nuisance. Fix: put the payload in a file with the Write tool (use the session scratchpad), then "
    "run ONE bare command - python <abs path>.py, or pwsh -File <abs path>.ps1, or playwright-cli --raw run-code "
    "--filename=<abs path>.js. Commands that legitimately need semicolons or pipes - sqlpackage connection strings, "
    "dotnet -p: property lists, gh --jq, az --query JMESPath - must also go in a .ps1 and run via pwsh -File. Never "
    "inline code with -c, -e, -Command or run-code <snippet>. If you need two commands, issue two separate tool "
    "calls; the working directory persists between them, but shell variables and functions do not, so pass values "
    "as arguments. The script's body is judged too: one that runs a gate step or a test harness, sleeps or waits, "
    "or runs git commit or push is refused, so it may only do the work itself. Any change to this hook must be "
    "verified with tests/hooks/test_shell_command_rules.py.",
)

DOUBLED_BACKSLASH_REASON = messages.Message(
    "shell_command_rules.DOUBLED_BACKSLASH_REASON",
    "Blocked: this command contains a doubled backslash (\\\\). Claude Code's permission matcher splits a command "
    "there even inside a quoted argument, so a part matches no permissions.allow rule and the call waits on an "
    "approval prompt; in an unattended session nobody answers it. Fix: put the payload (a regex, a pattern, a UNC "
    "path) in a file with the Write tool (use the session scratchpad), then run ONE bare command - python <abs "
    "path>.py or pwsh -File <abs path>.ps1 - or use the Grep tool for a content search. A path with single "
    "backslashes is fine.",
)

CD_CHAIN_REASON = messages.Message(
    "shell_command_rules.CD_CHAIN_REASON",
    "Blocked: do not chain cd with && or ; before a command. Pass the full path directly to the command instead "
    "(e.g. dotnet build <full path to project>).",
)

PUSHD_REASON = messages.Message(
    "shell_command_rules.PUSHD_REASON",
    "Blocked: Push-Location/Pop-Location (or pushd/popd) is the same cd-chaining workaround under a different name. "
    "Pass the full path directly to the command instead. If a tool genuinely requires a specific cwd (e.g. dotnet "
    "test with a global.json test runner), issue a standalone Set-Location call by itself first (not chained with ; "
    "or &&), then run plain commands in subsequent calls - the working directory persists across calls.",
)

PWSH_FLAGS_REASON = messages.Message(
    "shell_command_rules.PWSH_FLAGS_REASON",
    "Blocked: the only auto-approved way to run a PowerShell script here is exactly - pwsh -File <abs path>. The "
    "allow-rule PowerShell(pwsh -File *) is a PREFIX match over the WHOLE command, so any flag placed before -File "
    "(-NoProfile, -NonInteractive, -Command) misses it and forces a manual approval prompt on EVERY call. That cost "
    "is invisible to the agent - the tool result looks exactly like success - and is paid by the operator instead. "
    "Drop the extra flags. Never use powershell or powershell.exe either: the PowerShell tool is ALREADY pwsh 7, so "
    "those spawn a nested Windows PowerShell 5.1. Any change to this hook must be verified with "
    "tests/hooks/test_shell_command_rules.py.",
)

INLINE_CODE_REASON = messages.Message(
    "shell_command_rules.INLINE_CODE_REASON",
    "Blocked: inline code (python -c, node -e or -p) runs with no file for this hook to read, so the allow tail "
    "would approve it while the script-body intent check never sees what it does. Write the code to a file in your "
    "session scratchpad (the path the harness names) with the Write tool and run ONE bare command: python <abs "
    "path>.py. Any change to this hook must be verified with tests/hooks/test_shell_command_rules.py.",
)

RE_INTERPRETER = deferred_pattern.deferred(
    lambda: re.compile(
        rf"^(?:{plain_words.alternation((PY_LAUNCHER, PYTHON, PYTHONW, NODE))}){EXE_SUFFIX}$", re.IGNORECASE
    )
)
VALUE_LETTERS = {option[1] for option in SHORT_VALUE_OPTIONS}
CLUSTER_LETTERS = "".join(sorted(set(string.ascii_letters) - VALUE_LETTERS))
RE_PYTHON_INLINE_FLAG = deferred_pattern.deferred(
    lambda: re.compile(rf"^-[{CLUSTER_LETTERS}]*{re.escape(python_args.INLINE_LETTER)}")
)
NODE_SHORT_EVALS = "".join(flag[1:] for flag in NODE_EVAL_FLAGS if not flag.startswith(END_OF_OPTIONS))
NODE_LONG_EVALS = tuple(flag for flag in NODE_EVAL_FLAGS if flag.startswith(END_OF_OPTIONS))
RE_NODE_INLINE_FLAG = deferred_pattern.deferred(
    lambda: re.compile(
        rf"^(?:-[A-Za-z]*[{NODE_SHORT_EVALS}][A-Za-z]*|(?:{plain_words.alternation(NODE_LONG_EVALS)}))(?:$|=)"
    )
)

RE_GIT_BRANCH_CREATING = deferred_pattern.deferred(
    lambda: re.compile(
        rf"\b{GIT_NAME}\b.*\b(?:{re.escape(WORKTREE)}\s+{re.escape(ADD)}|{plain_words.alternation((CHECKOUT, SWITCH))})\b",
        re.IGNORECASE,
    )
)
RE_GIT_COMMAND = deferred_pattern.deferred(lambda: re.compile(rf"^{GIT_NAME}$", re.IGNORECASE))

SESSION_BRANCH_REASON = messages.Message(
    "shell_command_rules.SESSION_BRANCH_REASON",
    "Blocked: a branch or worktree this session creates is named by the session id and lives at one path per "
    "repository. Expected branch: {branch}. Expected worktree path: {path}. Found: {found}. Use exactly: git -C "
    '<repo> worktree add -b {branch} "{path}" origin/main. Any change to this hook must be verified with '
    "tests/hooks/test_shell_command_worktrees.py.",
)
REPO_PLACEHOLDER = "<repo>"
CREATING_BRANCH = messages.Message(
    "shell_command_rules.CREATING_BRANCH",
    "git {subcommand} creating branch '{branch}'",
)
DETACHED = messages.Message("shell_command_rules.DETACHED", "a detached worktree")
WRONG_PATH = messages.Message("shell_command_rules.WRONG_PATH", "worktree path '{path}'")
WRONG_BRANCH = messages.Message("shell_command_rules.WRONG_BRANCH", "branch '{branch}'")
NO_PATH = messages.Message("shell_command_rules.NO_PATH", "(none)")
NO_BRANCH = messages.Message("shell_command_rules.NO_BRANCH", "(no name)")
FOLDER_NAMED_BRANCH = messages.Message(
    "shell_command_rules.FOLDER_NAMED_BRANCH",
    "(git would name it after the folder)",
)
PROBLEM_JOIN = ", "

RE_GIT_STASH = deferred_pattern.deferred(lambda: re.compile(rf"\b{GIT_NAME}\b.*\b{re.escape(STASH)}\b", re.IGNORECASE))
RE_AUTOSTASH = deferred_pattern.deferred(
    lambda: re.compile(rf"\b{GIT_NAME}\b.*\s{re.escape(AUTOSTASH)}\b", re.IGNORECASE)
)
RE_STASH_REF = deferred_pattern.deferred(lambda: re.compile(r"^(?:stash@\{\d+\}|\d+)$"))
RE_STASH_COMMIT = deferred_pattern.deferred(
    lambda: re.compile(rf"^[0-9a-f]{{{HASH_SHORTEST},{HASH_LONGEST}}}$", re.IGNORECASE)
)
RE_SESSION_REF = deferred_pattern.deferred(
    lambda: re.compile(rf"\b{re.escape(SESSION_REF_ROOT)}/(?P<owner>[^/\s\"']+)", re.IGNORECASE)
)
RE_GIT_WORD = deferred_pattern.deferred(lambda: re.compile(rf"\b{GIT_NAME}\b", re.IGNORECASE))
STASH_REASON = messages.Message(
    "shell_command_rules.STASH_REASON",
    "Blocked: {found}. refs/stash is one stack every worktree of the repo shares, and a stash@{{n}} is a position "
    "that another session's push moves between this check and the command, so no session writes that stack or acts "
    "on a position in it. To move a checkout past files that hold your changes, set aside only those files: git diff "
    "HEAD --binary --output=<patch in your scratchpad> -- <files>, then git restore --staged --worktree -- <files>, "
    "then the fast-forward, then git apply --3way <patch>; never git reset --hard, which discards every other change "
    "in the checkout. A copy under this session's own ref is git stash create (it prints a commit and stores "
    "nothing), then git update-ref refs/sessions/{session}/stash <that commit>; restore it with git stash apply "
    "--index refs/sessions/{session}/stash, verify the result, then git update-ref -d "
    "refs/sessions/{session}/stash. An entry this session pushed onto the stack before is applied by "
    "its commit hash (git stash list shows it with --format=%H %gs), never by its position. Any change to this hook "
    "must be verified with tests/hooks/test_stash_rule.py.",
)
AUTOSTASH_FOUND = messages.Message(
    "shell_command_rules.AUTOSTASH_FOUND",
    "--autostash, which writes the shared stash stack",
)
FOREIGN_REF = messages.Message(
    "shell_command_rules.FOREIGN_REF",
    "a ref under refs/sessions/{owner}, another session's",
)
POSITION_ONLY = messages.Message(
    "shell_command_rules.POSITION_ONLY",
    "git stash {action}, which can name an entry only by a position another session's push moves",
)
STACK_WRITE = messages.Message(
    "shell_command_rules.STACK_WRITE",
    "git stash {words}, which writes the shared stash stack",
)
BARE_STASH = messages.Message("shell_command_rules.BARE_STASH", "(bare)")
NO_COMMIT_NAMED = messages.Message(
    "shell_command_rules.NO_COMMIT_NAMED",
    "git stash {action} naming no commit, which takes stash@{{0}}, whoever pushed it",
)
AT_POSITION = messages.Message(
    "shell_command_rules.AT_POSITION",
    "git stash {action} {target}, a position another session's push can move before the command runs",
)
NOT_A_COMMIT = messages.Message(
    "shell_command_rules.NOT_A_COMMIT",
    "git stash {action} {target}, which names neither this session's ref nor a commit hash",
)
LIST_UNREAD = messages.Message(
    "shell_command_rules.LIST_UNREAD",
    "git stash {action}: the stash list could not be read, so {target} cannot be shown to be this session's",
)
NOT_SET_ASIDE = messages.Message(
    "shell_command_rules.NOT_SET_ASIDE",
    "git stash {action} {target}, a commit this session did not set aside",
)

RE_WORKTREE_REMOVAL = deferred_pattern.deferred(
    lambda: re.compile(
        rf"\b{re.escape(WORKTREE)}\s+{re.escape(REMOVE)}\b|\b(?:{plain_words.alternation(REMOVE_COMMANDS)})\b.*"
        rf"{PATH_SEPARATOR}{re.escape(WORKTREES_FOLDER)}{PATH_SEPARATOR}",
        re.IGNORECASE,
    )
)
RE_REMOVE_COMMAND = deferred_pattern.deferred(
    lambda: re.compile(rf"^(?:{plain_words.alternation(REMOVE_COMMANDS)})$", re.IGNORECASE)
)
RE_CITED_PATH = deferred_pattern.deferred(lambda: re.compile(r"[A-Za-z]:\\[^\s:,;\"'()]+"))

WORKTREE_REMOVAL_REASON = messages.Message(
    "shell_command_rules.WORKTREE_REMOVAL_REASON",
    "Blocked: this removes the worktree {path}, and this session's audit has not been run against it: {problem}. "
    "Run the session-audit skill first (scripts/session_audit.py sync, record every message, re-record each verdict "
    "that cites a file under the worktree with the same line where the work landed, such as the main checkout), "
    "then remove it. A verdict citing a removed worktree stops resolving and reopens as stale-evidence. Any change "
    "to this hook must be verified with tests/hooks/test_shell_command_worktrees.py.",
)
NO_AUDIT = messages.Message("shell_command_rules.NO_AUDIT", "no session audit has been run in this session")
UNRECORDED = messages.Message(
    "shell_command_rules.UNRECORDED",
    "{count} operator message(s) have no verdict ({ids})",
)
CITING = messages.Message("shell_command_rules.CITING", "{count} verdict(s) cite files under it ({ids})")
SHOWN_UNRECORDED = 5
SHOWN_CITING = 8
ID_JOIN = ", "
QUOTE_CHARS = "\"'"
DOUBLE_QUOTE = '"'
PROGRAM_TOKEN = 0
ARGUMENTS_START = 1
NEXT_TOKEN = 1
OPTION_AND_VALUE = 2
ACTION_TOKEN = 0
ACTION_ARGUMENTS = 1
PATH_POSITIONAL = 0
BRANCH_POSITIONAL = 1
AFTER_BRANCH_NAME = 1
REMOVE_TOKEN = 1
REMOVAL_ARGUMENTS = 2
ALL_BUT_NEWEST = -1
OWNER_GROUP = "owner"
COMMAND_GROUP = "command"
SCRIPT_PATH_GROUP = "path"
WHOLE_MATCH = 0

GIT_READONLY_REASON = messages.Message(
    "shell_command_rules.GIT_READONLY_REASON",
    "Auto-approved: git read-only subcommand, single bare invocation, no shell operators, no config-override, "
    "exec-path, upload-pack or output flag.",
)
PREFIX_REASON = messages.Message(
    "shell_command_rules.PREFIX_REASON",
    "Auto-approved by PreToolUse allow tail (prefix: {prefix}) - single bare invocation, no shell operators, no "
    "file redirect.",
)

RE_SHELL_PREFIX_RULE = deferred_pattern.deferred(lambda: re.compile(r"\A(?P<command>[^()*:]+?)(?: \*|:\*)\Z"))
JUDGED_BY_OWN_RULE = frozenset({git_args.GIT})
WILDCARD = "*"
PREFIX_WILDCARD = " *"
LEGACY_PREFIX_WILDCARD = ":*"
ANY_TEXT = ".*"
OPTIONAL_ARGUMENTS = r"(?:\s.*)?"
WHOLE_FORM = r"\A{body}\Z"
FORM_JOIN = ", "
DENYING_MODES = (claude_code_protocol.DEFAULT_PERMISSION_MODE, claude_code_protocol.DONT_ASK_PERMISSION_MODE)
UNALLOWED_REASON = messages.Message(
    "shell_command_rules.UNALLOWED_REASON",
    "Blocked: no permissions.allow rule in the user settings matches this command, so it would stop on the "
    "operator's approval prompt. Write it as one bare command that one of these allowed forms matches: {forms}. "
    'Logic that needs more than one command goes in a script file, run as python "<abs path>" or '
    'pwsh -File "<abs path>".',
)

DENY = "deny"
ALLOW = "allow"
DEFER = "defer"
DENIED = 1
PASSED = 0

RE_SCRIPT_INSTALL = deferred_pattern.deferred(
    lambda: re.compile(
        rf"(?:^|[;{{(|&]|=)\s*(?:&\s*)?(?:{plain_words.alternation(INSTALL_CMDLETS)}|"
        rf"(?:{re.escape(PYTHON)}{EXE_SUFFIX}\s+{re.escape(python_args.MODULE_OPTION)}\s+)?{re.escape(PIP)}3?\s+{re.escape(INSTALL)}|"
        rf"{re.escape(NPM)}(?:\.cmd)?\s+(?:{plain_words.alternation(NPM_INSTALLS)})\s+(?:[^\r\n]*\s)?(?:{plain_words.alternation(NPM_GLOBAL_FLAGS)})\b|"
        rf"(?:{plain_words.alternation(PACKAGE_MANAGERS)})\s+{re.escape(INSTALL)})\b[^\r\n]*"
        rf"|['\"]{re.escape(PIP)}3?['\"]\s*,\s*['\"]{re.escape(INSTALL)}['\"][^\r\n]*",
        re.IGNORECASE | re.MULTILINE,
    )
)
SCRIPT_INSTALL_REASON = messages.Message(
    "shell_command_rules.SCRIPT_INSTALL_REASON",
    "Blocked: {script} installs software ({call}) from inside a script, where no permission prompt reaches the "
    "operator. An install changes the machine for every session on it, so it runs only as its own bare command, "
    "where the operator sees it and approves it.",
)
RE_TOKEN_PUNCTUATION = deferred_pattern.deferred(lambda: re.compile(r"[\"',\[\]]"))


class ShellFiles(ports.FileChecks, Protocol):
    def read_text(self, path: str, *, errors: str) -> str: ...

    def read_lines(self, path: str) -> list[str]: ...


@dataclass(frozen=True)
class Shell:
    files: ShellFiles
    git: ports.GitCalls
    reviewed: Callable[[str], bool]
    prefixes: Callable[[], Sequence[str]]
    allowed: Callable[[], Sequence[str]]
    audits: Callable[[], str]
    record: ErrorRecorder
    data_script: Callable[[str], bool]
    mapped: Callable[[str, Sequence[str]], str | None]

    def without_mapping(self) -> Shell:
        return Shell(
            files=self.files,
            git=self.git,
            reviewed=self.reviewed,
            prefixes=self.prefixes,
            allowed=self.allowed,
            audits=self.audits,
            record=self.record,
            data_script=self.data_script,
            mapped=no_mapping,
        )


def process_shell(adapters: Adapters) -> Shell:
    from harness.hooks import reviewed_code
    from harness.shared import claude_temp, session_home

    def settings() -> object:
        return user_settings.merged_allow(user_settings.settings_paths(adapters.environ), adapters.files)

    return Shell(
        files=adapters.files,
        git=adapters.git,
        reviewed=lambda path: reviewed_code.reviewed(
            path, session_home.workspace_root(adapters.environ), files=adapters.files, run=adapters.run
        ),
        prefixes=lambda: allow_prefixes(settings()),
        allowed=lambda: allowed_forms(settings()),
        audits=lambda: os.path.join(claude_temp.audits_root_of(adapters), SESSION_AUDIT_FOLDER),
        record=adapters.record,
        data_script=functools.partial(data_scripts.holds, adapters.environ, env_names.HARNESS_GIT_WRITE_DATA),
        mapped=functools.partial(skill_commands.mapped_command, environ=adapters.environ, files=adapters.files),
    )


def program_name(token: str) -> str:
    *_, name = re.split(PATH_SEPARATOR, token)
    return name


def runs_inline_code(cmd: str) -> bool:
    try:
        tokens = [token.strip(QUOTE_CHARS) for token in shlex.split(cmd, posix=False)]
    except ValueError:
        words = cmd.split()
        return bool(words) and bool(RE_INTERPRETER.match(program_name(words[PROGRAM_TOKEN].strip(QUOTE_CHARS))))
    if not tokens:
        return False
    interpreter = program_name(tokens[PROGRAM_TOKEN])
    if not RE_INTERPRETER.match(interpreter):
        return False
    return (
        node_inline(tokens[ARGUMENTS_START:])
        if interpreter.lower().startswith(NODE)
        else python_inline(tokens[ARGUMENTS_START:])
    )


def node_inline(arguments: Sequence[str]) -> bool:
    for token in arguments:
        if token == END_OF_OPTIONS:
            return False
        if RE_NODE_INLINE_FLAG.match(token):
            return True
    return False


def python_inline(arguments: Sequence[str]) -> bool:
    skip = False
    for token in arguments:
        if skip:
            skip = False
        elif RE_PYTHON_INLINE_FLAG.match(token):
            return True
        elif token in PYTHON_OPTIONS_WITH_VALUE:
            skip = True
        elif token in (python_args.MODULE_OPTION, END_OF_OPTIONS) or not token.startswith("-"):
            return False
    return False


def session_folder(profile: str, session_id: str) -> str:
    return os.path.join(profile, workspace_names.SOURCE_FOLDER, WORKTREES_FOLDER, session_id)


def session_worktree_path(profile: str, session_id: str, repo: str) -> str:
    return os.path.join(session_folder(profile, session_id), repo)


def same_path(left: str, right: str) -> bool:
    return os.path.normcase(os.path.normpath(left)) == os.path.normcase(os.path.normpath(right))


NO_SUBCOMMAND = -1


def git_subcommand(tokens: Sequence[str]) -> tuple[str | None, int]:
    if not tokens or not RE_GIT_COMMAND.match(program_name(tokens[PROGRAM_TOKEN])):
        return None, NO_SUBCOMMAND
    directory: str | None = None
    index = ARGUMENTS_START
    while index < len(tokens):
        token = tokens[index]
        if token in GIT_GLOBAL_OPTIONS_WITH_VALUE:
            if token == DIRECTORY_OPTION and index + NEXT_TOKEN < len(tokens):
                directory = tokens[index + NEXT_TOKEN]
            index += OPTION_AND_VALUE
            continue
        if token.startswith("-"):
            index += NEXT_TOKEN
            continue
        return directory, index
    return directory, NO_SUBCOMMAND


def names_flag(tokens: Sequence[str], flags: Sequence[str]) -> bool:
    return any(token in flags for token in tokens)


def flag_value(tokens: Sequence[str], flags: Sequence[str]) -> str | None:
    for index, token in enumerate(tokens):
        if token in flags:
            return tokens[index + NEXT_TOKEN] if index + NEXT_TOKEN < len(tokens) else None
        for flag in flags:
            if flag.startswith(END_OF_OPTIONS) and token.startswith(flag + OPTION_VALUE_MARK):
                return token[len(flag + OPTION_VALUE_MARK) :]
    return None


def session_branch_violation(cmd: str, session_id: str | None, profile: str | None) -> messages.Text | None:
    if not session_id or not profile or not RE_GIT_BRANCH_CREATING.search(cmd):
        return None
    tokens = plain_words.command_words(cmd)
    directory, index = git_subcommand(tokens)
    if index == NO_SUBCOMMAND:
        return None
    subcommand = tokens[index]
    rest = tokens[index + NEXT_TOKEN :]
    if subcommand in (CHECKOUT, SWITCH):
        flags = BRANCH_FLAGS if subcommand == CHECKOUT else SWITCH_CREATE_FLAGS
        branch = flag_value(rest, flags)
        if branch == session_id or (branch is None and not names_flag(rest, flags)):
            return None
        named = branch if branch is not None else messages.text(NO_BRANCH)
        return messages.text(CREATING_BRANCH, subcommand=subcommand, branch=named)
    if subcommand != WORKTREE or not rest or rest[ACTION_TOKEN] != ADD:
        return None
    return worktree_add_violation(rest[ACTION_ARGUMENTS:], directory, session_folder(profile, session_id), session_id)


def worktree_add_positionals(arguments: Sequence[str]) -> list[str]:
    positionals: list[str] = []
    skip = False
    for token in arguments:
        if skip:
            skip = False
        elif token in BRANCH_FLAGS or token in WORKTREE_ADD_OPTIONS_WITH_VALUE:
            skip = True
        elif not token.startswith("-"):
            positionals.append(token)
    return positionals


def expected_worktree(directory: str | None, folder: str) -> str:
    repo = os.path.basename(os.path.normpath(directory)) if directory else REPO_PLACEHOLDER
    return os.path.join(folder, repo)


def in_session_folder(path: str, directory: str | None, folder: str) -> bool:
    if directory:
        return same_path(path, expected_worktree(directory, folder))
    return same_path(os.path.dirname(os.path.normpath(path)), folder)


def worktree_add_path(positionals: Sequence[str], directory: str | None) -> str | None:
    path = positionals[PATH_POSITIONAL] if positionals else None
    if path and not os.path.isabs(path) and directory and os.path.isabs(directory):
        return os.path.join(directory, path)
    return path


def worktree_path_problem(path: str | None, directory: str | None, folder: str) -> messages.Text | None:
    if path and os.path.isabs(path) and in_session_folder(path, directory, folder):
        return None
    return messages.text(WRONG_PATH, path=path or messages.text(NO_PATH))


def branch_named(branch: str | None, unnamed: bool) -> str | messages.Text:
    if branch is not None:
        return branch
    return messages.text(NO_BRANCH) if unnamed else messages.text(FOLDER_NAMED_BRANCH)


def worktree_branch_problem(
    arguments: Sequence[str], positionals: Sequence[str], session_id: str
) -> messages.Text | None:
    branch = flag_value(arguments, BRANCH_FLAGS)
    unnamed = branch is None and names_flag(arguments, BRANCH_FLAGS)
    if branch is None and not unnamed and len(positionals) > BRANCH_POSITIONAL:
        branch = positionals[BRANCH_POSITIONAL]
    if branch == session_id:
        return None
    return messages.text(WRONG_BRANCH, branch=branch_named(branch, unnamed))


def worktree_add_violation(
    arguments: Sequence[str], directory: str | None, folder: str, session_id: str
) -> messages.Text | None:
    positionals = worktree_add_positionals(arguments)
    detached = messages.text(DETACHED) if any(flag in arguments for flag in DETACH_FLAGS) else None
    found = (
        detached,
        worktree_path_problem(worktree_add_path(positionals, directory), directory, folder),
        worktree_branch_problem(arguments, positionals, session_id),
    )
    problems = [problem for problem in found if problem is not None]
    return messages.joined(PROBLEM_JOIN, problems) if problems else None


type OwnedStashes = Callable[[str | None, str], set[str] | None]


def owned_stash_commits(directory: str | None, session_id: str, git: ports.GitCalls) -> set[str] | None:
    listed = git.git(directory, *STASH_LIST)
    ref = git.git(directory, *VERIFY_REF, SESSION_STASH_REF.format(session=session_id))
    if listed.returncode != exit_codes.SUCCEEDED:
        return None
    owned = {
        commit.strip().lower()
        for commit, _, subject in (line.partition(NUL) for line in run_output.output_lines(listed))
        if stash_message_is(subject, session_id)
    }
    named = run_output.succeeded_stripped(ref)
    if named:
        owned.add(named.lower())
    return owned


def stash_message_is(subject: str, session_id: str) -> bool:
    _, _, owner = subject.rpartition(STASH_SUBJECT_SEPARATOR)
    return owner.strip() == session_id


def stash_violation(cmd: str | None, session_id: str | None, owned: OwnedStashes) -> messages.Text | None:
    if not session_id or not cmd:
        return None
    if RE_AUTOSTASH.search(cmd):
        return messages.text(AUTOSTASH_FOUND)
    if RE_GIT_WORD.search(cmd):
        owners = [found[OWNER_GROUP] for found in RE_SESSION_REF.finditer(cmd)]
        foreign = [owner for owner in owners if owner.lower() != session_id.lower()]
        if foreign:
            return messages.text(FOREIGN_REF, owner=next(iter(foreign)))
    invocation = stash_invocation(cmd) if RE_GIT_STASH.search(cmd) else None
    if invocation is None:
        return None
    directory, rest = invocation
    return stash_action_violation(rest, directory, session_id, owned)


def stash_invocation(cmd: str) -> tuple[str | None, list[str]] | None:
    tokens = plain_words.command_words(cmd)
    while tokens and tokens[PROGRAM_TOKEN] == CALL_OPERATOR:
        tokens = tokens[ARGUMENTS_START:]
    directory, index = git_subcommand(tokens)
    if index == NO_SUBCOMMAND or tokens[index] != STASH:
        return None
    return directory, tokens[index + NEXT_TOKEN :]


def stash_action_violation(
    rest: Sequence[str], directory: str | None, session_id: str, owned: OwnedStashes
) -> messages.Text | None:
    named = bool(rest) and not rest[ACTION_TOKEN].startswith("-")
    action = rest[ACTION_TOKEN] if named else STASH_DEFAULT_ACTION
    arguments = rest[ACTION_ARGUMENTS:] if named else rest
    if action in STASH_READS:
        return None
    if action in STASH_BY_COMMIT:
        return stash_restore_violation(action, arguments, directory, session_id, owned)
    if action in STASH_POSITION_ACTIONS:
        return messages.text(POSITION_ONLY, action=action)
    return messages.text(STACK_WRITE, words=plain_words.SPACE.join(rest) or messages.text(BARE_STASH))


def stash_restore_violation(
    action: str, arguments: Sequence[str], directory: str | None, session_id: str, owned: OwnedStashes
) -> messages.Text | None:
    positionals = [token for token in arguments if not token.startswith("-")]
    named = positionals[AFTER_BRANCH_NAME:] if action == BRANCH else positionals
    if not named:
        return messages.text(NO_COMMIT_NAMED, action=action)
    target = next(iter(named))
    if target.lower() == SESSION_STASH_REF.format(session=session_id).lower():
        return None
    if RE_STASH_REF.match(target):
        return messages.text(AT_POSITION, action=action, target=target)
    if not RE_STASH_COMMIT.match(target):
        return messages.text(NOT_A_COMMIT, action=action, target=target)
    commits = owned(directory, session_id)
    if commits is None:
        return messages.text(LIST_UNREAD, action=action, target=target)
    if not any(commit.startswith(target.lower()) for commit in commits):
        return messages.text(NOT_SET_ASIDE, action=action, target=target)
    return None


def removal_target(cmd: str, profile: str | None) -> str | None:
    if not RE_WORKTREE_REMOVAL.search(cmd):
        return None
    tokens = plain_words.command_words(cmd)
    directory, index = git_subcommand(tokens)
    if index != NO_SUBCOMMAND:
        return git_worktree_removal(tokens[index:], directory)
    if not tokens or not RE_REMOVE_COMMAND.match(tokens[PROGRAM_TOKEN]) or not profile:
        return None
    return next(
        (token for token in tokens[ARGUMENTS_START:] if not token.startswith("-") and worktree_folder(token, profile)),
        None,
    )


def git_worktree_removal(subcommand: Sequence[str], directory: str | None) -> str | None:
    if subcommand[ACTION_TOKEN] != WORKTREE or len(subcommand) <= REMOVE_TOKEN or subcommand[REMOVE_TOKEN] != REMOVE:
        return None
    paths = [token for token in subcommand[REMOVAL_ARGUMENTS:] if not token.startswith("-")]
    if not paths:
        return None
    target = next(iter(paths))
    return os.path.join(directory, target) if directory and not os.path.isabs(target) else target


def worktree_folder(token: str, profile: str) -> bool:
    root = os.path.normcase(os.path.normpath(os.path.join(profile, workspace_names.SOURCE_FOLDER, WORKTREES_FOLDER)))
    path = os.path.normcase(os.path.normpath(token))
    return allowed_paths.beneath(path, root) and len(os.path.relpath(path, root).split(os.sep)) <= WORKTREE_DEPTH


def audit_rows(path: str, files: ShellFiles) -> list[dict[str, Any]] | None:
    try:
        lines = files.read_lines(path)
    except OSError:
        return None
    rows: list[dict[str, Any]] = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get(claude_code_protocol.BLOCK_ID), str):
            rows.append(row)
    return rows


def short_ids(ids: Sequence[str], shown: int) -> str:
    return ID_JOIN.join(message_id[: safe_names.SHORT_ID_LENGTH] for message_id in ids[:shown])


def cited_paths(evidence: object) -> list[str]:
    return RE_CITED_PATH.findall(evidence) if isinstance(evidence, str) else []


def worktree_removal_problem(target: str, session_id: str, shell: Shell) -> messages.Text | None:
    folder = os.path.join(shell.audits(), session_id)
    cataloged = audit_rows(os.path.join(folder, claude_temp.MESSAGES_JSONL), shell.files)
    if cataloged is None:
        return messages.text(NO_AUDIT)
    verdicts = {
        row[claude_code_protocol.BLOCK_ID]: row
        for row in audit_rows(os.path.join(folder, claude_temp.AUDIT_VERDICTS), shell.files) or []
    }
    ordered = [
        row[claude_code_protocol.BLOCK_ID]
        for row in sorted(cataloged, key=lambda row: (bool(row.get(ROW_TS)), str(row.get(ROW_TS))))
    ]
    unrecorded = [message_id for message_id in ordered[:ALL_BUT_NEWEST] if message_id not in verdicts]
    if unrecorded:
        return messages.text(UNRECORDED, count=len(unrecorded), ids=short_ids(unrecorded, SHOWN_UNRECORDED))
    prefix = os.path.normcase(os.path.normpath(target)) + os.sep
    citing = sorted(
        message_id
        for message_id, row in verdicts.items()
        if any(
            os.path.normcase(os.path.normpath(path)).startswith(prefix) for path in cited_paths(row.get(ROW_EVIDENCE))
        )
    )
    if citing:
        return messages.text(CITING, count=len(citing), ids=short_ids(citing, SHOWN_CITING))
    return None


def allow_prefixes(settings: object) -> tuple[str, ...]:
    prefixes = []
    for body in user_settings.allow_rules(settings, claude_code_protocol.POWERSHELL):
        found = RE_SHELL_PREFIX_RULE.match(body)
        if found and found[COMMAND_GROUP].split()[PROGRAM_TOKEN].lower() not in JUDGED_BY_OWN_RULE:
            prefixes.append(found[COMMAND_GROUP] + plain_words.SPACE)
    return tuple(prefixes)


def allowed_forms(settings: object) -> tuple[str, ...]:
    forms = user_settings.allow_rules(settings, claude_code_protocol.POWERSHELL)
    return (WILDCARD, *forms) if user_settings.allows_whole_tool(settings, claude_code_protocol.POWERSHELL) else forms


def form_pattern(form: str) -> re.Pattern[str]:
    if form.endswith(LEGACY_PREFIX_WILDCARD):
        form = form[: -len(LEGACY_PREFIX_WILDCARD)] + PREFIX_WILDCARD
    if form.endswith(PREFIX_WILDCARD):
        body = wildcard_body(form[: -len(PREFIX_WILDCARD)]) + OPTIONAL_ARGUMENTS
    else:
        body = wildcard_body(form)
    return re.compile(WHOLE_FORM.format(body=body), re.DOTALL | re.IGNORECASE)


def wildcard_body(head: str) -> str:
    return ANY_TEXT.join(re.escape(part) for part in head.split(WILDCARD))


def form_allows(command: str, forms: Sequence[str]) -> bool:
    return any(form_pattern(form).match(command) for form in forms)


def test_intent(text: str | None, pattern: re.Pattern[str]) -> bool:
    if not text:
        return False
    if pattern.search(text):
        return True
    return bool(pattern.search(RE_TOKEN_PUNCTUATION.sub(" ", text)))


def denies_unlisted(mode: str | None) -> bool:
    return mode is None or mode in DENYING_MODES


def evaluate(
    cmd: str | None,
    session_id: str | None = None,
    profile: str | None = None,
    *,
    shell: Shell | Adapters,
    mode: str | None = None,
) -> tuple[str, messages.Text | None, int]:
    for pattern, reason in INTENT_RULES:
        if test_intent(cmd, pattern):
            return DENY, messages.text(reason), DENIED
    if not cmd:
        return DEFER, None, PASSED
    shell = built(shell, process_shell)
    refusal = (
        command_refusal(cmd, session_id, profile, shell)
        or script_body_refusal(cmd, session_id, profile, shell)
        or mapped_refusal(cmd, session_id, profile, shell)
        or shape_refusal(cmd)
    )
    if refusal:
        return DENY, refusal, DENIED
    return allow_tail(cmd.strip(), shell.prefixes(), shell.allowed() if denies_unlisted(mode) else ())


def owned_by(shell: Shell) -> OwnedStashes:
    return lambda directory, session_id: owned_stash_commits(directory, session_id, shell.git)


def command_refusal(cmd: str, session_id: str | None, profile: str | None, shell: Shell) -> messages.Text | None:
    found = session_branch_violation(cmd, session_id, profile)
    if found and session_id and profile:
        directory, _ = git_subcommand(plain_words.command_words(cmd))
        path = expected_worktree(directory, session_folder(profile, session_id))
        return messages.text(SESSION_BRANCH_REASON, branch=session_id, path=path, found=found)
    if not session_id:
        return None
    return line_refusal(cmd, session_id, profile, shell)


def script_text(script_path: str, shell: Shell) -> str | None:
    try:
        return shell.files.read_text(script_path, errors=text_lines.REPLACE)
    except Exception as hook_error:
        shell.record(hook_error)
        return None


def script_body_refusal(cmd: str, session_id: str | None, profile: str | None, shell: Shell) -> messages.Text | None:
    m = RE_SCRIPT_CALL.match(cmd)
    script_path = m.group(SCRIPT_PATH_GROUP).strip(DOUBLE_QUOTE) if m else None
    if not script_path or not shell.files.is_file(script_path):
        return None
    body = script_text(script_path, shell)
    if body is None:
        return None
    found = messages.text(SCRIPT_FOUND, script=script_path)
    if session_id:
        for line in body.splitlines():
            reason = line_refusal(line.strip(), session_id, profile, shell)
            if reason:
                return messages.concatenated(reason, found)
    install = RE_SCRIPT_INSTALL.search(body)
    if install and not shell.reviewed(script_path):
        return messages.text(SCRIPT_INSTALL_REASON, script=script_path, call=install.group(WHOLE_MATCH).strip())
    return intent_refusal(body, script_path, data=shell.data_script(script_path))


def no_mapping(path: str, arguments: Sequence[str]) -> str | None:
    return None


def mapped_refusal(cmd: str, session_id: str | None, profile: str | None, shell: Shell) -> messages.Text | None:
    m = RE_SCRIPT_CALL.match(cmd)
    if not m:
        return None
    mapped = shell.mapped(m.group(SCRIPT_PATH_GROUP).strip(DOUBLE_QUOTE), plain_words.command_words(cmd[m.end() :]))
    if mapped is None:
        return None
    decision, reason, _ = evaluate(mapped, session_id, profile, shell=shell.without_mapping())
    return reason if decision == DENY else None


def line_refusal(line: str, session_id: str, profile: str | None, shell: Shell) -> messages.Text | None:
    stash = stash_violation(line, session_id, owned_by(shell))
    if stash:
        return messages.text(STASH_REASON, found=stash, session=session_id)
    target = removal_target(line, profile)
    problem = worktree_removal_problem(target, session_id, shell) if target else None
    return messages.text(WORKTREE_REMOVAL_REASON, path=target, problem=problem) if problem else None


def intent_refusal(body: str, script_path: str, *, data: bool) -> messages.Text | None:
    if not body or data:
        return None
    reason = next((reason for pattern, reason in INTENT_RULES if test_intent(body, pattern)), None)
    if reason is None:
        return None
    return messages.concatenated(
        messages.text(reason),
        messages.text(SCRIPT_FOUND, script=script_path),
        messages.text(EXEMPT_ADVICE, variable=env_names.HARNESS_GIT_WRITE_DATA),
    )


def shape_refusal(cmd: str) -> messages.Text | None:
    for pattern, reason in (
        (RE_CD_CHAIN, CD_CHAIN_REASON),
        (RE_PUSHD, PUSHD_REASON),
        (RE_SHELL_OPERATOR, SHELL_OPERATOR_REASON),
        (RE_DOUBLED_BACKSLASH, DOUBLED_BACKSLASH_REASON),
    ):
        if pattern.search(cmd):
            return messages.text(reason)
    t = cmd.strip()
    if RE_POWERSHELL_CALL.search(t) and not t.lower().startswith(PWSH_FILE.lower() + " "):
        return messages.text(PWSH_FLAGS_REASON)
    return messages.text(INLINE_CODE_REASON) if runs_inline_code(t) else None


def allow_tail(t: str, prefixes: Sequence[str], allowed: Sequence[str] = ()) -> tuple[str, messages.Text | None, int]:
    words = RE_QUOTED_ARGUMENT.sub("", t)
    if RE_REDIRECT.search(words) or RE_PIP_INSTALL.search(words):
        return DEFER, None, PASSED
    if RE_GIT_READONLY.search(t) and not RE_GIT_DANGEROUS_FLAG.search(t):
        return ALLOW, messages.text(GIT_READONLY_REASON), PASSED
    for prefix in prefixes:
        if t.lower().startswith(prefix.lower()):
            return ALLOW, messages.text(PREFIX_REASON, prefix=prefix.strip()), PASSED
    if not allowed or form_allows(t, allowed):
        return DEFER, None, PASSED
    return DENY, messages.text(UNALLOWED_REASON, forms=FORM_JOIN.join(allowed)), DENIED


def message_commands(texts: Sequence[str]) -> list[str]:
    return [
        RE_TEMPLATE_SLOT.sub(FILLED_SLOT, found.group(MESSAGE_COMMAND_GROUP))
        for text in texts
        for found in RE_MESSAGE_COMMAND.finditer(text)
    ]


def message_command_allowed(command: str) -> bool:
    if any(test_intent(command, pattern) for pattern, _ in INTENT_RULES) or shape_refusal(command):
        return False
    program = next(program for program in MESSAGE_PROGRAMS if command.startswith(program))
    decision, _, _ = allow_tail(command, [program + " "])
    return decision == ALLOW


def refused_message_commands(texts: Sequence[str]) -> list[str]:
    return [command for command in message_commands(texts) if not message_command_allowed(command)]
