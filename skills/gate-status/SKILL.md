---
name: gate-status
description: Say which workspace repos are gated green, stale, red or never gated, and which files changed since each one's last passing gate, from the gate records rather than memory. Runs this skill's scripts/gate_status_cli.py, which reads this machine's <Repo>.<COMPUTERNAME>.last.json (each checkout's own folder under records in Gates' state root, Get-GateStateRoot) and compares the tree id it recorded with the checkout's tree id now (git write-tree over a copy of the index, untracked files included). Use when the operator asks which apps are fully gated green, what is ready to check in or commit, whether a repo needs its gate again, did anything change since the last gate, is X still green, what's left to gate, or before any claim that a repo is green, verified, ready or done. Also before re-running a gate, to learn whether its record is already GREEN-CURRENT, and after a compaction or a peer's work, when a remembered gate result may not describe the tree as it is now.
---

# Gate status

A gate result is read from its record, never recalled. The record is owned by the gate library
(`SCHEMA.md` beside `GATE_LIBRARY`) and the reader by `harness/shared/gate_status.py`; this skill only says how
to answer from them.

## Procedure

1. Run `python "<this skill's base directory>\scripts\gate_status_cli.py"` for every gated repo, or name repos after
   it. Add `--json` when another script consumes the result.
2. Answer from the output alone, one line per repo, in its own terms:
   - `GREEN-CURRENT`: gated green on exactly the current inputs. With `CURRENT-IMPLICIT`, the only state that
     supports "green", "ready to check in" or a `DONE:` naming the repo. Still name any step the record lists as
     not passed (`SKIPPED`, `NOT RUN`).
   - `CURRENT-IMPLICIT`: no uncommitted change and HEAD is origin's default branch HEAD, committed before it had a
     green gate. Checked in and pushed, which stands in for a gate run; read it as `GREEN-CURRENT`. A landing a
     green gate covered reads `GREEN-CURRENT` itself. No gate runs on it: a gate never runs on a
     clean repo. A RUNNING record on such a checkout reads `CURRENT-IMPLICIT` too: whatever that run was gating
     has landed or gone.
   - `GREEN-STALE`: passed, then the listed files changed. Say which files, and that its gate is owed again.
   - `RED`, `DRIFTED`, `RUNNING`, `STOPPED`, `SUPERSEDED`, `NEVER-GATED`: not green; say which, with the time and
     machine the record gives. `RUNNING` is a gate in flight; `STOPPED` is one whose process is gone with no verdict,
     so nothing is running. `SUPERSEDED` is a gate that stopped because its repo landed on main while it ran.
3. A repo with no `gate.ps1` is not in the output; say so rather than calling it green.
4. **Once a change is checked in and pushed, record the landing:** pull the repo's main checkout, then run
   `pwsh -File "<the folder GATE_LIBRARY names>\Write-GateLanding.ps1" -RepoPath "<main checkout>"`, the Gates
   library's own writer of the landing record (its `SCHEMA.md`). It refuses unless that checkout is at origin's HEAD,
   writes `LANDED` with the sha into the main checkout's record, and prints a `LANDED:` line; this skill's reader then
   shows the state: `GREEN-CURRENT` when a checkout clean at the landed commit was gated green (record it before
   removing that worktree, whose record goes with it), `CURRENT-IMPLICIT` when the clean checkout's change was committed
   before it had a green gate, `NEVER-GATED` naming any uncommitted file (a peer's work, still owed its gate). Every gate still running whose
   checkout is clean with its HEAD in the landed commit reads that record between steps and stops as `SUPERSEDED`, so
   no slot is spent on a tree main has moved past; a gate whose own change is still uncommitted keeps running. The
   Stop hook's merged-branch cleanup names the same command.

## Rules

- **Never answer from the conversation.** A gate a session remembers passing is a claim; the record is the
  evidence, and a peer's edit since then is visible only there.
- **Run no gate to answer this.** The reader takes a git tree id and reads JSON; it runs no step.
- **Ready to check in also needs a clean handover:** the record's `GREEN-CURRENT` says the tree passed, not
  that the commit message is drafted or that a dependency is published first (a Modules consumer needs its
  pinned version on the registry). Name those separately.
