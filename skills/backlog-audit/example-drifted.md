# Example drifted backlog (regression fixture)

Every claim below is **false** against the git history it describes, and each is a different drift class.
If the detectors ever pass this file clean, a detector is broken.

Self-test:

```
python scripts/repo_truth.py --root <workspace> --since <date> --out <dump> --branches parking-lot-sweep
python scripts/reconcile.py example-drifted.md <dump>
python scripts/claim_scan.py example-drifted.md
python scripts/validate_doc.py example-drifted.md
```

Expect: reconcile exits 1 on the phantom branch; claim_scan reports completion, hedged and narrative
hits; validate_doc exits 1 on residual completion markers and a dangling citation.

---

## 1. Phantom provenance - the whole-document banner

> **The sweep's code is not committed.** Every code change recorded below as done in
> this pass lives on the **`parking-lot-sweep`** branch, in per-repo worktrees under
> `C:/scratch/worktrees/parking-lot-sweep`, **uncommitted and unpushed, pending the operator's review.**
> Nothing has been merged and nothing has been deployed. Where a status line below says "DONE", read it
> as *written, gated and sitting in a working tree* - not as shipped.

**Why it is false:** that branch existed in no repo, and the work had been merged to `main` in five of
them. Every "read DONE as not-shipped" qualifier under it was wrong in the opposite direction.

## 2. Listed-but-reverted

- **The web app's un-renderable silent-login iframe - REMOVED.** Removed end to end across
  `app.component.{html,ts,css,spec.ts}`, `auth/auth.service.ts`, `PlaywrightFixture.cs`, `DESIGN.md` and
  `README.md`. Verified by the full CI gate - lint clean, vitest 135/135, E2E 21/21 - and by the decisive
  check: the E2E run log contains **zero** `bff/login` requests.

**Why it is false:** `b8906c1 Remove the silent-login iframe` was followed the next day by
`eef6c4b Restore the silent-login iframe`. The operator undid it. Ground rule 3 applies: delete the
entry, record the decision in the permanent doc, do not reopen it as work.

## 3. Completion report - a closed item grown into a proof narrative

**The API - the predicate tests do not discriminate. DONE.** Four SQL-text tests were added, driving the
real repository through the existing FakePool. Proven both ways: swapping `= 'public'` for `!= 'private'`
turns the new tests red while the older route test stays **GREEN** - that green *is* the evidence the
fake-based test never discriminated. The mirror swap reds the share-slug tests while all 115 collection
route tests stay green. **Route tests were deliberately NOT rewritten**, and "rewrite the route tests"
was the wrong remedy.

**Why it is bloat:** the work shipped. The commit is the record of how it was proved. The durable rule
(a SQL-resident predicate must be pinned by a test asserting the query text) belongs in TESTING.md; the
entry belongs nowhere.

## 4. Self-contradiction - two sections, one document

- **`.sql` is absent from the scanner's `$extMap`** - doc blocker cleared, **scanner change still
  unwritten.** What remains is the one-line code change and its verification.

...and forty lines later, in the same document:

> Full breakdown, branch scanner: **509 `needs-triage`** (TypeScript 176, **Sql 165**, Yaml 110 ...).
> The 165 SQL rows still open are genuine running commentary below the first statement.

**Why it matters:** the second passage reports the rows the "unwritten" change produced. The code agreed
with the second. Check a document against itself before checking it against the world - it is free.

## 5. Stale measurement, and a dangling citation

`catalog_cache.tier` holds `''` where NULL belongs - 769 of 2,631 rows, measured once and quoted ever
since. Re-measured later: 882 of 3,111. See §99 for the repair script.

**Why it is false:** the table grows. A single count against a mutable table is a timestamp, not a fact.
And §99 does not exist - a citation to a section that was deleted without sweeping its references.
