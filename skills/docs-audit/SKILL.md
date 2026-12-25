---
name: docs-audit
description: Deep, thorough, active audit of the agent-facing reference docs in a workspace's docs folder (its per-repo agent guides included) plus the workspace AGENTS.md index, the global ~/.claude/CLAUDE.md and any other agent doc named with --also, one file at a time, with every claim verified empirically against code, vendor source, live systems and config, then trimmed, migrated and compacted so the doc reads terse, current and agent-targeted. Use it whenever the operator says a doc is bloated, takes an inordinate amount of context, needs a deep or thorough audit, must be verified line by line, has narrative or history or dates or commit SHAs in it, says "load-bearing", carries British vocabulary, holds repo-specific content in a global file, or should be trimmed, compacted, cleaned up or made to read like it was written for agents. Also use it for "audit every agent doc", "is this doc still true", "verify everything, take nothing at face value", "migrate the repo-specific lines out", "this reads like a story", "remove the anecdotes", "the six criteria". Not for a status-bearing working doc (a backlog, an audit ledger, a review round: that is backlog-audit), not for memory files (memory-audit), and not for a repo's own README, ARCHITECTURE.md, TESTING.md or DESIGN.md as a whole (repos-audit owns those; this skill only fixes the copies of a claim it disproved).
---

# Docs Audit

Make every line of an agent-facing reference doc earn its place: true today, checkable, terse, in the
file that owns its subject, and useful to an agent about to act. The deliverable is the edited docs
plus a report of what was wrong; a report alone is not the deliverable.

Scope is the workspace's docs folder (`--docs-root`, every markdown file under it, per-repo agent guides
included) plus the docs outside it that agents read the same way and that rot the same way: the
workspace's own `AGENTS.md` index, the global `%USERPROFILE%\.claude\CLAUDE.md`, and any agent doc kept
beside the code that enforces it. Each of those enters the run through `--also` on `snapshot.py` and
`docs_manifest.py`. For `CLAUDE.md`, criterion 4 reads "nothing workspace-specific in a global file": a line
about one workspace's repos, hosts or scripts moves to that workspace's `AGENTS.md` or docs folder. A doc whose
content is status belongs to backlog-audit, not here: name it with `--exclude <file name>` on
`docs_manifest.py init`, which leaves it out of the run. Each repo's
own top-level markdown is not audited as a whole here (repos-audit does that); it is swept per disproved claim (step 6).

## The six criteria, and what detects each

| # | Criterion | Mechanical detector | What only reading settles |
|---|---|---|---|
| 1 | Correct: every claim verified empirically | `claim_inventory.py` resolves links, anchors, paths; `claim_ledger.py` refuses a file with an unverdicted claim | the claim itself, against code, vendor source, live config |
| 2 | Complete and coherent: nothing key missing, reads as one document | none | a per-endpoint or per-repo sweep of what the doc generalizes from one example |
| 3 | No narrative, anecdote, history, dates, SHAs, or tells such as "load-bearing" | `prose_lint.py` definitive classes | a story told without any tell word |
| 4 | Nothing repo-specific in a global doc | `prose_lint.py --fleet` and `claim_inventory.py` flag the repo names the fleet manifest `HARNESS_FLEET_MANIFEST` lists | whether the line is a fleet principle stated through one repo, or one repo's fact |
| 5 | Terse, factual, no prose | `prose_lint.py` advisory: long sentences, reasoning connectives, figures | the rewrite |
| 6 | Actionable: a past edge case stays only if it changes what to do next | none | for each surviving line, the action it changes |

Criteria 3 and 4 have a pre-write test that decides most lines: strip every date, every "earlier",
"used to", "was measured", and every sentence about what a run, commit or session did. If the
paragraph still teaches the rule, that is the paragraph to keep. For criterion 4, strip the repo name
and the paths; if nothing generalizable remains, it was never a fleet fact and it moves.

## Ground rules

- **No guessing, no assuming, no going by memory. Every verdict cites what produced it**: a
  `file:line`, the command and what it printed, the URL read, or the vendor source file. The
  ledger enforces the shape; the agent supplies the substance.
