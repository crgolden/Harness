---
name: repos-audit
description: Deep, ledger-backed audit of the repositories themselves and their public docs (README.md, ARCHITECTURE.md, TESTING.md, DESIGN.md), one repo at a time, after syncing each checkout to the latest commit of its origin default branch. Finds anything that does not belong in a public repo (a secret, a key file, a LAN address, a user-profile path, a private host or email, an agent file pointing at private docs), any public doc that references private documentation or another app's repo, a required doc that is missing or not linked from README, docs nested deeper than one layer, README sections missing (technologies, prerequisites, clone, secrets and environment, run locally, tests, gate), and folders or projects no doc names. Holds every repo, private ones included, to isolation: no secret, no sensitive file, nothing naming its workspace or a sibling repo. Use it when the operator says audit the repos, audit the public docs, audit README or TESTING.md, can someone clone this and run it, is anything private in a public repo, does any public doc reference the private docs, are the apps decoupled, is every repo's documentation consistent, progressive disclosure, one-layer nesting, every part of the codebase documented, DESIGN.md for UI repos, is a repo coupled to its workspace, or can a repo run without the other repos. Not for the workspace's private agent docs or the global CLAUDE.md (docs-audit), not for a backlog (backlog-audit), not for memory (memory-audit).
---

# Repos Audit

Make every public repo stand on its own: a stranger clones it, reads README.md, and can build, configure, run and
test it without knowing any other repo exists, and nothing in it is private. The deliverable is the edited repos plus a
report of what was wrong; a report alone is the deliverable only for a run the operator asked to keep read-only.

Scope is every git checkout directly under the workspace, in one of three modes that `repos_manifest.py init` decides
from GitHub, never from a list:

| Mode | Which repos | Criteria |
|---|---|---|
| `public` | visibility PUBLIC, read through each repo's own origin remote, and any repo whose visibility GitHub would not tell | all eight below |
| `isolation` | visibility PRIVATE or INTERNAL | 1 (secrets and sensitive files; a private repo may hold private markers and terms) and 8 |
| `excluded` | a checkout git cannot list | none; the manifest records why |

## The eight criteria, and what detects each

