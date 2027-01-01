---
name: config-audit
description: Audit configuration drift across the four sources - local files (appsettings*.json, local.settings.json, .env*, User Secrets), GitHub repo secrets and variables, cloud app settings (Azure App Service / Function App), and the secret store (Key Vault). Use when config has "drifted", when asked to find dead or stale settings, unused secrets, orphaned Key Vault entries, unreferenced GitHub secrets/variables, duplicated values (DRY), or missing values. Triggers - audit our config, which settings are dead, cull stale secrets, are any Key Vault secrets orphaned, do we have duplicate config values, what secrets does this app actually need, config hygiene, appsettings vs Key Vault vs GitHub drift, dead app settings, unused GitHub variables.
---

# Four-Source Config Audit

Reconcile what the code actually reads against what each of the four sources actually holds, then cull
only what is provably dead in a source where deletion is safe.

**Default posture is read-only.** Producing the report is the deliverable. Deleting anything needs the
operator's explicit go-ahead, and some sources are never safe to delete from at all (see Ground rules).

Three things to know before you trust a run:

- **The guard enforces rules 1, 2 and 4 below as this file states them.** Its unit tests prove each rule
  fires *and* that the benign twin of each rule still passes, so a block-everything guard cannot masquerade
  as a working one. Against the live workspace, run it on the workspace's own regression plan with
  `--expect-blocked` set to that plan's BLOCK count.
- **The configured `dump` command and `analyze_config.py`, which consumes its dump, are unproven against live
  `az` and `gh`.** Before relying on either, make it prove itself on a case whose answer you already know.
- **If the gate does not run, the report has to say so.** A hand-checked pass and a gated pass are not
  the same claim, and only one of them is evidence.

## The four sources, and the one asymmetry that matters

| Source | Role | Safe to cull? |
|---|---|---|
| Local files in a repo (`appsettings*.json`) | Onboarding documentation for anyone who clones | **No** - see rule 1 |
| Local secret stores (`local.settings.json`, `.env*`, User Secrets, credential stores) | The developer's own credentials | **Never** - see rule 2 |
| GitHub repo secrets and variables | CI inputs | Yes, when no workflow references them |
| Cloud app settings | Runtime config | Yes, when no code reads them |
| Secret store (Key Vault) | Production secrets | Yes, when no live app setting references them |

The asymmetry: a `null` key in a public repo and the same name in Azure are not the same object. The repo
copy documents the shape of the app's external configuration for a future cloner; the Azure copy is either
load-bearing or drift. Cull the cloud copy, keep the repo copy.

## Ground rules (each one cost something)

0. **No guessing, no assuming, no going by memory. Every verdict cites the evidence that produced it.**
   In this audit a verdict is "this key is dead", and the cost of guessing is a deleted secret.

   - **A verdict names its proof:** the `file:line` that reads the key, the live read that found it, or
     the command and what it printed. If a row cannot name one, it is not a finding yet.
   - **A document is evidence about the document, never about the config.** A README's settings table, an
     `appsettings.json` comment, a doc naming which secrets an app "needs", and a workflow comment are all
     claims someone made on some day. The four sources are the sources; a fifth document describing them
     is not one, and doc drift is a finding to report rather than an input to trust.
   - **Absence of a grep hit is not proof of absence.** A key can be consumed by `IConfiguration`, by
     `Environment.GetEnvironmentVariable` / `process.env` / `os.environ`, by a test fixture, or by a
     tooling script that sets `$env:X` before launching a suite. This is rule 5 below, and it is the
     single most expensive assumption available here.
   - **A prior session's write-up is a claim, not evidence - including your own, and including a PR body.**
     One entry in the founding audit inherited "this is a zero-delta pattern" from its own PR description;
     measuring showed the exclusion did move the denominator.
   - **A check must discriminate: break it and watch it fail before trusting a pass.** Run
     `check_deletions.py` against the workspace's regression plan and confirm it blocks every BLOCK row.
     `--expect-blocked <n>` makes the count itself the assertion and exits 3 when it does not hold.
   - **Unresolved is a reportable state.** Report the key you cannot classify. Do not resolve it by
     inference, and never toward deletion.

1. **Never cull a `null`-valued key from an `appsettings*.json` in a public repo, even one nothing reads.**
   The null *is* the documentation: it tells a cloner which secret to create locally. "Nothing reads it" is
   not sufficient grounds. Report it instead. This skill exists partly because 16 such keys across 6 apps
   were culled and every one had to be restored.

   **The one exception: the feature that consumed the key has itself been deleted, in the same change.**
   Then the placeholder is not documentation, it is a false instruction: it tells a cloner to provision
   something that nothing will ever read again. The test is *"does a consumer still exist anywhere?"*, not
   *"is the value null?"*, and it is only satisfiable when you can point at the deletion. **An audit alone
   never meets it**, because an audit does not delete features; this exception belongs to the change that
   removes the reader, not to a later sweep that finds the key sitting there. A key deleted this way is
   never restored on the strength of the rule above: a grep of every repo for its name returns nothing
   outside documentation, and a live read it does return is a real finding, and the key comes back.

