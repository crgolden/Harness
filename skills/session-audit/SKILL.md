---
name: session-audit
description: Audit the current Claude Code session from its transcript, without running any gate, build or test - find every operator ask still outstanding or incomplete, count the questions the agent put to the operator and aggregate the repeats (asked X n times, verbatim or reworded, how many with no operator reply between), and publish the results as a visual report page (an artifact). Catalogs every operator message (typed, queued, mid-turn, tool_result riders, rejected-tool feedback, AskUserQuestion answers, claude -p prompts, slash commands) into a per-session cache keyed by $CLAUDE_CODE_SESSION_ID that survives compaction, follows a compact_boundary back to the transcript it forked from, and rescans only new bytes. Use when the operator says audit this session, did I miss anything, what's left, was everything I asked addressed, is anything incomplete, check every instruction I gave you, you forgot something I asked earlier, how many times did you ask me that, stop asking me the same question, you keep repeating the question, repeated questions, question spam, show me the audit, visual report, before claiming a long session is finished, or after a compaction when earlier asks may have been lost. Also to judge a session against its pinned GOAL:, its work-product declaration (%TEMP%\claude\work-products) and the approvals on added items, and the Stop hook's refused asks. Also for "Noted, I'll do X" promises with no matching edit, mid-turn messages never acted on, rejected-tool feedback that was ignored, an AskUserQuestion decision not carried out, and multi-part asks where only one part was done.
---

# Session audit

Every operator message in this session gets a verdict backed by current-state evidence. The transcript
is the source because compaction summaries drop and paraphrase asks. The cache is what makes a second
run cheap and what survives when the transcript does not.

**This skill runs no gate, build or test.** Evidence comes from reading: `Read`, `Grep`, `Glob`, one
`git -C <repo> status --short` / `git log` per repo touched, a read-only CLI query. An ask only a build or
test can settle is not finished: it is `outstanding`, quoting the open declared item that holds the work left,
never counted as addressed. No status waits on a gate.

## The script

`scripts/session_audit.py` in this skill's folder, run as
`python "<this skill's base directory>\scripts\session_audit.py" <command>`:

