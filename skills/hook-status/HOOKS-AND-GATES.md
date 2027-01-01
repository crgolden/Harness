# Hooks and gates: the map

Every Claude Code hook this workspace registers, every check those hooks run, the gate run they judge, and the order a message meets them in,
drawn as Mermaid flowcharts. This file is the map; the reasons behind each hook stay with their owners:
`PRETOOLUSE-HOOK.md` (the dispatcher and every PreToolUse check), `STOP-HOOK.md` (the Stop hook),
`harness/hooks/stop-hook-rules.txt` (what earns a stop, the detail behind the short card every session starts with) and the gate protocol
the workspace keeps beside its repositories. Each diagram is one file in `diagrams/`, the only copy:
`scripts/hook_status.py` reads them to render the page with the live state of every session.

## Registration

`settings/settings.sample.json` holds the command for every event, registered in the workspace's project settings. Each command is a short `python -c` bootstrap that joins `CLAUDE_PROJECT_DIR` and the settings value `HARNESS_ROOT`
to find this clone and runs a file from it, so the live hooks change only with the clone, and a launcher that
cannot load fails closed.

| Event | Matcher | Bootstrap runs | When the checkout is missing or broken |
|---|---|---|---|
| `SessionStart` | every source (startup, resume, clear, compact) | `harness\launch_session_start.py` -> `adapters\session_start_io.py` | reports to the operator and tells the agent to read the rules card itself |
| `PreToolUse` | `*` | `harness\launch_dispatcher.py` -> `entries\hook_dispatcher.py` -> `invoke_hook_dispatcher.py` | denies every tool but `SendMessage`, `ListAgents`, `ToolSearch` |
| `PostToolUse` | `*` | the same launcher, `PostToolUse` branch | reports that the edit was not checked |
| `UserPromptSubmit` | every prompt | `harness\launch_prompt.py` -> `entries\prompt_hook.py` -> `prompt_check.py` | holds back `/goal` and `GOAL:` prompts only |
| `Stop` | every turn end | `harness\launch_stop.py` -> `entries\stop_hook.py` -> `stop_check.py` | blocks every stop |
| `MessageDisplay` | every message shown | `entries\message_display_hook.py` -> `message_display_check.py` | the message shows unchecked |
| `PermissionRequest` | `*` | `entries\permission_request_hook.py` -> `permission_requests.py` | only the terminal's prompt can answer |
| `FileChanged` | the files SessionStart names (`watchPaths`), with `asyncRewake` | `entries\file_changed_hook.py` -> `invoke_session_activity.py` | nothing wakes an idle session |

Claude Code's own `/goal` registers a second `Stop` hook while a goal is active. It is the platform's, not this
repository's, and the charts show where it sits.

## A message through every hook and check

The PreToolUse dispatcher imports every check registered for the tool, judges them all at once and waits for every one, and
merges the verdicts the way the host merges separate hooks: a failure to judge is a deny, then deny beats ask beats
allow, and a defer from every check hands the call to `permissions.allow` and the permission mode. A `PostToolUse`
reminder can only add context, because the edit is already on disk.

The chart: [diagrams/message.mmd](diagrams/message.mmd).

### Every hook

Every hook, the event it fires for, its module, what it judges, its answers and its tests are the rows of
[hooks.json](../../harness/skills/hook_status/hooks.json), which the report page renders as its table.

## The Stop hook's decision

The signals are alternative allow paths, so the order among them changes nothing; the vetoes run after the
disjunction and each one blocks whatever signal was earned, with the operator's own grant and a quoted `REFUSING:`
carved out. The block reason names only the check that failed; `stop-hook-rules.txt` holds the rules behind it.

The chart: [diagrams/stop.mmd](diagrams/stop.mmd).

Every decision lands in `claude-stop-hook\decisions.log` as `<time>\t<session>\t<signal>`, and the facts it was
judged on in `facts.log` beside it; the per-turn block count is `<session>.json` in the same folder and the asks
delivered since the operator last wrote are `<session>.question.json`.

## A gate run

The gate-cadence hook judges the launch; the gate library's `GateCommon.ps1`, which each app gate loads through the
`GATE_LIBRARY` variable, runs the gate; the record it writes is what
`gate_status.py` and the status page read.

The chart: [diagrams/gate.mmd](diagrams/gate.mmd).

## The state the hooks write, and where

| State | Path | Written by | Read by |
|---|---|---|---|
| Session registry | `~/.claude/sessions/<pid>.json` (name, status, `waitingFor`, pid, `procStart`, `pidDomain`) | Claude Code | the Stop hook's peer check, `hook_status.py` |
| Transcript | `~/.claude/projects/<slug>/<session>.jsonl` | Claude Code | every check that needs the session's history |
| Stop hook decisions and facts | `<account root>\claude-stop-hook\decisions.log`, `facts.log` | `stop_check.py` | `find_stop_hook_misfires_cli.py`, `hook_status.py` |
| Stop hook per-session state | `<account root>\claude-stop-hook\<session>.json` (block count and the run of refusals with no tool call), `.question.json` (delivered asks), `.goal.json` (goal latch), `.repos.json` and `.written.json` (files the session wrote), `.branches.json` (branches it made) | `stop_check.py`, `goal_pin.py` | the same |
| Transcript store | `<account root>\transcript-store\<key>.sqlite` (an index of each transcript's lines and calls, and the classifiers' verdicts on its calls) | `harness.transcripts.session`, for every hook that asks it | the same |
| Gate-cadence ledger | `<account root>\gate-cadence-cache\work-products\` (the work-product ledger) | `work_product_closure.py` | the cadence hook, the Stop hook's gate checks |
| Work-product declaration | `<account root>\work-products\<session>.json` | the session | the cadence hook, the Stop hook, `hook_status.py` |
| Gate record and per-step carry | `<Gates state root>\records\<checkout key>\<Repo>.<MACHINE>.last.json`, `<Repo>.<MACHINE>.json`, one folder per checkout on this account's local disk (`claude_temp.gate_records_dir_of`); a file-tool write there denies and ejects | `GateCommon.ps1` | `gate_status.py`, the cadence hook, the Stop hook, `hook_status.py` |
| Gate slot | `<Gates state root>\gate-slot.lock` (`Get-GateStateRoot`) (per account, the same for every logon session; byte 0 locked for the gate's life, so a read of it fails while a gate holds the slot) and `gate-slot.json` (the holder) | `GateSlot.ps1` | the cadence hook, `hook_status.py` |
| Quarantine record | `<account root>\claude-hooks.quarantine\<session>.json` | `session_quarantine.py` through the dispatcher | the dispatcher, the Stop hook, `hook_status.py` |
| Session record | `<account root>\agent-sessions\<session>.json`, and the operator's signed part in `operator\<session>.json` beside it | `session_record_cli.py`; the sync service alone writes the operator's part | the goal check, the Stop hook, the message display, the session activity notices |
| Commit cards | `<account root>\parking-lot\<session>\commits\<key>.json` | `parking_lot.py` | the card check, the Stop hook, the session record |

`<account root>` is what `claude_temp.account_root_of` and `Get-ClaudeAccountRoot` return: the account's `claude` temp
folder, in its long spelling, the same for every logon even where Remote Desktop gives each session a numbered temp
folder of its own. Nothing machine-specific is written outside it, and nothing reads session state anywhere else.
