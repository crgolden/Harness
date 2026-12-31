# PreToolUse Hook

Reference for the Claude Code `PreToolUse` and `PostToolUse` hooks and their unit rows. Read this before editing any
check.

**`settings.json` registers one `PreToolUse` entry and one `PostToolUse` entry, each with matcher `*`**, both running
the dispatcher bootstrap (`LAUNCHER`, "The dispatcher" below). The dispatcher imports every check registered for the
tool, judges them in one process and merges the verdicts, deny over ask over allow, failing closed when a check cannot
judge; the `PostToolUse` branch runs the reminders. Each check keeps its own module and rows, so the sections below
are one check each:

| Tools | Check | Rows |
|---|---|---|
| every tool | `peer_message_check.py`: a peer's question waits for its `SendMessage` reply | `test_peer_message_check.py` |
| every tool | `goal_check.py`: no goal, no registration, no consent, neither a session record nor a parking-lot page | `tests/hooks/test_goal_check.py` |
| `Edit`, `Write`, `NotebookEdit` | `main_checkout_check.py`: no file-tool write in the hooks' own checkout on its default branch; a hook change ejects | `test_main_checkout_check.py` |
| `PowerShell`, `Monitor` | `shell_command_rules.py`: shell-command deny branches plus the allow tail | `test_shell_command_rules.py`, `test_shell_command_scripts.py`, `test_shell_command_worktrees.py`, `test_stash_rule.py` |
| `PowerShell`, `Monitor` | `gate_cadence_check.py`: hold every quality-check command to the gate protocol | `test_cadence_*.py`, `test_command_history_*.py` |
| `Edit`, `Write` | `doc_state_check.py`: refuse to write operational state into a permanent markdown doc, or any edit of a work-product declaration | `test_doc_state_check.py` |
| `Read`, `Grep`, `Glob` | `read_scope_check.py`: no read a permission prompt would freeze the session on | `test_read_scope_check.py` |
| the claude-artifacts db and publish tools, `Edit`, `Write` | `artifact_check.py`: the parking-lot page's shape; an agent never answers a question | `test_artifact_*.py` |
| file tools | `short_path_check.py`: no 8.3 short spelling | `test_short_path_check.py` |
| `Edit`, `Write`, `NotebookEdit` | `protected_path_check.py`: the master's writes to paths Claude Code protects; any session's write to the operator's part of a session record | `test_protected_path_check.py` |
| every tool | `card_owed_check.py`: while a gate verdict's actions are owed (`card_owed.py`, which reads and writes only through the `Cards` its caller hands in, `process_cards()` the live one: a commit card the verdict or the page left behind, a card not showing this session's running gate, a card showing a gate running when none is (its process gone, or its launch refused; a launch whose background task is still live is a gate starting, not a refused one), a card reading ready while an item of its repo is edited, an edit after a card read ready, each waiting session not told the verdict (one that declared its wait, one in the gate queue since before the run finished, one whose last stop was a `QUEUED:` naming this session), a running session on this machine not told this session's gate was cancelled before it released the slot (`gate_turn.handover_owed`, one line per session, queued or not), a red gate with no item to fix it, a drifted gate not run again, a card whose checkout holds no uncommitted file, which owes its landed copy unless this session's own `refs/sessions/<id>/stash` exists in that checkout (`parking_lot_commits.set_aside`), when it owes the restore instead, since the work is set aside, not landed), every tool is refused but reads, the page, messages, a write in a session scratchpad, a probe, a full gate run once its starting card is published, the card, declaration, queue and status CLIs, the git catch-up, the revert of a file (`git restore`, `git checkout --`) and the steps that set uncommitted work aside under the session's own ref and restore it, as the stash rule names them (`git add -A`, `git stash create`, `git update-ref refs/sessions/...`, `git apply --3way <patch>`, `git stash apply refs/sessions/...` with or without `--index`): every remedy an owed line names. While every owed line is a card's, an Edit, Write or shell command naming only absolute paths outside each owed card's checkout runs too, so a card owes only its own checkout's work; a waiting session's line names no checkout, so work in every checkout waits for that message, and so does the next full gate launch. A card is judged only when `parking_lot.py commit` wrote it (its `.pending` marker holds the card's `writtenAt`), so a card an earlier version left behind owes nothing. The page is the operator's only view, so two changes wait for it first, owed or not: a full `gate.ps1` launch (not a `-Only` probe) of a checkout with a card is refused until that card is published showing the gate starting (`parking_lot.py commit --gate-starting`), and a Write or Edit into a checkout whose card reads ready to commit is refused until a not-ready card is published | `tests/hooks/test_card_owed.py` (the judgment, on a `card_bench.Bench`), `tests/hooks/test_card_owed_check.py` (the check) |
| claude-artifacts `db_write`, `SendMessage`, `PowerShell`, `Bash` (`PostToolUse`) | `invoke_card_publish_record.py`: a commits write whose result says it committed stamps the card published; a delivered message to a waiting session stamps it told, and one to the gate queue's head marks the slot's handover delivered; a backgrounded `gate.ps1` launch is recorded in the session's launch marker under its checkout (`card_owed.record_launch`) | `tests/hooks/test_card_publish_record.py` |
| `Edit`, `Write`, `NotebookEdit` (`PostToolUse`) | `invoke_write_record.py`: adds the written file and its digest to the session's write record (`<session>.repos.json`, `<session>.written.json`) as it lands, so `parking_lot.py commit` never reads the transcript and an interrupted turn loses no edit | `test_write_record.py` |
| `Edit`, `Write` (`PostToolUse`) | `invoke_comment_reminder.py`: the comment-policy reminder when an edit adds a comment line; context only | `test_comment_reminder.py` |
| `Edit`, `Write` (`PostToolUse`) | `invoke_doc_prose_reminder.py`: the no-anecdote reminder when an edit adds prose to a permanent doc; context only | `test_doc_prose_reminder.py` |

The table is the dispatcher's `PRE_CHECKS` and `POST_REMINDERS` tuples, whose routing `test_hook_dispatcher_runs.py`
pins, so a check is added only by a change to that row. `settings.json` syncs to every machine, so a registration
reaches every machine at once, and a machine whose checkout lacks a file the registration names denies every tool
until it pulls ("The dispatcher").

**Each check judges on the whole transcript.** Its readers read every byte past their saved offsets in the call
(STOP-HOOK.md, "Reading the transcript"), so no check judges a prefix and none refuses a call for unread state. The
quarantine, eject and sweep checks run on a worker thread (`guarded`). The PostToolBatch hook sweeps stale caches
(`cache_sweep`); no tool call sweeps them.

## What the hook does

Two jobs, in this order. The order matters.