- **The doc under audit is the thing being tested, never a source.** Two docs agreeing is a
  duplicated claim. A prior session's write-up, a memory entry and a summary are claims too.
- **A vendor mechanism is verified from the vendor's source or docs page**, never from a sibling
  agent doc: the same false vendor claim can sit in two docs at once. A local `node_modules` or
  package checkout is the vendor's source; a docs page fetched with WebFetch is the vendor's docs.
  Read it for the mechanism the doc claims, then stop; do not drill into vendor source to predict
  what an analyzer will say about our code.
- **A claim about a live system is verified against the live system**: a discovery document, an
  App Service setting, a package's declared peer range. The committed config is a claim about what
  was deployed, not evidence of it. The one deliberate exception is a store whose checked-in seed
  scripts are its source of truth: its rows are verified from those scripts, never by connecting to
  the database.
- **A settling probe is a command, not a description.** An `UNRESOLVED` verdict names the exact
  Grep, script, URL or file to read that would close it, so the operator or the next session can run
  it without reconstructing the question.
- **A claim can be right for the wrong reason.** A rule whose stated rationale is contradicted by
  vendor source keeps the rule only if it stands without the rationale; then the rationale goes.
- **An authorization or behavior claim generalized from one controller, route file or repo is
  false for its siblings until each is read.** Verify per endpoint group and per repo, and write the
  table that results rather than the sentence.
- **Absence of a grep hit is not proof of absence.** Prove absence with something that would have
  found it: a package reference that does not exist, a schema query, a build.
- **A stated count is the tell that nobody re-checked each file.** Re-derive it or delete it.
- **Unresolved is a reportable state.** An `UNRESOLVED` verdict names the probe that would settle
  it and goes in the report; it never becomes a rewrite by inference.
- **Never weaken a detector to clear a finding.** A false positive is fixed at the source with a
  planted control beside it, in the script, never by a carve-out in this file.

## Context discipline: the conversation is never the state

The tree is far larger than a session holds, and a compaction summary is a claim like any other. The
procedure below is built so that nothing needed to continue lives only in the transcript.

- **The unit of work is one file.** Nothing about a second doc enters context except the lines
  `citers.py` prints and the headings `headings_index.py` prints. Never read a sibling doc "to see
  what already has a home"; ask the index.
- **Evidence goes to disk the moment it exists.** Each verdict is a `claim_ledger.py add` in the same tool
  round as the grep or read that produced it, never batched for the rewrite. A file cannot be marked
  done while any claim lacks a verdict, so an interrupted pass resumes at the first open claim.
- **The run directory is the state.** Pass `--run %TEMP%\claude\audits\docs-audit\<run-id>`
  (`claude_temp.audits_root_of`): outside every repo and every `.claude` folder, where a write raises a
  permission prompt the allow rules cannot silence, and outside the session's own folder, so it outlives
  the session. The session scratchpad holds only probe scripts and outputs that are cheap to regenerate,
  never a ledger. `docs_manifest.py status --run <dir>` answers "where was I" after any compaction.
