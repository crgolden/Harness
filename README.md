# Harness

[![Gate](https://github.com/crgolden/Harness/actions/workflows/ci.yml/badge.svg)](https://github.com/crgolden/Harness/actions/workflows/ci.yml)

[![Quality gate](https://sonarcloud.io/api/project_badges/quality_gate?project=crgolden_Harness)](https://sonarcloud.io/summary/new_code?id=crgolden_Harness)

Hooks and skills for [Claude Code](https://code.claude.com) that keep a session working toward a goal its operator
set, until the work is finished and proven:

- **A Stop hook** that lets a turn end only on an earned stop: a closing question, a `NEEDED:` line naming
  something only the operator can supply, a declared wait, or a `DONE:` carrying the proof. Every refusal names the
  step that earns the next stop. The rules a session reads are `harness/hooks/stop-hook-rules.txt`; the design is
  [STOP-HOOK.md](STOP-HOOK.md).
- **PreToolUse and PostToolUse checks**, run by one dispatcher: a goal before any tool, a declared work product, gate
  cadence, read scope, protected paths, shell command rules and more. The design is
  [PRETOOLUSE-HOOK.md](PRETOOLUSE-HOOK.md); the map of every check is
  [skills/hook-status/HOOKS-AND-GATES.md](skills/hook-status/HOOKS-AND-GATES.md).
- **One entry point for every transcript read**, `harness/transcripts`: a per-transcript index each hook call
  extends by the bytes appended since the last one. Who reads what, and the rule that holds every other read to it,
  is [TRANSCRIPT-READS.md](TRANSCRIPT-READS.md).
- **Skills** under `skills/`: audits of docs, memory, backlogs, repos, configuration and the session itself, the
  session record a session keeps for its operator, and hook and gate status. A skill whose work is specific to
  one fleet (`fleet-audit`, `machine-audit`, `sdlc-audit`, `version-audit`, `observability-audit`, `triage-audit`,
  `coordination`'s poke, `config-audit`'s dump) is a thin stub that runs the command you configure.
- **An optional triage profile** for an unattended agent: [TRIAGE.md](TRIAGE.md).

How the code is laid out is [ARCHITECTURE.md](ARCHITECTURE.md); how it is tested is [TESTING.md](TESTING.md); how
its report pages are styled is [DESIGN.md](DESIGN.md).

## Prerequisites

- Claude Code.
- Python 3.15 on `PATH` as `python`. The hooks use the standard library alone; the tests need
  `requirements-dev.txt`.
- git.
- Windows, Linux or macOS. Every Windows-only call has a POSIX arm beside it (the file lock, the reader and replace
  fallbacks, the temp-folder paths, the named pipe, process liveness), chosen by `ON_WINDOWS` in
  `harness/shared/os_names.py`. mypy checks each arm on its own platform: the `Mypy` step treats `ON_WINDOWS` as true
  and the `Mypy for Linux` step as false, and the POSIX arms reach the lock module through a typed protocol loaded at
  run time. CI runs the tests on `windows-latest` only, so the POSIX arms are type-checked but not exercised by a CI
  job.
- PowerShell 7 and a gate library, only to run the gate (see Gate).

## Install

Clone the repository, then wire it up one of two ways.

### As a plugin

The repository is a Claude Code plugin: `.claude-plugin/plugin.json`, `hooks/hooks.json` and `skills/`. Install it
with Claude Code's plugin commands from a marketplace that lists the clone. The plugin registers PreToolUse,
PostToolUse, PostToolBatch, SessionStart, Stop, UserPromptSubmit, MessageDisplay, PermissionRequest and FileChanged, and offers one
option, `messages`, a message override file (see Messages).

### From a project settings file

[settings/settings.sample.json](settings/settings.sample.json) holds the hook entries and the `env` values to put in
the workspace's `.claude/settings.local.json`, so the hooks run only in sessions started in that workspace. Each
launcher is a `python -c` program that finds the clone at `HARNESS_ROOT`, joined onto the project folder Claude Code
hands every hook (`CLAUDE_PROJECT_DIR`), so `HARNESS_ROOT` may be relative to it or absolute. A launcher that finds
no clone fails closed: PreToolUse denies, Stop blocks, and the prompt check refuses a goal, each naming the
setting. Link each skill you want into `<workspace>\.claude\skills\<name>`.

## Configuration

Nothing beyond `HARNESS_ROOT` (settings form) is required. Every other value is optional, and every check that reads
one does nothing when it is unset. Put the `HARNESS_*` values in the settings file's `env`;
[settings/settings.sample.json](settings/settings.sample.json) shows each with an example value. Claude Code copies an
`env` value as written, so a value naming a folder is relative or spelled out in full, never `~` or `%VAR%`;
`GATE_STATE_ROOT` is the exception, since each of its readers expands `%VAR%` in it.
`GATE_LIBRARY` and `GATE_STATE_ROOT` go in the same `env`: a gate a session runs inherits them. A gate run from a
terminal or a scheduled task reads no settings file, so that process sets both itself. Name the folder the hooks
default to, `gate-state` inside the account's `claude` temp folder, so every reader shares one slot and nothing is kept
outside that folder.

| Variable | Unset | Set |
|---|---|---|
| `HARNESS_ROOT` | the settings launchers fail closed | the clone, relative to the project folder or absolute |
| `HARNESS_WORKSPACE` | a skill script run from a tool call refuses (`set HARNESS_WORKSPACE`); hooks use `CLAUDE_PROJECT_DIR` | the workspace folder, for skill scripts (Claude Code gives `CLAUDE_PROJECT_DIR` to hooks only): `.` when sessions start in the workspace, or absolute. A relative value resolves against `CLAUDE_PROJECT_DIR` in a hook, whatever folder the session has moved to, and against the tool call's working folder in a skill script |
| `HARNESS_RUN_QUEUE_PIPE` | `run_queue_cli.py` refuses, so whatever calls it keeps its own queue | the named pipe of the service that keeps this machine's run queue (ARCHITECTURE.md, "Run queue") |
| `HARNESS_CARETAKER_INSTRUCTIONS` | a caretaker run gets no section to follow for an outside event or a follow-up, and reads both as data | the workspace-relative markdown file whose sections say what a run does with an outside event (`Events from <source>`) or a follow-up that names one (ARCHITECTURE.md, "Caretaker runs") |
| `HARNESS_OPERATOR_PUBLIC_KEY` | no answer in a session record counts, and `start` says so | the public key of the app the operator answers in: its RSA modulus, big-endian, in base64, with exponent 65537 (ARCHITECTURE.md, "Session records") |
| `HARNESS_MESSAGES` | the built-in messages | a message override file, relative to the workspace or absolute |
| `HARNESS_REPO_GUIDE` | the audits know no guide folder | a workspace-relative template naming `{repo}`, each repo's agent guide; the docs, memory and repos audits take the guide folder from it, and no hook makes a session read one |
| `HARNESS_DOCS_FOLDER` | no workspace docs folder | the workspace-relative folder holding the workspace's private docs |
| `HARNESS_STATUS_DOCS` | no doc is status-bearing by name | the file names of status-bearing docs (a backlog, an audit ledger), separated by the platform's path separator, which the doc-state check and the prose reminder leave alone |
| `HARNESS_GATE_STEP_DATA` | every script a command runs is judged for gate steps | workspace-relative scripts, separated by the platform's path separator, whose gate-step strings are data, so running one is no gate |
| `HARNESS_GIT_WRITE_DATA` | every script a command runs is judged for git writes | workspace-relative scripts, separated by the platform's path separator, whose `git commit` and `git push` strings are test data |
| `HARNESS_PEER_WAIT_MAX_SECONDS` | no wait on a peer session measures true | how recently a peer must have changed the files a session waits on |
| `HARNESS_QUEUE_HEAD_EXPIRY_SECONDS` | no gate-queue head expires | how long the first session in the gate queue may leave a free slot untaken |
| `HARNESS_HOOK_BUDGET_MILLISECONDS` | 2000 | every hook run's budget, whatever its event; a slower run shows a system message naming its slowest check, or reading the input or setting up when that took longest |
| `HARNESS_SKILL_COMMANDS` | a fleet stub refuses, naming this variable | a JSON file mapping each stub skill and action to its command line ([sample](skills/skill-commands.sample.json), [schema](skills/skill-commands.schema.json)) |
| `HARNESS_FLEET_MANIFEST` | the docs-audit repository checks refuse, naming this variable | a workspace-relative JSON file whose `repos` rows each carry a repository `name` |
| `HARNESS_MASTER_WAKE_TASK` | a master session's `IDLE:` is refused, since no wake task is known | the scheduled task that wakes a master session |
| `HARNESS_QUICK_EDIT_COMMAND` | nothing restores the console's quick-edit mode after the classic renderer is set on Windows Server 2019 | a JSON list of words, run detached in the workspace at session start on that platform, that restores quick-edit mode |
| `HARNESS_TRIAGE_ROOT` | the triage hooks refuse everything | the triage account's profile folder ([TRIAGE.md](TRIAGE.md)) |
| `GATE_LIBRARY` | no gate runs; the cadence check judges no library load | the gate library script (see Gate) |
| `GATE_STATE_ROOT` | `gate-state` inside the account's `claude` temp folder | the folder the gate library writes its slot, queue and records in; `%VAR%` is expanded |

A launcher you run outside Claude Code may set a role: `MASTER_SESSION` (a master session that keeps a standing
goal), `MASTER_WAKE` (a turn its wake task started) or `HARNESS_SESSION_POKE` (a turn another session's poke
started). `caretaker_run_cli.py` sets `HARNESS_CARETAKER_RUN` itself, for a run that works one event with nobody
watching (ARCHITECTURE.md, "Caretaker runs"). A session that `session_command_cli.py` starts or resumes has no role
unless it already works such events (ARCHITECTURE.md, "Session commands"). With none set, a session is an ordinary one.

State lives in the account root, a `claude` folder in the account's local temp folder that
`harness/shared/claude_temp.py` alone computes (`CLAUDE_CODE_TMPDIR` names Claude Code's own scratch). Nothing
machine-specific is written outside it. Every reader treats a missing file as a fresh start.

### Messages

A refusal is a fixed head and a body you can override, for a localized or a workspace-specific wording.
`messages/defaults.json` holds every default by key, and its `$schema` key names `messages/messages.schema.json`
for an editor to check a copy's shape against; copy it, keep the keys you change, and point `HARNESS_MESSAGES` (or
the plugin's `messages` option) at the copy. `python
harness/entries/messages_cli.py check [<file>]` names any key no message holds and any value whose placeholders
differ from the default's. A key the file lacks, or a value that fails the check, keeps its default.

## Run the tests

```
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
python -m pytest integration -q --basetemp=.state
```

## Gate

Every change passes the repository's gate, the steps in `gate.steps.psd1`, which mirror
`.github/workflows/ci.yml`. `gate.ps1` hands the manifest to a gate library: set `GATE_LIBRARY` to that library's
entry script, then run

```
pwsh -File gate.ps1
```

It prints a step table and ends on a `GATE:` line. Without a library, run the workflow's `run:` steps in order; the
same commands judge the change in CI.