| # | Criterion | Detector (`inventory.py` kind) | What only reading settles |
|---|---|---|---|
| 1 | Nothing that does not belong in a public repo, in the tree or its history | `secret:*` (tracked-tree patterns, `secret:history` from gitleaks over every ref with `--redact`, `secret:github-alert` from GitHub's secret-scanning alerts), `secret-scanning-disabled`, `sensitive-file`, `private:*`, `agent-file` (an agent instruction file README.md does not link); `history-not-scanned` when gitleaks is missing or fails | whether an advisory match is a placeholder or a real value |
| 2 | No public doc references private documentation or the private workspace | `private-doc-ref` (the workspace's docs folder, `HARNESS_DOCS_FOLDER`, and the guide folder `HARNESS_REPO_GUIDE` names; with no docs folder configured, the run prints a line saying no reference to it was judged), `outside-link`, `workspace-ref` | whether an agent file's pointer leaks a private path |
| 3 | Each app's docs are decoupled from every other app | `cross-app-link`, `cross-app-host`, `cross-app-name`, `outside-link` | how the app reaches a dependency without naming its repo (a configured URL, a published package) |
| 4 | README covers what the app is, its key components and technologies, prerequisites, clone, secrets and environment, run locally, tests and gate (the command that checks a change before it is committed) | `readme-topic` (headings) | whether each section actually works from a fresh clone |
| 5 | The doc set is present and consistent: README.md, ARCHITECTURE.md and TESTING.md in every repo, DESIGN.md wherever the tracked tree shows a UI, each with the sections most repos' copy of it shares | `missing-doc`, `design-without-ui` (UI judged from tracked files, printed as evidence); the report's consistency items (`remedies.py`: a section most repos share, measured from each doc's `##` headings, missing from one) | what each missing section should say for that repo |
| 6 | Progressive disclosure, one layer deep: README links every root doc, and no doc lives below the root | `unlinked-doc`, `nested-doc`, `dead-link` | whether a nested README belongs to a separately published package |
| 7 | Every distinct part of the codebase is named in a root doc | `uncovered-part` (top-level folders, project files, workflows) | whether the doc says what the part does, not just its name |
| 8 | Every repo runs beside any group of repos, or none: no workspace path, no sibling repo's path or name, no workspace name | `consumer-path`, `consumer-name` | whether a name is the sibling repo or an unrelated word |

## Ground rules

- **No guessing, no assuming, no going by memory. Every verdict cites what produced it**: a `file:line`, the command
  and what it printed, or the URL read. `findings_ledger.py` refuses any other shape. The command is one a reader can run as
  written from the workspace (`git -C <Repo> ls-files -- <file>`, `git -C <Repo> grep -n ...`, `gh api ...`), never a
  scratch script that is not in the skill.
- **A heading hit is not a read.** `readme-topic` says no heading names a topic; it is `CONFIRMED` only after reading
  the README shows the topic is not covered, else `UNRESOLVED` with the read as its settling probe.
- **Latest first.** A repo's docs are never read, judged or edited on a stale checkout. `repos_manifest.py start` runs the
  sync and refuses a repo that is dirty and behind origin, on another branch, ahead of origin, or whose origin has no
  default branch; it never forces, stashes or resets. A dirty checkout already at origin's head is current: `sync.json`
  lists its uncommitted files, and they are audited as they stand. A refused repo is reported with its reason, and
  the operator decides.
- **The doc under audit is the subject, never the source.** A README claim about a command, a setting or a version is
  verified against the code, the project file, the workflow or the vendor page that owns it.
- **Public means anyone.** Write every edit for a stranger with only this repo: no workspace path, no machine name,
  no private host, no sibling repo, no link outside the repo except a vendor's or a package registry's public page.
- **A dependency on another app is configuration, not a repo.** The doc names the setting, what it expects and how to
  point it at a local stand-in or a public endpoint; it never says to clone or run the other app.
- **Redact what was found.** Secret, marker and private-term findings carry kind and `file:line` only. Never paste
  the matched value into a verdict, a report, a commit message or the parking lot.
- **Absence of a hit is not proof of absence.** Each detector carries rows of both signs in its unit suite
  (`tests/skills/repos_audit/test_inventory_detectors.py`) that fail when it stops firing or starts firing on a clean
  tree; never weaken a detector to clear a finding, fix it with a new row.
- **Unresolved is a reportable state.** An `UNRESOLVED` verdict names the probe that would settle it, after `settle:`.

## Context discipline: the run folder is the state

- **The unit of work is one repo.** Verify it (step 7) before starting the next; its ledger survives a compaction.
- **The run folder** defaults to `%TEMP%\claude\audits\repos-audit\<run-id>` (`claude_temp.audits_root_of`), outside
  every repo and every `.claude` folder, so no write there prompts. Verdict files for `findings_ledger.py bulk` go in the session
  scratchpad. A run's summary and report link go on the coordination board's `audits` collection, which every machine
  reads.
- `repos_manifest.py status --run <dir>` answers "where was I" after any compaction.
- **Verification fans out; editing never does.** A subagent may verify one repo's findings and append verdicts; the
  parent re-derives a sample before applying any edit, and makes every edit itself.

## Procedure

Every command is one bare `python "<this skill>\scripts\<script>" ...` call: no `cd`, no `;`, no `|`, no inline `-c`.

### 0. Set up the run once

```
python scripts/repos_manifest.py init --workspace <workspace> --run-id <id>
```

It prints the run folder. Read the mode column and its reason: a repo GitHub would not name (no origin, `gh` not
signed in) is held to every criterion, and a checkout git cannot list is `excluded`.

### 1. Start the repo: sync it to the latest commit

`python scripts/repos_manifest.py start --run <run> <Repo>` fetches, fast-forwards and records `sync.json`. A refusal is a
finding for the report, never a reason to stash, reset or switch branches.

### 2. Inventory it

```
python scripts/inventory.py --run <run> <Repo> --private-terms <terms file>
```

The terms file is the workspace's own list of private literals (host names, an email, a tenant): one per line, kept
outside every repo. Pass it for every repo: a finding's detail quotes its line, and only the terms file redacts a
private name from it. The script refuses to run without `--private-terms` or an explicit
`--no-private-terms`. Read `findings.tsv`, not the repo again. It refuses a repo whose sync is missing, skipped or
older than HEAD; `--unsynced` runs a read-only inventory anyway, stamps the receipt, and `verified` refuses it. A
finding's id is a hash of its kind and file, so a re-inventory keeps the id of a finding still present, and
`findings_ledger.py check` refuses `FIXED` on any finding the inventory still reports.

### 3. Verify every finding, writing each verdict as it lands

`CONFIRMED`, `FALSE_POSITIVE`, `FIXED` or `UNRESOLVED`, through `findings_ledger.py add` or, for several, a scratchpad file and
`findings_ledger.py bulk`. Settle each by the code that owns the subject: the project file for a version, the workflow for a
command, `appsettings*.json` and the options class for a setting, the tracked tree for a part. A `FALSE_POSITIVE` means
the detector gets a row in `tests/skills/repos_audit/test_inventory_detectors.py` and its fix in `inventory.py` in
the same turn. `CONFIRMED`, `FALSE_POSITIVE` and `FIXED` need a `file:line`, a command written `$ ...`, or a URL (a
public doc's own `file:line` is proof here, since the docs are the audit's subject), and `UNRESOLVED` a `settle:`
naming the probe. Each verdict records the content hash it was given on, and `check` exits 1 while a current finding
lacks a verdict, carries `FIXED` the inventory still reports, or carries `FALSE_POSITIVE` for content that has since
changed.

### 4. Edit the docs (skip on a read-only run)

Edit only after the repo's findings all have a verdict. One fact, one doc: README holds what the app is, its
components and technologies, prerequisites, clone, secrets and environment, run locally, tests and the gate, each in a
few lines with a link to the root doc that owns the depth (ARCHITECTURE.md for the codemap and boundaries,
TESTING.md for every tier and how to run it, DESIGN.md for the UI). Those docs link onward to nothing below the root.
ARCHITECTURE.md follows the codemap shape: a bird's-eye view, then each part by name and what it does, invariants,
boundaries and cross-cutting concerns, naming files rather than linking them (matklad, "ARCHITECTURE.md"). A DESIGN.md
that already uses Google's DESIGN.md format keeps its section order. No dates, SHAs, history, first person, em-dashes or
British spellings. The repo is git-tracked: the turn ends with a drafted commit message per repo and no commit.

### 5. Re-inventory and close the loop

Run `inventory.py` again. A finding the edit removed is gone; one it introduced gets a verdict now. `verified`
compares the receipt's doc digests with the tree, so an edit after the last inventory refuses it.

### 6. Gate what changed

Run the repo's own gate once, after its last edit, as the gate protocol requires; a read-only run gates nothing.

### 7. Mark the repo verified and report before moving on

`python scripts/repos_manifest.py verified --run <run> <Repo>` refuses without a complete ledger and a current receipt.
Verified means every finding has a verdict, not that anything is fixed; what is still broken is the work list.

### 8. Publish the run page

```
python scripts/report.py <run> --out <scratchpad>/repos-audit.html
```

Publish that file with `publish_files`, `icon: chart`, and republish the same path after each repo so the URL stays.
The page reads only the run folder and leads with the work list (`remedies.py` over the data in `remedies.json`):
one item per distinct fix, in exposure order (secrets and private content, the operator's repository settings,
history, private-doc references, coupling to other apps and to the workspace, missing docs, links and nesting,
README structure and coverage), each with its owner (an agent edit, or the operator for a setting only they can
change), the action, and every repo and line it covers with that repo's own sources (project files, settings, test
projects, CI). A finding kind with no entry in `remedies.json` lands under its `unknown` entry, a gap to fix there;
the `Repos-audit remedies config lint` gate step refuses an entry or title no finding kind reaches.

## Report structure

Per repo, in the turn that finishes it:

```
<Repo> (<mode>): sync <state>, <definitive>/<all> findings
Confirmed: <kind> <file:line> -> <evidence> -> <fix or "read-only run">
False positives: <kind> <file:line> -> <evidence> -> <row added to the detector's unit suite>
Missing docs: <names> | none
Unresolved: <finding> -> settle by <probe>
Outside the repo: <finding> (not acted on)
```

At the end: `repos_manifest.py status`, the page URL, and the drafted commit messages for every repo edited.

## Delegating verification

A verifying subagent's prompt restates: the Bash tool is denied, so use the PowerShell tool; `python`, never
`python3`; one bare command per call, no `cd`, `;`, `|` or inline `-c`; Grep and Glob with `path` scoped to one repo;
it never edits a repo, only appends verdicts; it never pastes a matched secret or private value; and it records
`UNRESOLVED` with a settling probe rather than a guess.

## Pitfalls

- A Glob or Grep rooted at the workspace times out on `node_modules`; scope `path` to one repo.
- `gh` signed out makes every repo `UNKNOWN` and therefore `excluded`, and every secret-scanning read a
  `secret-scan-unavailable` finding; `gh auth status` settles it before `init`.
- A secret deleted from the tree stays in the published history. The tracked-tree patterns cannot see it; only
  GitHub's alerts and a history scanner can, so `history-not-scanned` is never verdicted `FALSE_POSITIVE`.
- A vendored file (`wwwroot/lib`, `node_modules`, `bin`, `obj`) is skipped by every detector except
  `sensitive-file`; a tracked key file is a finding wherever it sits.
- A heading match only shows a README topic has a heading; criterion 4 is met when a fresh clone follows it.
- A sibling repo whose name is also a top-level folder of the repo under audit is left out of the isolation detectors,
  since the match would be that repo's own folder; `inventory.json` lists those names under `unchecked_names`, so read
  them by hand.
