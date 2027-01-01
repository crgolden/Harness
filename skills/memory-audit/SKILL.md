---
name: memory-audit
description: Audit and consolidate agent memory and markdown docs. Use when memory is "unoptimized", bloated, duplicated, or anecdotal; when asked to find themes to collapse (word cloud, hotspot graph), make every memory "earn its place", migrate memory into the workspace docs or repo docs, fix dangling [[links]] or stale doc rows, or clean up MEMORY.md. Triggers - audit our memory, clean up memories, collapse duplicated themes, anecdotes have no place in memories, would this be better in the docs, would anything in the docs be better as a memory, memory ledger, MEMORY.md is too long, memory index over its read limit, 25KB budget, 200 lines, entries dropping off the index, memory descriptions are paragraphs, is this the intended way to use auto memory.
---

# Memory & Docs Audit

Turn a sprawl of memory files and stale markdown into a small set of files that each earn their place:
non-obvious, still true, not derivable from the repo's own docs, and stripped of narrative.

## Step 0: read the harness contract, do not audit from this file's assumptions

**WebFetch `https://code.claude.com/docs/en/memory` before step 1, every time.** Auto memory is a
product feature with hard, documented limits, and this skill is a doc *about* that product: by its own
"a document is evidence about the document" rule it is a claim to re-derive, not a source. It costs one
call, and skipping it means optimising against the wrong constraint.

What that page states, and the consequences for this procedure. Re-verify rather than trusting the list:
the product moves, and an older `docs.claude.com/en/docs/claude-code/memory` path redirects to the URL
above:

- **`MEMORY.md` is loaded into every session, capped at "the first 200 lines, or the first 25KB,
  whichever comes first". Content past that threshold is not loaded, silently.** So the index is a
  per-session context tax paid in every repo sharing the store, and an index that grows past the cap
  starts dropping entries with no error. **Measure the index against 200 lines / 25,600 bytes as the
  FIRST metric of the audit, and put it in the report.** Paragraph-length index entries consume the
  budget many times faster than trigger phrases do, so the ratio is worth reporting.
- **Topic files are NOT loaded at startup.** Claude reads them on demand. That makes the index line the
  recall mechanism, and it is why a 5KB `description` paragraph is nearly pure waste: nothing reads it
  until you are already reading the body.
- **`description` is a ONE-LINE summary** (the harness contract in the system prompt says so). Keep it
  keyword-dense per global CLAUDE.md, but one line, not the multi-paragraph blocks that accumulate.
- **`type` is exactly `user` / `feedback` / `project` / `reference`**, and memory is documented to skip
  anything derivable from the codebase and anything CLAUDE.md already says. That is the docs-first rule
  below, stated by the vendor.
- **`modified` in frontmatter is stamped by Claude Code when IT writes a memory file** - see the step 4
  warning, because a script write bypasses it.
- The store lives at `~/.claude/projects/<project>/memory/`, `<project>` derived from the git
  repository so all worktrees share one store (`autoMemoryDirectory` can move it), and the directory is
  excluded from the transcript retention sweep.

**Note any deliberate local deviation rather than "fixing" it.** The docs call auto memory machine-local
and not shared across machines; a store living in a synced folder, or reached by a junction from a second
project, is a setup choice. Report it as a deviation, never as a defect to repair.

## Ground rules (learned from the incident this skill distills)

