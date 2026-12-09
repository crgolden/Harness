---
name: backlog-audit
description: Audit a status-bearing working document (PARKING-LOT.md, LIFECYCLE_AUDIT.md, an incident log, a punch list, a migration tracker) against the actual codebase, git history, and live database, then delete what has shipped and migrate what is durable. Use when a backlog has "drifted", grown bloated, or filled with anecdotes and completion reports; when asked whether an item is still open, whether something actually shipped, or whether a DONE claim is true. Triggers - audit PARKING-LOT.md, is this still outstanding, did this actually ship, the parking lot is bloated, closed items are still listed, entries were added without pruning, verify these claims against the code, ground this in empirical evidence do not guess, the doc says done but is it, stale backlog entries, does this item still need to be here, drift keeps coming back, a temp doc is holding durable knowledge.
---

# Backlog / Status-Doc Audit

A working document that records status decays in one direction: entries are added when work is found and
almost never deleted when work lands. Left alone it becomes a record of *what was once true*, which is
indistinguishable in shape from a record of what is true now. This skill reconciles every claim in such a
document against git, the code, and the live system, then shrinks the document to what is actually open.

**The deliverable is the edited document plus the durable rules extracted out of it.** A report about the
drift is not the deliverable; a smaller, true document is.

## The nine drift classes, and what actually detects each

Drift is not one failure. Each class has a different detector, and grepping the working tree - the obvious
move - detects only two of them.

| Class | What it looks like in the doc | What detects it |
|---|---|---|
| **Shipped-but-listed** | Entry reads as open; the work merged weeks ago | Commit log over the window |
| **Listed-but-reverted** | "REMOVED <date>", and the operator put it back | Commit **pairs** (`Remove X` then `Restore X`) |
| **Completion report** | A closed item expanded into how it was proved | Narrative-marker scan |
| **Phantom provenance** | "lives on branch X, in worktree Y, pending review" | `git branch --list`, `git worktree list` |
| **Uncommitted DONE** | "DONE" for work that exists only in a working tree | `git status --porcelain`, `git diff --stat` |
| **Self-contradiction** | Two sections of the same doc disagree | Cross-read by subject before any external check |
| **Stale measurement** | A count taken once and quoted forever | Re-query the source |
| **Leaked-durable** | A *permanent* doc asserts the temp doc's claim | Grep the permanent docs for the claim |
| **Silently-false open entry** | Entry carries **no marker at all**, reads as ordinary open work, and its content has quietly become untrue | Nothing in this toolchain. Read each section the implementers' own reports name as closed |

**The ninth is invisible to every script here, and that is worth understanding before trusting a clean
run.** `claim_scan.py` classifies by marker and `reconcile.py` hunts completion-*marked* claims with no
commit; both are aimed at an entry claiming a completion it does not have. The inverse - an unmarked entry
whose facts rotted underneath it - produces no marker to scan and no claim to reconcile: a section still
describing a defect whose fix sits in a worktree, a manual step that became a migration, a decision another
section of the same file records as made.

**The detector is the implementers' own output, not the document.** Each agent's structured report lists
the sections it closed. That list is the checklist, and every section on it gets read against the code
before the pass is called done.

**Most of these are the document contradicting itself** - ground rule 5, and free evidence. Reading the
file against itself catches them without touching a repo. Do that pass first; it is the cheapest one
available and it is the one most often skipped.

The leaked-durable class is the expensive one. A stale line in a parking lot misleads whoever reads that file; a stale
line in a repo's agent guide misleads every future session in that repo. Audit outward from the temp doc into
the permanent docs it touched, not just the temp doc itself.

## Ground rules

0. **No guessing, no assuming, no going by memory. Every verdict cites the evidence that produced it.**
   This is the rule the others are instances of, and it is the one the operator states first.

   - **The document under audit is the thing being tested. It is never a source.** An entry does not
     corroborate another entry, a summary table does not corroborate the section it summarizes, and a
     section's own confident wording is not evidence for it. Two entries agreeing is a duplicated claim,
     not a confirmation.
   - **A prior session's write-up is a claim, not evidence - including your own.** Recalled facts,
     conversation summaries, and memory entries reflect what was true when written. Re-derive them.
   - **A verdict names its proof:** a commit hash, a `file:line`, the query and its output, or the command
     and what it printed. If a disposition cannot name one, it is not a verdict yet.
   - **Absence of a grep hit is not proof of absence.** The target may be named differently, reached by a
     different mechanism, or live in a repo not currently cloned. Prove absence with something that would
     have found it - a full build under `TreatWarningsAsErrors`, a schema query, the enforcing script.
   - **A check must discriminate: break it and watch it fail before trusting a pass.** A regex that matches
     everything returns `ok` and means nothing; an assertion that cannot fail is not an assertion. This is
     why `validate_doc.py` rejects an assertion phrase that is a bare section number, and why
     `check_migrated.py` reports an over-matching phrase as UNFALSIFIABLE instead of passing it.
   - **Unresolved is a reportable state.** When the evidence does not settle a claim, mark it unverified
     and say what would settle it. Do not close the gap by inference, and do not let a plausible reading
     become the record.