- **Verification fans out; editing never does.** A subagent (within the machine's concurrency cap)
  may take the next file's `claims.tsv` and write
  verdicts to its ledger while the parent rewrites the current file. The parent re-derives a random
  sample of each subagent's `VERIFIED` verdicts before applying them; a sample that never finds a
  wrong verdict has not been drawn from the right population. Editing stays in the parent because
  the doc-read PreToolUse check judges the parent transcript, and the parent must have read the
  target file in full within the same transcript anyway.
- **Expect compaction between files, and design for it.** Finish a file (step 9) before starting
  the next; a half-finished file is recoverable from its ledger, a half-finished rewrite is not.
- **Order is smallest first, fleet before `REPOS/`.** A small file is re-read least and rots most,
  and migration flows fleet to repo, so a fleet file's migrations land in a repo file not yet
  audited rather than one already signed off.

## Procedure

### 0. Set up the run once

```
python scripts/snapshot.py <docs dir> <run dir> --also <workspace>\AGENTS.md --also %USERPROFILE%\.claude\CLAUDE.md --also <each other agent doc>
python scripts/docs_manifest.py init --docs-root <docs dir> --run <run dir> --also <workspace>\AGENTS.md --also %USERPROFILE%\.claude\CLAUDE.md --also <each other agent doc>
```

The snapshot is the only reversal path for an unversioned tree; `snapshot.py --verify <zip>
<docs dir> <rel>` asserts a file is in it and byte-identical to the live file, and `docs_manifest.py
start` keeps a per-file `before.md` in the ledger dir. Other sessions edit these docs during a run:
`docs_manifest.py status` reports any `UNINDEXED` file, `done` refuses while one exists, and the remedy is
`snapshot.py` again followed by `docs_manifest.py refresh`. Each script's detectors are held by Harness's unit rows,
each with a control of the opposite sign, so a script that runs is one the check already judged.

### 1. Start the file and read it in full

`python scripts/docs_manifest.py start --run <run dir> <relative path>`, then Read the whole file, with
`offset` pages when the token cap truncates. For a `REPOS/<Repo>.md` this Read is also what the
doc-read check requires before the first edit; a Read from before a compaction does not count.

### 2. Inventory the claims

```
python scripts/claim_inventory.py <doc> --workspace <workspace root> --out <ledger dir>/claims.tsv
```

One row per asserting line, with what the script already knows: dead links and anchors
(definitive), unresolved paths (advisory), `file:line` citations, dates, SHAs, figures, tells,
British spellings, repo names in a fleet doc. Read the TSV, not the doc again.

### 3. Verify every claim, writing each verdict as it lands

For each row, do what settles it and record it in the same tool round:

```
python scripts/claim_ledger.py add <ledger dir> C42 VERIFIED <Repo>/src/server.ts:21
python scripts/claim_ledger.py add <ledger dir> C57 FALSE "$ az webapp config appsettings list ... printed false"
python scripts/claim_ledger.py add <ledger dir> C61 DELETE 3b
python scripts/claim_ledger.py add <ledger dir> C70 MIGRATE REPOS/<Repo>.md
python scripts/claim_ledger.py add <ledger dir> C83 UNRESOLVED "settle: read the live discovery document"
```

The ledger refuses a verdict without its evidence. `VERIFIED` and `FALSE` need a code or config `file:line`, a
command written `$ ...`, a URL, or `vendor:` naming the vendor source read; a markdown `file:line` alone is refused,
since a doc is a second copy of the claim and never its proof, except for a claim about a doc (a pointer line),
written `doc: <path>.md:<line>` citing the heading the pointer names. `DELETE` needs a criterion tag (`3a` to `3d`,
`4`, `5`, `6`), `MIGRATE` a path ending in `.md`, `UNRESOLVED` a `settle:` naming the probe. `check` exits 1 while a
claim lacks a verdict or `claims.tsv` was regenerated after the last verdict, since the ids are line numbers.

Where to look, by claim shape: a code path or symbol in the named repo (Grep with `path` set to
the repo; a Glob or Grep rooted at the workspace times out on `node_modules`); a vendor mechanism in
that vendor's source under the repo's `node_modules` or package cache, or its docs page; a live
setting through `az`, `gh api`, `npm info` or a script that fetches the URL (these often exceed the
tool timeout and move to the background: Read the output file rather than re-running); a config
value in the committed `appsettings*.json` plus the live setting it pairs with. Inline `python -c`
and any `;` or `|` in a command are blocked by the shell check: put the probe in a scratchpad script
and run one bare command.

`python scripts/claim_ledger.py status <ledger dir>` lists what is still open. Batch the independent
probes in one response; each is a separate bare command. Prefer `bulk` to `add`: Write the
verdicts as `id<TAB>VERDICT<TAB>evidence` lines to a file in the ledger dir and run
`python scripts/claim_ledger.py bulk <ledger dir> <file>`, one call, validated as a whole, appended only
if every row carries its proof. An `add` on the command line cannot carry `;`, `|` or `&` in its
evidence (the shell check blocks the call), and real evidence usually lists several sources.

### 4. Disposition, then decide the shape of the rewrite

Each row now maps to keep-as-is, rewrite (FALSE), delete (3, 5, 6) or migrate (4). Before writing a
migrated line, `python scripts/headings_index.py <docs dir> --grep <subject>` finds the section
that already owns the subject; grep that file for the fact, because it is usually already there and a
blind migration creates the duplicate the next audit unpicks.

Keep the heading text that other files cite: `python scripts/citers.py <doc> --docs-root <docs dir>
--workspace <workspace root>` prints every citing line and the heading each names. Renaming a cited
heading is allowed only with the citers repointed in the same turn (step 7).

### 5. Rewrite

Check line endings first (`crlf=0` or not; the Write tool emits LF and a trailing newline whatever the
file had). A file under about 150 lines is rewritten whole with Write; a larger one is edited with
anchored Edits or backlog-audit's `splice.py`, because a concurrent writer survives a splice and not
a whole-file write. Rules of the surviving text:

- One fact, one owning doc. A repo-specific line in a fleet file becomes a name inventory plus a
  pointer; the fact goes to `REPOS/<Repo>.md`.
- No dates, SHAs, figures with units, ship or deploy state, run narrative, first person, or tells.
  A vendor's documented constant and a generic placeholder stay; a measured reading does not.
- A rule keeps at most the mechanism it needs to be applied, never the story of how it was found.
- Headings name a subject, never a state.
- Where a doc cites another doc by `file:line`, cite the heading or the symbol instead; a line
  number is stale on the next edit.
- No em-dashes, no British spellings, no "load-bearing".

### 6. Sweep the repo's own docs for each disproved claim

```
python scripts/repo_copies.py --workspace <workspace root> --repo <Repo> "<four or more words of the false sentence>"
```

A false claim in `REPOS/<Repo>.md` is usually a copy of one in that repo's `ARCHITECTURE.md`,
`TESTING.md`, `README.md` or `DESIGN.md`. Fix every hit in the same turn; those files are
git-tracked, so the turn ends with a drafted commit message per repo and no commit. This is the
only way those files enter this audit: per phrase, never wholesale. A repo's public docs as a whole (presence,
progressive disclosure, isolation, nothing private) are the repos-audit skill's.

