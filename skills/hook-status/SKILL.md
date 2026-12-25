---
name: hook-status
description: Say which hook or gate every Claude Code session on this machine is stuck on right now, and show the map of every hook and gate as Mermaid flowcharts. Reads the session registry (~/.claude/sessions), each transcript's tail (open tool calls, PreToolUse denials, Stop blocks, /goal records, hook timeouts), the Stop hook's decision log and state, the work-product declarations, the gate records and the machine's gate slot; never a session's own account of itself. Use when the operator asks why a session is stuck, what a session is waiting on, which check denied it, whether the Stop hook is blocking it, is anyone gating, is the gate slot held, what are all the sessions doing, which hooks do we have, how does a message flow through the hooks, show me the hook flowchart, the gate flowchart, the stop hook flowchart, document the hooks and gates, hook status page, session status page, or says a session is frozen, hung, not responding, spinning, or stuck on a permission prompt. Runs no gate, build or test.
---

# Hook status

One reader, `scripts/hook_status.py`, and one map, `HOOKS-AND-GATES.md`. The reader says where each session stands
against the hooks and gates from what the hooks themselves wrote; the map says what the hooks and gates are and in
what order a message meets them. The rationale for each hook stays with its owner (Harness's `PRETOOLUSE-HOOK.md` and
`STOP-HOOK.md`); nothing here restates it.

## Procedure

1. Run `python "<this skill's base directory>\scripts\hook_status.py"` and answer from its output: one line per
   session with the hook or gate it is stuck on and the hook's own reason, then the gate slot, any RUNNING gate
   record and any quarantine record. `--json` gives the same as data.
2. For the page, write it and publish it: `python "<base>\scripts\hook_status.py" --out "<scratchpad>\hook-status.html" --for-artifact`,
   then `publish_files` on that file (title `Hook and Gate Watch`, icon `pulse`). The artifact renders the Mermaid
   blocks itself, which is what `--for-artifact` leaves the script tag out for. Without the flag the file is a
   complete page that loads Mermaid from cdnjs and opens from disk.
3. For the map alone, `--diagrams` prints the three Mermaid sources, kept one per file in `diagrams/`, which
   `HOOKS-AND-GATES.md` links to.

## How a session's state is read

| The page says | Measured from |
|---|---|
| waiting on the operator | the registry entry's `status: waiting` and `waitingFor` (a permission prompt), with the open tool call's age from the transcript |
| denied by `<check>` | the newest transcript record is a tool result opening `PreToolUse:<Tool> hook error:`; the check is the one whose own reason text the denial carries (`load_signatures` reads every `*_REASON` constant from the live check modules) |
| blocked by the Stop hook (`block:<tag>`) | the newest record is a Stop `hook_additional_context` attachment (or a `Stop hook feedback:` record) opening `STOP HOOK:`, with no `turn_duration` record after it; the tag is the newest line for the session in `claude-stop-hook\decisions.log` |
| held by /goal | the newest record is `Stop hook feedback:` from Claude Code's own /goal hook (it opens with the condition in brackets) and the turn has not ended |
| in a `<Tool>` call | the newest assistant record is a `tool_use` with no `tool_result` yet; past 600 s (Claude Code's default hook timeout, which no hook entry lowers) the hook budget is spent, so the tool runs or a prompt is open |
| gating `<Repo>` | that, and a RUNNING gate record naming this session, with its current step |
| a reply to `<peer>` is owed | `peer_message_check.decide` on the transcript answers deny |
| idle after an earned stop / turn ended over /goal | a `turn_duration` record newer than the newest assistant record; the stop signal comes from `decisions.log` |
| ejected | the quarantine's own judgment (`session_quarantine.quarantined`): a standing record, else an eject in the transcript, either newer than any release the operator wrote |
| process gone | the registry entry's pid is not running, or its creation time differs from the recorded `procStart` (off Windows, it began after the entry's `updatedAt`) |

A session is on this machine when its entry's `pidDomain` is this session's own (the Windows form of the machine name
when this session has no entry). One registered on another machine is listed as such: the registry syncs across machines, its process cannot
be checked from here, and its transcript tail is read as it synced.

## Rules

- **Run no gate to answer this.** The reader opens files and queries the registry; it runs no step.
- **A chip is a measurement, the detail is the hook's own words.** Quote the detail when reporting why a session is
  stuck; never paraphrase a hook's reason into a different cause.
- **Never answer from the conversation.** A peer's "I'm gating" is a claim; the gate record and the slot are the
  measurement.
- **The unit suite is the proof.** `tests/skills/hook_status/` builds registry entries, transcripts, stop-hook logs,
  gate records and a held slot in memory and pins every row above in both directions; Harness's gate runs it with the
  other unit tests, and its `Hook-status data lint` step holds `hooks.json`, the flowcharts, this file and the page
  template to the live hooks.