- **No guessing, no assuming, no going by memory - least of all here, where memory is the subject.**
  Every verdict cites the evidence that produced it: the `file:line` that still exists, the script whose
  behavior you read, the grep that found the doc already carrying the fact.
  - **A memory file is the thing being tested, never a source.** Two memories agreeing is a duplicated
    claim, not a confirmation, and a memory's confident wording is not evidence for it. The same goes for
    a doc row describing a script: read the script.
  - **A prior session's write-up is a claim, not evidence - including your own.** Every memory is a prior
    session's write-up by definition, which is why "verify before writing, both directions" below is not
    optional politeness.
  - **No verdict from a filename or an index line** (this is why step 2 says read every file completely).
  - **Absence of a grep hit is not proof of absence** - a fact may be worded differently in the target doc.
    Prove absence with something that would have found it, not with one phrasing.
  - **A check must discriminate: break it and watch it fail before trusting a pass.** Confirm
    `validate_memory.py` actually fails on a planted dangling `[[link]]` before reading its OK as meaning
    anything. **And when the thing under test already fails for unrelated reasons - as a store full of
    em-dashes does - the exit code is not the control**: assert the planted defect's own named line
    appears, and that it is absent from an untouched copy.
  - **Unresolved is a reportable state.** A memory you cannot verify is flagged for the operator, not
    quietly retired and not quietly kept.

- **Anecdotes have no place in memories.** A memory states the rule, the mechanism, and how to apply it.
  Dates, "RECURRING (3x)" tallies, incident timelines, and fault attribution are all dropped; the backup
  zip is the archive. The same applies to standing reference docs (session narrative belongs in a backlog
  file like PARKING-LOT.md, if anywhere).
  - **The one exception, and it is a real conflict to resolve rather than a licence: ONE short verbatim
    quote per SETTLED directive.** A `type: feedback` store will usually contain its own rule that an
    entry is the operator's words *only* if it quotes them, and that an unquoted note may not be cited
    back as their instruction. Strip every quote and no directive is citable again. So split quotes by
    the job they do:
    - **Attribution anchor** - one quote establishing provenance for a decision the operator settled, of
      the form "use X for Y" or a question that closed an option off. **Keep exactly one per item.**
    - **Incident apparatus** - recurrence tallies, what-I-did/why-it-was-wrong tables, multi-paragraph
      reconstructions, and rhetorical quotes that re-argue a rule already stated in the sentence above
      them. **Drop all of it.** This is the bulk of the bytes.
    Both categories are normally present, so the answer is a split rather than all or nothing.
    **Put the split in the report's flags section** so the operator can reverse it from the backup; do
    not put it to them as a blocking question.
  - Report the anecdote metrics you can actually trust. A raw count of double-quoted spans also catches
    code literals (`"Category=E2E"`), so it overstates the drop; dated references and recurrence markers
    are clean signals, and operator speech is better matched as an italicised or sentence-shaped quote.
- **Docs-first placement.** A fact any agent working in the repo needs belongs in the repo's docs
  (its agent guide, the workspace's docs folder, a tool's own agent doc); memory keeps agent-behavioral rules, user
  preferences, harness mechanics, and pointer maps with trigger-rich descriptions. If a memory merely
  restates a doc, replace it with a pointer or delete it.
- **Verify before writing, both directions.** Grep the docs before migrating (the fact may already be
  there); ground-truth a doc's claims against the actual scripts/code before copying them (stale rows are
  common - this audit found "alert-only" checks that auto-clear, audit rows for services that were
  removed, filter descriptions predating the filter).
- **Descriptions are search hooks, not summaries** (per global CLAUDE.md Memory Hygiene): list the error
  strings, symptom phrases, command names, and question forms a future session would type.
- **House style:** no em-dashes, no hardcoded user-profile paths (`%USERPROFILE%`/`$env:USERPROFILE`),
  no brittle counts or deploy status, every `[[link]]` resolves, one fact one home.

## Procedure

### 1. Inventory - including links

- Enumerate every memory location (canonical store, any legacy dirs) AND every junction/symlink that
  reaches them: `python scripts/find_links.py <root>` walks a tree and prints reparse points with
  targets. Know which directory the harness actually loads and what points at it BEFORE deleting or
  recreating anything. Delete/write files *through* a junctioned directory; never remove or recreate the
  directory itself (that severs the link).
- Cross-check the index: entries pointing at missing files (ghosts), files missing from the index,
  dangling `[[wikilinks]]`.

### 2. Read everything, then measure