1. **A closed item is deleted, not annotated.** The dominant bloat mechanism is not new entries - it is
   closed entries growing into completion reports: what was proved, how it was proved red, which fixture
   was planted, how many tests went green. **The commit is that record.** Three-way split per closed item:
   the durable rule goes to the doc that owns the subject, the proof-of-work goes nowhere, the entry is
   deleted.

2. **Reconcile against the commit log, not the working tree.** Grepping for each claimed artifact is the
   slow path *and it cannot distinguish "never done" from "done then reverted."* One `git log` per repo
   over the window answers dozens of claims at once and surfaces reversals nothing else can see: an entry
   reading "REMOVED <date>" over a `Remove X` commit followed by a `Restore X` commit records a change the
   operator undid.

3. **A reverted closure is not reopened work.** When the operator undoes a change, the entry is not flipped
   back to open - the operator made a decision. Delete the entry and record the decision in the permanent
   doc, so the next agent does not "helpfully" redo the thing that was deliberately undone.

4. **A "DONE but uncommitted" claim decays into a lie and must not be written.** Either the work is
   committed (delete the entry) or it is not (the entry is open, and say where the code sits). The worst
   instance is a whole-document banner asserting provenance (*"every change below lives on branch X,
   uncommitted, pending review"*): when the branch exists nowhere and the work is merged, every qualifier
   under that banner is wrong in the opposite direction.

5. **Check the document against itself before checking it against the world.** Two sections contradicting
   each other is free evidence and a high-yield signal: a section calling a change unwritten while another
   reports what that change produced tells you exactly which claim to check against the code.

6. **Scope the re-verification to the delta.** Re-verifying items the window never touched costs hours and
   finds nothing. Verify (a) every claim inside the added content, (b) any item the commit window touches,
   and (c) anything a permanent doc now asserts. Everything else stands on its previous verification.
   Wandering outside that scope is the single easiest way to burn a session on nothing.

7. **Read the schema before querying it, and re-measure rather than quoting.** Assumed column names cost
   round trips. And a single count against a mutable table is a timestamp, not a fact - prefer a query
   carrying its own evidence of change (an audit-trail row, a `last_seen_at`, a range) over a bare
   `count(*)`.

8. **Never publish a table of counts without a totals row and a script that regenerates it.** A grouped
   table with no total hides arithmetic errors, and a headline figure with no counting rule cannot be
   reconciled. State the counting rule beside the number and ship the re-derivation script next to the
   document.

9. **Edit with anchored splices, never a whole-file rewrite.** Other agents and the operator write to these
   documents while you work. An anchored splice that fails loudly on a missed anchor survives a concurrent
   writer; a `Write` of the whole file silently clobbers it.

## Procedure

### 1. Measure the delta before reading anything

If a prior version exists (a scratchpad snapshot, a git blob, a backup), diff first. It tells you where to
spend the session.

```
python scripts/doc_delta.py <doc> <previous-version> --out delta.txt
```

Prints added/removed hunks with totals. Growth concentrated in sections that also carry completion markers
is the completion-report class, and it is usually most of the diff.

If no prior version exists, snapshot now (`--snapshot <dir>`) so the *next* audit has one, and continue.

### 2. Inventory every claim in the document

```
python scripts/claim_scan.py <doc> --out claims.tsv
```

Groups by owning section and classifies each line: `completion` (DONE/CLOSED/BUILT/SHIPPED/FIXED/REMOVED),
`hedged` (uncommitted, pending review, on branch X, not deployed), `narrative` (proven both ways, proved
red, planted fixture, N/N tests green, "correcting this entry"), `measurement` (dated figures, counts,
percentages), and `citation` (internal section references).

Every `completion` line needs a verdict in step 4. Every `narrative` line is a deletion candidate on sight.
Every `hedged` line is rule 4 waiting to happen.

### 3. Dump git ground truth across the whole workspace

```
python scripts/repo_truth.py --root <workspace> --since <YYYY-MM-DD> --out <scratchpad>
```

Per repo: current branch, HEAD, `status --porcelain`, `diff --stat`, `worktree list`, the commit log over
the window, and an existence check for any branch name the document names (`--branches <name>,<name>`).
Writes a readable file per repo plus `commits.tsv`, `dirty.tsv` and `branches.tsv` for the next step, and runs no
mutating git command.

Run this **before** grepping for individual artifacts. It answers most claims at once, and it finds repos
a hand-made list misses.

### 4. Reconcile claims against ground truth

```
python scripts/reconcile.py <doc> <dump-dir> --out reconcile.md
```

Cross-references the claim inventory against `commits.tsv` and the status dumps, and reports:

- **PHANTOM BRANCH** - a branch or worktree the document names that exists nowhere (exits non-zero).
- **REVERSAL PAIRS** - commits whose messages are near-inverses over the same subject
  (`Remove`/`Restore`, `Add`/`Drop`, `Enable`/`Disable`, anything `Revert`). Each one is a potential
  listed-but-reverted entry; **check every pair by hand** - this detector proposes, it does not conclude.
- **UNCOMMITTED-DONE** - repos with dirty trees, listed beside the document's `hedged` and `completion`
  lines so you can pair them.
- **UNMATCHED COMPLETION CLAIMS** - `completion` lines with no plausible commit in the window. Either the
  work predates the window (widen it) or the claim is false.

Treat all four as leads. The verdict comes from reading the commit or the code, not from the script.

### 5. Verify what only the live system can answer

For each `measurement` claim the document leans on, re-query the source: the database, the deployed
config, the metric store. Read the migration or schema for a column name before querying it (rule 7).

Record which figures moved. A migration applied in production can close an item or unblock one the
document still describes as blocked, and neither is discoverable from the repo alone.

### 6. Disposition every entry, then splice

Map each entry to exactly one of: **delete** (shipped, or reverted by decision), **compress** (open, but
carrying a completion report or history), **keep** (open and already terse), **migrate-then-delete** (the
entry is closed but leaves a durable rule behind).

Before deleting anything that leaves a rule behind, **grep the target doc for the rule first** - it is
usually already there, and migrating blind creates the duplication the next audit has to unpick.

Apply large removals with:

```
python scripts/splice.py <doc> --first "<exact first line>" --last "<exact last line>" --new-file <path>
```

Exact-line anchors, `--new-file` empty to delete outright. It refuses to run if either anchor is missing or
ambiguous, which is what makes it safe under a concurrent writer. Use the Edit tool for small changes;
reach for this at roughly 20 lines and up.

### 7. Audit outward into the permanent docs

Anything the sweep touched may have written a claim into a doc that outlives the backlog. For each closed
or reverted entry, grep the permanent docs for its subject and correct what you find. This is where the
real damage lives: a repo's agent guide asserting a component removed after the operator restored it misleads
every later session in that repo.

Then reverse-check the document's own migration index, if it has one (a "durable lessons now live in X"
table). Do not hand-grep it:

```
python scripts/check_migrated.py <map.tsv> --root <docs-root>
```

`map.tsv` is `phrase<TAB>target-file`, one line per index row (`example-migrated.tsv` is an
example of the format). Matching is case-insensitive, and a phrase that matches too often is reported
**UNFALSIFIABLE** rather than passing. A hand-written check fails both ways: `deploy order` misses a doc
that says `deploy ORDER` and reports a correct document as missing a rule, while `\bid\b` against a style
guide matches everything and returns a meaningless `ok`.

### 8. Validate mechanically, and prove the stale claims are gone

```
python scripts/validate_doc.py <doc> --assert assertions.txt
```

Structural checks always run: ragged tables, broken relative links, unresolved anchors, section citations
resolving to no heading, orphaned content under a deleted heading, index-table rows naming sections that no
longer exist, and residual all-caps completion markers.

`assertions.txt` is the audit's own regression fixture - one `GONE<TAB>phrase` line per stale claim you
removed and one `PRESENT<TAB>phrase` per thing that must survive. Write the phrase, never the section
number: a section number can be legitimately re-used by new, open content, and the check then fires on
your own correct work. The validator rejects a bare section number for that reason.
`example-assertions.txt` is an example set and documents the format.

**Keep the assertions file beside the audited document**, not in the scratchpad. It is what lets the next
pass inherit proof instead of a promise, and it is how you detect the same claim drifting back in.

Snapshot the result (`scripts/doc_delta.py <doc> --snapshot <dir>`) so a concurrent writer's clobber is
detectable and reversible.

### Self-test the detectors before trusting them

`example-drifted.md` holds five false claims, one per drift class.
Run the toolchain against it from the skill's folder:

```
python scripts/reconcile.py example-drifted.md <dump-dir>
python scripts/validate_doc.py example-drifted.md
```

Expect `reconcile` to exit 1 naming exactly one phantom branch, and `validate_doc` to exit 1 on a dangling
citation plus four completion markers. **If either passes clean, a detector is broken**: a phantom-branch
matcher that fires on `` `else` `` (an if/else branch) or a reversal matcher that counts the inverse verbs
in its word overlap and misses a real `Remove`/`Restore` pair shows up here.