### 7. Repoint every citer

```
python scripts/citers.py <doc> --docs-root <docs dir> --workspace <workspace root> --record <ledger dir>
```

It exits 1 naming each citing line whose anchor, `§` reference or quoted heading does not
resolves. Fix each in the file that cites (that file's full Read is required first if it is a
`REPOS/<Repo>.md`), re-run, and only a clean run records `citers.ok`. Update the doc's index row
in `AGENTS.md` if the file's subjects changed; the row is a search hook, so name the new subjects.

### 8. Lint the result and re-inventory

```
python scripts/prose_lint.py <doc> [--fleet] --record <ledger dir>
python scripts/claim_inventory.py <doc> --workspace <workspace root> --out <ledger dir>/claims.tsv
```

Definitive classes must be zero; advisory hits are read one by one. Re-running the inventory re-keys
the ledger to the new line numbers, and `claim_ledger.py check` refuses a ledger older than its claims,
so the last step of every file is one pass over the new rows: each is either a line carried
through (verdict carried, with the new id) or a line this rewrite introduced (verified now, like any
other claim). Use `audit_own_edits.py` from memory-audit on the git-tracked files touched in step 6.

When the file is one the workspace's required-phrases config names (a JSON object mapping a doc, relative to the
Gates checkout, to the caveats its readers rely on), also run
`python scripts/required_phrases.py check --config <that file>`: each `MISSING` line is a caveat the rewrite
dropped, restored or reworded together with the phrase in the config. The check runs here rather than in a
gate, so an edit to the doc owes no test step.

### 9. Mark the file done and report before moving on

`python scripts/docs_manifest.py done --run <run dir> <relative path>` refuses without a complete
ledger, `lint.ok` and `citers.ok`. Then write the per-file report to the operator in the turn: the
claims that were false with their evidence, what was deleted and under which criterion, what
migrated where, every `UNRESOLVED` with its settling probe, and anything found outside the doc
(a key in a local settings file, a stale citation in an excluded doc, a candidate for the next
skill). Findings never go into a doc on the agent's own initiative.

## Delegating verification