- Read every file completely. No verdict from a filename or an index line.
- `python scripts/analyze_memory.py <dir> [<dir2> ...]` prints per-file size, anecdote load (dates,
  quoted phrases >= 15 chars, incident/recurrence markers), term and bigram frequencies, and
  regex-tagged theme co-occurrence. The theme heatmap is what exposes thematic duplication that TF-IDF
  misses (same lesson re-argued in different vocabulary across dozens of files).
- Measure `MEMORY.md` against the session-load budget (200 lines / 25,600 bytes) and record the longest
  index line. This is the headline number; see step 0.
- Verify referenced artifacts still exist (scripts, agent definitions, scheduled tasks, checkouts).
  A memory naming something that no longer exists is retired or corrected, never copied forward.
  **Do this as one script that prints the evidence per claim** (path, exists/absent, size) rather than
  a verdict, with "absent" as a distinct loud outcome. Batch every artifact the whole corpus names into
  that single run; it is one tool call and it is where the real findings come from.
- **Cross-check the memories against EACH OTHER first - a contradiction between two files is free
  evidence and costs nothing to find.** Where two files disagree about the same artifact, at least one
  is stale and the disagreement names the probe that settles it. Two files naming different
  implementations of the same hook, or different paths for the same store, is the common shape.
- **The highest-value finding is usually a stale claim that is actively steering behaviour**, not a
  duplicated theme. Prioritise any memory asserting that something does not exist, is unreachable, or
  must never be created: such a claim suppresses work rather than merely wasting context, it tends to be
  duplicated across several files, and a `Test-Path` settles it.

### 3. Back up, then disposition every file

- Zip ALL affected directories to `~/.claude/backups/memory-pre-consolidation-<date>.zip` before any
  deletion. Reversal must be an unzip. **Have the backup script refuse loudly on a missing source or an
  empty archive, and read every zip back (`testzip`, entry count) in the same run** - a silent empty
  backup makes every later delete unrecoverable while looking like success.
- **Back up the UN-VERSIONED doc trees too, not just memory.** Step 5 edits docs, and a workspace's
  agent-doc tree frequently has no `.git` of its own, which makes a clobbered edit recoverable only from
  a session transcript. Take that archive before the first doc edit, not after.
- **Later steps must refuse to delete a file that is not in the archive.** Assert membership by name
  against the zip immediately before `os.remove`, so a mismatched path or a half-written backup blocks
  the deletion instead of silently discarding the file.