2. **Never delete anything from a local secret store.** `local.settings.json` is the Functions app's User
   Secrets equivalent; `.env` / `.env.local` are the Node and Python equivalents; `%APPDATA%\Microsoft\
   UserSecrets\<id>\secrets.json` and any local credential store are the same class. **The gitignore is the
   tell.** Adding or reading is fine; removing a key never is, because there is no git history to recover
   from and AppData does not sync between machines. If a key there looks dead, report it and leave it.

3. **Never delete a line you have not captured first.** An edit script that drops matching lines without
   printing them destroys values unread, so they cannot even be quoted back for restoration. Capture, then
   delete. Better: for secret-bearing files, do not delete at all (rule 2).

4. **"Nothing in this workspace references it" does not mean orphan.** Repos come and go from a machine's
   clone set. A User Secrets id that no local `.csproj` claims may belong to an app that is simply not
   cloned right now. Absence from the current checkout is not evidence of death for anything irreversible.

5. **Detect reads across every mechanism, not just the framework one.** A key can be consumed by
   `IConfiguration` binding, by `Environment.GetEnvironmentVariable` / `process.env` / `os.environ`, by a
   test fixture, or by a tooling script that sets `$env:X` from User Secrets before launching a suite.
   Grepping only for `Configuration[...]` manufactures false deaths - that is exactly how smoke-test
   credentials were "proven" dead in this skill's founding incident. `scripts/find_config_readers.py`
   covers all of them.

6. **Secret values never enter the transcript.** Compare by SHA-256 hash in a local script; print names,
   hashes, and booleans only. Duplicate detection needs hashes, not plaintext.

7. **When a cull is challenged, go to the code before you defend or retreat.** Both reflexes are wrong.
   Reverting everything on the first objection throws away the audit; defending a call the operator
   questions costs more. Re-derive the supply chain from the source (`find_config_readers.py`, the launch
   script, the workflow) and say plainly which it was. In the founding audit one challenge was factually
   answerable (the smoke suite still worked, proven by the chain from User Secrets through the launcher to
   `Environment.GetEnvironmentVariable`) and the very next one was correct and required reverting 16 keys.
   Same posture produced both answers.

## Procedure

### 1. Learn the topology before touching anything

Read the workspace's deployment and architecture docs first: which apps exist, which secret store, how secrets reach the app (platform-resolved
`@Microsoft.KeyVault(SecretUri=...)` references vs SDK calls), and which environments use which source.
Confirm CLI auth (`az account show`, `gh auth status`) before planning any live reads.

### 2. Build the consumed-key model, per app

```
python scripts/find_config_readers.py <repo-root> --json > readers/<app>.json
```

It walks source, tests, workflows, and tooling scripts (skipping `bin`/`obj`/`node_modules`/`dist`/
`.venv`/`.angular`) and reports every key with the mechanism and `file:line` that consumes it. Read the
mechanism column: a key consumed only by `env-var` or `ps-script-sets` is one that the framework never
binds, and is precisely the class that looks dead to a naive grep.

For breadth, fan out read-only Explore agents per repo group rather than reading every file inline.

### 3. Dump the live state, values hashed

```
python "<this skill's base directory>\scripts\run.py" dump [arguments]
```

`dump` runs the command the operator configured (`HARNESS_SKILL_COMMANDS`, `../skill-commands.schema.json`); the
cloud and repository it reads, and how it is named, are that command's arguments.

Writes, into the scratchpad and never the repo: app settings per app classified as Key Vault reference
(with the target secret name extracted) or literal, secret-store entries as name plus value hash, GitHub
variables with values, and local file entries as key plus hash. Requires `az` and `gh` already logged in.
It calls only read verbs (`list`, `show`) and discovers the apps from the resource group unless `-Apps` or
`-FunctionApps` names them, and the owner's unarchived repositories unless `-Repos` names them (the owner from
`-Owner`, else `GITHUB_OWNER`, else the configured command's own checkout's origin; with none it refuses rather than dump an empty
GitHub half); `-LocalFiles` adds `local.settings.json` or `.env` files to hash for duplicate detection.

### 4. Cross-reference mechanically

```
python scripts/analyze_config.py <dump-dir> --readers readers/ [--app-prefix <prefix>] [--reference-file <file> ...] --out analysis.md
```

The script reads an app's reader model under the app's name, then under that name with `--app-prefix` removed (the prefix every
hosted app name carries and the repo name lacks), then by a `--map app=stem` pair.

Produces: settings present in the cloud that no code reads and no platform prefix explains; secret-store
entries with no live reference (true orphans); duplicate value groups across all four sources by hash; and
GitHub secrets/variables no workflow in their own repo reads. An app setting is not the only reader of a
secret: pass every JSON file that names one as `{"KeyVault": "<secret>"}` (each machine's gate environment
file in the config repository, for one) as a `--reference-file`, or a secret only that file reads is reported
an orphan. Assert full coverage - every live item must land in
exactly one bucket, or the model in step 2 is incomplete.