| Command | Does |
|---|---|
| `sync [--rescan]` | Reads each transcript of the chain from its cached byte offset, appends new operator messages to the catalog and lists them, and lists every new unclassified record. `--rescan` reads from byte 0 and rebuilds the chain, keeping ids and verdicts, and refreshes every cataloged message and residue row from the current `classify`: a changed text prints `~ <id> [status]: 'old' -> 'new'`, and `CLOSED VERDICT WAS JUDGED ON THE OLD TEXT` means that verdict needs re-examining. Run it after any change to `classify`, since an incremental sync never revisits bytes before its offset |
| `reconcile` | Recounts operator messages by a second route up to the synced offsets, compares per channel with the catalog, requires every `lastPrompt` text to be a prefix of a cataloged message, and prints a table of every user and queued-command record shape; exit 1 on a mismatch. A cataloged message whose record uuid is absent from the chain's transcripts (a session moved machines and the synced copy lacks bytes cataloged from the old one) is listed, not recounted. On a match it stamps the synced offsets as reconciled |
| `residue` | Every unclassified record, uncapped |
| `pending [--full]` | Every message not closed: unexamined first, then open ones with their last evidence |
| `replies [--all]` | For every message not closed (every message with `--all`), the first assistant record after it that carries text: its uuid, which is what `answered` cites, and an excerpt. A reply that lands after the next operator message is flagged, since it may answer that one instead. Triage a long catalog with it before opening `context` per row |
| `context <id> [--through <id> \| --messages N] [--max-chars N] [--find TEXT]` | The message, then everything that followed it up to the next operator message, or through a later one. Each assistant text is shown cut to 700 characters. `--find TEXT` prints instead each assistant record in the same window whose FULL text contains TEXT (case-insensitive) as `FOUND <uuid>` with the passage around the match, then a count or `NO MATCH`; tool inputs and user records never match |
| `record <id> --status S (--evidence "..." \| --evidence-file PATH)` | Appends a verdict; rejects one whose evidence does not meet the status's bar. Evidence containing `;`, `\|`, `&`, a backtick, `$( )` or a newline goes in a file written with `Write`: the PreToolUse hook denies any command line carrying them |
| `report` | Rechecks cited evidence, lists every `no-action` row, counts by status, lists the open rows; exit 1 unless everything is closed AND `reconcile` matched at the current sync |
| `questions [--all]` | Every question the agent put to the operator up to the synced offsets, grouped ([Repeated questions](#repeated-questions)): per group the count, verbatim and reworded, closing, inline and ask-tool, first and last time, how many repeats came with no operator message since the previous ask, each reworded variant, and the record uuids. Repeated groups only, every group with `--all`. Then every run of asking stops with no operator message between, whatever their wording |
| `page [--out PATH \| --record-url URL]` | Writes the report page (`session-audit.html` in the session cache unless `--out`) from the catalog, the verdicts and the question groups, and says whether it was published before. Refuses, exit 1, while any message has no verdict or `reconcile` has not matched at the current sync: the page reports a finished audit. `--record-url` stores the published url in `state.json`, so a later run republishes to the same artifact |
| `sweep [--project-dir DIR]` | `sync` + `reconcile` over every transcript in the project directory, each into a throwaway cache; exit 1 if any mismatches |

The checks: `tests/skills/session_audit/` is the unit suite, one file per slice of the module on an in-memory bench;
`integration/skills/session_audit/test_session_audit.py` runs `scripts/session_audit.py` as a process for its wiring;
and `harness/shared/mutation_run.py` proves the unit suite can fail. None is an audit command
([Verifying the script](#verifying-the-script)).

`context` prints `ASSISTANT <uuid>` text, `TOOL` calls, `ERROR <tool>` for every `is_error` result (a
rejected edit, a hook `Blocked:`), `RESIDUE`, `PEER <name>` messages, and `OPERATOR <id>` for other asks
inside a widened window. Records shared by two transcripts of a chain print once. A `TOOL` line is a
call, not an effect: the `ERROR` line after it, or its absence, says whether it landed.

To the gate-cadence hook an audit command is an ordinary command, while the test files (by their names) and
`mutation_run.py` (because it runs the unit suite) are gate steps, never run on their own
([Verifying the script](#verifying-the-script)); a script that runs either for you is refused as a gate
wrapper. **Keep fixtures and harness code out of `session_audit.py`**: a string there
containing `GATE:` or a harness name makes the hook classify every audit command as a gate and refuse it
until the goal is finished. The same holds for any scratch script written during an audit. Run `sync` one
at a time; runs share the cache's `state.json`.

## The hooks an audited session ran under

The audit judges a session against the hooks that governed it, so the ones that shape its record:

- **The goal.** No tool but the reply tools runs until the operator sets one with `/goal` (a `goal_status`
  attachment in the transcript) or a line opening `GOAL:`, before their third message. An active `/goal`
  outranks a `GOAL:` line; a later `GOAL:` line re-pins a text goal and `GOAL: none` retires it. A `GOAL:`
  mid-sentence, in another case or inside quotes is the operator naming the term, not setting a goal. The goal
  is an operator ask like any other and gets a verdict; every earned stop restates it verbatim.
- **The work product.** `%TEMP%\claude\work-products\<session-id>.json` (`CLAUDE_CODE_TMPDIR` when set) lists the
  session's items under
  `repos`, each `done` or not. An item added or reworded after the first declaration carries an
  `approval`: three or more words of an operator message, verbatim, which the cadence hook checks against
  the operator's records at gate time, and the pinned goal never counts as one. A removed item sits under
  `dropped` with the same kind of approval. At gate time the cadence hook also refuses an item that names no
  file changed in its repo since the first declaration: an item is an edit, never an outcome such as a gate
  or a check passing. Read the declaration beside the catalog: an operator ask
  no item covers is `outstanding` unless the work landed anyway, and is declared before its verdict is recorded
  (`record` refuses an open verdict that names no declared item); a `done` item is a claim, judged like any
  narration; an `approval` that is not in the catalog verbatim is a finding.
- **Acceptance checks.** A declaration may carry an `acceptance` list: live-state commands with an expected
  output, each with an `approval` of eight or more operator words. A `DONE:` is refused while any check
  fails, times out or is unapproved, because the items are the session's edits and the checks are the goal.
  An audit judges the ask against those checks run now, never against the items alone.
- **Questions on the parking-lot page.** A question the session parked, and an answer the operator gave on
  that page, live in the page's store, not the transcript: the catalog never sees a page answer. The
  cadence hook counts a page answer as the operator's words only once the session read it back from its own
  page (`artifact_check.page_answers`). Read the page's `questions` store beside the `questions`
  command, and treat an approval quoting a page answer the session never read back as not given.
- **Stops.** A turn ends only on a closing question, a line opening `NEEDED:`, `REFUSING:`, `QUEUED:` or
  `WAITING:`, or `DONE:` with `VERIFIED:` (`harness/hooks/stop-hook-rules.txt`); anything else, and any
  failing veto, is refused, and the Stop hook's feedback is a Stop `hook_additional_context` attachment, or
  an `isMeta` record opening `Stop hook feedback:` (Claude Code's `/goal` hook, or any `decision: block`). The first ask after each operator message is refused once, and earns the stop
  only after real work, so a refused ask followed by work and the same ask is the designed retry.
  `questions` counts the closing asks the Stop hook refused: the operator saw them, but the turn went on.
  A `REFUSING:` or an ask resting on what the operator did quotes the operator; a `DONE:` owes a closed
  declaration.
- **Gate verdicts.** A gate's verdict is this machine's record, `<Repo>.<COMPUTERNAME>.last.json` in the
  checkout's own folder under `records` in Gates' state root (`Get-GateStateRoot`), read through `harness/shared/gate_status.py`
  (`--all-checkouts` lists a worktree's record beside the main checkout's), and a session's "it passed" is
  settled by that record, never by the narration.

Ids take any unique prefix, including the form every listing prints: 8 characters, plus `:<tool_use_id>`
for a message that came out of a tool_result. A bare 8-character prefix of a record that yielded two
messages picks the one without a suffix. `--session <id>` audits a session other
than this one.

**Where the cache lives.** `%TEMP%\claude\audits\session-audit\<session-id>\` (`claude_temp.audits_root_of`):
the same place whatever directory the command runs from, where no write prompts, never untracked files in a
repo, and outside the session's own scratchpad. `state.json` holds the chain and, per transcript, the
byte offset and a hash of the 4 KB before it; `messages.jsonl` holds every message's full text;
`verdicts.jsonl` is append-only, latest row per id wins; `residue.jsonl` holds the unclassified records.
The session id comes from `$CLAUDE_CODE_SESSION_ID`, which does not change across compaction, so a
post-compaction run finds the same cache with nothing to remember.

**A transcript whose first `system` record is a `compact_boundary`, ahead of any user, assistant or
attachment record, continues another one.** Its
`logicalParentUuid` names a record in the transcript it forked from, under a different session id. `sync`
finds the transcript in the project directory holding that uuid, catalogs it up to and including that
record, and repeats for that transcript's own parent, into this session's one catalog. Records the two
files share are cataloged once, by uuid, and every ordering is (position in the chain, byte offset).
`CHAIN BROKEN` means the parent is not in the project directory and every ask from before the fork is
missing from the catalog; say so in the report. Every later `sync` looks for the parent again.

**A shrunk or rewritten transcript triggers a full rescan** (`REWIND:` in the output). Cataloged ids
are kept and never duplicated, and verdicts survive. **A missing transcript is reported as missing,
never as zero messages**; the cached text still supports judging from current state.

## Procedure

An audit of your own session judges finished work, so it runs once, after the last edit: while your declaration
holds an item still being edited (`"done": false` with no `pending` question and no `waitsOn` peer), the gate-cadence
hook denies every `session_audit.py` run and the Stop hook owes none, unless the operator asked for the audit in a
message newer than the declaration's last change.

1. **`sync`, then `reconcile`.** Read the new-message list in full. A `MISMATCH` means the catalog is
   not trustworthy; stop and fix the script before judging anything. Read the shape table: a shape you
   have not seen before is a channel the extractor may be missing.
2. **Read every residue row** (`sync` lists the new ones, `residue` all of them). They are prose user
   records carrying no human origin: `!` shell commands (`<bash-input>`), their output, and `[Request
   interrupted by user]`. An interrupt means the operator stopped whatever followed the preceding
   message, so that message's verdict must account for it.
3. **`pending`, then `replies`.** Work every row, unexamined first; `replies` lists each question's candidate
   `answered` uuid, and `context` is still how you judge whether that reply answered it. `replies` names only the
   FIRST text after the message, and an answer often lands later, in a turn's closing report; find that record with
   `context <id> --find "<a phrase of the answer>"` and cite its `FOUND` uuid. Never search `context`'s own output
   for it: the 700-character cut hides everything past the start of a long report.
4. **For each message**, run `context <id>`, then establish from current state whether every part of
   the ask landed. When the work continued past a "continue" or "yes", widen the window with
   `--through <id>`. Split a multi-part message ("(1) ... (2) ...", "and also ...") and check each part;
   one missing part makes the whole message `outstanding`, with the missing part named in the evidence.
5. **`record`** the verdict (statuses below).
6. **Do only the outstanding work an audited message asked for.** A finding is not an ask: work that no
   operator message directed (a promise of your own, a doc you think stale, an item a refused stop names) is
   reported in step 7, never started, and an audit invoked to read declares no new item for it. A question
   the transcript holds no reply to is answered in the report and recorded `needs-operator` naming a parked
   question (`q12`) when only the operator can settle what follows from it. Re-`record` each row whose asked
   work you finished as `addressed` with its new evidence.
7. **`reconcile` again if you synced again, then `report`**, and give the operator its open list: each
   `needs-operator` row as a question with your recommendation first, each `outstanding` row with the open
   item that holds it, each `stale-evidence` row re-examined. Read the `no-action` list it prints; each
   is a message you decided was owed nothing.
8. **`questions`, and give the operator every repeated group and every run**: "asked X n times (v
   verbatim, r reworded), u with no reply between", and "r repeat stops in k runs". A group whose repeats came with no operator message between is a
   question asked again in place of working; say so, and never ask it again in the report. If it is
   still unanswered and only the operator can decide it, ask it once, with your recommendation first.
9. **Publish the page, last.** Only after every message has a verdict and `reconcile` matched; `page`
   refuses before that. Run `page`, Read the file it wrote, then publish it with `publish_files`:
   to the url `page` names when it was published before, otherwise as a new artifact followed by
   `page --record-url <url>`. Give the operator the link. Regenerate and republish after any later
   `record`, so the page never shows verdicts older than the report: once a url is recorded, `record` and a
   `report` that demotes a row print `PAGE STALE`, and the Stop hook (`harness/hooks/work_product_closure.py`) refuses every
   hand-off and `DONE:` while the newest verdict is newer than the last successful publish of the page.
10. **Before removing a worktree**, run the audit and re-record every verdict whose evidence cites a file under it,
   citing the same line where the work landed (the main checkout, or the commit). A removed file stops resolving and
   its verdict reopens as `stale-evidence`; `harness/hooks/shell_command_rules.py` denies the removal until no verdict
   cites the worktree and every operator message but the newest has a verdict.

**The reply to the operator leads with one markdown table of every cataloged message, in transcript
order**, columns `#`, `Ask` (the operator's words, shortened), `Verdict` (the status) and `Evidence` (the
`file:line`, command output, commit or reply uuid the verdict cites, in a few words). Consecutive rows
with the same verdict and one shared reason (a run of acknowledgements) may share a row, numbered
`3–5`. Open rows stay in the table with their status; the open list from step 7, the question findings
from step 8 and the page link follow it as prose. The page does not replace the table.

The message that invoked this skill is the current ask; record it `no-action` with evidence
`invoked-this-audit` once the report is delivered.

## Repeated questions

A question is the last line of an assistant text block when it ends in `?` (markdown emphasis
ignored), any line of a text block that starts `NEEDED:` (the Stop hook's ask, emphasis ignored, counted
once even when it also ends in `?`), or one `AskUserQuestion` prompt. Each is read up to the synced offsets, once by uuid across the
chain, never from a sidechain. Its kind is `closing` when the turn ended after it (the next record is an
operator message, a stop-hook record or any other user record that carries no tool_result), `inline` when
a tool call or another text block followed first, and `ask-tool` for an `AskUserQuestion` prompt. A
closing question asked again with no operator message between is the convenient-stop pattern: the
question stood in for the work.

Grouping compares a key: lowercased, markdown and link syntax removed, a leading `NEEDED:`-style label or
list marker removed, punctuation other than `. / : -` turned to spaces. Equal keys are verbatim repeats.
A key that is not equal joins the first group whose key scores `difflib` ratio 0.8 or more
(`QUESTION_SIMILARITY`), and counts as reworded. Most repeats are verbatim; 0.8 folds in a repeat that
gained a prefix ("still waiting on your answer: ...") or lost a word. Two different questions written
from one long template, differing only in a noun or two, can also reach 0.8, so read every reworded
variant `questions` and the page list before quoting a group's count.
"Unanswered" counts cataloged operator messages between consecutive asks of the group, so it is only
as complete as the catalog: run it after `reconcile` matches.

Wording-based groups miss an ask restated in new words each time it is posted. **Runs** catch it by
ignoring wording: a stop is one reply's closing asks (a `?` last line and any `NEEDED:` lines count once
together), and a run is consecutive stops with no cataloged operator message between one stop's ask
and the next. Every stop after the first in a run is a repeat stop: the operator was asked again before
replying. `questions`, `report` and the page each give the repeat-stop count; `questions` and the page
list every run.

## Statuses

| Status | Closed? | Evidence the script requires |
|---|---|---|
| `addressed` | yes | A `file.ext:line` that exists with at least that many lines (absolute, or relative to the workspace or a repo directly under it), a `$ command -> what it printed`, or a commit that `git cat-file -e` finds in one of those repos. EVERY cited `file.ext:line` must resolve, whatever else the evidence holds. Commits are looked up only when no file line and no command is given, uuids never count as shas, and each sha is looked up once per run |
| `answered` | yes | The uuid of an assistant record positioned after the message (`context` prints it); for questions only |
| `superseded` | yes | The id of a LATER message that replaced or withdrew the ask |
| `no-action` | yes | Starts with `acknowledgement`, `status-report`, `invoked-this-audit` or `question-withdrawn`, then why |
| `outstanding` | no | What is missing, and at least four consecutive words of the open declared item (repos) or open standing item that holds the work |
| `needs-operator` | no | The decision or value only the operator holds, and the declared item it blocks, quoted the same way |
| `stale-evidence` | no | Set only by `report`, when any `file.ext:line` an `addressed` verdict cites stops resolving or reads differently from when it was recorded (`record` stores a hash of each cited line; the reason prints the line's current text), or cites a `file.ext:line` with no stored hash at all, even beside a `$ command`; `record` rejects it |

An open verdict names declared work because work no item declares is invisible to the Stop hook: a session could
close every flag it wrote and stop while that work stays undone. `record` refuses an open verdict whose evidence
quotes no open item or standing item of the session's declaration (punctuation ignored, and a quote of stopwords
alone names nothing); declare the work first, with the operator's words as its approval. A declaration that exists
and holds no open item refuses it too. `record` refuses any status the table does not list, and a row carrying one
reads as `outstanding`. When this machine holds no declaration file for the session (a session
audited from another machine, or one whose declaration was removed), `record` takes the verdict and `report` marks
it `UNDECLARED`, naming the missing file. `report` re-checks every open row against the declaration as it is now and
marks one whose item is gone or done `UNDECLARED`.

The Stop hook reads the same verdicts through `harness/hooks/declared_items.py`, judging each by the rule `record`
and `report` share (`harness/hooks/declared_verdicts.py`). A `DONE:` is refused, naming the rows, while an operator
message other than the newest has no verdict, while the latest verdict of any message is `outstanding` or
`needs-operator` and names no open item, or while the published page is older than the newest verdict
(`work_product_closure.audited_problem`). A declared wait's `NEEDED:` stands again only while the audit holds no
message without a verdict and no stale page (`stop_check.audit_work_left`). A row recorded before its item existed,
or one whose item was later marked done, therefore holds the session at its next `DONE:` instead of waiting for
someone to read `report`.

The script checks that cited evidence exists, not that it proves the ask. That is on you.

## Rules

- **The transcript's narration is never proof.** "Noted, I'll add X", "Done", a DONE: line, a summary
  table: each is a claim the session made. `addressed` cites the file, commit or command output as it is
  now. The most common real finding is an acknowledgement with no edit behind it. A `$ command ->
  output` is one run during this audit, with its output quoted; a command recalled from the transcript
  passes the script's bar and proves nothing, and the script cannot tell the two apart.
- **A reply is not an answer to an instruction.** `answered` is only for a question. An instruction that
  was discussed but not executed is `outstanding`.
- **Rejection feedback and question answers are instructions.** A `rejection-feedback` row is what the
  operator typed instead of letting the tool call run; a `question-answer` row is a decision that binds
  the work after it. Judge each on whether the work followed it.
- **The transcript does not hold every reply the operator saw.** Claude Code can show an assistant text
  block without persisting it, while persisting the tool calls from the same response, so `context` can
  show tool calls with no answer around them. No reply in the transcript is therefore not proof that no
  reply was given, and an unpersisted reply cannot be cited. Record the question `outstanding`, answer
  it again in the report, and close it on the next run with that report's uuid.
- **A later message can close an earlier one only by replacing or withdrawing it.** "Yes" to a proposal
  makes the proposal the ask; record the "yes" `no-action` and judge the proposal's execution on the
  message that asked for it.
- **Re-derive, do not recall.** A verdict recorded in a previous run is a claim too. `report` rechecks
  only cited file lines, and a line that moved, or a verdict recorded before line hashing, demotes a
  verdict whose work may still stand: re-examine it and re-`record` it with the line's current number. If you have reason to doubt any other closed verdict,
  re-`record` it.
- **One `git status` per repo per run**, never a loop over it.
- **Never write findings into permanent docs.** The report goes to the operator.

## What the extractor sees, and what it cannot

Operator messages, by channel:

- `typed`, `queued`, `suggestion_accepted`, `human`: `type:"user"` records with `origin.kind:"human"`,
  named by `promptSource`, excluding `isCompactSummary` and `isMeta`;
- `mid-turn`: `type:"attachment"` records with `attachment.type:"queued_command"` and
  `attachment.origin.kind:"human"`, messages sent while a turn was running. **A `type:"user"`-only filter
  cannot see these**, and the operator sends many instructions this way. Claude Code writes that attachment
  only once the turn ends, so until then a mid-turn message is a `queue-operation` record
  (`operation:"remove"`, `reason:"absorbed_mid_turn"`) whose text the next `api-request-blob` surfaces under the
  harness's own "The user sent a new message while you were working:" wrapper. Both together catalog it at
  once, id `queued-<commandUuid>` (`hold_absorbed`, then `catalog_surfaced`), and the attachment that lands later, whose `source_uuid` is
  that `commandUuid`, adds no row. A queue operation alone carries no origin, so one the harness never surfaced
  as the user's (a peer message, a task notification) is never cataloged;
- `with-tool-result`: a `type:"user"` record carrying a `tool_result` block plus a plain `text` block,
  with no origin or a human one: a message sent while a tool call was running rides in on that tool's
  result. A rider text starting with `<` is listed as residue, neither cataloged nor dropped;
- `rejection-feedback`: a `tool_result` with `is_error` whose content STARTS WITH "The user doesn't want
  to proceed with this tool use." and contains "the user said:". The text is only what the operator
  typed after it, cut before the harness's trailing "Note: The user's next message may contain ..."
  note. A rejection with nothing typed is not a message. Id `<uuid>:<tool_use_id>`;
- `question-answer`: a `tool_result` without `is_error` whose content starts with "Your questions have
  been answered", "The user answered" or "User has answered": the operator's AskUserQuestion answers and
  notes. Id `<uuid>:<tool_use_id>`;
- `sdk`: `type:"user"` records with no origin and `promptSource:"sdk"`, the prompt of a `claude -p`
  session;
- `slash`: `type:"user"` records with no origin carrying `<command-name>`, when the command has
  arguments or is not a built-in local command (`LOCAL_COMMANDS` in the script).

The two tool_result channels are anchored to the START of the result on purpose: the same phrases quoted
inside a Read, Grep or shell result (any look at a transcript, or at this script) are tool output.
`reconcile` counts them by a route that does not use those text anchors: rejections by the record-level
`toolUseResult`, answers by mapping `tool_use_id` to an `AskUserQuestion` call.

Excluded: peer `<cross-session-message>` records (origin `peer`), task notifications, stop-hook and
other `isMeta` records, tool results with no operator text in or beside them, compaction summaries, and
every `queue-operation` record but the mid-turn removal above. `last-prompt` records are not cataloged either:
`reconcile` uses them only as a cross-check. It compares with `<pasted_content>` tags and all whitespace
removed, because `lastPrompt` inlines a paste that the transcript wraps in tags, and it drops a trailing
`…`, because `lastPrompt` is cut to 200 characters. A `/command args` prompt matches a cataloged slash
message, a `! cmd` prompt matches its `<bash-input>` residue row, and a bare local command such as
`/compact` is skipped. Nothing is deduplicated by text: "yes" three times is three messages. The same
text can arrive as a mid-turn attachment and then, seconds later, as a typed message when the operator
re-sends it; judge the pair as one ask and record the earlier one `superseded` by the later.

Blind spots, stated so a clean report is not over-read:

- An operator instruction **relayed by a peer session** arrives as a peer message and is not cataloged;
  `context` shows it as a `PEER` line.
- Subagent transcripts under `<session-id>/subagents/` are not read.
- Typed and pasted text are not distinguished.
- A headless `claude -p --resume <id>` keeps the session id and appends to the same transcript, so the
  cache follows it. An interactive `/resume` or `claude --resume` is untested; if it issued a new id,
  the resumed session would start an empty cache unless its transcript begins with a `compact_boundary`.
  One interactive resume followed by `sync` settles it.
- A message sent into a CLI session from the Claude mobile app, the desktop app or claude.ai on the web
  (Remote Control) is
  written exactly like one typed at the terminal: a `type:"user"` record, or a `queued_command`
  attachment when it arrives mid-turn, with `origin.kind:"human"` and `entrypoint:"cli"`. It is
  cataloged, and nothing in the record says which device sent it. A session STARTED in the desktop app or
  in the cloud is untested: its transcript never reaches this machine, so the skill must run inside such a
  session, and its `reconcile` shape table shows any origin kind it does not catalog.
- A line is scanned only if it contains the compact `"type":"user"`, `"queued_command"`, `"absorbed_mid_turn"`
  or `"api-request-blob"` token. This
  matches Claude Code's compact serialization; if a future version changes it, `sync` finds nothing new
  and `reconcile` reports the mismatch.

## Verifying the script

The first three run in Harness's gate and in CI, its Python unit test, Cosmic Ray mutation run and Python integration
test steps, once the last edit of the work product is made, never a step at a time while it is open (one bare
command, `pwsh -File "<Harness>\gate.ps1"`); a single unit row may be probed with `-Only`. The fourth is an audit
command. All four must pass:

1. `tests/skills/session_audit/` passes under pytest. Every row runs on the bench in `bench.py`: the files, git, the
   environment, the clock and the sweep's scratch folder are in-memory fakes, every id, path and text is generated, and
   every printed line is the module's own constant, so no row reads a disk or starts a process. The slices are
   `cli`, `catalog`, `sync`, `record`, `context`, `report`, `questions`, `page` and `pure`.
   They pin the must-find row for every channel, the must-skip rows
   (peer, task notification, isMeta, compaction summary, a bare tool result, a rejection with nothing
   typed, a tool result quoting both anchors mid-text, `/model` with no arguments, an assistant "I'll
   add X"), the incremental and rewind cases, a rescan refreshing a cataloged row, the printed id forms
   resolving, the chain (followed, cut at the fork point, broken,
   deduplicated), every evidence bar in both directions, the `context` window lines, `report`'s recheck
   and reconcile requirement, `reconcile` catching a planted message, the cache root, and a missing
   transcript. For questions it pins the fold of a verbatim, a labelled and a reworded repeat into one
   group, a template pair kept apart, a repeated `NEEDED:` line anywhere in a block, each kind, the
   unanswered count, a closing ask the Stop hook refused counted as refused beside an answered one that is
   not, runs broken only by an operator message with a two-ask stop counted once,
   last-line-only for a `?`, sidechain,
   unsynced bytes and a chain copy each skipped or counted once, and the `questions` and `report`
   output. For the page it pins that transcript text cannot close the data script tag, the title, the
   absence of a document skeleton, the refusal before every message has a verdict and before `reconcile`
   matches, the default path and the recorded url.
2. `integration/skills/session_audit/test_session_audit.py` passes under pytest. It runs `scripts/session_audit.py` as
   a process over the clone's checked-in data folder only: a cache root inside the clone is refused, a run naming no
   session is refused, and a command line naming no command ends through the parser. Reconcile matching a catalog
   whose every row a transcript record holds, and catching an invented row, are unit rows of the `report` slice.
3. `python -m harness.entries.mutation_run_cli` (from the Harness root) prints `MUTATION RUN: PASSED`. It copies
   every file `git ls-files` lists in the clone into a
   throwaway git repository whose one commit holds origin's `session_audit.py`, and has Cosmic Ray mutate only the
   lines the change touched against origin's default branch (`cr-filter-git`), so on a pull request it mutates the
   pull request's lines and on the default branch itself nothing. The copy is the only tree on the suite's path, and
   the run refuses a target whose suite still passes with the copy's module made unimportable, since then no mutant
   of it could ever be killed. After the suite over the unmutated copy passes, every mutant must make
   `python -m pytest -x -q` over the copy exit non-zero; a survivor names its line and operator, and gets a unit test
   that kills it.
4. `sweep` prints `SWEEP: N of N transcripts reconcile`. It syncs every transcript in the current
   session's project directory into a throwaway cache and reconciles each, because one transcript
   proves only the shapes it happens to contain.