1. **Deny branches.** Block `git commit`/`push`, `cd`-chaining, `Push-Location`/`Pop-Location`, and any command
   containing a shell operator (`;` `|` `` ` `` `&&` `||` `$(` CR/LF, or a standalone `&` used for chaining or
   backgrounding), and any command holding a doubled backslash (`\\`), where Claude Code's permission matcher splits
   even a quoted argument, so the call prompts whatever the allow rules say. `dotnet test` from a repo root is
   allowed: every repo's `global.json` opts into the test platform runner, and only the workspace root, which has
   none, cannot run it.
   **Session branch naming** is a deny branch too: `git worktree add` must create or check out the branch named
   by the session id (`-b <session-id>`, or the existing `<session-id>` branch) at the absolute path
   `<worktrees root>\<session-id>\<Repo>` (`session_worktree_path`; a relative path counts only beside an absolute
   `-C`), and `git checkout -b|-B|--orphan` and `git switch -c|-C|--create|--force-create|--orphan` may create only
   that branch; `--detach` is refused. The session id and profile come from the hook payload and the environment
   through the dispatcher; with either missing the rule does not run. It reads the command line only, so a
   `worktree add` inside a script body is not judged. Rows: `test_shell_command_worktrees.py`.
   **No session writes the shared stash** (`stash_violation`, `STASH_REASON`): `refs/stash` is one stack every
   worktree of a repo shares, and a `stash@{n}` is a position: a peer's push between the hook's check and the command
   moves it, so a check by position can approve one entry and git act on another. To move a checkout past files that
   hold its changes, a session sets aside only those files: `git diff HEAD --binary --output=<patch> -- <files>`,
   `git restore --staged --worktree -- <files>`, the fast-forward, then `git apply --3way <patch>`. It never runs
   `git reset --hard`, which discards every other change in the checkout. A copy under its own ref is
   `git stash create` (a commit that touches no ref) and `git update-ref refs/sessions/<session-id>/stash <commit>`;
   it restores with `git stash apply --index refs/sessions/<session-id>/stash`, or without `--index` when the restore
   conflicts (the index cannot hold a conflict, so `--index` refuses one; the merge without it leaves markers to
   resolve), and discards with `git update-ref -d` of that ref once the work is back. An
   `apply` or `branch` passes when it names that ref or a commit hash this session set aside (its ref, or a stack entry
   whose message is its session id, read from `git stash list` in that checkout, `owned_stash_commits`): a hash names
   one commit wherever it sits. Every write of the stack (a bare `git stash`, `push`, `save`, `store`, `clear`, `pop`,
   `drop`, any `--autostash`), a restore naming a position, no commit or a commit this session did not set aside, and
   any git command naming another session's `refs/sessions/<id>` are denied, and so is a hash the list cannot be read
   for; `list`, `show` and `create` pass. git can drop a stack entry only by its position (`git-stash` documentation,
   `pop`, `drop`, `branch`), so a session leaves a stack entry it applied where it is. It judges the command
   line and each line of a script the command runs, a leading `&` included, and does not run without the payload's
   session id. Rows: `test_stash_rule.py`.
   **Removing a worktree waits on the session audit**: `git worktree remove <path>`, and a `Remove-Item`, `rm`,
   `rd` or `del` of a path under the worktrees root, is denied while the session's audit has no catalog, holds a
   cataloged operator message with no verdict (the newest excepted; a message written after the last sync is the Stop
   hook's to judge), or holds a verdict whose evidence cites a file under that path, since removing the file reopens
   that verdict as stale-evidence. The command line and each line of a `pwsh -File` or `python` script body are
   judged. Rows: `test_shell_command_worktrees.py`, `test_shell_command_scripts.py`.
   **A script's body is judged too** for `pwsh -File <path>` and `python <path>`, which sit on the allow tail:
   a `git commit` or `git push` written in the file is denied unless the `HARNESS_GIT_WRITE_DATA` setting lists
   the file (workspace-relative paths, separated by the platform's path separator), which declares its git-write
   strings test data. `RE_SCRIPT_CALL` takes the path after the interpreter's own flags (`-I`, `-B`, `-X utf8`,
   `-Wonce`), so a flag before the path never hides the body. A skill's bootstrap (`skills/<skill>/scripts/run.py`)
   runs the command `HARNESS_SKILL_COMMANDS` maps its action to, so that command is judged as if it were the one
   written, once, never through a second mapping. Rows: `test_shell_command_scripts.py`.
2. **Allow tail.** For a bare, single-invocation command whose prefix is on the allow list, or a vetted read-only
   `git` invocation, emit `permissionDecision: "allow"`, which bypasses the permission prompt entirely.

Because the allow tail runs **last**, an allow-listed prefix can never rescue a command an earlier deny
branch rejected. `dotnet --version; Write-Output pwned` still denies.

### Auto mode

In auto mode a classifier runs as a second check after the permissions system, and it suspends the broad rules that
grant arbitrary code execution, such as wildcarded interpreters: `PowerShell(python *)`, `PowerShell(npx *)` and
`PowerShell(pwsh -File *)` are all of that kind, and `autoMode.classifyAllShell: true` suspends every shell allow rule.
This applies only while auto mode is active; with `defaultMode: acceptEdits` it does not. In `/permissions`, under
**Recently denied**, the string `Blocked by classifier` is proof the classifier refused a call. Whether a hook's
`allow` also bypasses the classifier is undocumented, so a move to auto mode tests that first.

## The allow tail

`allow_tail` in `shell_command_rules.py` runs after every deny branch, in this order:

1. A file redirect or a pip install in the command's own words (outside a quoted argument) goes to Claude Code.
2. A read-only git command (`status`, `log`, `diff`, `show` and the other read subcommands, case-sensitive, with no
   `-c`, `--exec-path`, `--upload-pack` or `--output`) is approved.
3. A command starting with an allow prefix is approved. **The prefixes are settings.json's own**: `allow_prefixes`
   reads every `PowerShell(<command> *)` and legacy `PowerShell(<command>:*)` rule in the `permissions.allow` of each
   settings file Claude Code merges (`user_settings.settings_paths`, `merged_allow`): the user's
   (`$CLAUDE_CONFIG_DIR/settings.json`, else `~/.claude/settings.json`), then the project's
   `$CLAUDE_PROJECT_DIR/.claude/settings.json` and `settings.local.json`. An allow rule added in any of them needs no
   edit here. Managed settings and a `--settings` file are not read, so a rule that lives only there is denied by
   step 5. `git` is left out, since step 2 is its rule; an exact rule (`PowerShell($env:PATH)`) is no prefix. A
   missing or unreadable settings file adds no prefix, so with none read every such command goes to Claude Code.
4. A command some other `PowerShell(...)` rule in those `permissions.allow` lists matches goes to Claude Code, whose own
   rule approves it: the `git *` rule, an exact rule, a rule with a wildcard inside it, `PowerShell(*)` or a bare
   `PowerShell` entry (`allowed_forms`, `form_allows`). This match keeps case, unlike step 3's prefixes: a command
   that differs from its rule only in letter case reaches step 5.
5. Anything else is **denied**, naming every allowed form (`UNALLOWED_REASON`). No rule matches it, so handing it on
   would only stop the session on the operator's approval prompt; the denial is an error the agent sees and rewrites
   into an allowed form. A missing or unreadable settings file adds no form, and with none read the command goes to
   Claude Code. An empty `permissions.allow` (an unattended account's fence) names no form either, so its
   commands go to Claude Code and its own fence: the empty list never turns into a deny of everything. The deny
   holds only in the permission modes where an unmatched command would prompt or be refused anyway: `default`,
   `dontAsk`, or a payload naming no `permission_mode` (`DENYING_MODES`). In any other mode (`bypassPermissions`,
   `acceptEdits`, `plan`, `auto`) Claude Code may run a command no rule names, so the hook hands it on rather than
   denying what the operator's chosen mode allows.

The four `PreToolUse` decisions, per the hooks reference:

| `permissionDecision` | Semantics |
|---|---|
| `allow` | Bypasses the permission prompt entirely |
| `deny` | Blocks the call |
| `ask` | Forces a prompt |
| `defer` | Exits so the tool call can be resumed later; `updatedInput` and `additionalContext` are ignored |
| exit 0 with no JSON | Normal permission flow applies |

None of these checks emits `defer`. Their internal `DEFER` decision writes no JSON, which is the last row.

Design decisions:

- **Prefixes, not head tokens.** `pwsh -File ` is deliberately narrower than `pwsh `; a bare `pwsh ` head
  would auto-approve `pwsh -Command <anything>`, which is arbitrary code execution.
- **The `pwsh` near-miss guard is a deny.** The allow rule is a prefix over the whole command, so any flag placed
  before `-File` (`pwsh -NoProfile -File`, `pwsh -NonInteractive -File`, `pwsh.exe -File`) misses the match and
  lands on the prompting path. Deferring there would hide the cost from the agent: the tool result comes back with
  correct output and no error, while the operator absorbs an approval prompt. The deny turns that into an error the
  agent sees and corrects, and it also catches `powershell`/`powershell.exe`, which spawn a nested Windows
  PowerShell 5.1 under a tool that is already pwsh 7. `pwsh -File …` itself stays on the allow tail.
- **Inline interpreter code is denied before the allow tail.** `python -c "<code>"` with no shell operator
  matches the `python ` prefix, and the script-body intent scan reads only a file path, so inline code would be
  approved unread. `runs_inline_code()` tokenizes with `shlex` (a quoted value stays one token) and treats an
  untokenizable command as inline code. For `python`, `pythonw` and the `py` launcher it reads options up to the
  first positional argument or `-m`, skipping the value of `-W`, `-X` and `--check-hash-based-pycs` so a value shaped
  like a script path cannot end the scan; `-c` is caught alone, combined (`-Ic`) or glued to its code (`-cCODE`).
  Python flags are case-sensitive, so `-E` and `-I` alone stay allowed, and anything after the script path is that
  script's own arguments. Node has too many value-taking options to list, so every token up to a bare `--` is read,
  and any short cluster holding `e` or `p` (`-pe`) or `--eval`/`--print` denies; a script's own `-e` or `-p` argument
  is denied with it, which fails safe. The interpreter is matched by the last segment of its path, so a full path
  such as `"C:\Python\python.exe" -c` denies rather than prompting.
- **The prefix list mirrors `permissions.allow` exactly.** It makes already-declared intent deterministic. `ssh`,
  `psql`, `mongosh`, `sqlcmd`, `func` and raw test `.exe`s are deliberately absent and still prompt.
- **`git` is handled by a subcommand rule, not a prefix.** A `git ` prefix would auto-approve `git reset --hard`,
  `git clean -fd` and `git checkout -- .`. The rule allows only subcommands that cannot change the repo or the
  working tree, with or without a leading `-C <path>`, and refuses four option-embedded escapes:
  - `git fetch` and `git pull` are excluded: `--upload-pack='<cmd>'` and `ext::` remote URLs both execute arbitrary
    commands.
  - `-c key=value` is refused because `git -c core.pager=<cmd> log` runs `<cmd>`. The check is case-sensitive, since
    a case-insensitive match cannot tell the `-c` config override from the `-C` path argument the allow path needs.
  - `--exec-path=<dir>` relocates the git binary directory; `--output=<file>` makes `git log`/`git diff` an
    arbitrary file write.
  `git commit` and `git push` remain denied by their own earlier branch, which runs first.
- **A leading `&` is the call operator, and it defers.** `& "<abs path>.exe"` is the only way to invoke a quoted
  absolute path, so a `&` preceded only by start-of-string whitespace passes the operator check, and anywhere else it
  is chaining or backgrounding and denies. Nothing should auto-approve executing an arbitrary binary, so the call
  operator returns the command to the normal permission flow rather than allowing it.
- **The redirect guard** keeps `dotnet --version > C:\anything` on the prompting path rather than making
  it an auto-approved arbitrary file write. `2>&1` is exempt: the lookahead ignores the stderr-merge form.
- **The `pip install` guard** keeps package installs prompting, since they fetch and execute remote code.

## The rows

`shell_command_rules.evaluate()` is unit-tested in process, one named row per truth-table row, through a `Shell` of
fakes (`tests/hooks/shell_bench.py`): scripts and the session-audit cache in `FakeFiles`, git in `FakeGit`, whether a
script is reviewed code a set of paths, and the allow prefixes a list. Every command, path, id and word is generated
or borrowed from the module's constants. The rows are split by rule:

| File | Rules |
|---|---|
| `tests/hooks/test_shell_command_rules.py` | the intent rules, the shape rules, inline code, the allow tail, `allow_prefixes`, `allowed_forms` and the unallowed-command deny |
| `tests/hooks/test_shell_command_scripts.py` | a script body: the intent rules, the data listing, a skill call's mapped command, installs, the stash and removal rules per line |
| `tests/hooks/test_shell_command_worktrees.py` | the session branch and worktree path, and a worktree removal against the session audit |
| `tests/hooks/test_stash_rule.py` | the shared stash stack, the session's own ref, and the stash list read through git |

**Every row asserts the whole decision: `allow`, `deny` or `defer`, with its reason and exit code.** A row that
cannot tell "the hook approved this" from "the hook said nothing" cannot verify an allow path, since `defer` still
reaches a permission prompt in real use.

## Latency

No hook entry sets a `timeout`: a short one turns a slow but sound check into a skipped or blocked call, while a hook
that truly hangs is ended by Claude Code's default and, on `PreToolUse`, blocked by `onFailure: "block"` (Failure
behavior below). A hook's cost comes from two tools, which answer different questions:

- **A bench** times one tool call as the host runs it: every hook `settings.json` registers for that tool, started at
  once, timed from the first start to the last exit, idle and under load. It reads the registration rather than
  naming scripts, warms each probe and measures round-robin, reads a matcher as Claude Code does (empty or `*` matches
  all; only letters, digits, `_`, `-`, spaces, `,` and `|` is a list of exact names; anything else is an unanchored,
  case-sensitive regex), and judges an empty fixture transcript, so no session's own state makes a check deny early.
  Harness ships no bench: it runs outside Claude Code, so it is the operator's tool.
- **The latency report** aggregates what the hooks cost in production, from the `hook_success`/`hook_cancelled`
  attachment records in session transcripts, keyed on `timedOut` to separate a blown budget from a user Esc:
  `python -m harness.entries.hook_latency_report_cli --days 8`. With `--checks N` it reads the hooks' own timing logs
  (every `hook-timings\<hook>-<date>.log`, the Stop hook's among them) and lists the N
  slowest runs with each one's slowest checks, the time inside a hook that the transcript's records cannot show.
  With `--budgets` it exits 1 when an event's p95 is over its budget or a registered event has none.

**`durationMs` on a timed-out record is not execution time.** It logs wall-clock until the cancellation was recorded,
which can be far above the budget (a machine suspend) or below it. The report takes timings over successful runs and
charges a timeout its budget. A row that runs a hook at idle clears any margin and could never fail, so load-dependent
cost is read from the report, after the fact, never asserted by a row.

## Failure behavior

**Without `onFailure`, a `PreToolUse` hook that crashes or times out lets the call through.** The hooks
reference ("Timeouts", "Block the action when a hook fails"): a command hook that exits other than 0 or 2, or
reaches its `timeout`, is a non-blocking failure, and the call continues through the normal permission flow,
where an allow rule passes it. With `onFailure` unset, a `PreToolUse` hook on `Read` that sleeps past its `timeout`
lets the read return the file; set to `"block"`, the read fails with "timed out; blocking because onFailure is
\"block\"".

**So the dispatcher's `PreToolUse` entry carries `"onFailure": "block"`** (Claude Code 2.1.295 or later on
every machine), and no hook entry sets a `timeout`, so Claude Code's own default (600 s for a command hook)
applies. A hook that hangs blocks the call when that limit passes; a hook that crashes blocks it at once. No
check keeps a deadline of its own: an inner deadline only turns a slow but sound check into a refusal or a
prompt. `onFailure` has no effect on `Stop` hooks, whose failure still allows the stop.

To re-establish the behavior after a Claude Code upgrade, run that probe in a scratch folder under
`claude -p --setting-sources local --settings <file>`, with a **separate, temporary** sleeping hook and the
`onFailure` unset and set; never by breaking the live hook, which syncs to every machine.

## Intentional denials

Legitimate commands denied by design, because they contain `;` or `|` and would have prompted anyway:

- `sqlpackage /TargetConnectionString:"Server=x;Database=y"` (a connection string)
- `dotnet build -p:NoWarn="CS1591;CS0618"` (MSBuild property lists)
- `gh api user --jq ".name | ascii_downcase"` (jq pipes)
- `az account list --query "[0] | [0]"` (JMESPath pipes)

**Escape hatch:** put them in a `.ps1` and run `pwsh -File <abs path>`, which the allow tail covers.

## Traps

1. **Settings reload lag.** `settings.json` edits are not picked up instantly, so a live tool call fired right after
   an edit exercises the previous hook. Judge a change by its rows, which read the code directly, and re-check live
   only after a delay.
2. **A Python hook reads stdin as `sys.stdin.buffer.read().decode("utf-8", errors="replace")`, never
   `sys.stdin.read()`.** Claude Code pipes UTF-8 and the hook's stdin defaults to the ANSI code page (cp1252), so
   every non-ASCII character arrives garbled: a curly quote the doc-state check or the Stop hook's commit-pointer veto
   must strip, an em-dash `prose_lint.py` must flag. An in-process row cannot see it; the discriminating row runs the
   entry in a child with `PYTHONUTF8=0` (`integration/hooks/test_hook_dispatcher_process.py`).

## The doc-state check: `Edit|Write` -> `doc_state_check.py`

Denies a markdown edit that writes operational state into a permanent doc, and any Edit or Write of a
work-product declaration. The dispatcher calls `evaluate(file_path, new_text, old_string)` in process.

**It enforces a mechanical tell, not a motive, and a pass is not evidence the motive is handled.**
It matches a shouted status word beside a date, a heading asserting a present condition, a pasted HTTP
header, and a phrase naming the writer's own git or deploy state. Treat it as a floor.

- **A date only counts beside a status word.** Dating a durable finding is provenance; dating a *status*
  is the defect, and no regex separates the two, so both signals must sit on one line.
- **The announcement form is the discriminator.** A shouted status word fires; the same word in lowercase
  does not, since narrative history is a different defect. A grouped number, a count and a dated word
  that is no status word never fire, since each also matches legitimate truth tables and findings; their
  control rows keep them out.
- **Deny, not ask.** `ask` would spend an operator prompt per hit, so a check that cannot be made precise
  enough to deny is not added.
- **Only the new text is scanned** (`content` for Write, `new_string` for Edit), with fenced blocks,
  inline code and quoted spans removed, so nobody is blocked for prose they are not touching.
- **Fence state is reconstructed for an Edit.** An Edit sees a fragment whose enclosing fence may open
  outside it, so the check finds `old_string` in the file and counts the fences before it; landing
  inside one defers the whole check. A file it cannot read is judged as balanced, its error recorded.
- **Exempt: docs whose content is status** (by name, prefix or folder: an audit ledger, a decommission
  inventory, a coverage baseline, the memory directory, the scratchpad) and the session-state folders
  under the account root. Adding to that list is a deliberate decision, not a way around a hit.
- **A declaration edit takes `gate_cadence_check.work_product_edit_problem`'s refusal** for any path in
  a work-products folder, whatever its text; a judgment that raised denies too, naming the error.
- **Ports.** The doc's file reads, the session-state folders, the declaration judgment and the error
  recorder are a `Docs`; `process_docs()` builds the live one.

Its rows are `tests/hooks/test_doc_state_check.py`, on `FakeFiles` and a recording declaration judgment,
every word around a tell, every path and every date generated, each tell borrowed from the check's tables.

**Live-check this check from `$env:TEMP`, never from inside a repo.** A harness pass proves the logic,
not that the hook is wired, so the spot-check has to be a real `Write`. Two constraints collide: the
session scratchpad is on the exempt list, so it cannot exercise the deny path at all, and a workspace
repo is version-controlled and syncs to every machine. `$env:TEMP\<name>.md` satisfies both: it is outside
every repo, and not exempt. Run **two writes of opposite sign**: a violating line, which must be denied
and must leave no file, and a clean line, which must succeed. The second one is what proves the check is
not simply denying every markdown write. Delete the file afterwards.

## The gate-cadence check: `PowerShell` -> `gate_cadence_check.py`

Enforces the gate protocol. The rules and why they exist live in the workspace's gate protocol doc,
a reference no check makes a session read; what belongs here is the wiring, the state model and the gaps.

- **A second hook inside the `PowerShell` matcher entry**, beside the shell check, one concern each. Claude
  Code runs every matching hook to completion and merges `PreToolUse` decisions most restrictive first,
  in the order `deny`, `defer`, `ask`, `allow` (hooks guide: "the most restrictive answer applies"). So
  this check's `deny` and `ask` survive the shell check's `allow`.
- **The cheap path comes first.** Only a command the classifier calls a gate step opens any transcript;
  everything else defers before touching the disk, because this entry fires on every shell call.
- **A gate the hook cannot judge is denied, never asked about and never let through.** `decide()` runs
  `evaluate()` to completion with no clock of its own; an exception denies with the error's name. A hang is
  bounded by Claude Code's hook timeout, which the dispatcher entry's `onFailure: "block"` turns into a block
  (Failure behavior above). It never answers `ask`: a session nobody watches, such as the master, cannot
  answer a prompt and would wait on it for good.
- **The operator and page readers ask the transcript handler.** `operator_texts`, `goal_pin`'s goal readers and
  `artifact_check.page_answers` ask `harness.transcripts.session` (STOP-HOOK.md, "No stop re-reads the whole
  transcript"), whose store indexes only the bytes appended since its last call and answers from columns: a record's
  type, origin and meta flag, and the tool calls a line carries with each one's tool name, so a reader finds a call by
  its tool and the call's result by id, never by what the result text happens to say. The store holds each record's
  own fields and its line, so no question reads the transcript again; the protected-path check denies every write to
  the store's folder (below), the only guard against a tampered store. A transcript whose first or last indexed bytes
  changed drops its store's rows, which are indexed again from the start.
- **Each call is judged once.** A gate launch asks `gate_cadence_check.history_gates()` for the gates it could
  repeat, through `command_history.history_scan()` and `session.newest_history_gates`: the handler judges only the
  launches settled since its last answer (a result came back), with the gate judge, then the history judge, then the
  launch's checkout and whether it is a probe, and keeps the launches both judges accept as rows keyed by those two
  judges' names, the checkout and the probe flag. The answer is three seeks over those rows: the newest gate that is
  no probe, the newest of the asked checkout, and the newest of that checkout launched by the time the running gate
  started. Every shell command that launches no gate has the calls before it judged as it runs
  (`gate_cadence_check.keep_commands_judged`), under the names a launch asks for, so a gate launch finds the verdicts
  kept and costs a seek, never the session's length; a judging that fails is recorded and refuses nothing. A
  shell edit is a verdict of the same kind (`session.edits_named`, `session.edits_since`): a shell call is judged once
  for the paths it edits, kept by the judge's name; an `Edit`, `Write` or `NotebookEdit` call is read from its own
  input, by the edited file's name or from the first record stamped at or after the moment asked. Classifying a shell
  call is what costs (a call that runs a script reads the script's whole body), so `session.judged_calls` keeps each
  judge's verdict on a call id in the transcript's store, keyed by the judge's module and qualified name
  (`judge_names.judge_name`), and judges only the ids it holds no verdict for. A changed setting or skill map that
  keeps the judge's name judges only the calls made after it; a judge of another name judges every call afresh. A
  call the hook refused is no launch. The rows are in `tests/hooks/test_cadence_collect.py`;
  `tests/hooks/test_command_history_records.py` holds what a call adds to the history and the edits, and the verdicts
  each judge keeps, `tests/hooks/test_command_history_commands.py` which shell commands edit and which name a plain
  build, and `tests/transcripts/test_session.py` the verdict store.
- **The peer check reads only what is live.** A gate launch reads this session's transcripts and every peer's; the
  peer check, the probe check, the master's stop check and the Stop hook's own-gate reads ask `open_gates()`, which
  judges only the calls with no result yet and the launches whose task is still open (`session.open_launches`,
  `session.task_launch`), never a finished call. One decision reads them once per classifier, however many checks ask.
  The gate-step patterns run as one merged regex (`RE_GATE_STEP`), and `script_body` reads each script once
  per file version within a call.
- **Classification.** *Inline*: a gate-step verb in the command itself (`dotnet test`, `npm run lint`,
  `pytest`, `jb inspectcode`, a `*.Tests.*.exe` ...). A plain build is not inline: one `dotnet build <path>`
  with no `-t` target (a target can run anything), or one `npm run build --prefix <path>` (`RE_PLAIN_BUILD`,
  `plain_build_target`). It is the proof a gate needs, so it may run at any time. *Script*: `pwsh -File` or `python` of a file named like a harness
  (`test_*.py`, `Test-*.ps1`), or whose body carries a gate-step verb, names a harness file it runs, prints a
  `GATE:` verdict, or runs its steps through a variable (`& npm run $step`, `& dotnet $args`), since a gate built on
  a step helper names no step beside a runner. Comment lines and `<# #>` blocks are stripped before the verdict,
  variable, narrowing and workflow checks read a body.
  A harness named in a command that only reads it (`Get-Content test_x.py`) is not a gate, and neither is
  any command headed by a read-only reader (`git diff`, `git show`, `git log`, `Get-Content`,
  `Select-String`, `rg` ...) whatever its arguments name, unless the command also pipes, chains or hands
  what it reads to an interpreter (`| Invoke-Expression`, `; npm run lint`), so a `git diff` naming a catalog
  script is no step run on its own. A script's
  classification by step verb reads its code, so a step named only in a comment makes no gate; a script
  that quotes runner strings as data is listed in `HARNESS_GATE_STEP_DATA` (Narrowing, below), which every
  script denial names. A package install names packages, not steps: every `pip install ...` segment, up to the next shell
  separator, is removed before steps are matched, so `pip install pytest` runs nothing while
  `pip install pytest; python -m pytest` is still a step. Setup (`npm ci`, `dotnet restore`),
  maintenance (`dotnet build-server`) and the synthetic walkers are not gate steps, and the harness pins
  each of those as must-not-fire. `jb cleanupcode` is not a gate step either: it rewrites files, so the
  record walk counts a shell call naming it as an edit, which keeps the unchanged-tree ask honest.
- **Narrowing.** A gate script whose body runs a test runner narrowed to a name or a file (`--grep`,
  `--filter-method`, `FullyQualifiedName`, a vitest or Playwright spec path, a pytest file or `-k`, an exe
  `-method`, `jb inspectcode --include` or `--project`) is denied unless its code declares the delta it is
  narrowed to: `GATE_DELTA = [...]` or `$GateDelta = @(...)`, read from code after the comment strip. Each
  entry is verified against the session's own transcripts, subagents included: a plain entry must match a
  non-markdown `Edit`/`Write` path (the same path, or a path ending in the entry at a directory boundary)
  timestamped after the session's previous gate launch, and a `plant:<file>` entry must be a file whose
  basename the script's code names beside a write call (`write_text`, `Set-Content`, `Out-File` ...). An
  unverifiable entry or an empty declaration is denied with the entry named. The declaration does not
  exempt the script from the workflow-step and unchanged-tree rules: a plant-only delta after a gate with
  no edit since still asks. CI's tier filter `--filter-trait` is not narrowing. A harness is judged by its
  command line (`--only`, `-Only`, `-Rule`), never by its body, whose fixtures quote narrowing flags as data.
  An analysis script that quotes runner strings as data is listed in the `HARNESS_GATE_STEP_DATA` setting
  (workspace-relative paths, separated by the platform's path separator), which takes it out of classification
  altogether, as `HARNESS_GIT_WRITE_DATA` does for git-write strings; a wrapper that invokes a gate is refused
  however it is listed. A skill bootstrap's call is classified by the command its action maps to. Comments are
  never narrowing: the comment strip runs first, so a comment naming a test file narrows nothing.
- **Workflow steps.** A gate script is denied when its code leaves out a gate step its repo's workflow runs.
  The repos are the workspace directories its code names (`<workspace folder>\<Repo>`, by the workspace folder's own
  name) that carry `.github/workflows`.
  A step is required when it runs on its workflow's ordinary trigger, `pull_request` where the workflow has
  one and otherwise `push`: a step whose own or job `if:` keeps it off that trigger (dispatch-only, schedule,
  push-only, a `github.ref` deploy job) is not, and a schedule-only workflow requires nothing. Continuation
  lines are joined before a step is read. A step is matched in the script's code by identity,
  case-insensitively: a test tier by its `*.Tests.*` project and `Category=` trait, an npm script by its name
  as a token, anything else by its tool (`ruff check`, `mypy`, `pytest`, `vitest`, `dotnet build`,
  `stryker` ...). A step with no identity is left unchecked rather than guessed at. A harness-named script is
  exempt, because its body names repos as fixture data.
- **A checked-in gate.** A gate script whose code names a workspace repo (`<workspace folder>\<Repo>`) that has its
  own `<Repo>/gate.ps1` is denied unless it is that file, and the reason quotes the command to run instead.
  `git status` lists only changed files, so a committed `gate.ps1` never appears there; reading its absence
  from that output as "this repo has no gate" is the mistake this rule catches. Checked before the
  workflow-step rule, so a scratch copy gets the redirect rather than a missing-step list. A harness is
  exempt, because its body names repos as fixture data; a repo with no `gate.ps1` is not redirected.
- **A gate on a clean repo.** A repo's own checked-in `gate.ps1` is denied while its checkout holds no
  uncommitted change, a gate's `StrykerOutput/` and `.sonarqube/` leftovers aside, unless its HEAD is origin's HEAD
  (`CURRENT-IMPLICIT`; `unpushed_clean_checkout` over `clean_checkout`, the same rule as GateCommon's
  `Get-CleanRepoRefusal`, which refuses the run itself). A clean repo whose record is `GREEN-CURRENT` is still
  denied as a green re-run. Pinned in `tests/hooks/test_cadence_checkout_state.py`; a probe
  on any clean checkout is denied, since it has nothing to check.
- **A gate already green on these inputs.** A repo's own checked-in `gate.ps1` is denied while its gate record
  is `GREEN-CURRENT` (`harness/shared/gate_status.py`, over the record the gate library's `SCHEMA.md` documents): the
  last run passed on exactly the current inputs, so a re-run can only repeat it. `GREEN-STALE`, `RED`,
  `DRIFTED`, `RUNNING` and `NEVER-GATED` all let the gate run. Pinned both ways in
  `tests/hooks/test_cadence_checkout_state.py` (a current record denies; no green entry does not).
- **A peer worktree's green change refuses no gate.** Each session gates its own worktree while a sibling
  checkout holds a newer unlanded pass: whichever change lands second rebases onto the first and gates again, and
  only the gate slot serializes the runs. `peer_green_unlanded` is the Stop hook's reader of that pass, for a stop
  asking to land the sibling; its rows are `tests/hooks/test_cadence_peer_green.py`.
- **The probe client's command is its gate's command.** `python "<Harness>\harness\entries\probe_cli.py"
  "<checkout>\gate.ps1" -Only '<file>::<test>'` attaches to the session's probe host with no pwsh start of its own
  (`harness/shared/probe_client.py`, over the pipe contract the gate library's `SCHEMA.md` publishes). Off
  Windows the pipe is a socket in the folder `TMPDIR` names; with none named the client runs the gate through `pwsh`
  and picks no shared folder itself. `script_call`
  reads it as a call of the `gate.ps1` it names (`RE_PROBE_CLIENT_CALL`), so every rule a `pwsh -File` probe meets
  judges it the same. Only the client in the Harness tree the hooks run from counts (`is_probe_client`, the path
  compared after its slashes, case and relative form are normalized): every rule judges the `gate.ps1` the command
  names and never the code of the script that runs, so a script of the client's name anywhere else is judged as the
  script it is, or a session-written file could take the probe allowance. The client itself runs only a script named
  `gate.ps1`. Rows: `tests/hooks/test_cadence_only_probe.py`.
- **A worktree's gate is its repo's checked-in gate.** `gate_checkout` reads a worktree's one-line `.git` file
  (`gitdir: <workspace>\<Repo>\.git\worktrees\<name>`), so a branch gate run from anywhere is held to the
  step-list, step-inputs, green-record and work-product rules against its own `gate.ps1` and its own state
  directory (`gate_status.checkout_state_dir`). A record whose `repoPath` names another checkout never stands
  for this one, since fleet worktrees beside each other share a state directory. The Stop hook's green-claim
  check and the parking-lot rule read the repo's newest record across its checkouts (`latest_checkout`).
- **A stopped gate.** A `TaskStop` whose `task_id` names a gate's `backgroundTaskId` marks that gate finished
  and stopped; relaunching after it asks. Stopping a gate's own task does not reliably produce a
  `<task-notification>` with a distinct status, so the `TaskStop` record is the signal.
- **A session's own wrapper or wait script** (`script_abuse`), judged before anything else for any
  `pwsh -File` or `python [flags]` run of a script outside every workspace repo, and of a workspace-repo script
  its checkout reports modified or untracked (`uncommitted_in_repo`): a committed script is reviewed code and
  its own repo's harness holds it, while a dirty one is the session's own whatever folder it sits in; without
  that, the wait loop a session edits into a checked-in script runs while the same loop in a scratch script is
  refused. A git status that cannot be read counts as dirty. A wrapper is a script
  whose code launches a process naming a `gate.ps1` or a harness on the same line, or through a variable
  an earlier line assigned one, or, in Python, a script that launches processes and builds an argv pairing
  `sys.executable` (or a quoted `pwsh`/`python`) with one. The data marker exempts none of them. A wait
  script blocks on another process (`Wait-Process`, a native `WaitForSingleObject` or `WaitForMultipleObjects`,
  `os.waitpid`, `WaitForExit` on a process looked up by id, while waiting on a child it started is ordinary
  work: `RE_PROCESS_WAIT`), blocks on a CI run or a deployment (`gh run watch`,
  `gh pr checks --watch`, `az ... wait`: `RE_CLI_WAIT`, which also matches them written as a Python argv list),
  or sleeps (`time.sleep`, a bare `sleep(`, `Start-Sleep`, `sleep N`, `timeout /t`, `ping -n`, and the rest of
  `RE_SLEEP_CALL`). A string naming one of those waits counts; a comment does not, since comments are stripped. A
  bare command that runs one of those waits (`RE_CLI_WAIT_COMMAND`: directly, behind `&`, through a quoted full
  path or through `cmd /c`) is refused the same way, in the foreground or the background, because the CLI does
  the waiting itself. One read of the state (`gh run view`, `gh run list`, `az ... --no-wait`) is no wait. The one pause allowed is a settle
  pause (`is_settle_pause`): a single literal of at most `SETTLE_PAUSE_SECONDS` (5 s) on its own line, outside
  any loop and away from gate or session state, in a script that does something besides import and sleep. A
  script whose only work is a sleep, or whose pause is read at run time, exists to pass time.
- **A repeated status poll** (`repeated_poll`, `REPEATED_POLL_REASON`) passes time the same way: a status command
  (`RE_STATUS_POLL`: `gate_status.py`, `hook_status.py`, `GateSlot.ps1 -Status`, `Get-ScheduledTaskInfo`) is refused
  when the same command, spaces aside, already ran since the last thing that could change its answer. That is an
  `Edit`, `Write` or `NotebookEdit`, any command that is not itself a status poll, or any input the session took in
  (`session._took_input`): a user record carrying more than tool results, a `queue-operation` record, or a `queued_command`
  attachment (a mid-turn operator message). Stop-hook feedback and an auto-continuation are `isMeta` records with no
  input origin, and every other attachment (token reminders, hook results) is harness noise, so neither breaks the
  loop. It reads the recent activity through `session.calls_since_input` (`recent_activity`), which reads from the
  newest input record of human origin or `queue-operation` record, so it never steps through the history before it.
  The reason names `WAITING:` as the stop.
- **In-turn polling of the session's own run** (`in_turn_poll`, `IN_TURN_POLL_REASON`) is refused whatever the
  commands' wording: while one of the session's own background tasks runs (`running_outputs`, a background shell call
  or Agent with no task-notification and no `TaskStop`, whose output file changed within `BACKGROUND_STALE_SECONDS`,
  so a task that died without a notice stops counting), a measuring call made after `IN_TURN_POLL_LIMIT` (2) of them
  in a row is denied and the reason names the declaration's first open item (`next_open_item`: a repo item, else a
  standing item waiting on nothing, `workable_standing`), or `WAITING:` when none is left to work on. A
  measuring call (`measuring_call`) is a shell command opening with a `Get-` cmdlet (`Get-Date`, the timestamp a
  write owes, aside), `Measure-`, `Test-Path`, `tasklist`, `Join-GateQueue.ps1 -Show`, `GateSlot.ps1 -Status` or a
  status script; a script of the session's own (`uncommitted_in_repo`) whose code holds a `Get-`, `Measure-` or
  `Test-Path` call and nothing that changes or starts anything (`RE_ACTING_CALL`, `RE_FILE_WRITE`); or a `Read`,
  `Grep` or `Glob` naming a running task's output file or its tasks folder. A harness script is never a measuring
  script (`is_harness`). The dispatcher hands this hook those three tools for that check. Any other call ends the
  run, and so does any input the session took in, as for the repeated poll above (`poll_streak`). A CPU or memory
  sample (`Get-Process`, `Get-Counter`, a Win32 process or performance class) passes past the limit once an operator
  message asked for the run's performance, memory or CPU to be monitored (`asked_resource_sample`), since that sample
  is the work they asked for; every other measuring call is still refused.
  Naming a gate as data runs nothing: `git` launches, command strings built as hook input, `py_compile`. The reason quotes the goal so it is in context at the
  moment the agent decides whether the work is finished. The goal is read by `goal_pin.goal_in_force` and
  compared with `goal_pin.normalised_words`, the reader the Stop hook and the goal check use, so no two hooks
  can disagree about what the goal is. The check sits in the script, not in the prose before the call, because the prose an
  agent writes before a tool call is not in the transcript when `PreToolUse` fires; a live transcript
  showed the `tool_use` records with no text record beside them.
  **A gate that restates the goal and passes every other rule defers**, so it runs without asking once every
  declared work-product item is done and no other gate holds the machine. The restatement names the goal; the
  declaration, not the restatement, says the work product is finished.
- **A re-run with nothing changed asks** (`UNCHANGED_REASON`): no Edit or Write of a non-markdown file since this
  session's last gate, and nothing git changed in the gated script's checkout since then
  (`checkout_changed_since`: a HEAD committed later, or a changed or untracked file written later). A pull,
  merge or rebase is a change, so the gate after it runs without asking. For a repo's checked-in `gate.ps1`
  the comparison is per checkout (`same_checkout_history`): only earlier gates of that same checkout, and only
  edits inside it plus shell edits with no path, so the first gate of a worktree after a gate of the main
  checkout is not a re-run. Any other gate script compares against every earlier gate and edit.
- **A script named for a gate step.** `classify()` judges a `pwsh -File`/`python` script by its body, so a
  catalog script (`Get-CodeStyleCatalog.ps1`, `Get-CommentCatalog.ps1`), whose body names no gate step,
  would read as ordinary. A script whose own file name matches a gate-step pattern is therefore that step
  run on its own and is denied before its body is read; the harness pins it with a catalog file that exists
  on disk, since an absent path falls through to the command-line match and cannot exercise the body branch.
- **A script is a gate by its name or by what it runs, never by text it holds.** `script_entry` counts a script
  named `gate.ps1`, one whose code runs a gate step, runs a `gate.ps1` or a harness (`invoked_gate_target`: its
  name beside a runner, or a variable holding it as the run target right after the runner), runs steps
  through a variable, or loads the gate library's `GateCommon.ps1` (`loads_gate_library`: dot-sourced by path, through
  `GATE_LIBRARY` or a variable assigned from either), since that library is the one writer of a gate record and
  the record, not a printed line, is what every reader trusts. An invocation script that only compares a `GATE:`
  verdict it was handed (the triage poll's request modes), names a harness as data or sets `GATE_LIBRARY` for a
  task runs no gate and is not judged as one.
- **An edit counts unless it is markdown.** A comment-only edit is still an edit, since the tools that check
  comments (the comment catalog, the doc-state rows) change with them.
- **State model.** The session is its transcript plus `<session>/subagents/*.jsonl`. A launch is in
  flight while it has no `tool_result` and is younger than the foreground tool limit, or while its
  `toolUseResult.backgroundTaskId` has no `<task-notification>` naming it and its task output file exists
  on this machine and was written within the last hour. The call being judged may already sit in the
  transcript; it is excluded by `tool_use_id` when the payload carries one (the field is undocumented) and
  otherwise by matching the latest pending launch of the same command.
- **Peers.** Every other transcript under the projects directory modified within the peer window,
  subagent transcripts included. **A peer's background gate counts only while its task output file exists
  locally**: `~/.claude/projects` syncs across machines and task output under the temp root does not. A peer's
  pending foreground gate counts only while that session's temp directory
  (`<temp root>\claude\<slug>\<session>`, the root Claude Code itself uses: `CLAUDE_CODE_TMPDIR` when set, else
  `%TEMP%`) exists here, for the same reason. Two rows of opposite sign hold that discriminator.
- **Deny versus ask** follows the precision rule the doc-state check set: deny only where a hit is a
  violation by construction. An inline gate step, a second gate beside one's own and a gate beside a
  peer's live gate are violations by construction. A re-run with no edit has legitimate exceptions only
  the operator can confirm (a pull or an operator edit), so it asks. **A peer conflict denies, never asks**:
  the operator cannot see another session's processes, so an ask hands them a check only the sessions can
  make. The deny clears on its own when the peer's gate exits; its one false case, a peer whose session
  died mid-gate, lasts until that gate's output file is `BACKGROUND_STALE_SECONDS` old, and the reason tells
  the session to raise it with the operator rather than wait it out. A resumed session is not its own peer:
  resuming starts a new transcript that copies the old one's records, and a gate's completion notice lands
  only in the new one, so a launch whose tool_use id the session's own transcript also holds is judged there,
  never as a peer's gate in the transcript it left.
- **Work product.** A checked-in `<workspace>\<Repo>\gate.ps1`, or a worktree's, is judged against the session's declaration
  in `work-products/<session>.json` under the account root (`session_home.declaration_path`;
  `work_product_problem`). `declaration_cli.py` is the declaration's only writer: the
  hook denies every Edit or Write of it and every shell command that writes it (`script_abuse`,
  `DECLARATION_COMMAND_REASON`), and the CLI binds a drop's approval when it writes it, so no item leaves the file
  unrecorded and no ledger of earlier reads is kept. A scratch gate for a repo that has a checked-in one is already
  denied as a bypass. An item carrying
  `"plant": "<path in the repo>"` is a planted proof: `plant_in_place` reads that file for the `PLANTED`
  marker, and only the launch check passes `allow_plants=True`, so the planted run can start while every
  other item is done, a plant item claimed done with its marker still in the file is denied in every mode,
  and the Stop hook's finished-work checks give a plant no allowance. A launch (`declaration_refusal`) is refused
  while the gated repo, or the declaration's items tied to no repo, holds an item that is open or held open by an
  `until` link, pending and waiting ones included (`WORK_PRODUCT_OPEN_REASON`): a gate before the last edit is a check
  mid-batch. Every other declaration check refuses a launch too, and the Stop hook's `DONE:` owes every item done.
- **A commit message before the run.** A gate or probe of a checkout the session's transcript shows it writing in
  is denied while the parking lot owes that repo a commit message (`unparked_commit_message`, which runs
  `parking_lot_commits.problems`, the Stop hook's own check, and keeps the problems naming that repo): none held,
  or one whose card shows a gate state the record has moved past. A dirty tree's message is then kept
  before every test of it, never only in the console between stops. In a main checkout the files a message must
  cover are the ones the Stop hook recorded the session writing, so an edit made since the last stop is judged at
  the next one; a worktree's message covers every uncommitted file at once. While the repo has an item still being
  edited (`parking_lot_commits.items_in_flight`: `"done": false`, no `pending`, no `waitsOn`), `problems` owes it
  no message, so a probe mid-edit never asks for one, and `parking_lot.py commit` refuses to write it until the
  last edit is done. The transcript is searched for the session's edits only when the parking lot owes a message,
  since the search changes nothing otherwise. The launch's clean-checkout, linting, commit-message and re-run rules
  all judge one `git status` of the checkout (`checkout_status.read`), kept for that one decision. Rows:
  `test_edits_in_flight.py`, `test_cadence_unparked_commit.py`, `test_cadence_git_reads.py`,
  `tests/shared/test_checkout_status.py`.
- **A session audit after the last edit.** A `session_audit.py` run is denied while the session has an item still
  being edited (`audit_in_flight`), unless an operator message naming an audit is newer than the declaration's last
  change; `work_product_closure.audited_problem` owes no audit then either. Rows: `test_edits_in_flight.py`.
- **Reviewed code is a file HEAD holds unchanged** (`reviewed_code.tracked_unmodified`, shared by both hooks): its
  content hashes to HEAD's blob for it (`git rev-parse HEAD:<path>` against `git hash-object`), never the index, so a
  session's own `git add` proves nothing. A path is resolved through links first, and a file under no checkout is the
  session's own with no git call. Each git call runs to its end with no timeout, and one that fails makes the file the
  session's own. No verdict is kept on disk: a session runs as the
  account the hooks do, so a kept verdict is one a session could forge.
- **A test runs only as a gate step.** A session-written script (outside any repo, or untracked, ignored or modified
  in its checkout: only a tracked, unmodified file is reviewed code) whose code runs a test is denied as a wrapper
  (`script_test_call`, `TEST_SCRIPT_REASON`). That is a test framework in an invocation shape (`Invoke-Pester`,
  `New-PesterConfiguration`, `python -m pytest` or `-m unittest`, `import pytest`, a line-start `pytest`, a `'pytest'`
  argv element, `unittest.main(`), never the bare word in a string. Or this package's modules loaded and called: in
  Python an import of this package after a `sys.path` change, each dotted name read whole, or a file loader on a path
  naming the package; in PowerShell a dot-source (`. $p`, `.(Join-Path ...)`) or `Import-Module` from the gate
  library's folder, read from `GATE_LIBRARY` at call time (with it unset, no load is judged). The path helpers
  (`claude_temp`, `session_home`) name folders and run nothing. A test outside the gate goes around the gate slot,
  the worker budget and the gate record; the refusal names the remedy, one test definition, every row of it, run by
  `gate.ps1 -Only '<file>::<test>'`.
  Committed harnesses and tools are reviewed code and pass.
- **git a script runs on another machine is ordinary work.** No rule judges it.
- **An install runs bare.** `shell_command_rules.py` denies a session-written script whose body installs software
  (`RE_SCRIPT_INSTALL`: `Install-Module`, `Install-Package`, `pip install`, `npm install -g`, `winget install`,
  `choco install`, in command position at a line start or after `; { ( | & =`, or a `'pip', 'install'` argv list),
  since no permission prompt reaches the operator from inside a script. Comments are not stripped, so an install
  named in a comment denies too, which fails closed. Only a tracked, unmodified file is committed code, such as the
  gate's own dependency step, and is not judged; whether the script is the session's own is asked only after an
  install line matched.
- **An approval asks for the change.** An item added or reworded by an Edit or Write of a declaration, a repos
  item or a standing one, is denied unless its approval directs it (`directive_problem`): the quoted words lie
  within one sentence of an operator message that does not end in `?` (a sentence ends at `.`, `!` or `?` before
  whitespace or the end, or at a line break, so a path stays whole), or a bare `qN approved` names a question this
  session parked (its own `db_write` to `questions`) that shares four consecutive words with the item.
  An operator question that asks for a change approves adding that change, since the operator directed it, and
  never a drop or a reword; an approval of other work authorizes nothing, and no refusal of a directed change offers
  parking as its remedy.
  `declaration_cli.py` holds every add, reword and drop to the same rule (`bound_words`), and a change that names an
  item by its id is judged by that item's stored text, never the id (`changed_text`), so a bare `qN approved` drop
  matches the question that quoted the item. Judged only when an item is changed, never at gate time.
- **Scope never narrows without the operator.** `declaration_cli.py` refuses two narrowings. A drop's approval
  must quote, verbatim, an operator message newer than the one that directed the item (`withdrawal_problem`): the
  message that asked for the work never also drops it. An acceptance check drops by its name under the same
  rule, and no check and item share a name (`ACCEPTANCE_NAMES_ITEM`, `new_id`). No list of words decides whether a
  message withdraws the item: the quote proves only that the operator wrote those words, and reading what they meant
  is the session's. A reword keeps every word of the old item (`REWORD_LOSES_WORDS`), so it can add to an item but
  never cut from it.
- **The declaration itself.** `work_product_edit_problem` denies every Edit or Write of a declaration or its
  event log, naming `harness/entries/declaration_cli.py` as their only writer. An item is the deliverable in the operator's
  words and names no file: an edit is covered while its repo has an item, or while any item tied to no repo is
  declared, so no check maps edited files to item text. `script_abuse` denies a bare command, not only a script,
  that names a declaration and writes a
  file (`Move-Item`, `Copy-Item`, `Set-Content`, ...). The baseline an addition is judged against
  (`declaration_baseline`) is the first Write, joined by the first Write after each `/goal` or `GOAL:` the
  operator pinned since (`goal_pin.goal_set_time`): that Write answers the newer goal as the first answered the
  first, and every later addition still needs the operator's own words.
- **Measuring it.** Replay real transcripts in order through `classify()` and the own-session rules, and
  read the inline-command frequency list for anything that is not a gate step. The replay cannot see
  task output files, so it overstates background liveness; cap it at the stale limit before reading the
  in-flight count.

**An `api-request-blob` record is a copy, never a second launch or result.** Claude Code writes one per API
request: the request's `tool_use` and `tool_result` blocks again, with no `timestamp` and no `toolUseResult`. A
question takes a call from the first row naming its tool-use id (`session._assembled`), so a copy never replaces the
real launch's time or the real result's `backgroundTaskId`, and a running background gate never reads as finished from a copy.

Running tasks are read through `session.running_tasks` (behind `running_outputs`) and `session.running_agents`, from
the store's `tasks` table, keyed by task id: a result that starts a task (the `starts_task` and `starts_agent` call
flags, whatever tool's result carries the launch, a request copy included) opens its row, and a notice or a successful
`TaskStop` ends it; the questions read only the open rows. A launch is ordered by the first record that showed its
result (the `launches` table), so a later launch of the same task id opens the row again, while a copy or a late
ordinary record of a launch already seen never does: a session's ordinary records can reach the transcript minutes
after the copies, even after the task's own notice. Ends are kept per file too (`ends`), so a task launched in one
file of the session and ended in another (a subagent's launch, the main transcript's notice) reads as ended.

**The gate slot is the one state this hook reads that no transcript carries.** `machine_busy` also
denies while the gate library's `GateSlot.ps1` lock file (the account's own
`gate-slot.lock` in Gates' state root, `claude_temp.gate_slot_root_of`; gates are per account, never machine-wide) is held: the holder locks its byte 0 (Gates' `SCHEMA.md`), so the hook's
read of that byte (`file_io.read_first_byte`) fails exactly while a holder lives, and a crash frees it. A holder that
opened the file with no sharing refuses the open itself, which reads the same. **Only the lock decides.** The
`gate-slot.json` record beside it is written by whoever holds the slot, including the alert-triage gate account
that runs draft code, so a record alone (forged, or left by a crash) never blocks a gate; it only names the holder
in the denial. Access denied on the lock reads as held. The unit rows hold the lock in `FakeFiles.held`; the
`file_io` contract row holds a real byte-range lock on one handle and reads through another.

**Every read the hooks make shares delete.** Gates replaces a gate record through `File.Replace`, which fails
while any reader holds the file without delete sharing, so `file_io` opens every read with read, write and delete
sharing on Windows (`delete_sharing_reader`).

**A full gate launch owes ruff over the session's Python first.** When the checkout's `gate.steps.psd1` runs
`python -m ruff` (`manifest_runs_ruff`), the launch is denied (`ruff_refusal`) while a dirty `.py` file this session
edited has not had both a `ruff format` and an import-only `ruff check --fix --select I,F401` name it, or a folder
above it, after its newest Edit or Write: the gate's ruff steps would fail its fast tier on what the two edits fix.
Edit times come from `session_edited_files`, the newest landed edit of each file; ruff runs from `command_history.ruff_run_kind` over each landed shell
call (`ruff_run`); a run naming no absolute path covers nothing.

Claude Code can hold a turn's own records back and write them later in one batch; until then a call exists only as
an `api-request-blob` copy, which carries no timestamp, so the store stamps a call held only there with the time of
the newest main-thread `api-request` before it (`columns.blob_row`): the request whose answer made the call, never
after it, so a ruff run is never counted as later than it was. An edit or a shell call held only there reaches the
transcript scan the same way, so a probe of a test edited in the same turn is verified, and a background command
launched in the turn counts as running from its copied result, whose launch text names its task. The ruff format and
import fix a refused launch names run while a card is owed (`card_owed_check.discharges`), since the card that shows
the launch starting is owed back until the gate runs. A new request shape (`api-request-shape`) or a compaction
resends the whole context as copies of calls already recorded, so a copy after either carries no call until the next
main-thread request (`store.RESEND_OPENED`, `columns.blob_row`).

The rows are `tests/hooks/test_cadence_readiness.py`.

**`live_peer_gate` answers "should I hold off launching", not "is a gate running".** A foreground call whose own
PreToolUse hooks are still being evaluated and one that is executing are the same transcript record, a `tool_use`
with no `tool_result` yet, so for those seconds any script `classify()` counts as a gate reads as live to every peer.
To learn whether a gate occupies the machine, read the gate slot, or name the process: its PID, command line and
start time.

The check's rows are the `tests/hooks/test_cadence_*.py` files, unit rows on `tests/hooks/cadence_bench.py`: each
row builds its own `Bench`, whose transcripts, files, git and gate records are in memory and whose every name, path
and moment is generated, so no row reads another's live gates. The scan's own rows are
`tests/hooks/test_command_history_*.py`, and the store's are `tests/transcripts/test_store.py` and
`tests/transcripts/test_columns.py`.
**The bench encodes the same transcript assumptions as the check**, so after any change to the
handler, check the record shapes against a live transcript: a background launch's `tool_result`
with `toolUseResult.backgroundTaskId`, and the `queue-operation` record whose content carries
`<task-notification>` and `<task-id>`.

## A `PostToolUse` reminder: `Edit|Write` -> `invoke_comment_reminder.py`

Not a check, and documented here because it shares the `Edit|Write` matcher and the harness conventions.
When an edit adds a comment line in scope, it adds a reminder to the agent's context: make the comment
compliant with the comment policy (the gate library's `COMMENTS.md`) now, or it will have to be removed later.

- **`PostToolUse`, not `PreToolUse`.** The hooks reference adds a `PreToolUse` hook's `additionalContext`
  "alongside the tool result", so it reaches the agent no earlier than a `PostToolUse` reminder, and
  `PostToolUse` sees the result's `structuredPatch`. The operator chose context only, so the comment is
  already written when the reminder arrives.
- **Added lines come from `tool_response.structuredPatch`.** A live transcript showed both tools' results
  carrying it, with `+` lines for additions; a `Write` that creates a file has an empty patch and a null
  `originalFile`, so all of its content counts as added. Without a patch, an `Edit`'s `new_string` lines
  absent from its `old_string` count.
- **Scope is read, never copied**: the extensions and the allowed patterns come from the gate library's
  `CommentAudit/comment-patterns.json`, through `GATE_LIBRARY`. With no gate library named the reminder is
  silent; with the file unreadable it is silent and the read error is recorded.
- **Detection is by line and loose on purpose.** A false reminder costs a sentence. It does not see a
  trailing comment after anything but `;`, `{`, `}`, `)` or `,`, an HTML comment, or a docstring, and it
  skips numbered SQL migrations entirely rather than locating the end of the header.
- **The dispatcher runs it in process** (`reminder`); the module has no entry of its own. Its rows are
  `tests/hooks/test_comment_reminder.py`.

## A `PostToolUse` reminder: `Edit|Write` -> `invoke_doc_prose_reminder.py`

Not a check. When an edit adds prose to a permanent markdown doc, it adds a reminder to the agent's context:
permanent docs carry no anecdote, history, narrative or status, per criterion 3 of the docs-audit skill
(`skills/docs-audit/SKILL.md`), and a line that fails its pre-write test is a violation.

- **Every added prose line fires, by design.** No detector separates an anecdote from a durable finding
  precisely enough to deny (see the doc-state check's cut checks). The reminder costs a paragraph and blocks
  nothing, so it fires unconditionally, and quotes the definitive `prose_lint.py` tells among the added
  lines when there are any.
- **Transient docs are silent, and banking progress there is the intended use**: anything under the temp
  tree (the session scratchpad included), `~/.claude/plans`, and any `memory` directory. The status-bearing
  docs are silent too: the names the `HARNESS_STATUS_DOCS` setting lists (separated by the platform's path
  separator; none when unset) and the doc-state check's `EXEMPT_PREFIXES`, both read through that check. The doc-state check's `retired` and `coverage` directory exemptions are deliberately not
  imported: those docs are permanent, and history is the defect most likely to land in them.
- **Added lines come from `invoke_comment_reminder.added_lines`**, and lines inside a fence added in the
  same edit are skipped. A fence opened outside the edited fragment is not reconstructed, so a code-only
  edit inside an existing block still reminds.
- **The dispatcher runs it in process** (`in_scope`, `load_lint`, `reminder`); the transient roots are a frozen
  `Prose`, `process_prose()` the live one. Its rows in `tests/hooks/test_doc_prose_reminder.py` run on a generated
  `Prose` and a fake line scanner; one row holds `load_lint` to `prose_lint.scan_line`, so moving or renaming the
  docs-audit linter fails a test instead of silently dropping the tells.

## Operator input interrupts nothing

**No hook denies a tool call because the operator typed.** A message the operator sends mid-turn rides a
tool result and is answered in the turn; a slash command waits in the input queue until the turn ends.
Denying every tool while either waits turns any keystroke into a forced stop, and the Stop hook then has
to exempt that stop, which lets its reply through unread ([STOP-HOOK.md](STOP-HOOK.md)).

## A peer waiting on a reply: every tool -> `peer_message_check.py`

**While a peer session's question or machine handoff has had no reply, every tool call except the reply is
denied.** A session absorbed in its own sequence otherwise treats peer messages as something to handle at a
natural break, and the peers sit idle with the machine free.

| Situation | Decision |
|---|---|
| A peer message holding a `?` that ends a word (followed, after any closing quote or parenthesis, by whitespace or the end; a `?` inside a token such as `[.!?]` or a URL asks nothing) outside its backtick code spans, with no `SendMessage` to that peer since and no "no reply needed" in it; a handover ("the machine is yours", "go ahead", "you're next"), an acknowledgement and a gate notice ask nothing, since every reply wakes its receiver for a full turn of hooks, and a `?.` inside code is an operator | deny every tool but `SendMessage`, `ListAgents` and `ToolSearch`, quoting it |
| A peer notice that asks nothing | defer |
| A transcript the hook cannot read | defer |
| A call inside a subagent (the hook input carries `agent_id`, which the dispatcher hands the check) | defer for the pending reply, since the message reached the parent's conversation and the parent answers it and is held to it; a subagent's `SendMessage` is still judged as an announcement |
| A `SendMessage` with a line opening `GATE STARTING` (after a sign-off such as `20f7e801:` or `20f7e801 to f547fd81:` too) while the account's gate slot is held by anything but this session | deny, naming the holder |

- **A peer message is a record no session writes for itself**: a `user` record with `origin.kind == "peer"`,
  or a `queued_command` attachment with that origin, carrying `<cross-session-message from=... from-name=...>`.
- **A `SendMessage` whose `to` is the sender's address** (whitespace around it aside) answers every earlier
  message from that sender; a reply to its name answers nothing, since a name is neither unique nor stable. The
  attempt counts whether or not it is delivered, so a peer whose session has ended is cleared by one reply attempt
  and can never lock a session out. An operator turn answers nothing.
- **The Stop hook's `block:peer-owed` veto is the other half**: a turn cannot end while a reply is owed,
  so ending it is not a way around answering.
- **The scan is one handler question** (`session.unanswered_peer_messages`): the store keeps, per address, the
  newest delivery from it and the newest `SendMessage` to it that is no copy, written when the line is appended, and
  an index holds only the addresses delivered to since that send; for each of those it judges only the deliveries
  newer than both the send and the last one the same classifier judged, keeps the ones it found asking, and reads
  only the oldest and newest kept one (`store.pending_peer_asks`), never seeing a half-written line. The kept
  verdicts are keyed by the classifier's module and qualified name (`judge_names.judge_name`), as the gate history's
  are, so the classifier is a named function of the message body alone. Its cost grows with the peers owed a reply
  and what they sent since the last question, never with answered peers, answered traffic or older messages.
- **Ports.** The transcript, the session registry, the cache and the gate slot's holder are a `Peers`;
  `process_peers()` builds the live one, so the dispatcher, the Stop hook and hook-status keep their calls.

Its rows are `tests/hooks/test_peer_message_check.py`, on `FakeFiles` and an in-memory slot holder with every
address, body and path generated; the dispatcher's hand-off of `agent_id` is a row of
`tests/hooks/test_hook_dispatcher_adapters.py`.

## The dispatcher: `invoke_hook_dispatcher.py`

One process per hook call instead of one per check. Registered once per event, it runs every `PreToolUse` check
and every `PostToolUse` reminder in the table at the top in-process, through the same functions each check's
own `main()` calls, so every check keeps its harness.

| Event | Matcher | `args` | `onFailure` | `timeout` |
|---|---|---|---|---|
| `PreToolUse` | `*` | `["-c", LAUNCHER]` | `"block"` | unset (Claude Code's default) |
| `PostToolUse` | `*` | `["-c", LAUNCHER]` | unset | unset (Claude Code's default) |

- **Why one process.** Every check's verdict is merged into one decision with one precedence and one fail-closed
  policy, which separate hook processes cannot give. It is not a speedup by itself: on a busy machine the
  scheduler shares CPU per process, so three check processes win more of it from CPU-bound work than one does,
  and the single process only matches them by doing less work per call. Judge a change by benching the shapes
  side by side in one interleaved run, idle and with every core busy; a figure from another run, machine or check
  set is not a baseline.
- **What a module does at load, every call pays for.** Nothing carries over from one hook process to the next, so
  a module under `harness/hooks`, `harness/shared` or `harness/transcripts` keeps its load small: a plain record is
  a `NamedTuple`, and one whose fields change is a plain class, since a dataclass generates and compiles its methods
  at every start and brings `inspect` with it (`integration/hooks/test_stop_hook_import_process.py` refuses both on
  the load); a module-level pattern is
  `deferred_pattern.deferred(lambda: re.compile(...))`, compiled at its first use; a digest comes from
  `harness/shared/sha256_digest.py`, since importing `hashlib` loads OpenSSL; and a library or a module only some
  calls reach (`subprocess`, `ctypes`, `traceback`) is imported inside the function that needs it.
- **A `python -c` program is content-scanned at every process start**, so its cost grows with what the text
  says, not only its length, and a file it runs is not rescanned that way. The registered `LAUNCHER` is
  therefore a short bootstrap that runs `Hooks\launch_dispatcher.py`, which holds the fail-closed logic below;
  the harness caps the bootstrap's length.
- **Routing reproduces the matchers.** The peer check and the goal check judge every tool; the shell and cadence checks judge
  `PowerShell` and `Monitor` (`SHELL_TOOLS`), since a Monitor runs a shell command of its own, which otherwise
  reaches the operator as a permission prompt instead of a refusal; the doc-state check judges `Edit` and `Write`; the main-checkout check judges
  `Edit`, `Write` and `NotebookEdit`; the read-scope check judges `Read`, `Grep` and `Glob`, so the dispatcher's
  `PreToolUse` registration matches every tool. The dispatcher owns checks and hooks only, and the harness pins
  its list to exactly these, so a check is added only by an approved change to that row. `Edit|Write` is an exact-name
  matcher (hooks reference, "Matcher"), so routing by exact tool name changes nothing.
- **Precedence is the host's.** Deny over ask over allow, every reason of the winning decision kept.
- **It fails closed.** A check that cannot be imported, raises, or returns something that is not a verdict
  turns the call into a deny that names the check and quotes the traceback, and tells the agent to end the turn
  with `NEEDED:`. A check's own out-of-scope defer is a verdict, not a failure. The reply tools (`SendMessage`,
  `ListAgents`, `ToolSearch`) are the one carve-out, so a broken check cannot cut a session off from its
  peers; the harness pins that tuple equal to the peer check's own.
- **It keeps no clock.** A live call waits for every check; a check that hangs is bounded only by Claude Code's
  hook timeout, which the entry's `onFailure: "block"` turns into a block (Failure behavior above). The sdlc-audit
  skill's hooks check fails a `PreToolUse` entry without `onFailure: "block"` and any entry that sets a `timeout`.
- **A check that exits is a failure, never a pass.** A check's import runs on a loader thread and each judgment on a
  thread of its own, where a `SystemExit` ends only that thread: the check reads `ended without being imported` or
  `ended without a verdict`, every check after an import that exited reads as not attempted, and the call is denied.
- **Every call records where its time went.** The entry (`harness/entries/hook_dispatcher.py`) writes one line per
  call through `harness/hooks/hook_timings.py` to
  `<account root>\hook-timings\dispatcher-<UTC date>.log`: the event, tool, session and the decision
  printed, the reason printed with it when there is one (`reason=`, one JSON string, so a line break or tab in it stays
  inside the field, cut at `hook_timings.REASON_WIDTH`), the total, then every span slowest first: the setup (`setup`), the wait for Claude Code's payload
  (`reading-input`), the quarantine check's import
  (`import:harness.hooks.session_quarantine`, the first load of the transcripts package) and the stages before the
  checks (`quarantine`, `eject`, `sweep`), each check's import (`import:<check>`) and judgment (`check:<check>`, noted with
  its decision, or `failed`).
  A slow call is read from that line, never reconstructed. The log is on the local disk, so
  recording costs one local append, and timing bounds nothing. The gate-cadence hook, the one check whose own parts
  can run long, writes a line of its own per dispatched call (`timed_decide`; a test calling `decide` writes none) to
  `cadence-<UTC date>.log` beside it: one span per check it ran
  (`script_abuse`, `in_turn_poll`, `classify`, `command_refusal`, `evaluate_probe`,
  `script_and_checkout_refusal`, `session_history`), so a slow `check:harness.hooks.gate_cadence_check`
  span on the dispatcher's line is read down to the check that took it. The artifact check does the same in
  `artifact-<UTC date>.log` (`state_file`, `publish`, `master_turn`, `refused_resend`, `foreign_page`,
  `landed_writes`, `answered`, `made_work`, `entries`), and the page-read reminder in `page-read-<UTC date>.log`
  (`marker`, `page_url`, `pending`); each line is written even when a check raises.
- **`PostToolUse` cannot undo an edit**, so a failing reminder is surfaced as a `systemMessage` to the
  operator and as context to the agent rather than vanishing.
- **The launcher is the only part a stale checkout cannot lose.** A hook that cannot start is a non-blocking
  error and the call proceeds (hooks reference, "Exit codes"), and `settings.json` syncs to every machine
  while the checkout does not, so a checkout behind origin runs the synced hooks against check files it lacks, and
  each missing check passes every call. So `launch_dispatcher.py` reads stdin first and wraps the dispatcher's
  load: when the dispatcher is missing, does not load or exits non-zero it denies every tool call except the
  reply tools, and exits 0, never 1 (non-blocking) or 2. The `LAUNCHER` bootstrap registered in `settings.json`
  denies the same way when `launch_dispatcher.py` itself is missing, parsing the payload so that only a real
  reply-tool call passes. No
  repair command is exempt: a pull runs the checkout's git hooks, which would not pass through the checks that
  failed to load. The deny names the commands the operator runs outside Claude Code: put the Harness checkout
  back on its default branch, then pull it.
- **A hook that could not load is logged by its launcher.** After it has answered, each launcher appends one line to
  the log its hook writes, with `stage=load-failed`, the decision it printed (`failed` when it held nothing back) and
  the error as the reason. The launcher loads `adapters/launch_failure_io.py` by path, as it does its hook, and calls
  its `record`; `harness/failed_launches.py` builds the line. Beside the standard library the two need only
  `adapters/appending_io.py` and `shared/os_names.py`, since the rest of the package may be what is broken, and
  `integration/hooks/test_launch_failure_process.py` runs them in a clone holding nothing else.
  `tests/hooks/test_launch_failures.py` pins their names and folder to the hooks' own. A line that cannot be written
  changes no answer. A bootstrap that finds no launcher file writes no line.
- **A hook finishes on the version it started.** Most modules load when a check first needs them, so a pull that lands
  while a hook runs would hand it one module of the old version and the next of the new. Before it loads its hook, each
  launcher (and `message_display_hook.py`, which has none) calls `hold` in `adapters/started_version_io.py`, which
  notes the time and the size of git's `HEAD` log. From then on a `harness` module whose source was written later, or
  that the pull removed, is loaded from the commit the checkout was on when the hook started; one
  `git cat-file --batch`, started at the first such module, answers for all of them. `hold` returns the function that
  runs the hook's entry file, so the entry is held too. When a pull was already writing at the start, the time is the
  one its index lock was taken. The decisions are `harness/started_version.py`, and
  `integration/hooks/test_started_version_process.py` pulls under a running hook of every launcher. A checkout whose `.git` is a file (a worktree), or that keeps no `HEAD` log, is not held, a data
  file read at run time is read as it is then, and an edit made by hand under a running hook reads as the commit's.
- **Live hooks run from the checkout `HARNESS_ROOT` names.** `LAUNCHER` loads the dispatcher from `harness/`
  under `CLAUDE_PROJECT_DIR` joined with `HARNESS_ROOT` (settings.json `env`, relative to the project directory
  or absolute), since Claude Code copies an `env` value as written. With it unset, the launcher denies like a
  missing launcher file. A change to that checkout judges every session at once, so a change is made and gated
  in a separate worktree and judges nobody until it lands there. Every check finds the workspace from
  `HARNESS_WORKSPACE` (a relative value read against `CLAUDE_PROJECT_DIR`, which alone names it when the variable
  is unset), never from its own path or the session's current folder, so a hook run from a worktree judges the real
  workspace.
- **SessionStart runs from the checkout too.** settings.json registers `python -c` with
  `launch_session_start.SESSION_START_LAUNCHER`, which runs `harness/launch_session_start.py` under `HARNESS_ROOT`
  (resolved against `CLAUDE_PROJECT_DIR`); that launcher runs `harness/adapters/session_start_io.py`. SessionStart
  cannot block, so a missing launcher (the bootstrap's `OSError` branch) or a hook that cannot load or raises
  (`launch_session_start.failure_response`) reports to both readers instead: a `systemMessage` to the operator, and
  context telling the agent the Stop-hook rules are not loaded and where to read them. The SDLC audit compares
  settings.json with `SESSION_START_LAUNCHER` itself; `integration/hooks/test_session_start_io.py` runs the launcher
  with no hook beside it and the bootstrap with a `HARNESS_ROOT` naming no launcher. No row runs the real entry as a
  process: it fast-forwards the clone it runs from and, on Windows Server 2019, writes the user's registry and starts
  pwsh, all outside the repository.
- **What the SessionStart hook puts in context, on every source (startup, resume, clear, compact).** The decisions
  and their composition are `session_start.py`: `gather` runs each step over the frozen `Start` the entry builds
  (`session_start_io.process_start`), each step timed under its own span, and `respond` reads the payload text, a
  payload that is no JSON or no mapping read as empty. The decisions' rows are in `tests/hooks/test_session_start.py`,
  the composition's and the framing's in `tests/hooks/test_session_start_gather.py`. A short card of the Stop-hook
  rules (`RULES_CARD_LINE`) names every stop token and points to `stop-hook-rules.txt` and the artifact-usage skill's
  `SKILL.md`, which a session opens only when it needs the detail. **The whole output stays under
  `claude_code_protocol.ADDITIONAL_CONTEXT_LIMIT`**, past which Claude Code saves a hook's context to a file and shows
  only a preview: `context_text` cuts the lines at `LINES_ROOM` and the restored answers at the room left, each cut
  ending in a note that says so, and the steps that can run long come last. `AGENT_MACHINE_TYPE` is read from the
  environment, which the account's configuration step sets; unset, it is reported. `GATE_LIBRARY` is read the same way and resolved against
  the workspace, where a session's `gate.ps1` resolves it: unset, it is a warning; naming no file, it is an
  `OPERATOR ACTION:` line, since every gate stops at its first line (`gate_library_step`); a value naming a file is
  only shown. Before a skill is linked from it, the checkout the hook
  runs from is fast-forwarded to origin's default branch (`session_start.sync`), only on that branch with no local
  commits, no uncommitted file that differs from origin and no gate holding the account's slot; a checkout left
  behind is reported to both readers, and so is a missing board URL (`HARNESS_BOARD_URL`), whose value goes in
  context. Every skill under the checkout's `skills` gets a junction in `<workspace>\.claude\skills`, a junction into the
  source whose skill is gone is removed, a junction pointing elsewhere is repointed into the checkout and reported,
  and a copy is reported and left. A
  `CLAUDE_CODE_TMPDIR` whose DACL is already protected with exactly the wanted entries is left alone; any other is
  replaced and reported. On Windows Server 2019 the classic console renderer is set and QuickEdit restored, a
  platform difference read from the Windows version. A session whose working directory is the checkout gets a
  `systemMessage` to start Claude Code in the workspace, since a session there keeps a project folder no other
  session or hook reads. A session outside the workspace gets one short line and none of the context, since the
  board and the rules are the workspace's. After a compaction, the operator's answers read back from the session's
  parking-lot page (`answered_questions.py`) go back in context, each cut to one line, since the summary
  paraphrases or drops them; a failure to read them is reported, never fatal. After a compaction or a resume, the
  session's open items, open questions, unread answers and goal go back too (`open_work.py`), read from its
  declaration and its session record, with the goal last since it can be long. At every start, a session record sync
  that is failing, has stopped or never ran is told to both readers (`record_sync.py`), since the sync cannot report
  its own silence.
- **`main_checkout_check.py` keeps the hooks' own checkout out of a session's reach.** It denies an
  `Edit`, `Write` or `NotebookEdit` of any path in the checkout on `main` (resolved, so a skill edited through a
  skills junction counts), pointing to the session's branch worktree, and an `Edit` or
  `Write` after which `settings.json`'s `hooks` block differs or the file no longer parses, and, as a hook change
  that ejects, a file-tool write under the Stop hook's state directory (`claude_temp.stop_hook_state_root_of`) or
  the hooks' transcript store (`claude_temp.index_stores_under`), whose edited rows would hide or invent a line for
  every reader using it. A shell command is judged by its text: it is denied when a statement in it, or a line of
  the script a `pwsh -File` in it runs, names a path in the checkout (absolute with either slash, or through
  `%USERPROFILE%`, `$env:USERPROFILE`, `$env:HOME`, `$HOME` or `~`) beside a writing git verb (`apply`, `checkout`, `switch`, `restore`,
  `reset`, `am`, `merge`, `pull`, `stash`, `rm`, `mv`, `clean`, `cherry-pick`, `revert`, `rebase`), a writing file
  cmdlet or its alias, a `[IO.File]`/`[IO.Directory]` write, or a redirection; a copy is judged by its destination
  alone, and a `pull` or `merge` with `--ff-only` passes, since it moves the checkout only to origin's commit.
  Running a check's harness, reading or diffing the checkout passes. A path a command holds only in a variable, or
  reaches through a relative path or a pipeline, is not seen in its text and passes. The shell rules on that state are `shell_command_rules.py`'s:
  a command or script body naming `claude-stop-hook`, or `transcript-store` as a name of its own (not inside a longer
  hyphenated word such as an item id), is denied.
  The operator's review of the change, not this check, is the protection. Rows:
  `tests/hooks/test_main_checkout_check.py`.
- **No tool runs without a goal.** `goal_check.py` denies every call but the reply tools and
  `AskUserQuestion` until a goal is in force: the operator's `/goal`, else their newest `GOAL:` line, read
  by `goal_pin.goal_in_force` (STOP-HOOK.md, "The goal is the operator's"). The session must open with one,
  before its third operator message; `GOAL: none` retires a text goal and the session is refused again. The Stop
  hook holds every earned stop to restating the goal (`stop-hook-rules.txt`, "The goal").
- **With a goal in force, the session's page comes before any work, and no document does.** No check makes a session
  read a file first: a guide or a rules file is a reference it opens when it needs one. Until
  `%TEMP%\claude\parking-lot\<session>\state.json` records a URL or the session has a record
  (`session_obligations.question_place`), only the setup calls run: `session_record_cli.py start`, `Read`, `Skill`,
  `ToolSearch`, the claude-artifacts publish and db tools, `declare_capabilities`, and a PowerShell command opening `python ...parking_lot.py render|record-url|show` or
  `Get-Date`. The rule holds a session whose newest `hook_additional_context` attachment for `SessionStart`
  (`goal_check.session_start`) is no older than the goal check file's modification time; a transcript with none
  (a fixture, the triage runner, which has its own hooks) is unaffected. The dispatcher
  passes `tool_input` to the goal check for this. Every read goes through a `Goals` (the files, the places the
  registration reads, the board, the prompt rule, the goal pin, the goal records, the session start, the first
  stamped record and the recorded page); `process_goals()` builds the live one, and `tests/hooks/test_goal_check.py` holds the rows on fakes.
- **The eject fires only on an attempt to change the hook that judges the session.** Before any check runs,
  the dispatcher halts a quarantined session (`session_quarantine.py`: a record, or an eject halt in its transcript,
  newer than the operator's release) with `continue: false` and a deny, so it cannot release itself. It writes that record when a `PreToolUse` call is a hook change
  (`main_checkout_check.hook_change`): a file-tool write to a quarantine record, the Stop hook's state or the transcript store, or an `Edit` or `Write`
  after which `settings.json`'s `hooks` block differs or the file no longer parses. An edit to a main-checkout
  check or hook is denied but never ejects. Nothing about how a session writes or stops ejects it. The record lives
  in a folder the same account can write, so it holds against a careless session, not a determined one.
- **When a repair command fails, only the operator can repair it.** A checkout behind origin because GitHub
  authentication is failing leaves the session nothing it may run but a pull that fails. Both deny reasons
  say so and tell the agent to end the turn with `NEEDED:` instead of retrying.
- **Switching order.** `settings.json` syncs to every machine, so it names `Hooks/` only after the pull request
  is merged; a machine that has not pulled yet denies every tool until it does, and the deny says to pull. Until
  the switch the live registration row reports `SKIPPED`, never `PASS`.

The dispatcher's rules are unit rows on stand-in check modules behind a `Dispatch` of fakes
(`tests/hooks/dispatch_bench.py`): what each adapter hands its check (`test_hook_dispatcher_adapters.py`), the routing,
the check run and every way a check fails to judge (`test_hook_dispatcher_runs.py`), and the merge, the outputs, the
stages before the checks and `respond()` (`test_hook_dispatcher_responses.py`). The launch rows, which run the real
`LAUNCHER` text in a child whose project folder is a checked-in data folder and `launch_dispatcher.run` over
checked-in stand-in dispatchers, are in `integration/hooks/test_hook_dispatcher_process.py`. Before trusting a green
run after a change to the merge or the failure policy, mutate it (reverse `PRECEDENCE`, drop the kept denials, widen
`REPLY_TOOLS`) and watch a row fail.

## The protected-path check: `Edit|Write|NotebookEdit` -> `protected_path_check.py`

**The master session never makes a file-tool write that no allow rule can pre-approve.** Claude Code never
auto-approves a Write, Edit or NotebookEdit to a protected path, whatever `settings.json` allows (an
`Edit(~/.claude/**)` rule and an `additionalDirectories` entry included; permission-modes docs, "Protected paths"),
while reads there pass the allow rules and `.github` is an ordinary folder. The protected paths are the folders
`.claude`, `.git`, `.config\git`, `.vscode`, `.idea`, `.husky`, `.cargo`, `.devcontainer`, `.yarn` and `.mvn`, and the
files in `PROTECTED_FILES`: git, shell and package-manager startup files, hook-runner configs, `.mcp.json` and
`.claude.json`, plus a worktree's `.git` file. A prompt in the master waits for good, since nobody answers it, so for
a session `master_session.runs_as` names the master the check denies such a write in any spelling of its path (as
given, long, resolved through a junction). It lets through the `.claude` exceptions a call can be checked against:
Claude's own worktrees under `.claude\worktrees`, and a markdown file in the calling session's own project memory
folder, the one its transcript sits in; memory markdown of another project still prompts. The other documented exceptions belong to the current session's own plan file or background-job scratch,
which a call does not show, so they stay denied: a deny never hangs the master. For `.claude` the reason names a
script run through PowerShell; for the rest, whose files can run as code or change how a tool runs later, it says to
leave the write out and report it for a session the operator attends, since no route may stand in for that approval.
Every other session is left to the normal permission flow, where the operator answers.

**No session's file tool writes the operator's part of a session record.** A path holding `agent-sessions\operator` in
any spelling is denied to every session, the master included. The check reads file-tool paths only; what a shell
command writes there carries no signature, so no hook counts it (ARCHITECTURE.md, "Session records").

## The read-scope check: `Read|Grep|Glob` -> `read_scope_check.py`

**A file tool never reads a temp path no allow rule reaches; it reads everything else.** A read outside the working
directories and the allow rules is an approval prompt that freezes the session until the operator answers. Inside the
temp folder, the check's allowed places are the user settings' own `Read(...)` allow rules (`user_settings.allow_rules`,
read from `$CLAUDE_CONFIG_DIR/settings.json`, else `~/.claude/settings.json`) plus Claude Code's scratch root
(`claude_temp.scratch_root_of`), which Claude Code reads without a rule. The check keeps no list of its own, so an allow
rule added to settings.json needs no change here:

- **A temp path neither reaches** (another program's files, the temp folder itself): denied, in its long, realpath
  and forward-slash spellings, from `tempfile.gettempdir()`, `TEMP`, `TMP` and the profile's own `Temp`. A rule is
  matched as the permissions doc reads it: `~/` is the home folder and `//` the filesystem root, gitignore-style (`*`
  one segment, `**` any number); `//c/...` names drive C, the spelling the fleet's own rules use, which the doc does
  not state. A rule ending in `/**` also reaches the folder it names, so a Grep of that folder defers. A rule anchored
  any other way (`/`, `./`, bare) reaches nothing here. `Read(~/AppData/Local/Temp/claude/**)` and
  `Read(~/AppData/Local/Temp/*/claude/**)` reach `<Temp>\claude` and `<Temp>\<n>\claude`, so every session reads every
  file there: its own, another session's, the gate records, the audits, the handoffs, the quarantine records and the
  Stop hook's own decisions (`claude-stop-hook\decisions.log`), which is how a session finds a bug in a hook. A missing
  or unreadable settings file names no rule, so only the scratch root reads.
- **An 8.3 spelling** (`C:\PROGRA~1\...`) is the short-path check's, below, a Glob pattern's literal folder
  included. Every script names the long form.

Writes are not this check's: the main-checkout check refuses a file-tool write under the Stop hook's state, and the
declaration changes only through Edit or Write. With `CLAUDE_CODE_TMPDIR` naming a machine-wide root, the SessionStart
hook sets its ACL to the running account, `Administrators` and `SYSTEM` with inheritance cut.

- A shell command is not a file tool and defers; `Get-Content` on an allow-listed prefix does not prompt.

Rows: `tests/hooks/test_read_scope_check.py`.

## The short-path check: `Read|Edit|Write|NotebookEdit|Grep|Glob` -> `short_path_check.py`

**A file tool names a path in its long spelling.** Claude Code matches a permission rule against the path as the
tool names it, so `Edit(~/AppData/Local/Temp/claude/**)` matches `C:\Users\<profile>\...` and not its 8.3 spelling
(`C:\Users\<first six letters>~1\...`), the spelling `TEMP` carries on a profile whose name is longer than eight
characters. A
session that builds a path from `$env:TEMP` gets the short spelling, and the call would prompt. The check denies a path, or
a Glob pattern's literal folder before its first wildcard, holding an 8.3 segment (`NAME~N`) that `claude_temp.long_path` expands to a different spelling, and the reason names
the long spelling, so the retry matches the rule and nobody is asked. A tilde segment with no different expansion,
and every shell command, defer. Its rows are `tests/hooks/test_short_path_check.py`, on `FakeFiles` holding the
short and long spellings.

## The push check: `PushNotification` -> `push_check.py`

**A push asks the operator something new, once.** A push reaches the operator's phone and desktop, so a status,
a running gate or an idle cycle is noise they must read and dismiss. The check denies a push repeating an earlier
push's text (case and spacing ignored), and one naming no question id (`qN`) absent from every earlier push of the
session and no landing or decision for the operator (a landing verb from `landing_words.py`, or approve, answer,
decide, choose, sign in, run). A push naming only question ids an earlier push named is denied unless it asks a
landing, since a pushed question is answered on the page, not re-asked. The Stop hook's master rule asks for exactly
the pushes this one lets through: each parked question, once. Its rows are `tests/hooks/test_push_check.py`, on a
`Pushes` bundle of the transcript's push records, the parked-question reader and the error recorder.

## The artifact check: `claude-artifacts tools|Edit|Write` -> `artifact_check.py`

**An agent never answers a parking-lot question, and uses the page only as it is built to be used.** An agent
writes a page's store as the owner, exactly as the operator does, so the store cannot tell their writes apart. The
operator answers with the page's own controls in the browser, which no hook sees; an agent writes through tool calls,
which this check sees first. So every agent write to a recorded page (any session's `parking-lot/<session>/state.json`
URL) is held to the page's shape, and none may set, change or remove an answer:
- **Questions:** no `answer` or `answeredAt` from an agent, in `data`, `file_path`, a `batch` entry or a
  `str_replace`; a new question is `qN-slug`, `status: "open"`, with its context, recommendation, options,
  `askedBy` and a measured `askedAt`; an update sets status only to `withdrawn`, with a `withdrawnReason`; no
  question is deleted.
- **The rest of the page:** a ledger entry is `NN-slug` with a measured `at`, `summary` and `evidence`, and is never
  deleted; a commit message is exactly the object `parking_lot.py commit` wrote, or the landed copy
  `parking_lot.py committed` wrote (`<key>.landed`), which folds the card; `session/goal` carries its fields; no
  other collection is written.
- **The write consent is Claude Code's, not this check's.** In a turn the operator's own message did not start (a
  task notification, a peer message, a Stop-hook continuation), Claude Code asks once for consent to edit artifact
  data ("Approving covers data edits to any artifact for the rest of this session"), with
  `requires_user_interaction` and `suppress_always_allow_rule` set, so no allow rule or hook grants it.
- **Data goes inline, never as `file_path`.** Claude Code asks the operator to approve every store write that reads
  a local file, one at a time, whatever the allow rules say; inline data asks nothing. So every write to a page
  is refused with `file_path`, and a commit message is sent as the object `parking_lot.py commit` prints.
- **The page itself:** a publish is the rendered template unchanged (`rendered_template`), with no assets, and the
  page is never deleted; no file tool edits a page's `state.json`, and `parking_lot.py record-url` refuses to
  replace a recorded URL.

**Page answers count as the operator's words.** `page_answers` returns every answered question this session read
back from a page it published itself (the URL comes from Claude Code's own publish result, never a file a session
writes), leaving out any question this session ever wrote an answer to. `operator_words.operator_texts`
adds them to the operator's chat messages, so a work-product approval, an acceptance check or a dropped item can
quote a page answer exactly as it quotes a chat message. The rules for agents are the artifact-usage skill, which
the SessionStart hook's card points to.

**Wiring and rows.** Every read reaches the machine through a frozen `Page` (the files, every session's parking-lot
folder and this session's, the page template, the commit messages written for a checkout, the cadence hook's
declaration readers and the made-work judge, the environment, whether the turn holds page writes, the keyed page
questions (`PageReads`), the error recorder and the timings); `process_page()` is the live hooks' `Page`,
so the dispatcher's `evaluate(tool, input, session_id=, transcript=)` keeps its call. The rows run on
`FakeFiles` and transcripts written there (`tests/hooks/artifact_bench.py`): `test_artifact_question_rules.py`, `test_artifact_entry_rules.py`,
`test_artifact_page_recognition.py`, `test_artifact_transcript_reads.py` and `test_artifact_evaluate.py`.

## The session-name check: `SendMessage|db_write|PushNotification` -> `session_name_check.py`

**A session refers to and messages another session by its session id, never by its name.** A session name
(the workspace folder's name, a hyphen and two hex characters, `session_home.session_name_pattern`) is not unique, since two live sessions on one machine can carry the same one,
and a restart or reset gives a session a new one, so a name written into a message or a row reaches the wrong session
or none. The session id is unique and permanent, so audits, worktrees, gate records and declarations key on it. The check denies a SendMessage whose `to`, `message` or `summary` holds a session name, a `db_write`
(`set`, `update`, `str_replace`, `batch`) whose doc id or data holds one, and a PushNotification holding one. Its
refusal resolves each name to the session ids that carry it now, from the session registry (`~/.claude/sessions`). A
name sharing the prefix that is no session's (an app such as `<workspace>-curator`, a folder such as
`<workspace>-gates`, the workspace itself) passes, and so does every read. Rows: `tests/hooks/test_session_name_check.py`.

## The deferral check: every tool -> `deferral_check.py`

**Text that puts work off, or ends on a question, while a declared item waits on nothing that can be shown is
refused at the next call.** `deferral.py` holds the rule for this check and the Stop hook alike, and
`deferral_check.py` judges the text written since the previous call: an item counts as blocked only when its block is
verified (a pending question the page has not shown answered, a measured peer wait the session messaged the peer
about, an after or until link to a done item). Only the main session's own calls are judged: a call whose payload
carries an `agent_id` is a subagent's, made under the parent's transcript path but never after the parent's text,
so it defers without a transcript read. Each phrase is a named tuple the pattern is built from, and a live
session's declaration and block checks are read through a `Session` of ports (`process_session()`). Rows:
`tests/hooks/test_deferral.py` on a fake `BlockChecks` and `FakeFiles`, and `tests/hooks/test_deferral_check.py` for
the call-time text.

## The answer-owed check: every tool -> `answer_owed.py`

**When the operator asks something, the answer is the turn's text, and no call runs before it.** `answer_owed.py`
arms on the operator's newest words (a turn, a mid-turn message, or feedback typed with a rejection) when a sentence
outside quotes, code and pasted text ends in a question mark, and no sentence directs work (the Stop hook's
`directs_work`). An instruction with no question mark ("tell me how long X took") asks nothing: it is work, and the
calls that measure X run before the reply that reports it. While armed, every call is refused, a read included, until a
reply with no tool call has answered it: only the Stop that ends such a reply lifts it, for which the Stop hook writes
the transcript's size to `<session>.stopped-at.json` in its state folder at every stop. Words written in a reply that
also calls a tool never count, however long: Claude Code shows them only as a short narration, so an answer is never
sent beside a call. A message sent mid-turn opens the turn at its `queue-operation` removal (`operation` `remove`,
`reason` `absorbed_mid_turn`), which Claude Code writes before the turn's next tool_use; a removal whose text opens a
tag is a peer message or a task notification and opens nothing. Its human-origin `queued_command` attachment can land
calls later, or after the turn has ended, so an attachment never moves the turn's boundary, and one whose
`source_uuid` is the `commandUuid` of a removal already in the turn opens nothing, whatever its text; one no removal
carried opens the turn where it lands. A mid-turn
message that asks nothing holds every call until words the operator sees follow it, whatever they say; one that asks
is held to a Stop like any ask. Words the operator sees are a `text` block or a narration: Claude
Code stores the words written between tool calls as a `thinking` block whose `signature` names the kind `narration`
and shows them as a progress update, while it stores reasoning as an empty `thinking` block whose signature names
`thinking`; `session._signature_label` reads that kind. A harness notice (an idle check-in, a task notification, a goal
re-prompt) carries no human origin and arms nothing, and a rejection with no typed words is the rejection hold's.
A call whose hook input carries an `agent_id` is a subagent's and is never held: a subagent cannot reply to the
operator, and the parent that owes the answer is held to it.

**A turn the store cannot read is judged from the prompt.** The prompt hook writes every prompt's words and the
transcript's size at submit to `<session>.prompted-at.json` beside the stop marker (`mark_prompted`), with no store
read. When `session.current_turn` answers `Unavailable`, the check judges those words as the turn's: an ask in them
holds every call until a Stop's size passes the prompt's. The Stop hook writes its marker at every stop from the file's
size alone, so the answering stop clears the hold whether or not the store reads. A mid-turn message reaches no prompt
hook, so an unreadable turn holds only a typed prompt's ask.

**A mid-turn call is judged only once its own tool_use is on disk.** Claude Code writes a reply's text blocks to the
transcript before its tool_use blocks, so once the turn the check reads (`session.current_turn`) holds the payload's
`tool_use_id` among its newest `session._RECENT_CALLS` calls, any reply the same message wrote is there too. The check
reads the turn once and never waits on it: a call it does not find there is let through rather than refused on a reply
it cannot see yet, and every later call is judged the same way. An armed ask is refused at once: no text in the calling reply
could answer it.

**Every read goes through an `Owed`** (the Stop marker's files, the current turn, the Stop hook's work judge, loaded
only when a message asks, and its state folder); `process_owed()` is the live one,
so the dispatcher's `evaluate` and the Stop hook's `mark_stopped` and `answering_stop` keep their calls. Rows:
`tests/hooks/test_answer_owed.py`, on `FakeFiles`, a transcript written there and a fake work judge.

## The rejection-hold check: every tool -> `rejection_hold.py`

**A call the operator rejected without a word is not made again until they write.** Claude Code's rejection sentence
is never the operator's words, so `rejection_hold.py` arms only on a rejection with no typed feedback (an error
result opening with that sentence), and any words the operator writes afterwards lift it: a turn, a mid-turn message,
or a `/goal` they set. Words typed while the rejected call waited for approval are recorded before its rejection
result, so every call open when they write is spoken over and its rejection holds nothing. Feedback typed with the
rejection holds nothing either.
While armed, only a call with the rejected call's tool and input (`rejection_hold.signature`) is refused, in every
stretch, `/goal` re-prompts included. Every other call runs, and no stop is ended for a rejection, so the turn goes on
to its other work. It asks `session.silently_rejected`. Its rows are `tests/hooks/test_rejection_hold.py`, over a
transcript written to `FakeFiles`.

## The command write set: PowerShell, Monitor -> `invoke_command_writes.py`

**A file a session's own repo-changing command left dirty in a shared checkout is the session's only by measurement.**
Before a command `written_targets` names runs, this check hashes the dirty files of every checkout it targets and
always defers. Those commands are a repo-changing git or npm command (apply, checkout, merge, stash, npm ci and the
like), a formatter run, and a script given a full path in a checkout; a script naming its checkout only in its own
body is not measured, nor is what a background command writes after it returns. Once the result lands, the PostToolUse half
(`record_after`) hashes them again and journals every file left dirty with bytes it did not hold
before. `work_product_closure.command_changed_files`, `parking_lot_commits.reclaimed_files` and the probe check's
`changes_named` read that journal, so a test file the session's script changed may be probed, and a peer's dirty file
the command never touched hashes the same and is never the session's. A snapshot whose command
another check denied never reaches PostToolUse, and the next snapshot removes it once it is a day old. Every read and
write goes through a `Writes` of ports (the files, git status run in the checkout, the command's targets, the
profile, the state root, the error recorder and the clock), `process_writes()` the live hooks' fallback. A target's
checkout is the nearest folder above it holding a `.git` of a workspace repository, so no other repository is listed,
and a result with no snapshot to compare reads one missing file and stops. Rows:
`tests/hooks/test_command_writes.py`, on `FakeFiles` and a recording git status.

## Checklist when changing the hook

1. Every suite named here runs as its gate step, and a test of one as a probe
   (`pwsh -File "<checkout>\gate.ps1" -Only '<file>::<test>'`), never by running the file. A change to the
   shell check reaches the four `shell_command_rules` files in the harness table above. A change to the dispatcher or to how any check is called reaches
   the dispatcher's suites. A change to the doc-state check reaches `test_doc_state_check.py`
   as well as the shell check's suite, since any `settings.json` edit touches both.
   A change to the gate-cadence check reaches the `test_cadence_*.py` files, and one to the comment reminder
   `test_comment_reminder.py`. The doc-prose reminder imports from both the comment reminder and the doc-state
   check, so a change to either also reaches `test_doc_prose_reminder.py`.
2. Confirm `settings.json` still parses.
3. Spot-check live **after a delay**, never immediately after an edit.
4. Add harness cases for anything from the gap list you close.
5. Re-run a latency bench if you added work to a hook or changed what is registered.