### 9. Report what moved, and ask about anything you could not settle

State the drift classes found with their evidence, the durable rules migrated and where, and the figures
re-measured. Anything requiring a decision - a reverted closure, a scope question, an item needing the
operator's go-ahead - is asked plainly, not filed as a status line.

## Pitfalls

- **Write the audit's own findings WITHOUT live citation syntax or marker vocabulary.** A report *about*
  citations, written *into* the audited document, is itself citation-shaped text: a findings block quoting
  every section number it discusses adds dangling citations and `validate_doc.py` failures of its own, and a
  section explaining a drift class that spells out the word the completion-marker scan hunts for trips that
  scan. Name sections in words and describe a marker without spelling it: "claims a completion it does not
  have" costs nothing and scans clean.
- **A section-number pattern must accept a word suffix, not just a roman numeral.** A heading like
  `10-evidence` otherwise registers as no heading at all while citations to it truncate to the bare number,
  reporting dangling citations against a section that plainly exists.
- **`check_migrated.py` takes `--root <docs-root>`, not the workspace root.** Its target column holds bare
  filenames, so a workspace root reports MISSING FILE on every row. That reads as total collapse of the
  migration index and is purely a wrong path.
- **A citation check will report far more non-defects than defects, and that ratio is the finding.** Three
  classes account for most of them, and a pass that does not recognize them will "correct" documents that are
  already right: a citation
  whose own sentence says the target was retired; a citation into a *repo* doc that a checker scoped to the
  fleet docs resolves against the wrong file; and a self-citation on a line that happens to name another
  document.
- **Audit the SMALL docs first - correctness tracks how often a file is re-read, not how well it was
  written.** A large guide that remediation work keeps touching stays accurate, while nobody re-reads a file
  that looks trivial, so that is where the rot is. A size-ordered pass finds more per minute than a top-down
  one.
- **A circular dangling reference passes every link checker.** Doc A cites doc B for a procedure B does not
  contain, while B points back at A. Both files exist, both links resolve, no anchor is broken. **Only
  reading the target for the content it was cited FOR exposes it.** Same shape as a doc that hands an agent
  a command the environment has hard-denied: structurally valid, operationally false.
- **A concurrent agent will edit the document while you work.** Anchored splices survive it; a whole-file
  write does not. Snapshot, re-verify
  after, and tell the operator - they may want the other agent stopped. Note what you can and cannot claim
  afterwards: you can verify *your* edits survived, not that the other agent's edits elsewhere did.
- **Your own must-be-gone check will produce false positives if it matches structure instead of wording.**
  A heading pattern matches a re-added, *open* section of the same number and reports a stale claim that is
  gone. Assert on the stale phrasing.
- **A doc-claim checker with loose or case-sensitive patterns manufactures work.** `deploy order` missed
  `deploy ORDER` and reported a permanent doc as missing a rule it already carried - one step from
  "correcting" a correct document. And `\bid\b` against a style guide matches everything, so an `ok` from
  it means nothing. Case-insensitive, and specific enough to be falsifiable.
- **`git log` alone will not show you a revert.** Two commits a day apart with opposite verbs read as
  ordinary progress in a list. Look for the pair explicitly.
- **The absence of a branch is a positive finding, not a dead end.** `git branch --list <name>` returning
  nothing across every repo is what disproves a provenance banner. Check every repo, not one.
- **Worktrees live outside the workspace root, so a repo scan will not find them - read the
  `worktree list` output.** A closure claim the main tree contradicts may be true in a worktree on another
  branch, at a path outside the root the scan walked. **Grepping the main tree alone gives a confident wrong
  verdict** (rule 0: absence of a grep hit is not proof of absence). The correct verdict is neither "false"
  nor "closed" but rule 4: work on a branch is not CLOSED, and the entry must say where the code sits.
- **Uncommitted work can be the *answer*, not noise.** A dirty tree can be the real status of an item the
  document lists as untouched. Read the diff before judging the entry.
- **Do not chase why a repo's status looks the way it does.** Explaining a clean working tree changes no
  verdict. One check is warranted; a second is a rabbit hole.
- **`Get-ChildItem ... | Select-Object` and any `;`/`|` chaining break the permission match** on this
  harness - the call still succeeds and the operator silently absorbs a prompt. Put multi-step shell logic
  in a `.ps1` and run it as exactly `pwsh -File "<abs path>"`.
- **Read the whole added block before judging it.** Some of the growth is legitimate: an entry that is open
  *because* it is gated on a deploy correctly carries a "what is done" half. Delete the proof narrative,
  not the gating fact.