### 5. Classify with the rules applied, not by hand

```
python scripts/check_deletions.py <plan.tsv>
```

The plan is `scope<TAB>target<TAB>key`, scope in
`github-secret|github-var|appsetting|keyvault|repo-file|local-secret-file`. The script applies the ground
rules mechanically and exits non-zero on any BLOCK: null-valued keys in tracked repo files, anything in a
gitignored local secret store, anything under a User Secrets path. Run it before execution, every time.
Rules you enforce by hand are rules you will talk yourself out of at 2am.

Exit codes: 1 if anything is blocked, 2 if anything is unresolved and nothing is blocked, 0 only when every
row is allowed, 3 if `--expect-blocked` does not hold or the plan does not exist. **`UNRESOLVED` is a verdict,
not an error path** - an unreadable file, an absent key, an unrecognised scope and an untracked target all
land there rather than draining into `ALLOW`, because the failure this guard exists to prevent is a
deletion that looked approved because a check could not run.

The `null`-placeholder BLOCK is unconditional by design. Rule 1's one exception - a placeholder whose
*consumer* has been deleted, so it documents config nothing reads - is an operator judgment applied to a
blocked row, not a case the script decides. Keep it that way: the exception turns on "does anything still read this?", which is a fleet-wide
claim no per-row check can establish.

`example-plan.tsv` documents the format. The workspace's regression plan uses it: every BLOCK row in it is a
deletion the ground rules forbid, so a guard that passes one is broken. Run
`python scripts/check_deletions.py <regression plan> --repo-root <workspace> --expect-blocked <its BLOCK count>`
from the skill's folder.

### 6. Deliver the report before proposing execution

Table-formatted, grouped: Cull (per source, each row carrying its exact drafted command), Missing,
Duplicates, Security and stability, Doc drift. Start the page with `harness/shared/report-head.html` and take its
class lists from `STYLES` in `harness/shared/report_page.py`, as every report page does. Hand it over with
`session_record_cli.py report config-audit "<title>" "<summary>" <file>` and write a durable copy into the
workspace's docs folder (the folder `HARNESS_DOCS_FOLDER` names), indexed from its
index, so the cull list survives the session. Every row needs its evidence: `file:line` or the live read that proved it.

### 7. Execute only on explicit go-ahead, in blast-radius order

GitHub first (no runtime impact), then cloud app settings, then the secret store. Repo files last or never
per rule 1; local secret stores never per rule 2.

- **Batch cloud settings per app into one delete call** - each call restarts the app, so one restart per
  app instead of one per key.
- **Verify after every phase**, not at the end: re-list GitHub state; request each restarted app's
  `/health` yourself (`Invoke-WebRequest https://<app>.azurewebsites.net/health`) and confirm 200 *and the
  body* `Healthy` before the next batch; confirm function apps report `Running`. The fleet's monitors
  watch the apps continuously, so this is the session checking its own change, not a monitor.
- Soft-delete in the secret store is recoverable - record the scheduled purge date in the report.
- On a free/burstable tier, watch the restart-quota trap (a crash loop can disable the deploy path itself);
  the fleet's DEPLOYMENT.md documents the escape hatch.

### 8. Close the loop in the durable record

Update the report and the workspace doc with what actually happened: counts corrected during execution,
state that drifted between snapshot and execution, and any incident. A cull list that says "23" when 22
were deleted is a doc that will mislead the next audit.

## Pitfalls seen live

- **`az.cmd` on Windows corrupts arguments through cmd.exe.** A JMESPath projection containing `{}` or
  `()` fails with `} was unexpected at this time`; a value containing `|` (like `NODE|24-lts`) is silently
  truncated *while the command reports success*. Use simple `--query "[].name"` projections, put anything
  richer in a script, and always read the value back.
- **`az` and `gh` calls time out at the tool limit while the mutation already succeeded.** Never blind-
  retry a mutation on timeout - re-list the state and compare. In this session three `gh variable delete`
  calls timed out; two had actually completed.
- **`az ... appsettings delete` returns the settings that remain, not the ones removed.** Read the output
  as verification of the new state.
- **Live state drifts between snapshot and execution.** Settings appeared on a Function App between the
  audit dump and the cull. Re-read immediately before deleting, and never delete by index or by count.
- **A count from the audit is a hypothesis.** "All 10 apps have `KeyVaultUri`" was wrong by one. Verify
  per-target existence rather than asserting a fleet-wide number.
- **The scratchpad can be cleared mid-session.** Scripts and outputs written earlier may vanish; re-create
  them rather than assuming persistence. A page handed over can be read back from
  `agent-sessions\reports\<session id>` under `%TEMP%\claude` if the local copy is gone.
- **`git status --porcelain` is the honest check after repo edits** - and it will also surface unrelated
  in-flight work by the operator. Never touch files you did not change.
- **A gitignored file is invisible to `git status`**, which is exactly why rule 2 exists: there is no diff
  to review and no checkout to restore from.