The prompt for a verifying subagent restates, because a subagent starts cold: the Bash tool is
denied and every call to it costs the operator a prompt, so use the PowerShell tool; `python`, never
`python3`; one bare command per call, no `cd`, no `;`, no `|`, no inline `-c`; Grep and Glob with a
`path` scoped to one repo; it never edits a doc, only appends to the ledger with `claim_ledger.py add`; it
reads vendor mechanisms from vendor source or docs, never from agent docs; and it records
`UNRESOLVED` with a settling probe rather than a guess. Give it the `claims.tsv`, the ledger dir, the
repo names the doc concerns, and the evidence shapes `claim_ledger.py` accepts.

### 10. Publish the run artifact

```
python scripts/audit_artifact.py <run dir> --out <scratchpad>/docs-audit-ledger.html
```

Then publish that file with `publish_files`, `icon: chart`. Re-running the generator and
republishing the same path updates the same URL, so the page is regenerated after each file rather
than once at the end, and the operator watches the run progress on it.

The generator reads the run directory only, never a doc, so it costs the audit nothing and survives
a compaction. It charts five things, each answering a question about the run:

| View | Question |
|---|---|
| Evidence mix | what kind of evidence proved each `VERIFIED` claim: code, command, URL, vendor, doc |
| Rot heat map | which doc carried which detector class, before the rewrite |
| Dispositions | where every claim landed, per file |
| Size delta | bytes before and after, per rewritten file |
| Claim vocabulary | the words the audited corpus keeps using |

Read the evidence mix first. A bar dominated by `doc` means those claims were checked against
sibling markdown, which is a second copy of a claim rather than its proof; `claim_ledger.py` refuses a
bare `.md:NN` citation, so the only way into that column is an explicit `doc:` pointer, which is
legitimate only where the claim is about a doc. The page names the count and the files.

## Report structure

Per file, in the turn that finishes it:

```
<relative path>: <bytes before> -> <bytes after>
False claims: <claim> -> <evidence> -> <what the doc now says>
Deleted: <line summary> (criterion N)
Migrated: <line summary> -> <destination file § heading>
Repo docs swept: <Repo>/<file>:<line> fixed | NONE
Citers repointed: <file>:<line> | none needed
Unresolved: <claim> -> settle by <probe>
Outside the doc: <finding> (not acted on)
```

At the end of the run, `docs_manifest.py status` is the completion evidence, and the drafted commit
messages for any git-tracked repo docs touched in step 6. The published artifact URL goes in that
final turn too, regenerated from the finished run directory.

## Pitfalls seen live

- A Glob or Grep rooted at the workspace times out on `node_modules`; scope `path` to one repo.
- `az` and `npm info` routinely exceed the tool timeout and continue in the background; Read the
  output file the notice names instead of re-running the command.
- An inline `python -c` is blocked by the shell check; a probe of three lines goes in a scratchpad
  file and runs as one bare `python <path>`.
- A stated rationale can be contradicted by vendor source while the rule it justifies is still
  right. Drop the rationale, keep the rule, and say so in the report.
- A claim that names a mechanism in two apps ("the two Node BFFs") is a claim about both; read both
  files, not the first.
- Two docs can each point at the other for a subject neither holds. `citers.py` shows the pointer;
  only reading the target for the cited subject shows the hole.
- The doc-read check credits a full Read that is still in the transcript; after a compaction the
  parent re-Reads the guide before the first edit.
- A regex passed to `headings_index.py --grep` or any other argument may not contain `|`, `;` or
  `&` on this harness; the shell check blocks the whole command. Run one alternative per call.
- A doc "prediction" ("when X lands, Y must happen") may already have come true unnoticed. It is a
  standing check to run now, not prose to keep; it survives as "check `<command>` before doing Y".
- A devDependency is not wiring: check the config that executes, never the manifest.
- A grep hit in a transcript, a review doc or a memory file can be a quote of the doc under audit;
  it counts as a citation only when the citing file is in scope.
- A detector caveat in a doc describes the regex as it was when written; verify it against the
  harness fixtures and a scratch probe, never against the script's own header comment.
- A wrong `description` on this skill is a silent failure: it never fires. When the audit retires a
  filename or a heading this description names, fix the description in the same turn.