- Map every old file to exactly one disposition and keep the map (it becomes the report's collapse map):
  - **merge** into a consolidated topic file (group by theme, not by incident);
  - **migrate** into a repo doc, leaving at most a pointer in memory;
  - **retire**: dead (the thing it describes is gone), duplicated (docs or another rule already carry
    it), ghost (index entry with no file), or resolved one-offs derivable from the repo;
  - **keep** as-is (rare).
- The earning test for anything kept: would a cold agent act differently for having read it, and could
  it NOT have gotten that from the repo docs?

### 4. Write the consolidated set

- One topic file per theme; bodies are rules + mechanisms + "how to apply", linked with `[[name]]`.
  Keep each file under 200 lines; a theme that will not fit is two themes.
- Frontmatter `name` matches the filename; `description` is a ONE-LINE search-hook string (step 0);
  `type` is user/feedback/project/reference.
- Rebuild `MEMORY.md` as one line per file: link + hook phrases, and nothing that states a fact. An
  index line is a lossy compression that can invert what it points at (one read "no SSH to VM from
  desktops" while the file body said SSH works), so hooks are triggers to go read, never answers.

**Write the whole set from ONE script, not N `Write` calls, and guard it:**

- Memory files are treated as sensitive, so each `Write` costs its own approval prompt, one per file.
  A single script invocation is one approval for the whole set.
- **Emit line endings explicitly to match the store's existing convention** (measure it first). The
  `Write` tool emits LF regardless of the target, and `Set-Content`/`Out-File` introduce CRLF into LF
  files in synced folders; no check downstream sees either.
- **Re-add `modified` yourself** (an ISO 8601 UTC timestamp, nested under `metadata:` beside `type`;
  copy the shape from a file the harness wrote). Claude Code stamps that field when *it* writes a memory
  file, so a script write leaves every file with no freshness signal, and that signal is what warns a
  future session a memory is old enough to need re-deriving. The loss is otherwise invisible because the
  store still looks healthy, which is why `validate_memory.py` treats a missing stamp as a failure.
- Make the script **dry-run by default** and refuse to write on: an em-dash, a hardcoded profile path,
  a `[[link]]` resolving to nothing in the NEW set, a multi-line description, an index over budget, or
  a retired file missing from the backup. Print the per-file line/byte table in both modes so the shape
  is reviewable before anything lands.
- **Guard against a peer session that shares the store** (a junction from another project points at the
  same directory). Before writing, refuse if any file's mtime is newer than the backup. On a re-run over
  a store this script already wrote, mtime is useless because every file is newer: discriminate on
  CONTENT instead - a body-only edit leaves the index unchanged, so an index that no longer matches your
  rendering means someone else wrote.

### 5. Migrate into docs and repair them while there

- For each migrated fact, place it where that doc's own structure says it belongs (fleet file for
  principles, repo file for paths/specifics - respect the workspace's docs policy).
- Sweep ALL docs for references into memory (`[[...]]` in agent docs) and inline the substance;
  docs must never depend on agent-private memory.
- Fix what you find: sections referenced as "below" that do not exist, stale behavioral claims
  (verify against the script), broken internal anchors.

  ```
  python scripts/doc_refs.py <docs-dir> [<extra-index.md> ...]
  ```

  It reports dead link targets and dead anchors as **definitive**, and unresolved backticked
  paths as **advisory only**. Respect that split. A naive version of this check reported 546
  problems of which 544 were the checker, because prose names files by convention rather than
  by address: a .NET repo nests its project inside itself (`Service/X` on disk is
  `Service/Service/X`), a guide writes paths relative to the repo it documents, a doc may
  name a path precisely to say it was removed, and a bare `Program.cs` is not a path claim at
  all. **Never report an advisory hit as a broken reference without resolving it by hand
  first**, and remember the check cannot see whether an existing file is the one the sentence
  actually means. Harness's unit rows hold its controls in both directions (defects must fire,
  correct-but-tricky shapes must stay silent), and a run in which any class resolved nothing exits 1.
- Doc edits in git-tracked repos end with a drafted commit message; never commit.

### 6. Run the reverse pass (docs -> memory candidates)

The forward migration empties memory into docs; this pass proves nothing needs to flow the other way.
Sweep the doc tree for the only three grounds on which a fact earns a memory slot:

- **Needed before you would know which doc to open** - trap facts (a broken default command, a
  hot-reload gap, a read-this-first ordering). These stay in the doc; memory gets a pointer + trap
  line, if it does not already have one.
- **Operator or agent-conduct rules embedded in doc prose** ("do not reopen the question", "the
  operator settled it"). Generalize the rule into memory if it is not already there; leave the doc
  copy as decision provenance, tied to its item.
- **Private cross-project glue** (harness mechanics, junction layout, machine identity).

Run `python scripts/reverse_pass.py <docs-dir> <root-index-file>`. It prints two sections:

- **INDEX GAPS** (mechanical; exits 1 on any): docs the root index never links. A gap other docs
  reference is marked LOAD-BEARING - the doc exists and is used but is unreachable from the file a
  cold agent starts at. Fix the index, then re-run to zero.
- **MEMORY-CANDIDATE SIGNALS** (triage, never failures): file:line hits for operator/preference
  language, agent-conduct imperatives, read-first traps, and machine-name tokens. Apply the three
  grounds above to each hit; expect nearly all to be correctly placed doc content.

Expect the memory-candidate answer to be "almost nothing" - repo and infrastructure facts belong in
docs, and moving them into agent-private memory recreates the inverse problem (knowledge invisible
to humans, subagents, and git). Dated status claims and incident logs in evidence docs (parking
lots, incident trackers) are fine there; the anecdote ban is a memory rule. The sweep's real yield
is usually the index gaps.

### 7. Prove nothing was lost, then validate mechanically

**7a. Two completeness checks, because "did I lose anything?" is otherwise unanswerable.**

- **A SETTLED-decisions checklist.** Before rewriting, enumerate every operator decision the corpus
  records (never push, use X for subagents, local database only, this vendor is banned, that table is
  retired) as a regex list, then run it against the NEW corpus. **Include two deliberate absent-controls**
  - a phrase that must not survive, and a nonsense token - or a list that matches everything reports a
  clean pass and means nothing.
  - **Normalise whitespace before matching** (`re.sub(r"\s+", " ", corpus)`). A rule wrapped across two
    source lines is the same rule; a pattern that only matches your line breaks is testing your
    formatting, not the content, and reports losses that are not real.
- **Diff the OLD `MEMORY.md`'s hook phrases against the new corpus AND the whole docs tree.** The old
  index is a compressed inventory of what every retired file claimed to carry, which makes it the
  cheapest discriminating check for a silent loss. Classify each distinctive token three ways: carried
  into new memory (fine), **live in the docs (correctly placed - do NOT copy it back)**, or in neither
  (a real loss to restore or consciously retire).
  - **Known blind spot: an identifier-shaped tokenizer misses plain-English trap phrases.** A rule
    phrased as prose (which SQL predicate is safe against a `NOT NULL` column, which flag a runner
    rejects) carries no backtick, CamelCase or snake_case token to match on, so it can vanish while the
    diff reports clean. Pair the token diff with targeted greps for the concrete traps you read in
    step 2; that pairing is what makes the check discriminating rather than reassuring.
  - Expect most "losses" to be the retired filenames themselves appearing as link targets. Filter them
    before triaging, or the signal drowns.

**7b. Mechanical validation.**

- `python scripts/validate_memory.py <memory-dir>`: every file indexed, no ghost index entries, no
  dangling `[[links]]`, no em-dashes, no user-profile paths, frontmatter well-formed, `description` on
  one line, `modified` present, index within the 200-line / 25KB session budget, no topic file over 200
  lines. Run it after every wave of edits, not once at the end.
- `python scripts/check_operator_quotes.py <memory-dir> <projects-dir>`: every quote a memory attributes to the
  operator (followed by a date, or in a sentence naming the operator) must appear, as words, in something the
  operator actually typed: a typed or mid-turn message, feedback given with a rejected tool call, or an answer to a
  question, in any transcript under `<projects-dir>` (`~/.claude/projects`, synced across machines). A memory
  quote is trusted by every later session as the operator's ruling, so a planted or paraphrased one steers them
  all. **Each flag is a question for the operator, never proof of a plant**: a cleaned-up transcript cannot vouch
  for an old quote, and an illustrative phrase near the word "operator" is flagged too. Fix a confirmed paraphrase
  by quoting the record verbatim or dropping the quotation marks. Harness's unit rows hold its controls of both
  signs, each source a quote may or may not come from.
- **Prove it discriminates before trusting its OK, and beware that the BASELINE often already fails.**
  A store full of em-dashes exits non-zero for reasons unrelated to your planted defect, so **exit code
  alone is not a control**: assert that each planted defect produces its OWN named problem line, and
  that the same line is absent from an untouched copy. Run one control per defect class the validator
  claims to catch.
- A failing baseline is worth recording: it makes the post-rewrite pass a real change of state rather
  than a no-op.
- Re-read the store through every junction found in step 1 to prove sharing still works (identical byte
  count through both paths is the cheap proof).
- Legacy locations: reduce to a one-paragraph stub pointing at the canonical store, then (with the
  operator's go-ahead) delete. If the legacy directory turns out not to exist at all, that is a stale
  claim in the memory that described it, not a no-op.

### 8. Deliver the ledger

Hand over a report page so the exercise is inspectable (`session_record_cli.py report
memory-audit "<title>" "<summary>" <file>`), styled as every report page is: start it with
`harness/shared/report-head.html` and take its class lists from `STYLES` in `harness/shared/report_page.py`.
It shows summary tiles (files/bytes before and after,
retired count, anecdote markers removed), **the index measured against the 25KB/200-line session budget**,
word cloud, bigram soup, theme co-occurrence heatmap, collapse map (old file -> destination, expandable),
anecdote-load chart, retire list with reasons, **a corrections table (stale claim -> ground truth on
disk -> action)**, a verification table naming each control that was run, and a flags section for
judgment calls the operator should see. Hand it over again if follow-up passes change the end state.

- **The corrections table is the part the operator actually acts on.** Lead with it over the compression
  figures: which claims were wrong and which were steering behaviour is the finding, while a percentage
  saved is housekeeping.
- Scale each before/after bar to its own metric, never a shared axis - files, bytes and marker counts
  differ by orders of magnitude.
- **Do not report line count as the compression metric.** A corpus of paragraph-long lines can get
  dramatically smaller in bytes while line count goes UP, because reflowing prose into readable lines
  adds lines. Bytes and the index budget are the honest figures.
- Every number in the report is measured; a footer claiming "measured, not estimated" obliges you to
  recount anything you wrote from recollection.

## Pitfalls seen live

- Concurrent sessions edit memory while you work: treat on-disk changes as current state, merge around
  them, and re-run the validator afterward.
- The backup zip contains your own new files if written before the backup; exclude consolidation
  outputs from "old corpus" stats by name.
- `Set-Content`/`Out-File` introduce CRLF into LF files in synced folders and manufacture conflict
  waves; write with byte-exact tools.
- Machine names in filenames can match conflict-cleanup deletion patterns; check the pattern before
  naming anything `<base>-<MACHINE-NAME>.md`.
- Do not assert which machine you are on without reading `$env:COMPUTERNAME`.
- **The skills and commands around the audit can themselves carry a name the audit just proved dead.**
  A trigger phrase naming a renamed or deleted file makes that skill fire against a path that does not
  exist. Grep the skill and command tree for every filename the audit retires and fix the descriptions,
  since a description is a search hook and a dead hook fails silently.
- Scratch probe directories under a synced or scanned folder can fail `shutil.rmtree` with a Windows
  `PermissionError`; use a fresh directory per control and `ignore_errors=True` rather than reusing one.
- Reaching for `replace_all` on a short token (a `>` , a bare word) to patch a script mid-audit will
  match inside unrelated expressions; when the tool refuses a non-unique `old_string` it is protecting
  you - supply more context instead of widening the match.
- A validator that has no opinion on a property cannot vouch for it. Before reporting a clean run, read
  the validator and name what it does NOT check; a property nothing asserts can be lost silently while
  every check stays green.
- **Apply this skill's own anecdote rule to the edits you make to this skill, and do it with the
  script, not by intention.** A page about banning incident narrative is the easiest place to write
  some, because an example feels like it is illustrating the rule rather than breaking it. Note which
  kind of failure this is, because it decides the remedy: **written guidance is how an agent learns a
  rule it does not know, and it works for that. What it cannot do is stop an agent breaking a rule it
  already knows and is tempted past** - and this ban has been violated by an edit to the very file
  stating it. For that narrow class, and only that class, the remedy is a runnable check rather than a
  stronger sentence. Before handing over any edit to a standing reference:

  ```
  python scripts/audit_own_edits.py <repo> <path> [<path> ...]
  ```

  It diffs the working tree, scans only the added lines and every untracked file among the paths, and
  exits 1 on a date, timestamp, run narrative, present-tense status, pending-work claim, incident tally,
  measured figure, first person or recurrence marker. Harness's unit rows hold each shape with controls
  of both signs (a structural pair and a quoted example of a banned shape stay quiet), so a narrowing
  that turns it into a check that passes everything fails the gate.
