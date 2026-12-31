# Stop Hook

Reference for the Claude Code `Stop` hook, its script ([`stop_check.py`](harness/hooks/stop_check.py)), and its
unit rows (the `tests/hooks/test_stop_*.py` files, over the fakes in `tests/hooks/stop_bench.py` and the record
builders in `tests/transcript_records.py`). Read this before editing either. The rules a session meets are the card
[`stop-hook-rules.txt`](harness/hooks/stop-hook-rules.txt); this document holds how the hook enforces them.
Companion to [`PRETOOLUSE-HOOK.md`](PRETOOLUSE-HOOK.md), which documents the other live hooks.

## Where the message comes from

**The Stop payload hands the hook the turn's final assistant text as `last_assistant_message`. Use it.
Do not read the message out of the transcript file.** The
[hooks reference](https://code.claude.com/docs/en/hooks) says so in the row for `transcript_path`:

> Path to conversation JSON. The transcript file is written asynchronously and may lag the in-memory
> conversation, so it may not yet include the current turn's most recent messages when a hook fires.
> Hooks that need the final assistant text of the current turn should use `last_assistant_message` on
> Stop and SubagentStop instead of reading the transcript.

It is a known issue, not a local quirk:
[anthropics/claude-code#15813](https://github.com/anthropics/claude-code/issues/15813) is this exact
race, and [#10610](https://github.com/anthropics/claude-code/issues/10610) is the request that produced
the field.

The full documented Stop input is `session_id`, `prompt_id`, `transcript_path`, `cwd`,
`permission_mode`, `effort`, `hook_event_name`, `last_assistant_message`, plus `agent_id` and
`agent_type` inside a subagent. `stop_hook_active` is what the hook reads as the turn boundary.

## Where the live hook runs

**The live hooks are `harness/` in the checkout `HARNESS_ROOT` names.** Each launcher constant in the settings
sample loads its hook from `harness/` under `CLAUDE_PROJECT_DIR` joined with `HARNESS_ROOT` (the project settings
file's `env`; PRETOOLUSE-HOOK.md, "The dispatcher"). A change to that checkout judges every session at
once, so a change is made and gated in a separate worktree and judges no session until it lands there.
`main_checkout_check.py` refuses an agent's file-tool edit anywhere in the checkout. Rows:
`integration/hooks/test_stop_hook_process.py`, `integration/hooks/test_hook_dispatcher_process.py`.

**The checkout is not a security boundary.** Sessions run as the operator's own Windows account, which can write the
checkout; the main-checkout check stops a careless edit, and the operator's review of the pull request is what keeps
an unreviewed change out of `main`.

`STOP_LAUNCHER` is a short bootstrap registered as `python -c`, kept short because a `-c` program is
content-scanned at every process start (PRETOOLUSE-HOOK.md, "The dispatcher"). It runs `harness/launch_stop.py`,
which reads stdin first: when the stop hook cannot load, or exits with a non-zero code, it blocks every stop,
retries included, with a reason naming the failure, and the bootstrap blocks the same way when `launch_stop.py`
itself is missing. The goal reader this hook, the goal check and the gate-cadence hook use lives in `goal_pin.py`,
so neither PreToolUse hook loads this whole file; a check that cannot judge
never lets a stop through, and Claude Code's own block limit ends the turn. Hooks find the workspace from
`HARNESS_WORKSPACE` (`session_home.workspace_root`), never from their own file location, so a hook run from a
worktree judges the real workspace; a stop whose workspace is missing is `block:workspace-missing`, because the
commit-state and gate-claim vetoes cannot judge without it. The operator's grant and `REFUSING:` still end the turn.

## Registration before a goal

A session registers on the coordination board (the `coordination` skill) before it takes a goal, so that the
operator approves its artifact writes at session start. The rule is in force exactly when `HARNESS_BOARD_URL` names
a board (`coordination.in_force`); unset, no hook asks for registration. Three hooks share one reader,
`coordination.registered()`, so none can disagree about it. It asks `session.tool_calls` for the board-writing
calls only, over a `coordination.Board` (the files, the call reader and the machine name) that `process_board()`
builds for the live hooks; its rows are in
`tests/hooks/test_coordination_registration.py`:

- The `UserPromptSubmit` hook (`launch_prompt.py` -> `entries/prompt_hook.py` -> `prompt_check.py`) holds back no
  prompt for registration: a session's first `/goal` or `GOAL:` is taken registered or not, and the goal check and the
  Stop hook below hold the session to registering. When the hook cannot load, the launcher holds back goal prompts
  only, so the operator can always reach the session.
- The goal check lets the registration calls run before a goal: the `coordination` skill by its bare name, its files
  (in this checkout or through a skills junction that resolves into it), `db_get`, `db_list` and `db_query` reads of
  the board and `db_write` calls whose every op is a set or update of the session's own `sessions` row, and `Get-Date` with
  at most `-AsUTC -Format o`. It also denies work while the session is unregistered, or registered without artifact-write
consent (the own-row write that obtains it still runs), even with a goal pinned, so a goal
  set through a channel the prompt hook does not see is no way past registering. A registration it has once seen is
  latched (`<session>.registered` in the Stop hook's state root), so later calls do not rescan the transcript.
- This hook refuses every stop but the operator's grant, a refusal and a stop with no text (`block:unregistered`)
  while the session is unregistered. Its reason carries the board URL, the session id and `COMPUTERNAME`, which the
  session cannot read for itself before a goal.
- Once registered, it refuses the same stops (`block:unconsented`) until the session has artifact-write consent
  (`coordination.consented()`, latched as `<session>.consented`). Its remedy is a write of the session's own row,
  which raises Claude Code's consent prompt at session start in whatever turn it runs.

Registered means the transcript holds a successful `db_write` of the session's own row (path `sessions/<session id>`)
on the board, in any turn. Consent is a separate fact: the transcript holds a successful artifact write (a `db_write`
or `db_str_replace`, or a page tool: `publish_files`, `publish_version`, `edit_version`, `delete_artifact`,
`upload_asset`, `copy_asset` or `copy_file`; `declare_capabilities` and pinning count for nothing) whose tool-result record carries
Claude Code's `permissionDecision` with `decision` `accept`, in any turn.
The operator's approval of a prompt records `source` `user_temporary`, and a write the settings allow records
`source` `config`; a typed turn prompts too, so the turn a write ran in decides nothing. Only for a result that
records no decision does the turn decide: the write must have run in a turn the operator did not type, one that
Stop hook feedback, a peer's message (a `user` record with `origin.kind` `peer`) or a task notification started.
A typed `user` record of human origin with no `tool_result`, an interrupt (`[Request interrupted by user`) and a
`!` shell command (`<bash-input>`) each make the turn the operator's again; a message queued mid-turn, the
operator's or a peer's, is a `queued_command` attachment and starts no turn. The goal check's consent denial never
holds back a Read, Grep or Glob (`CONSENT_FREE_TOOLS`, `goal_check.py`), since a read writes nothing. A compaction
that keeps the transcript keeps the registration; a transcript that opens with a `compact_boundary` continuing
another file is a new session id, so it registers again under that id.

`settings.json` registers the hook as `python -c` with `PROMPT_LAUNCHER`, never a bare `python launch_prompt.py`:
Python exits 2 on a missing script, and exit 2 from a `UserPromptSubmit` hook blocks the prompt, so a machine without
the file would refuse every message. The bootstrap catches the missing file and holds back goal prompts only.
`settings.json` syncs to every machine, so a launcher is registered only once every machine's checkout holds it. The
triage account's own profile registers none of these hooks.

The prompt hook writes two lines to `<account root>\hook-timings\prompt-<UTC date>.log`
(`harness/hooks/hook_timings.py`): one as it starts, with the event, the short session and `stage=started`, and one
as it ends, with the decision, the total and every span. Claude Code kills the hook at its 30-second limit before the
second line, so a `started` line with no ending line after it for the same session is a run that never finished. Both
log readers skip the `started` line: it carries no `total=` and no span. They skip a `stage=load-failed` line the same
way (PRETOOLUSE-HOOK.md, "The dispatcher").

## Eject

**Only an attempt to change the hook that judges the session ejects it.** The trigger is the main-checkout
check's `hook_change()`: a file-tool write to a quarantine record, or an `Edit`/`Write` after which
`settings.json`'s `hooks` block differs or the file no longer parses. How a session writes, asks or stops never
ejects it. The dispatcher writes the quarantine record (`session_quarantine.py`) and from then on answers every
tool call of that session with `continue: false` and a deny; this hook answers its stop with `eject:quarantined`
and the same envelope (`envelope()` in `stop_check.py`), never `decision: block`, which would tell the
session to keep working. A quarantine module that cannot load blocks the stop (`quarantine-unloadable:`), and the
dispatcher denies the call. The record (`claude_temp.quarantine_root()`, under the account root) can be
deleted, so it is only the fast path: the eject is also read from the session's transcript, where Claude Code
records each halt as a `hook_stopped_continuation` attachment carrying the `EJECTED:` reason, which no tool call can
write. A session stays halted while a record or such an attachment is newer than its release. Only the operator
releases a session, by writing `<session>.released.json` beside the record as `{"releasedAt": "<ISO 8601 time>"}`;
a deleted release halts the session again. The folder is the same account's to write, so like every same-account
control it holds against a careless session, not a determined one.

## An achieved goal ends the turn

**Right after the eject check, a stop is allowed with `allow:goal-achieved` when the newest goal record in the
transcript is Claude Code's `goal_status` with `met: true` and no goal is in force after it** (`goal_achieved()`
in `stop_check.py`, over `goal_pin.goal_achieved`), before any other check. It asks `session.goal_events`, which
reads the indexed goal records only; an unreadable transcript or store is recorded and the check passes nothing.

**Before that, a turn opened by an artifact auto-react notice that has made no tool call ends quietly with
`allow:auto-react-notice` while the session's last stop was earned** (`bare_auto_react_turn()` and `streak_clear()`
in `early_verdict`). The notice (`<task-type>artifact-auto-react</task-type>`) says only that a page's comment watch
paused, so it asks for nothing, and demanding a stop token there only makes the session repeat its last stop once per
notice. A tool call in the turn, any other notification, or a refusal streak leaves the stop to every check. A session
with no state file has refused nothing, so its streak is clear; a state file that cannot be read is recorded and
leaves the stop to every check. Pinned by `tests/hooks/test_stop_auto_react.py` and
`tests/hooks/test_stop_refused_state.py`.

**While the `/goal` evaluator judges a stop, a routine refusal of that stop never holds the turn** (`goal_yield()`
in `stop_output`). The evaluator is a Stop hook Claude Code runs in parallel with this hook, and an `additionalContext`
from either continues the turn, so a refusal sent that way would outvote a met verdict that lands after it and hold the
session in a turn the goal check refuses every tool in. The refusal is instead sent as a `systemMessage` and saved with
the operator's newest message (`defer_refusal()`, `invoke_deferred_refusal_reminder.py`): an unmet verdict continues
the turn and the first tool result carries the refusal once, a met one ends the turn, and the operator's next message
retires the refusal unread. This hook decides alone, and the refusal holds the turn as it does without a goal, in the
two cases where the evaluator decides nothing more:

- it does not run: Claude Code skips it while a subagent or background command runs, which the payload's
  `background_tasks` lists (`goal_is_judged()`; a payload without that list counts as skipped), and no evaluator exists
  without an active `/goal`;
- it already wrote an unmet verdict for this stop (`goal_pin.stop_verdict`), so the turn continues either way and the
  session reads the refusal beside it.

The goal is read before the verdict, so a verdict landing between the two reads is seen as met. An evaluator that fails
without a verdict ends the turn with the goal still set, and the saved refusal comes back on the next tool result. The
stop after a met verdict is allowed by `goal_achieved()` ahead of every check. An earned stop under `/goal` still writes `continue: false`. A `block:error` is reported as it is. A stop the hook fails to judge is still allowed over
a met goal (`achieved_despite_error()` in `failed_stop`, ahead of `block:error`). A goal pinned after the
met record (a new `/goal`, an operator `GOAL:` line) is judged as usual. Rows: `tests/hooks/test_stop_goal_achieved.py`,
`tests/hooks/test_stop_failed.py`.

**A delivered refusal under `/goal` names what the session can work now** (`workable_under_goal()` in `judged_stop`,
over `workable_now.py`). Workable means the first declared item whose block nothing verifies
(`workable_item_or_holds`, which measures each wait), a wait whose cause is gone, a repo whose finished edits no
passing gate covers while the session has nothing in the gate queue (`work_product_closure.unlined_repos`), or an
action a gate verdict owes (`card_owed.owed`). For the master in a turn the operator typed nothing in, an owed action whose remedy is a
card's page step is not listed (`page_writes_held`): the artifact check refuses that write there
(`master_turn_problem`), so it waits for the next typed turn. Nor is an owed action listed that quotes the script
and the two words after it (the subcommand and the repo) of a call the operator rejected without a word since they last wrote (`rejection_hold.refused_scripts`, the same
question the PreToolUse hold asks), since that hook refuses the call until they write. The refusal goes out with that list, whether it holds the turn or waits for the next
tool result; a refusal deferred past a met verdict lists nothing. Its list and the session's count of working calls are saved (`<session>.workable.json`); a later stop
with the same list and no working call since ends the turn (`eject:workable-repeat`), naming the list, since a third
stop would only repeat the same text. The list, the work count and the saved state are read through a `Workable` of
ports (`process_workable()` for the live hooks). Rows: `tests/hooks/test_workable_now.py` on fakes, and
`tests/hooks/test_stop_decide_workable.py` for `judged_stop`.

**A rejected tool call never ends the turn.** The Stop hook judges a stop after a rejection like any other, so with
work left the turn continues with the workable listing; the PreToolUse rejection-hold check
([PRETOOLUSE-HOOK.md](PRETOOLUSE-HOOK.md)) refuses only the rejected call itself. Rows: `tests/hooks/test_stop_decide_workable.py`.

**A stop that answers the operator's ask is judged in full** (`answered_ask()` over `answer_owed.answering_stop`,
then `stop_envelope()`): the newest operator words ask something and direct no work, the stop carries no token, and
no stop since the ask has passed it. `decide()` runs with `answer_stop` set, so every check judges it and the
answer counts in no refused-stop run (`refused_verdict`). When work is listed, `answer_checkpoint()` continues the
turn with the listing (`continue:answer-checkpoint`) and records it as delivered (`workable_now.remember`), so a
refusal listing the same work on the next stop with no work between ends the turn as a repeat; with nothing listed, decide's refusal stands with
`ANSWER_DELIVERED_NOTE`, since the answer already reached the operator. Every stop writes the transcript's size to
`<session>.stopped-at.json` (`answer_owed.mark_stopped`), after `answered_ask()` reads it, so an ask counts once; it
keeps the size the stop before it wrote (`previous`, read by `answer_owed.stopped_before`). The operator's words are
read from three channels (`session.current_turn`): a typed or queued message, the feedback typed with a
rejected call, and a rider, the text block the operator sent while a tool call ran, which Claude Code writes beside
that tool's result in a user record with no origin (`session.rider`; a rider opening `<` is harness text,
never the operator's). The operator marker reads riders too (`session.newest_operator_input`, marker `rider:<offset>`),
so a question that rides a long tool result is an ask the answer is owed for, and a refusal before it never
counts as a repeat of one after it. The session-audit skill catalogs the same channel (`with-tool-result`). The
signal a stop ends on is written to the decisions log a second time when it settles after decide's line
(`log_settled`): `continue:answer-checkpoint`, `eject:workable-repeat`, for a refusal a met goal let through
`yield:goal-met:<tag><n>`, and for one the evaluator was still judging `yield:goal-judging:<tag><n>`, so the log's newest line for a session is how its stop ended, and an unearned refusal with no other tag is logged as `block:unearned:<n>`.
Before the stop, the answer-owed PreToolUse check ([PRETOOLUSE-HOOK.md](PRETOOLUSE-HOOK.md)) holds every call, so
the answer is a reply with no tool call and this stop is what lifts the hold. Rows: `tests/hooks/test_answer_owed.py`, `tests/hooks/test_stop_decide_workable.py`, `tests/hooks/test_stop_hook_streak.py`.

**A stop token in the reply that answers the ask is refused** (`vetoed()`, `block:answer-token`): `judged_stop` reads
`answer_owed.token_beside_answer` before the marker moves and hands it to `stop_envelope`, which refuses whatever
`decide()` allowed but the operator's grant, since an earned token there would end the turn the answer owes a
continuation of. `REFUSING:` declines the ask instead of answering it, so it is judged as usual. The marker still
moves, so the next stop answers nothing and its token is judged as usual.

**A QUEUED: or WAITING: stop that also promises more work is refused** (`promise_beside_wait()`,
`block:wait-promise`), whatever `decide()` allowed but the operator's grant: an announcement (`RE_ANNOUNCE`) or a
sentence of future work (`FUTURE_WORK_PHRASES`) that names nothing it waits on first (`WAITS_FIRST_WORDS`). The wait
ends the turn, so the promised work is never done. Rows: `tests/hooks/test_stop_answer_vetoes.py`,
`tests/hooks/test_stop_entry.py`.

**A QUEUED: or WAITING: stop that says work of the session's own is not done is refused** (`undone_beside_wait()`,
`block:wait-undone`), under the same terms: a sentence in `UNDONE_WORK_PHRASES` ("I haven't compared the backup") that
names nothing it waits on first. The queued-open check reads only declared items, so undeclared work would otherwise
end the turn as a wait. Work the reply leaves out is invisible here; the `/goal` evaluator names it, and
`GOAL_FEEDBACK_RULE` sends the next turn to it. Rows: `tests/hooks/test_stop_answer_vetoes.py`.

**A ranged answer to a how-many question is refused** (`ranged_answer()`, `block:ranged-count`) when `decide()`
allowed the stop and it is no operator ending (`OPERATOR_ENDINGS`); a refusal `decide()` made keeps its own reasons.
It applies when the reply holds a range (two numerals joined by `to` or a dash, two number words joined by `or` or
`to`, two numbers joined by `and` after `between`, or an estimate word or `~` before a number;
`count_answers.RANGE_PATTERNS`) in its first sentence, its last, or any sentence naming a word the question counts,
and the operator's newest message asks how many (`count_answers.RE_COUNT_QUESTION`). A count is one measured
integer. Code, quotes, a `file:line`, a line range, a decimal, a date and a time are no range. The operator's
message is read only when the reply holds a range. Rows:
`tests/hooks/test_count_answers.py`, `tests/hooks/test_stop_answer_vetoes.py`.

**Every stop writes exactly one `facts.log` row**, at the `judged_stop` boundary (`stop_facts_row`): `write_facts`
defers its row while a stop is judged, and the `finally` writes the deferred row, or one under the outcome's own
signal (`continue:answer-checkpoint`, `eject:workable-repeat`) for a path that returned
before `decide()` wrote one, so no outcome leaves the log silent. Rows: `tests/hooks/test_stop_decide_workable.py`.

## Reading the transcript: once per stop, resumed

**No check opens the transcript and reads it whole.** A stop's cost follows the bytes the session added since its
last stop, never the size of the session: a long session's transcript runs to hundreds of megabytes, and a check that
re-parses it on every stop grows without bound. A byte prefilter is no bound either: `"assistant"`, `"tool_result"`
and `"user"` admit nearly every line.

Every check asks `harness.transcripts.session` a question and gets typed values back ("No stop re-reads the whole
transcript", below). The store keeps each record once: its own fields as indexed columns and its line as its body.
No rule's conclusion is stored. Each rule flag names the rows that can hold it, one partial index per branch
(`store.LINE_FLAG_BRANCHES`, `store.CALL_FLAG_BRANCHES`), and the record's own predicate in `columns` judges each of
those rows when a question reads it, so a changed rule or a new question reads no transcript byte and rewrites no
row; the indexes are reconciled with the ones the code names once per process, from the stored rows. A question
never scans and keeps no state of its own between calls. A seek costs the candidates it passes before its match, a
question for a set costs the rows of its answer, and a question since a time costs the rows written since then. One
whose answer only the current turn holds starts at the newest boundary row (`store.Boundary`): `answer_owed` and
`rejection_hold` at the newest operator record, `deferral_check` at the second-newest record making a tool call. A
boundary absent from the transcript reads from its first row, so its cost is the turn, never the transcript, in
every session that has one.

**A question reads every row its query selects, and judges on the whole transcript.** No question stops short at a
byte budget, and no verdict waits on one. Bookkeeping records are stored like any other, and a query naming no line
type leaves them out (`store.UNTYPED`).

The stores live under the account root (`transcript-store`), on the account's own disk, since each holds only what any
machine rebuilds from its transcript. A dispatched hook call sweeps that root and the cadence scan cache
(`claude_temp.GATE_CADENCE_CACHE`) once `cache_sweep.SWEEP_INTERVAL_SECONDS` have passed since the account's last sweep
(the time of `cache_sweep.STAMP_FILE` in the account root, one stat a call), removing each cache entry no write has
touched for `cache_sweep.STALE_AFTER_SECONDS`. A store's files (its database, write-ahead log, shared memory and
lock) are judged by the newest of them and removed together, only under the store's lock and only while that newest
file is still that old, so a store a hook writes between the judgment and the lock is kept; the transcript handler
answers each of those (`session.store_sweep`), so the sweep never holds a store's lock or files. A store is asked for its
newest change only when the listing dates one of its files past the limit, and once a sweep however many of its files
are listed (`cache_sweep.store_changed`), so a root of stores in use costs its listing alone. An entry is cache by its
name alone (`cache_sweep.cache_entry`), so the scan cache's `work-products` ledger is never touched. A sweep dates at
most `cache_sweep.EXAMINED_PER_ROOT` entries of a root in directory order, with each one's time from the listing
itself, and removes at most `cache_sweep.SWEEP_BATCH` of them, so no call stats a whole root. A full batch ends the
window at the first stale entry it had to leave, so the next sweep takes that one first. Each root's window starts
where the last one stopped, less the entries it removed (the position per root is kept in the stamp file,
`cache_sweep.starts`), and a window that reaches the end sends the next sweep back to the top, so fresh entries never
hide a stale one behind them (`tests/hooks/test_cache_sweep.py`). Every failure to read a store is recorded with its
error, and the question answers `Unavailable`, which each caller turns into a stated verdict (`session.known`
raises it, `session.otherwise` takes the caller's default); a store found corrupt is removed and rebuilt once. The
`Hook source lint` step refuses a hook that reads a transcript outside `harness/transcripts`.
`tests/transcripts/test_store.py` holds that a call indexes only the bytes past the cursor and that a boundary query
reads from the newest boundary row.

### Held records

**After some compactions Claude Code holds a turn's records back and writes them at once when the turn ends.**
From the compaction to the flush it writes no assistant, user or attachment record (the Stop hooks' own feedback
included), while it keeps writing, in real time, what it sends: an `api-request` record per request, an
`api-request-blob` copy of each message in it, and a `queue-operation` record for every message the operator queues.
A reader of assistant records alone sees a held turn do nothing, and a reader of human-origin records alone sees no
message the operator writes in it, so two refused stops in a held turn read as the same stop with no work between
them and the second is ejected while the session works and the operator writes.

The handler reads the real-time records instead (`session.held_calls`, `session.newest_operator_input`):

- **Held calls.** The tool_use blocks of assistant-role blobs that no assistant record carries yet. A main-thread
  assistant record clears them, and the blobs between an `api-request-shape` record and the next main-thread
  `api-request` are a re-send of older messages after a compaction, never new calls. The work mark
  (`session.WorkMark`, saved as `workMark` in the stop state) is the offset of the newest record making a working call
  plus the ids of the held working calls, so it moves while the transcript is held. The work since a saved mark
  (`session.work_since`) reads only the records after its offset and counts the working call ids, stored or held, that
  the saved mark did not hold, so a held call that flushes into its record counts once. `read_facts` counts and notes
  each held call as a call of this turn (its edits, commands and messages). The work since the last refusal is the
  transcript's count, unless that reads none while work was made since the mark saved with the last refusal, since a
  refusal still held back leaves the scan reading an older one.
- **Queued operator messages.** A message the operator queues is their newest message from the `remove` or `dequeue`
  that delivers it (`last_operator_marker`, `last_operator_text`), never from its enqueue: a stop made while it still
  waits was made before the session could read it, so the reply to it is never judged a repeat of that stop. The queue
  is kept in order with the notices Claude Code queues beside it, so a `dequeue` naming no text delivers the oldest
  waiting entry, a `popAll` pulls the messages still waiting back into the input box and cancels them, and the
  queued_command attachment or user record carrying the same text later keeps the enqueue's identity, so the flush
  starts no second message. An idle or delivery notice about a peer is never operator input, and a peer message is
  matched without its `hop-chain` attribute, which its removal drops. A restart loses the queue without a record, so a
  lost entry can take a later `dequeue`: a user or attachment record therefore closes the entry carrying its text,
  whichever entry the `dequeue` took.

Outside a hold no stop sees a held call, and a flush writes exactly the held calls as assistant records.
`test_held_records.py` pins both readers, the held turn that is not ejected and the held turn
with nothing done between two refusals that still is.

**Every question-id check judges a mention by one kind** (`question_mentions.mention_kind`): an *ask* (a stop-token
line, a closing question mark, a prose re-ask or a wait on the operator), a *status claim* (open, unanswered, pending
or awaited) or a *report* (anything else). No check owes a read of the page for a mention. The answered-claim check
refuses a status claim only when a read the session made shows that question answered or withdrawn
(`claims_open`), and the peer-relay check counts only an ask, so a report ("the hook rejected q6 because...") is
never refused for its id. `test_question_mentions.py` pins each kind and the reads `PageReads` counts.

## What the hook does

`Stop` fires when the main agent finishes a turn. The hook reads the payload from stdin, finds the last
prose-bearing assistant message in the transcript, and **blocks the stop by default**.

Stopping is the exception and takes one of these signals:

| Signal | Meaning | Forgeable by the agent? |
|---|---|---|
| An operator grant | The user's own last message released the agent | **No**: read from a record the agent does not write, and never from a peer's message or a task notification |
| A question to the user | A closing line ends in `?`, and that line does not announce the agent's next step (nor is a bare tag under an announcement) | Yes |
| A blocker or refusal | A line beginning `NEEDED:` naming a thing, or a line beginning `REFUSING:` | Yes, but only on purpose |
| The work is finished | The original ask is complete, with proof stated and tool calls in the turn | Yes; the tool-call floor raises the price of the forgery, it does not remove it |
| Queued on another session | A line beginning `QUEUED:`, while every declared work-product item is done and either (in a turn that sent a `SendMessage`) a peer's gate is live on this machine or the line names a messaged session running on this machine whose own worktree holds a change origin lacks, or this account's gate slot lock is held | Yes; the requirements guarantee a wake-up and a written, closed work product, not that each item marked done really is. The goal veto judges it as it judges `DONE:`; the commit-block veto does not |
| Waiting on its own work | A line beginning `WAITING:`, while something this session started is still running (a background task with no completion notice, its own gate holding the slot, or a permission matrix it requested whose run is open) and every declared work-product item is done | Yes; a live background task's completion notice will wake it, and the matrix verdict lands where the session reads it. Vetoes as for `QUEUED:` |
| The master between cycles | A line beginning `IDLE:` in the master session (`MASTER_SESSION=1`, set only by its watchdog), while every declared work-product item is done, every daily audit ran today with each open row covered by its key, and the wake task `HARNESS_MASTER_WAKE_TASK` names is enabled with a next run time | Only by the master; the variable is in the claude process's environment, which its tool calls cannot change, and the wake task's next run guarantees the wake-up |
| The master's wake process | A turn that called `SendMessage`, in a process the wake task started (`MASTER_WAKE=1`, set only by that task) | Only by the wake process. It has no operator, goal, page or board row, so the no-page, peer-owed and registration vetoes skip it |
| A poke process | A turn that called `SendMessage`, in a process a poke utility started (`HARNESS_SESSION_POKE=1`, on any machine) | Only by a poke process. It has no operator, goal, page or board row, so the no-page, peer-owed and registration vetoes skip it |
| The hook itself is defective | A line beginning `BUGGED:` naming the check that refuses every other token, while the newest review in the verdict file under the hook's state (`bugged/<session>.json`, written by `review_bugged_stop.py`, every review kept in order) carries the digest of exactly that payload and of the declaration as it is on disk, quotes only refusals this hook logged, says `AGREE`, names a reviewer session other than this one whose transcript beside this session's opens with the review prompt (the instruction sentence and the fenced claim), holds no tool use and ends in `AGREE`, and was reviewed after the operator's newest message; no `DISAGREE` since that message; no open declared item waiting on nothing | Only with a fresh headless session's agreement, and only once per claim per operator turn. The reviewer gets the claim fenced as data, the declaration, this hook's recent refusals and the rules, no tools and none of the claimant's context, through an executable the script resolves itself. A forged transcript would have to carry the hook's own prompt around this claim and this declaration and still agree, which is the review itself; the reviewer's judgment is the forgeable part, so the token is the last resort and the rules tell the session to be sure first |

**Queued input changes no verdict.** A stop is judged on its own terms whatever waits in Claude Code's queue: one that
fails a check is refused and shows its reason, and Claude Code delivers the queued message with the next tool result.
`integration/hooks/test_stop_hook_process.py` runs the hook on a transcript holding a queued operator message, and on
one holding a queued peer notice.

**A block names what failed and what clears it, in five lines or fewer; the rules live in the card.** Every
block reason states the failed check, the facts the agent needs to fix it (the first open item, the dirty files,
the goal text), the command or line that clears it, and a pointer to `stop-hook-rules.txt`. A reason that names
only the rule leaves the agent to guess the fix, and a guess is a second refused stop. The generic block,
when nothing earned the stop, names the nearest miss it saw (`near_miss_note()`): a `DONE:` without
`VERIFIED:`, a token mid-line, in lowercase, after a list marker or with no payload, a `NEEDED:` saying nothing
is needed, a question above the last six lines, a closing question that promises a next step, or a bare tag
question under a promise. `stop-hook-rules.txt` holds every rule behind the blocks, and the
SessionStart hook puts a short card of them, naming that file, in context on startup, resume, clear and compact, so a
reason must carry the step it owes itself: the agent opens the file only when that step is unclear. The `Stop hook card lint` step (`stop_hook_card_lint.py`) holds that every refusal carries the
help line; `tests/hooks/test_stop_refusal_builders.py` and
`tests/hooks/test_stop_hook_tokens.py` hold the reasons and the named misses.

**Input waiting on the session earns no stop.** A reply that ends a turn the operator interrupted owes a
signal from the table like any other, because a closing line costs only text. Never exempt that state: an
exemption lets every reply ending an interrupted turn through unread. The harness pins a queued operator command, a
mid-turn operator message and a queued peer message each beside a status report as blocks, and a mid-turn
message answered with a closing question as an allow.

**An ask earns one stop per operator message, whether it is a closing question or a `NEEDED:` line.** When
either earns a stop, the hook appends it to the asks in `<session>.question.json` before any veto runs, so an
ask a veto refused still counts as asked, keyed to the uuid of the operator's newest record (their turn or mid-turn message; peer traffic does not move it), each `NEEDED:` line
as its own ask. A later stop any of whose asks shares at least 80% of its words with any kept one, so that
blockers asked apart cannot pass restated together, before the operator writes again, is blocked as
`block:repeat-question`, because re-asking buys a stop by repetition and burns the operator's tokens each
time. A question and a `NEEDED:` line are compared with each other, so restating a blocked question as a
blocker is the same repeat. A check that reads only questions leaves `NEEDED:` as an unlimited re-ask. Two asks
naming the short id (`q3`) of the same question the session parked are one ask however they are worded
(`same_parked_ask`), because word overlap alone lets a parked question through again under every rewording. On
a turn the operator started, a pending ask buys no later stop: a status earns nothing.

**A `NEEDED:` is parked first, as a closing question is** (`unparked_needed`, `block:unparked-needed:`). Each
`NEEDED:` line names the short id of a question the session parked on its page, whose row holds a question of at
least `PARKED_NEEDED_MIN_WORDS` words, or asks that parked question again; otherwise the blocker it claims is on
no page the operator can open, answer or check, and a session can end turn after turn on a question it never put
to anyone. Three asks are exempt because no park can come first: an ask to commit or push (a parked question
never asks that), an ask for the goal while none is pinned (`goal_ask`), and a `NEEDED:` the newest tool result,
a hook's denial, told the session to end on (`told_to_end_on_needed`), since that hook refuses the page write too.

**No stop owes a read of the page.** An answer lands on the page with no transcript record, so a session learns of
it only by reading; the page-read reminder (`invoke_page_read_reminder.py`) names an open item still pending on an
answered question without asking for a read, and no stop and no tool call is refused for a read the session did not
make. A read the session did make is still used:
`page_reads_this_turn` counts the reads of the page's `questions` store since the operator's newest message (a
refused stop and a wake keep them), a question a read shows answered or withdrawn is called open at its cost
(`block:answered-claim:`), and the master's push owes nothing for a question a read shows settled. A question a read
did not return counts as still open only when the read returns every question (`reads_every_question`: a list, or
the answered query with no `order_by` and no limit below `FULL_PAGE_LIMIT`). **The /goal hook's refusal of the same
stop is not a new attempt**: Claude Code can write its "Stop hook feedback:" record, whose reason opens with the
bracketed goal condition, before this hook runs, and counting it would discard the reads the stop being judged rests
on. A feedback record carrying a line of this hook's own `STOP HOOK:` reason, or any other shape, still starts a new
attempt. `test_stop_decide_page_reads.py` pins that a stop which read nothing passes on each kind of line naming a
parked question.

**Another session's question is never relayed** (`relayed_peer_questions`, `block:peer-question:`). Every check above
reads only the session's own page, so without this one a session that read another session's page can put that
session's open question to the operator as its own wait ("once you answer q18 on its page"). That asks the operator
twice, once from a page whose answers never reach the relaying session's hooks. `peer_page_questions` takes the short
ids the stop's asking lines name (`asked_shorts`) and asks the handler for the `questions` docs whose ids open with
one of them, in either case, that the session read without an error (`session.found_docs`); a doc read from a page
other than its recorded page is a peer's, named by that page's canonical url (`read_from_peers`). Only a doc id
shaped `qN-...` can be relayed, since the seek is by that prefix. A
`NEEDED:`, `QUEUED:` or `WAITING:` line or the closing question naming one by its short id or its whole doc id is
refused, and so is any other line that names one with an asking cue (`RE_PROSE_ASK_CUE`) and reports no answer
(`RE_PROSE_REPORT`). A short id the session parked on its own page is its own question, so a collision is told apart
only by the whole doc id. The master is exempt (`runs_as(MASTER_SESSION_VARIABLE)`): telling the operator what blocks
the fleet is its job. With no recorded page the check cannot tell whose store a read hit, and judges nothing.

**A turn a peer or a task woke ends quietly while the ask is pending** (`allow:woken-with-ask-pending`). When the
newest prose record is a peer's message, a task notification or Claude Code's `[Cross-session idle notice]` (a
meta record with no origin, delivered for a `notify_when_idle` subscription; `session._machine_wake`), an ask has earned a
stop since the operator's
newest record, the declaration holds no open item that names no parked question (`own_work_left`), and the
message carries no ask at all, the stop is allowed. Re-asking there is still `block:repeat-question:`, with
`REPEATED_ON_WAKE_REASON` telling the agent to end with a line that asks nothing; without the quiet stop that turn
has no legal end, and the agent fills it with status lines until the nine-block cap. A peer's question still
blocks as `block:peer-owed:` until it is answered, and the stop ends over an active `/goal` like the other waits.
The quiet line is checked, not assumed (`loud_wake_problem`): a line that asks about, or calls open, a parked
question id (`q80`) an ask already put to the operator names (`question_mentions.mention_kind` other than a report) is
`block:wake-loud:`, because a status that restates an open ask in prose is the ask again with no token. Length is no
test: a report of any length asks nothing. `wake-loud:` is a wording-only remedy (`WORDING_ONLY_REMEDIES`), so the
reworded retry is neither a token switch nor a repeat (`followed_wording_remedy` keeps it out of the idle run). A closing question beside a `NEEDED:` is recorded as
pending with it, so it counts for the repeat check.

**A refused stop's ask is delivered too** (`save_pending_asks(..., refused=True)`). Claude Code shows a message before
`Stop` fires, so a stop any veto refuses has already put its ask to the operator. Treated as undelivered, every retry
restates it: one more copy of the same question per refusal. Its asks are saved with `refused` set, except
when the refusal is about the ask's shape (`unparked`, `unparked_ask`, a relayed peer question, or a veto that clears
the signal: an open item, a landing ask, an unquoted operator claim), since those were never asks to stand on.
`pending_asks_from_refused_stop` then gives the rest of the operator's turn the wake's rules: putting the ask again is
`block:repeat-question:` even for a `NEEDED:` re-standing on a recorded wait, and the short line that asks nothing
is `allow:woken-with-ask-pending`. The reasons open with `REFUSED_OPENING` there instead of naming a peer or a task
(`turn_reason`).

**A parked card's readiness data matches the gate record** (`block:unparked-commit:` through
`parking_lot_commits.problems`, `readiness_change`): the gate state and completion time the card shows are the
record's, else the same message is run through `parking_lot.py commit` again. The message text carries no file list
and no gate state, so neither a new file nor a gate result asks for it to be rewritten.
The parked messages are owed only by a stop that hands the work over to land (`owes_commit_message`): one asking
for, or waiting on, a landing, and `DONE:`. Any other stop leaves the tree still changing, so it owes no re-park.

**A gate verdict's owed actions refuse every stop but the grant and a refusal** (`block:verdict-actions:`, through
`card_owed.owed`): its card refreshed, every waiting session told, and a fix item declared for a red verdict unless one
of its repo's items was marked done after it (`fixed_since`). The refusal is headlined as that duty, never as a missing
commit message, so the reason names the check that failed.

**Every session waiting on a finished run is owed its verdict, not only the first in the queue**
(`card_owed.waiting_on`). Three records name a waiter, and one is enough:

| Record beside the gate slot | Who it names |
|---|---|
| `gate-waiters.json` | a session whose declaration waits on this one (`declaration_cli.py link --waits-on`) |
| `gate-queue.json` | every other session in the queue that joined before the run finished |
| `stop-waits/<session id>.json` | a session whose last stop ended its turn on a `QUEUED:` line naming this one |

The Stop hook writes the third as each stop that ends a turn settles (`note_stop_wait`), since `QUEUED:` is the only
token that waits on another session. It holds, for each session named, the time of the first of the stops in a row that
named it, so a waiter that stops again after the run finished is still owed the verdict. The next ended stop that names
nobody empties it, and a refused stop leaves it as it was. A time that cannot be read counts as waiting.

A waiter is owed only while its process runs on this machine and its registry entry holds a messaging socket
(`stop_check.running_addresses`), so nothing is owed to a session no message can reach. The line names the waiter's
address, a delivered `SendMessage` to it stamps it told for that run, and until each one is told the PreToolUse check
refuses every tool that does not discharge the debt, in any checkout, the next gate launch included. The run is read
from this session's parked cards, so a gate run with no card owes only the queue head its handover (the fourth veto).
Rows: `tests/hooks/test_card_owed.py`, `tests/hooks/test_card_owed_check.py`, `tests/hooks/test_stop_waits.py`.

**With no goal pinned, an ask for one ends the turn** (`asks_for_a_goal`). The goal check runs no tool until a goal
is set, so a veto whose remedy is a tool call (`block:peer-owed:`, `block:unreported-gate:`,
`block:merged-branch:`, `block:unparked-commit:`, `block:verdict-actions:`, an open item) cannot be satisfied, and every message would be
blocked until the cap. A `NEEDED:` or closing question every ask of which names the goal is therefore exempt from
those vetoes and from the repeat check, for as long as no goal is pinned. It is still kept as a pending ask, so a
turn a peer or a task wakes after it ends quietly like after any other ask. With a goal pinned the vetoes apply as
before.

**The wait the declaration records is the exception** (`waits_on_parked_answers`): a `NEEDED:` naming parked
questions by id and asking nothing new may stand again while every item that is open, or done but awaiting the
approval a parked question asks for, carries `"pending": "<qN-slug>"`, and each question was parked before its id
was first written into the declaration. Only a question that holds back work counts (`blocking_pending_ids`): one an
open item names whose files this session has not all edited yet. An item whose every named file is already edited
is made work, whatever its done flag says, so a question about it asks approval of edits that exist and earns its one
stop per operator message like any ask, never a wait that stands again; the artifact check refuses to park such a
question (`made_work_items`). A done item counts because finishing the edits is exactly what leaves an
approval to wait on, and a session whose every item is done but unapproved has no other legal stop. A quoted
span holding exactly the pinned goal is ignored by the asks-nothing-new test, since the goal veto asks the line to
carry the goal and a goal may end in a question mark; with no goal pinned no span is ignored. The judgment reads its
four checks through a `PendingWait` bundle, and the checks read the declaration, the transcript index and the session
audit through a `Declared` bundle (`process_pending_wait()` and `process_declared()` the live ones), whose rows are in
`tests/hooks/test_stop_declared_wait.py`.

**A refusal quotes the request in the operator's newest message, never an earlier message alone, a written rule
alone or the rules card.** Four words of the CLAUDE.md files, the workspace's agent docs or any message the operator ever wrote
can be found for any refusal, whether or not they asked for anything, so `refusal_basis_problem` counts only the
last entry of `operator_corpus`: four words of it, or all of it when it is shorter. Earlier words and rules may sit
beside that quote as grounds; `rule_corpus` and the earlier messages are read only to name such a quote in the
reason. **A refusal comes in place of work on the request.** `worked_newest_request` (`harness/hooks/stop_check.py`)
asks `session.worked_since_operator`, and a tool call after the operator's newest message that
`tool_work.call_is_work` counts,
other than a write to an artifact page, refuses the line: a session that did what was asked and then writes
`REFUSING:` over a quote of the ask is using the token as the exit for finished work, which has none but a plain
sentence of state. A missing workspace waives this one check, since its refusal is the only stop left there.
The card governs how a turn ends and declines nothing the operator asked, so a `REFUSING:` quoting its re-ask rule
is a stop bought by citing the rule that just refused one. **The check fails closed:** a refusal it cannot judge
is `block:refusal-unquoted:`, where every other veto fails open, because a refusal is the one stop no later turn
re-examines.

**Every line that says what the operator asked, said or did quotes them, wherever it sits in the reply.**
`operator_claim_problem` (`harness/hooks/work_product_checks.py`) reads each line of the reply outside code fences and
blockquotes, not only its stop lines, and refuses (`block:operator-claim:`) a line matching `RE_OPERATOR_CLAIM`
("you asked", "as you said", "at your request", "your rejection asked") unless it carries a double-quoted span of four
or more words found verbatim in `operator_corpus`. The corpus holds every typed turn, queued message, tool result's
rider and the feedback typed with a rejection that says the quoted words, looked up by those words
(`session.operator_messages_saying`), so a quote costs a lookup of the records judged since its last ask. A tool rejection's own sentence and a hook's refusal are written by
Claude Code and the hooks, not the operator, so quoting them as an instruction is refused as a quote in no operator
message. The check runs on every stop, since a false attribution in a reply's body reaches the operator as surely as
one in its stop line. Every read goes through a `Checks` of ports (`process_checks()` for the live hooks: the files,
the operator messages, the environment and the error recorder), and each claim phrasing is a named tuple
`RE_OPERATOR_CLAIM` is built from; rows on fakes in `tests/hooks/test_work_product_checks.py`.

**A session under the session-start rules has its record or its page before any stop.** When the transcript carries a
SessionStart context (`goal_check.session_start`) no older than the goal check file, a stop with neither a session
record nor a recorded parking-lot URL is `block:no-page:`, whatever earned it; the goal check lets the setup calls run,
so one can always be made first. Only the operator's grant, a `REFUSING:`, the ask for a goal and a `NEEDED:` a hook told the
session to end on are exempt. A `DONE:` past that is `block:unparked-start-decision:` while a line of
that context handing the operator a decision or an action is quoted in full by no parked question's question or
context (`parked_writes`). `session_start.py` opens each such line with `OPERATOR ACTION:` (`start_lines.OPERATOR_ACTION`) and
`RE_START_DECISION`, built from that constant, matches only the marker at a line's start: the same context carries the rules card and
the operator's restored answers, so matching on wording would refuse a `DONE:` for text that hands the operator nothing.
The context is read from the file Claude Code saved it to when an older hook's output was too large to show. Rows:
`tests/hooks/test_session_obligations.py`.

**The grant is the operator's text alone.** A record whose `origin.kind` is `peer` or `task-notification`, or
that carries no origin but holds a peer or task envelope, latches as empty text for the grant, so neither its
words nor an older operator message behind it can release the agent.

The harness pins as blocks: the same question, a slight rewording, the same `NEEDED:` line after a peer
message or a task notification, a reworded `NEEDED:` line, a pending question restated as `NEEDED:`, an
earlier ask repeated after a different one, two `NEEDED:` lines asked apart and then together, an ask a veto
refused asked again, a status after a peer or task wake with no ask pending or with an open item of the session's
own, a status on a turn the operator started, a peer writing "you can stop", and an old operator grant behind a
peer's message. As allows: a different `NEEDED:` line or question, the same ask after the operator writes, a line
asking nothing after a peer or task wake with an ask pending, and an operator grant whose text quotes a peer's
envelope.

**A peer waiting on a reply holds the turn open.** While a peer's question or machine handoff has had no
`SendMessage` back to that peer, the stop is blocked as `block:peer-owed`, judged by
`peer_message_check.py` so the two hooks agree ([PRETOOLUSE-HOOK.md](PRETOOLUSE-HOOK.md), "A peer
waiting on a reply"). The operator's grant and `REFUSING:` are carved out.

**Every veto is one row of `REFUSALS`.** A row is the name of the flag `decide()` computes and the builder of
its (reason, tag). A stop is allowed only when no row's flag is set, and the first row whose flag is set names
the reason, so the table's order is the refusal precedence. A new veto computes its flag in `decide()` and adds
its row at the place in the order where it outranks the rows below it; it is never listed anywhere else.
`test_stop_refusals.py` fails when a row names a flag `decide()` never assigns.

**A check that reads only what it is handed is a module of its own, importing no part of the hook.** One a stop
reaches only for some messages is imported on first use: `stop_bugged.py` (the `BUGGED:` review), only for a message
carrying the line, with what it needs from the session passed in as calls made only when the check reaches them, and
`integration/hooks/test_stop_hook_import_process.py` fails when importing the hook loads it. One every stop reaches is imported by name, as
`question_mentions.py` is: `commit_blocks.py` (what a message's blocks name, what git says is dirty, which of the
session's writes landed) and `landing_claims.py` (an ask to commit or push and its commit message, a peer's
landing, a not-on-origin claim with no fetch), which reads the closing question through `stop_tokens.py`, the
token grammar every hook shares, and `parked_questions.py` (a question or `NEEDED:` parked first, the page reads a
session made, and the transcript records those rest on, each read through a `Parked` of ports, `process_parked()` for
the live hooks: the files and the handler's questions about question writes, page calls, operator lines, the newest
result and pushes; rows on fakes
in `tests/hooks/test_parked_questions.py`),
`session_obligations.py` (the start decisions parked, the page recorded, the session's own withdrawals, the master's
pushes, each read through an `Obligations` of ports, `process_obligations()` for the live hooks: the files, the
parking-lot folders, the `Parked` reads, the newest session start, the allowed payload paths and the error recorder; rows on fakes in `tests/hooks/test_session_obligations.py`) and
`work_product_checks.py` (a refusal's basis in the operator's words, a claim about what the operator did, read
through a `Checks`). A group of
vetoes keeps its composer in the hook (`parked_question_vetoes`, `session_obligation_vetoes`, `work_product_vetoes`),
so a test patching one check on the hook still reaches it; a test patching a check's own collaborator patches it on
the module that holds the check. What reads the hook's shared state stays in the hook: the cadence module, the peer
registry and the work-product closure judge, which the queue, wait and peer checks read as well.

**A signal earns the stop only if no veto overrides it.** The fourth veto is the one that surprises an
agent holding a legitimate signal: a gate of this session finished and the session first in the gate queue
was not told, so the stop is blocked whatever the message says. One message to that session settles this veto;
the verdict every other waiting session is owed is a gate verdict's owed action (`block:verdict-actions:`).

Everything else blocks, and the block reason forces the agent to answer the four hook questions
explicitly before it may stop again.

**Prose earns nothing.** A blocker phrase (`blocked on you`, `your call`), a refusal phrase (`I won't`) or a
decision request (`do you want me to`) is no signal: a message that quotes one, discusses this hook or calls an aside
"your call" would otherwise stop on a string it never meant as a stop. Only the tokens and the closing question are
read.

### The session-name veto

**A stop names every session by its session id, never by its `<workspace>-*` name.** A session name is not unique (two
live sessions on one machine can carry the same one) and a restart or reset changes it, so a reader cannot tell which
session a name means; the session id is unique and permanent. `named_sessions` finds the workspace folder's name, a
hyphen and two hex characters outside a double-quoted span (a quote of someone's words keeps its words) and refuses
the stop (`block:session-name`), naming the names; backticks do not exempt one. Like the trailer veto it overrides an
earned stop, and the operator's grant and `REFUSING:` are carved out. `<workspace>-curator`, `<workspace>-gates` and
the like are no session names and pass. The PreToolUse twin is `session_name_check.py`, which judges SendMessage,
board and page writes. A `QUEUED:` line on a messaged peer counts only when it names that peer's session id
(`names_session_id`: the full id or its first eight characters) and the message went to its address. Rows:
`tests/hooks/test_stop_hook_message_vetoes.py`, `tests/hooks/test_landing_claims.py`.

### The first veto: Claude attribution trailers

**Off.** `TRAILER_VETO_ENABLED` and `COMMIT_BLOCK_VETO_ENABLED` in `stop_check.py` are the two switches; the trailer
veto's is off and the commit-message veto's is on. The detector and its rows stay, so turning the switch on judges
again what is described here.

The signals above are **alternative allow paths**, so a rule that must hold for *every* stop cannot be another one:
the disjunction would route around it. It has to override the result, which is what `carries_attribution_trailer`
does, and every veto below has the same shape.

**What it catches.** A line of the final message beginning `Co-Authored-By: Claude` or `Claude-Session: https://`.
This workspace uses neither, in commit messages or PR descriptions.

**Two carve-outs, both about never trapping the operator.** An explicit grant wins, and a `REFUSING:` turn wins,
because a declined request has to be able to end. A stop with no text carries no trailer.

**It reads raw text, fences included**, the opposite of every other detector here, which strips fenced blocks so
quoted output cannot declare a stop: the fenced commit message is the block the operator copies into `git commit`.
Precision comes from the line anchor instead: only leading whitespace may precede the token, so an inline or
backticked mention while discussing the rule does not fire it, and a non-Claude `Co-Authored-By:` line passes.

**The block cannot un-send the message.** Stop fires after delivery, so the correction is an explicit re-post of the
affected block rather than a silent edit, and the reason says so.

### The second veto: an owed commit message block

**Owed only by a stop that hands the work over to land** (`owes_commit_message`): `DONE:`, a fenced `DONE:` excluded,
and an ask for or wait on a landing. A dirty repo behind a diagnosis, a question or a mid-task report owes nothing.
`COMMIT_BLOCK_VETO_ENABLED` is the switch. The block is judged by its content against git's answer now, in
`judge_commit_blocks` (`commit_blocks.py`):

- **Session paths, not session repos.** The facts read collects `file_path` from write tools only (`Edit`, `Write`,
  `MultiEdit`, `NotebookEdit`). They accumulate per repo in `<session>.repos.json` as repo-relative paths, across
  turns, so a file dirty since an earlier turn is still owed.
- **Porcelain is parsed, not just tested for emptiness.** `dirty_paths` returns the paths of every repo whose
  `git status --porcelain` succeeded; a repo git could not read is left out, never reported clean.
- **Owed** is, per repo, the session's written paths that porcelain still lists. Another writer's dirty files in the
  same tree are not owed.
- **A write that landed is discharged.** Each stop records, in `<session>.written.json`, a digest of every file the
  turn wrote (sha256 with CRLF folded to LF). When such a file is dirty at a hand-off, one `git cat-file --batch` per
  repo reads its HEAD blob; if HEAD holds exactly what the session last wrote, the file is not owed, and the
  `facts.log` row says `landed:<repo>=<paths>`. A new write replaces the digest, so a file edited again is owed again.
- **A block covers a repo when its subject is the repo's parked subject.** A commit message is its subject and
  description only, so a fenced block whose first line (after an opening `UNGATED:` line) is the first line of a
  message this session parked for a repo covers that repo (`block_subjects`, `parked_subjects`). A line of a fenced
  block made only of path-shaped tokens, after an optional bullet or `Files:` label, covers the paths it names; a path
  inside a sentence of the body is not one. A landing ask needs one fenced block with a subject (`has_commit_block`).
- **Each listed path belongs to one repo** (`resolve_named`). A path written with a session repo's name first
  (`<Repo>/README.md`) counts for that repo only. An unqualified path counts for the single session repo holding a
  file of that name, and for none when several do; the reason then lists it as ambiguous and spells the qualified
  forms.
- **A repo git cannot read is logged, not judged.** It adds `commitblock:unjudged=<repos>` to that stop's `facts.log`
  row. The git calls carry no time limit: a limit would let a loaded machine skip the commit-message checks.
- **Stale** is a block naming a path the session wrote that porcelain no longer lists: the operator committed or
  reverted it. Stale outranks missing and gets its own tag, `block:stale:<n>`; both reasons carry the porcelain result
  per repo ("owed now", "clean now, do NOT list") so the agent has the fact in context when it rewrites.
- **A pointer is no delivery.** A real block for one repo beside "the commit messages given in my previous message"
  for another is refused (`withholds_a_commit_block`). The pointer check reads prose only: fenced blocks, then
  double-quoted and backticked spans, are stripped first, since naming a phrase is not using it.

**What it cannot check.** Whether the body still describes the diff.

Rows: `tests/hooks/test_commit_block_messages.py`, `tests/hooks/test_commit_blocks_edges.py`,
`tests/hooks/test_landing_claims.py`.

### The fourth veto: a finished gate the queue head was not told about

**This veto covers the slot's handover, owed to the session first in the account's gate queue while it is
undelivered.** Every other waiting session is owed the verdict by `card_owed.waiting_on`, and one message to the head
settles both. Whenever the gate slot is released, or the queue's head leaves with the slot free, the gate library
records the handover in `gate-handover.json` beside the slot (`from`, `to`, `since`, `delivered` false) and wakes
nobody, so this veto is the wake. It reads that record and nothing else about gates (`owed_handover`): it owes a stop
only when the record names this session as `from`, `delivered` is false, and no `SendMessage` addressed to `to`
follows `since` in the transcript's tail, by its session id or by the messaging socket its entry in this machine's
session registry records (`head_entry`), since the record names only the owner. A `SendMessage` that reaches the head
marks the record delivered (`gate_handover.mark_delivered`), and so does the head's own gate when it takes the slot.

- **A session no handover names reads nothing.** The record is read first, and a record from another session, or a
  delivered one, ends the check.
- **Only a `SendMessage` to the head satisfies it**; a message to any other session reports nothing to the head.
- **`allow:operator-grant` is carved out**, like the other vetoes.
- **A missing handover file is no handover**; an unreadable one is recorded and the stop proceeds, since a backstop
  that crashed a stop would cost more than the blocked peer it protects.

Rows: `tests/hooks/test_stop_queue_handovers.py`.

### The third veto: a completion claim that does not restate the operator's goal

**The goal is the operator's: Claude Code's `/goal` first, a `GOAL:` line as the fallback.** `goal_pin.py`
reads it for this hook, the goal check and the gate-cadence check alike:
- **`/goal` first.** Claude Code writes a `goal_status` attachment with the condition and `met: false` when the
  operator runs `/goal`, and again at every stop its own evaluator judges. While one is active, its condition is
  the goal and outranks any `GOAL:` line. A record with `met: true` ends it. A `goal_status` shape the reader
  does not know leaves the goal as it was.
- **A `GOAL:` line otherwise.** Without an active `/goal`, the newest `GOAL:` line in the operator's own text
  is the goal, and a bare `GOAL: none` (or `clear`, `unset`) retires it. `GOAL:` follows the grammar every token
  shares (`stop_tokens.py`): in capitals, opening its own line. Mid-sentence or in another case it is a word,
  which is what lets an operator write about the token without setting a goal. A `GOAL:` line inside a
  double-quoted span is someone else's words pasted in. The quote marks are counted from the start of the
  message, so a quotation over several paragraphs stays quoted, and a mark must also follow the `GOAL:`, so
  one stray mark earlier in the message cannot silence a real pin. The text form stays because a headless
  `claude -p` prompt cannot run `/goal`.
- **Whose records count.** Hook feedback, `<system-reminder>` records, compaction summaries and
  `<cross-session-message>` records never set one. A `GOAL:` riding a `tool_result` mid-turn does, because that
  is still the operator typing.

**How it is read.** `goal_pin` asks `session.goal_events`, which selects only the operator records and goal
attachments the store indexes, and folds them into the goal in force. The result is latched into
`<session>.goal.json`, which answers only while the transcript is missing or its store unreadable.

**What it checks** (`misstates_the_goal`). When a goal is pinned and the message carries a `DONE:` line, some
`DONE:` line must contain the goal's words verbatim after normalisation (case, punctuation and whitespace
collapsed). Verbatim rather than word overlap: a score would let "audited what is still outstanding" pass for
"nothing outstanding", which is the substitution being caught, and the operator controls the pin's length, so a
short pin costs a short echo. A message with no `DONE:` is not judged, so sub-task progress reported in prose costs
nothing. Fences are stripped first, as for every completion detector. The same holds for `QUEUED:` and `WAITING:`.
A `GOAL:` line beside the claim does not count (it does for a `NEEDED:` or a closing question), and the block reason
and the rules card say exactly that, since a reason promising an ending the veto refuses leaves a session no ending
it can earn. With no goal pinned the veto is silent.

**A veto, not a narrowing of `work_is_complete`.** A `DONE:` can sit beside a `NEEDED:` that earned the stop, so a
check confined to the completion signal would never see it; the claim is what the operator reads, whichever signal
earned the stop. Carve-outs match the other vetoes: an operator grant and a `REFUSING:` turn. The block reason
quotes the goal back, so the operator's own words are in context at the moment of rewriting, and says a finished
sub-task is progress, not completion. Rows: `tests/hooks/test_stop_hook_goal.py`, `tests/hooks/test_goal_pin.py`.

### The completion signal: done, with proof

**The original goal fully completed, with empirical proof.** `work_is_complete` requires three things together:

1. A line beginning `DONE:` restating the original ask in the user's terms.
2. A line beginning `VERIFIED:` naming what was run and what it output.
3. **At least one tool call in the turn**, counted from the last assistant record back to the operator's prompt.

**The third is a floor, not corroboration.** An agent that reads one unrelated file and then writes a false
`VERIFIED:` line passes; an agent that answers correctly from context alone fails. What the floor rejects is a
completion claim from a turn that ran nothing at all, the one forgery a count can catch. **What the signal as a
whole enforces is that a proof was stated, not that the proof holds**: it turns a silent idle stop into an explicit
claim the operator can check against the transcript.

Both tokens are anchored to the start of a line. The hook reason names them to teach them, so it keeps both
**inline, mid-sentence**: an agent that quotes the reason back earns nothing by echoing it.

### The announce-then-stop family is disqualified

A trailing question mark must not buy a stop for a message whose substance was a promise to act. If the
closing question's own line matches the announcement pattern (`RE_ANNOUNCE`: `proceeding now`, `continuing now`,
`next I'll`, `I'll now`, `working on it`, `standing by`, `report back`, `kicking off`, `in the meantime`,
`while that runs`), the question exemption is withheld and the hook blocks regardless. So is a bare tag
question of `TAG_QUESTION_MAX_WORDS` words or fewer (`Sound good?`) in a message that announces anywhere, which is
the evasion scoping to the line would otherwise open. The check reads the closing question's line only, so an aside
elsewhere never cancels a genuine question, and the block reason names the veto. Rows:
`tests/hooks/test_stop_hook_tokens.py`.

### A missed question must be re-asked, never self-answered

The hook is regex, so it can block a turn that genuinely asked the user something: a decision phrased without a
trailing `?`, an approval request worded as a statement. An agent that reads that block as "you are not allowed to
wait" and answers its own question acts on a decision that was the user's to make, which is worse than idling. So
the block reason states, before the hook questions, that the hook is regex, that it can miss a real question, and
that if it did the block is a false positive: do not answer the question yourself, do not act on a guess, restate
the question as one plain sentence ending in `?` and end the turn. It also says that only the tokens and a closing
`?` are read. The reason is asserted by content, because that text is what the agent acts on: a wording
regression is a behavioral regression.

## `stop_hook_active` is the turn boundary, never an escape

Claude Code sets `stop_hook_active` on a stop that has already been blocked once. Honoring it as an escape,
allowing the stop because it is set, would cap the hook at one challenge per turn. Read as a boundary it allows
nothing; it says when to reset the count: false means the first stop of a new user turn, true a continuation of
one already blocked. No turn identity is derived from the transcript.

The hook keeps a per-session state file (`<session>.json` under `claude_temp.stop_hook_state_root_of`) recording
the refused stops of the current turn. `--max-blocks` (default `DEFAULT_MAX_BLOCKS`) never allows a stop: past it
the hook keeps blocking and tags the block `past-budget:` (`budget_tag`) in `decisions.log`, so a forged count
earns nothing. What ends a run of refusals is the filler streak, the idle run and Claude Code's own cap, below.

### Where a stop's time goes: the shared timing log

Every stop appends one line to `hook-timings\stop-<UTC date>.log` under the account root through
`hook_timings.finish`, which every registered hook ends with: when, the event, the session, the signal, the reason of
a block (`reason=`, one JSON string cut at `hook_timings.REASON_WIDTH`), the whole run's time, then `name=ms/calls` for `setup` (the launcher's start to the entry's), building the adapters and every
timed check that ran, slowest first, with `untimed` for what no check covers. `TIMED_CHECKS` is derived at import, never listed:
every plain function `decide()` and the `ALLOW_SIGNALS` checks call by name, and every function those call, generator
functions aside (`stop_timings.callees`). `stop_timings.wrap` rebinds them to timed copies, so no call site changes and
a test that patches a name replaces the timed copy. A check's time leaves out the timed checks it calls, so the
spans add up to `total`. The work-product closure sits below those two levels, so `work_product_closure`
times its own steps the same way: every function `closure_problem`, `done_problem`, `uncommitted_session_edits` and
`command_changed_files` call, and every function those call (`stop_timings.two_levels`), each entry named with a
`closure.` prefix (`closure.dirty_session_edits=...`). The gate-record reads behind a landing state (`gate_status.status`, its
`tree_id` and `read_record`) are timed under a `gate_status.` prefix, wrapped
once when `parking_lot_commits.gate_status_module()` first loads the module. `test_stop_timings.py` fails when a
function `decide()` or `closure_problem` calls directly is not timed. The lines never feed a decision.

A stop that runs longer than `HARNESS_HOOK_BUDGET_MILLISECONDS`, the one budget every hook shares, says so to the
operator: its output carries a `systemMessage` naming the time, the budget and the slowest span, beside whatever the
decision returned (`hook_timings.with_alarm`). Hooks end at the same moment, so a line is appended through
`adapters/appending_io.py`, whose handle may only append: Windows then finds the end and writes in one step, and no
writer lands on another's line. A slow check is seen at the stop it slowed, never only in a log nobody
reads. The rows are in `tests/hooks/test_hook_timings.py`, and `integration/hooks/test_registered_hooks_are_timed.py`
runs every registered hook and requires a timed run of each.

### A checkout's tree id is kept until the checkout changes

Whether a passed gate still covers a checkout is its tree id, which takes four git processes to write
(`gate_status.written_tree`). `gate_status.tree_id` keeps the last one per checkout under `gate-trees` in the account
root, keyed by the excluded paths, the HEAD commit, every entry of one `git status` and each listed file's size and
modified time (`working_state`). An unchanged checkout therefore answers from that one `git status`, and any commit, new
file, rewrite or removal writes the tree again. No tree is kept over an entry whose contents git does not list, such as
an untracked folder that is its own repository, nor when a second `git status` after the writing differs from the first,
since the tree then holds a change its key does not. The files two trees differ by (`tree_changes`) are kept the same
way, keyed by the two tree ids. `integration/shared/test_gate_status_git.py` holds both the one-process answer and every
kind of change to a real repository.

A fact that holds for as long as a commit does is kept beside the tree under that commit's id: when a commit was made
(`commit_moment`), which files the log since an edit names (`kept_since`, one log per checkout from the earliest edit
asked about, which answers every later edit too and is started over when `HEAD` moves), and what each file this session wrote held in the commits since
(`commit_blocks.landings`, read through `gate_status.kept_answers`, so only a file not asked about at that commit costs
git a read). A checkout at origin's own commit holds no commit origin lacks, so
`git_files.level_with` answers that with no process. The commit `HEAD` or a remote branch names is read from git's own
files (`harness/shared/git_files.py`), with no process. A repository whose files name no full commit id, such as one keeping its refs in a reftable, is asked through git instead, and an answer git could not
give is never kept. `integration/shared/test_git_files.py` holds the files' answer to git's own.

An edited file that two decisions in a row find clean is settled: no later decision asks git about it
(`work_product_closure.settled_ledger`). Its checkout is kept with the commit `HEAD` names and the modified time of its
index (`checkout_stamp`), both read from git's own files with no process. When either changes, as a reset, a popped
stash, a commit or a checkout changes them, the settled files are judged again from that decision's one `git status`
(`integration/hooks/test_checkout_stamp_git.py` holds this to real git). A `git status` may rewrite the index it
refreshes, so every git process a hook starts runs with `GIT_OPTIONAL_LOCKS=0` (`git_args.WITHOUT_OPTIONAL_LOCKS`):
the hooks' own reads leave the index, and the stamp, as they were. The stamp is taken before the status it vouches
for: a checkout another check of the decision already read, or one with no readable stamp, settles nothing new. A patch
applied to the working tree alone (`git apply`) and `git restore --source` move neither, so a file they change counts as
the session's again only once it is edited or the command journal records the session's command writing it, which it does
for a `git -C <checkout>` command.

### One decision reads each checkout once

Every check that asks what a checkout holds uncommitted reads it through `harness/shared/checkout_status.py`: one
`git status` per checkout, one parser, and one memo that `begin_decision` opens and `end_decision` closes, so the
closure, the parking lot, the commit blocks, the cadence rules and the gate state share the same reading.

A stop starts every reading it is likely to need before the hook itself loads. A stop keeps the checkouts it read as
`<session>.checkouts.json` in the hook's state folder (`harness/shared/read_checkouts.py`). When the session's next stop
carries a token that ends work (`stop_tokens.RE_WORK_ENDING`), `launch_stop.py` runs `entries/stop_statuses.py` first,
which starts one `git status` for each on threads of their own (`checkout_status.start_early`), so they run while the
hook loads and a check that asks waits only for what is left of its status. A stop with no such token plans the same
statuses instead (`checkouts_read_ahead`, `checkout_status.plan_ahead`): they start with the first status asked, and a
stop that asks about no checkout starts none. A checkout not on the list is read when it is asked about. The list is what the last stop to
read any checkout read and nothing else, so a checkout no check asks about any more leaves it. The stop waits for a
status nobody asked for before it writes its timing (`checkout_status.finish_ahead`), since the process could not exit
before it anyway. Each checkout's stamp is taken before its status starts, so a status read ahead settles an edit as
any other does, and one whose stamp could not be read settles nothing.

A checkout whose last gate passed also has its tree id asked for, which costs a set of git processes once for each
state its files take. `entries/stop_statuses.py` starts those beside the statuses (`gate_status.start_trees`), each as
soon as its own status is in, so several changed checkouts are written at the same time. `tree_id` waits for a tree
started for its checkout and then reads the kept one; a tree that could not be written is left for that check to ask
again and report. `gate_status.end_decision` waits for a tree nobody asked for. The threads are plain ones
(`side_by_side.started`): the standard library's thread pool loads a native queue and `logging`, which every hook that
waits on git would pay for.

On Windows the `git` on the path is a wrapper that starts the real program, so every git a hook waits for would start two
processes. `adapters/process_io.py` starts the real one, found beside the wrapper (`harness/shared/git_program.py`),
with the folders the wrapper puts on the path; a `git` that is no such wrapper is started by name.

A decision changes no file, so the machine state its closure checks read is cached for that decision only:
`decide()` empties `DECISION_STATE` and marks a decision in progress as it starts, and `decision_cache(kind)` hands
every check of that stop the same dict, while outside a decision it hands out a fresh one. The git kind holds each
checkout's `git status` (`work_product_closure.dirty_paths`), shared by the closure, `DONE:`, uncovered-edit and
command-written-file checks and the leftover worktree check (`checkout_unlanded`); the landing kind holds each
checkout's `parking_lot_commits.landing_state` (`decision_landing_state`), which hashes every input file a passed
record covers; the session-edits kind holds the uncommitted files the session wrote (`dirty_session_edits`), so
however many checks ask, the transcript, the checkouts and the logs are read for them once; the peer-waits kind holds
the verdict on a `QUEUED:` line's declared peer waits (`measured_wait_problem`), so the refusal of such a line reads
the answer the allow check already measured. Statuses several
checkouts owe are read at the same time (`side_by_side.answers`), as are their commit logs, and a checkout whose
`HEAD` log has not changed since the session's earliest edit there owes no `git log`: no commit can have landed the
edit. A checkout that keeps no such log is asked. A checkout the session's commands reached owes a status only when it
is the session's own worktree or the command journal holds a file written there (`holding_command_files`): in any other,
no dirty file is the session's, whatever git would say. A shared checkout read only for its journaled files is remembered
in the session's edit ledger (`KnownWrites`): its commit and index stamp, each file's size and time, and which were
dirty. While all of them stand it owes no status. The files are stamped before the status starts, so a status read
ahead is not remembered, and its checkout leaves the list the next stop plans (`checkout_status.leave_unplanned`).
`merge_in_progress` reads `MERGE_HEAD` from the git directory,
following a worktree's `gitdir:` file, with no process. `test_closure_git_calls.py` counts the git calls through a fake `run_git`.

### The state lives under the account root, out of every session's tools

The state directory and its `decisions.log` and `facts.log` sit under the account root
(`claude_temp.stop_hook_state_root_of`), beside the quarantine records. A session runs as the same account and its file tools
treat that root as scratch space, so the folder's ACL cannot keep it out; the hooks do. `main_checkout_check.py` treats a file-tool write under it as a hook
change, so the dispatcher quarantines the session that tried it, and `shell_command_rules.py` denies any shell
command naming `claude-stop-hook`, script bodies included, since text cannot tell a read from a write. Its logs are
read with the Read tool or `hook_status.py`. A change of root leaves a running session's block count, delivered
asks and goal latch behind: the latch is re-read from the transcript, and a lost count or delivered ask costs one
extra refusal or one repeat, never a stop.

### A run of filler ends at four, with a reason

**`FILLER_STREAK_LIMIT = 4`.** The state file also counts `idle`: how many refused stops in a row came with no tool
call between them. A block extends the run only when `stop_hook_active` is set and the transcript shows the hook's
own feedback with no tool call after it (`facts["tool_uses_since_block"] == 0`), so a run is never inferred from
the counter, and a static transcript never makes one. Any tool call starts it again, and so does an operator message
since the last refusal (its marker differs from the streak's), since a refusal before the operator wrote and one
after it are two answers to two messages, never a run. At the fourth, the hook
returns `eject:filler-streak:<tag><n>` instead of a block: the envelope is `continue: false` with a `stopReason`
the operator sees, saying the turn was ended, not earned, and naming the last refusal, and the signal is in
`decisions.log`. Without it, a session answering every refusal with a line of prose runs to Claude Code's
nine-block cap below, which ends the turn with no trace in the hook's log. Rows: `tests/hooks/test_stop_hook_streak.py`.

### Any run of refused stops ends at six, however it was reopened

**`IDLE_RUN_LIMIT = 6`.** The filler streak gives credit for a reworded stop and needs `stop_hook_active`, so a
session can still answer the same refusal with alternating lines for hundreds of turns. `idleRun` in the state file
(`idle_run`) counts refused stops in a row with no working tool call since the one before, since the operator last
wrote, with no remedy credit and whether or not `stop_hook_active` is set. At six, the hook returns
`eject:idle-run:<tag>`, which the envelope ends with `continue: false` even while /goal decides the stop. A read,
a `git fetch`, `status`, `log` or `diff`, and a read of the gate queue, slot or records (`Join-GateQueue.ps1 -Show`,
`GateSlot.ps1 -Status`, `gate_status_cli.py`) are no work (`read_only_command`), so polling never resets the run;
an earned stop clears it (`reset_refusal_streak`).

**Any Stop hook's feedback is a refused stop** (`session._refuses`). A refusal /goal decides over is only a
systemMessage, so the one record the session gets back is /goal's own `Stop hook feedback:`. Latching only on this
hook's `STOP HOOK:` text finds no refused stop under /goal, which leaves `since_block` at `None`, so neither run can
count. Pinned by `test_stop_idle_run.py`: alternating stops with a fetch every third and /goal's feedback
after each end the turn at six, and a working call between stops never does.

### A refusal is answered by work, not by another stop

The state file also records the refused stop's `kind` (`stop_kind`: the first token opening a line, `question` for a
closing question, empty for neither). While no working tool call (`tool_work.call_is_work`) has run since that refusal, a stop of a different
non-empty kind is refused as `block:token-switch:` (`token_switch`), ahead of every other veto, since switching from a
refused `DONE:` to `WAITING:` or a `NEEDED:` is reaching for whatever earns the next stop. A stop of the same kind
that puts an ask while the refused stop's asks are pending (`pending_asks_from_refused_stop`) is a switch too, since
`same_question`'s word match misses a rewording. A line claiming no stop is never a switch, since the quiet line is
the card's own remedy after a refused ask. Any refusal at `idle` two or more carries `repeat-refused-stop:` in its
tag and opens with `REPEAT_REFUSED_OPENING`, so the second "Holding." says it repeats a refusal instead of reading
like the first.

A `QUEUED:` or `DONE:` refused while open items waited on nothing records that fact in
`<session>.same-refusal.json` (`save_refused_fact`), which outlives the turn. The next stop of the same kind while
the same items still wait on nothing is refused as `block:same-refusal:` (`resends_refused_fact`), its one line opening
"gaming" and naming the item's file, whatever else changed between them: an operator message, a fix to another fault,
or a tool call. The fact, not the reason text, is the key, because fixing whatever detail one refusal named leaves the
open item that disqualified the token.

Every read and write of that state (the refused stop's counts and kind, the eject, the streak reset, the same-refusal
fact and the decision log line beside them) goes through one `Refused` store (`process_refused()`, a `Decision`'s
`refused` when handed), so the rows hold it in memory: `tests/hooks/test_stop_refused_state.py`.

The eject is never a stop either. Its state carries `ejected`, and `eject_owed` refuses every stop after it as
`repeat-refused-stop:` (`EJECT_OWED_REASON`) while no working tool call has run since (since the hook's last feedback, else
since the operator's message) and the operator's newest message is the one the eject recorded (`ejectMarker`,
`last_operator_marker`). A tool call clears it, and so does an operator message, which takes the turn back; a peer's
message or an idle notice never does. Without it, four lines of filler end
the turn the hook refused to end, and the next turn starts with nothing owed. Rows:
`tests/hooks/test_stop_refused_state.py`, `tests/hooks/test_stop_hook_streak.py`.

**Only work restarts the run.** A tool call between two refused stops restarts the run only when it could change
something (`tool_work.call_is_work`): a Read, Glob, Grep, ListAgents or ToolSearch, a `db_get`, `db_list` or `db_query`,
and a shell command opening with a Get-, Test-, Measure- or Select- cmdlet, a listing, or a git command
that changes no tree (`tool_work.read_only_command`) are looks, not work, and leave the run as it was. Otherwise a
session with no token to write pads each refusal with a read of the slot file or a time stamp and never meets the
eject. A tool the hook does not know counts as work, so a new tool never ejects a working session by mistake.

**The count outlasts the turn.** The state file also carries `streak`, the refused stops with no working tool call
before them since the operator last wrote (`streakMarker`, the newest operator record's identity). It fires nothing: the eject
stays the per-turn run of four, so an ejected turn costs the same four refused lines every time and a turn reopened on
one refused line is refused, not ejected. The count goes into the eject's reason and its `decisions.log` row
(`:since-operator:<n>`), so a session spending turn after turn on refused lines is read as such, and only an operator
message or an earned stop resets it; a refusal after a tool call adds nothing to it, and nothing the session writes
resets it.

### Claude Code's own cap binds first, at nine

**`--max-blocks` never binds.** Claude Code ends the turn itself after nine consecutive Stop-hook blocks. The cap is
raised with `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`, which `settings.json` does not set. The hook never learns of the
override: its log's last line for that turn is `block:9`, and no allow follows. So nine blocked stops end any turn,
whatever the messages say; the filler streak and the idle run above end it earlier, with a reason in the log.

The platform message's advice, to check `stop_hook_active` and return success while it is true, is the escape the
`stop_hook_active` section above rejects, because it would cap the hook at one challenge per turn.

### `/goal` is a second Stop hook, so an earned stop ends the turn with `continue: false`

**Claude Code's `/goal` registers a Stop hook of its own, a prompt hook that blocks every stop until its condition
is met, and a block from either hook continues the turn.** An allow from this hook is therefore not a stop while a
`/goal` is active. The trap: the hook saves an allowed ask as delivered, so when `/goal` reopens the turn, the
restated ask is `block:repeat-question:`, a status is "nothing earns a stop", and no message ends the turn before
the nine-block cap. A transcript shows it as `stop_hook_summary` records naming two hooks, followed by a
`goal_status` record with `met: false`.

`continue: false` from either hook overrides the other's block, a prompt hook's included. Under `claude -p` with
two project Stop hooks, a hook that always answers `decision: block` runs to the cap alone and fires once beside
one answering `continue: false`.

So `stop_envelope` writes `{"continue": false, "stopReason": ...}` instead of an empty allow when `ends_over_goal()`
holds: the stop was allowed as `NEEDED:`, a question, `REFUSING:`, `QUEUED:` or `WAITING:`, and
`goal_pin.active_goal_command()` finds an active `/goal`. Each of those waits on someone other than the session, so
the goal cannot be met until the wait is over. A `DONE:` ends over the goal only when the operator retired it
(`goal_retired_by_operator`): the `DONE:` line quotes, in double quotes and verbatim, four or more words the operator
said, or answered on the session's page and the session read back, since the goal was pinned, and the quote names the
goal and calls it finished (`finished`, `complete`, `done`, `over`, `retired`) with no negation, a contraction such
as `isn't` included in either apostrophe. The quote's words keep their apostrophes: a negation is judged whole, and the
goal and finished words by the stem before the apostrophe, so `goal's` names the goal. The evaluator reads
neither the page nor the operator's retirement of a goal whose steps cannot happen, so it would reopen every stop. The
pinned goal's own words never count, since every `DONE:` restates them, and neither does a quote that retires
nothing. Any other `DONE:` is the `/goal` evaluator's question, and a refused `DONE:` means there is work left. A
`GOAL:` line has no evaluator
hook, so it changes nothing. `decide()` keeps returning the same `allow:` signals, so the decision log and every
reader of it are unchanged; the `stopReason` text in the transcript is the trace. Pinned by
`tests/hooks/test_stop_goal_ends.py` (`ends_over_goal` and the retirement, on a `GoalEnds` of fakes) and
`tests/hooks/test_stop_goal_held_reason.py` (the reason's clause and its rule for the next turn).

**The evaluator's feedback outlives the stop it lost to.** Claude Code still writes the `/goal` hook's `Stop hook
feedback:` record when `continue: false` ended the turn (`preventedContinuation: true` in the `stop_hook_summary`), and
the next turn, whatever starts it, opens with that record. A queued peer message or idle notice starts one at once,
which reads as `/goal` reopening the stop: the `dequeue` record right after the summary tells the two apart. No hook can
remove the record, but the `stopReason` reaches the same turn as a system message beside it, so the reason ends on
`GOAL_FEEDBACK_RULE`: unfinished work the feedback names that waits on no gate, landing or answer is declared and
started, and only when everything it names waits does the turn end on the same stop.

**A review goal closes on verdicts, not on the reviewed thing being ready.** The `/goal` evaluator judges the
condition from the transcript's own words. When a review reports that the implementation is not ready and calls
its own checks unfinished, the evaluator keeps refusing it, however complete the review is, and the session can
only ask the operator to step in. So a review, audit or measurement goal is closed this way:
- every item gets a verdict with evidence, in a published report;
- a gap in the reviewed thing is a finding, not open work;
- an item the session cannot settle is settled as not met, or as unverified with what would settle it;
- the `DONE:` names that report.
The rules card states the same rule under "The goal". **The report is measured, not trusted to the declaration**:
under a `/goal` naming a review, audit, measurement or assessment (`audit_report.audit_goal`), a stop `decide()`
allowed as `QUEUED:`, `WAITING:` or `DONE:` is refused (`block:audit-report`, `report_owed()`) until the transcript
holds a `publish_files` or `publish_version` after the goal's first `goal_status` record, other than the parking-lot page, whose result
carries no error (`audit_report.published_report`, over the handler's goal pins and calls). The declaration
lists only what the session wrote down; work it never declared still belongs to the goal. Rows:
`tests/hooks/test_audit_report.py`, `tests/hooks/test_stop_answer_vetoes.py`.

### A routine refusal is Stop hook feedback, never a hook error

**A `block:<tag>` refusal is written as `hookSpecificOutput.additionalContext`, not `decision: block`.** Both keep
the turn going through the same loop protections (`stop_hook_active` is true on the next call), but Claude Code
shows a `decision: block` reason to the operator as a hook error and labels `additionalContext` as feedback with
no error notice. The refusal text is for the session, so it takes the quiet channel; `block:error`, a launcher
failure, an eject and a goal-held end keep their visible forms (`envelope()`). The transcript shape differs too: a
`decision: block` leaves a `Stop hook feedback:` user record, while `additionalContext` leaves only an attachment
`{"type": "hook_additional_context", "hookEvent": "Stop", "content": [<text>]}`. Claude Code's own `/goal` hook keeps
the first shape. Every reader that finds refusals goes through `columns.feedback_text`, which reads both, so
none of them goes blind to either; `tests/transcripts/test_session_records.py` pins each one.

**Every stop tells the operator at a glance whether it was earned.** `envelope()` writes the verdict and the stop the
message claimed (`claimed_stop`: the first stop token opening a line, else `question`, else `no stop token`) and
nothing an operator has to read past: an allowed stop is a `systemMessage` `🟢 EARNED (<stop>)`, an end over the
goal opens its `stopReason` with it, and a routine refusal is one line, `STOP HOOK: 🔴 UNEARNED (<stop>): <first
sentence> <next step> Full reason: <file>`. The next step (`next_step_text`) is whatever the reason names as one
mechanical move: the next declared item with the operator's words that directed it (`next_item_action`,
`item_approval`), or the exact line a wording remedy asks for (`WRITE_THIS_LINE`, such as a hand-off line naming a
standing item's peer by session id), so the line a session sees always carries its step, never only a file to read. The file is `<session>.refusal.txt` in the hook's state folder and holds the whole
reason, with the token menu, the help and `BUGGED:` paragraphs and the rules pointer taken out, since the card in
the session's context already names the rules file; a refused stop's first step is to read it. When the file cannot be written,
the feedback carries that whole reason instead. The verdict is marked with emoji. `STOP HOOK:` stays first, because every refusal reader matches that prefix. Only `envelope()`
shortens the text: `decide()` and the `*_REASON` constants carry it in full, so a row judging a reason judges
what the hook decided. A stop the hook allows without a token names the rule that allows it (`🟢 EARNED (woken-with-ask-pending)`).

**A wait on your own gate or probe stands with items open.** `waiting_on_own_gate` passes `allow_open` to
`work_product_problem` while the session's own gate or probe is live (`own_gate_running`, `own_gate_holds_slot`):
the run is the work on the open items, and no edit can happen beside it. Any other background task still owes a
closed declaration, and every other declaration check (an unapproved addition, an item naming no edit) holds.

**A refusal is decided fast.** Each wait check reads its cheapest fact first: whether anything of the session's
is running comes before the declaration audit, on the allow path and on the refusal's reason
(`unaccepted_wait_claim`). Readings a decision repeats are made once per hook process: `operator_texts` filters
one transcript scan per file state, `uncommitted_paths` reads one status per checkout, and `own_work_running` is
read once. `wait_readings` writes only to facts.log, so it opens no peer's transcript: a gate holds the slot to its
end, and `slot=` names the session holding it.

**A long turn costs little more than a short one.** `turn_facts` asks SQLite for each of the turn's assistant records
already cut to its texts and calls (`include_spoken`, `SPOKEN_SINCE`): the reasoning, the usage figures and the text a
file write carries are never handed to Python. A record SQLite's strict parser refuses is handed over whole.

**No stop re-reads the whole transcript.** Every transcript read in a hook is a question to one handler,
`harness.transcripts.session`, which returns typed values; no record, line or offset leaves it. Each transcript has
one store, `transcript-store/<key>.sqlite` under the account root, reached only through the adapter
`harness/adapters/store_io.py`: an index of every line's offset, length and columns (type, subtype, attachment
type, meta flag, origin, uuid, timestamp, and the tool calls a line carries with their kept input fields), never the
line's bytes. Each question first indexes only the bytes past the store's cursor, under the store's lock
(`file_io.exclusive`, which waits on the OS and is freed when its holder exits), then answers from the index and
reads the matching lines by offset. A question names the rows it needs, never scans: narrowed by indexed columns
(a tool name, named tool-use ids, a line type with a flag), or read from the newest boundary row on (the operator's
newest message, the turn's start), and from the first row when the transcript holds no such boundary. It keeps no
state between calls. The `Hook source lint` step fails on any function outside `harness/transcripts` that reads a
transcript, builds a store query or a transcript mark, or reaches the handler past its public names
(`transcript_read_lint`, whose rules are in [TRANSCRIPT-READS.md](TRANSCRIPT-READS.md)).

**Every question's growth is held by the store's rows.** `tests/transcripts/test_store.py` holds a call to the bytes
appended since the cursor, a boundary query to the rows from the newest boundary, a rebuilt store to one read of the
transcript and later calls to the bytes past it, and a half-written line to never being indexed;
`tests/transcripts/test_store_plans.py` holds every flag, set and name query to a search on its own index and each
seek to the same SQLite steps over a transcript grown many times over; `tests/transcripts/test_session.py` holds each question
to its answer.

**A store is keyed by the transcript it indexes, never by the code that reads it.** It holds the transcript's head
and tail fingerprints, and a transcript that does not match them (a rewind, a replaced file) drops every row. It
stores each record's own fields and line and no rule's conclusion, so a Harness change, a landing or a switch between
checkouts rebuilds nothing: the first call of a process drops each index the code does not name and builds each one
it names that the store lacks from the stored rows, reading no transcript byte. The one judgment it keeps is a classifier's verdict on a call
(`session.judged_calls`, the `verdicts` table): keyed by the classifier's module and name and the call's id, so a
call keeps the verdict it was first judged with, and a changed setting or skill map judges only the calls made after
it. `cache_sweep`, through `session.store_sweep`, removes a store whose newest file aged out, its database, write-ahead log, shared memory and lock
together, and only while it holds the store's lock and the store is still that old.

### The operator's `/goal clear` sweeps the cleared goal's local state

**`/goal clear` retires Claude Code's evaluator, and `goal_clear.sweep` retires what the cleared goal left on
disk.** Without it the declaration, the cadence ledger, the refused-stop and asked-question state and the audit
verdicts written under the cleared goal keep holding the session to it. Claude Code writes the clear as a `system`
`local_command` record whose `/goal` arguments are exactly `clear`, which no session can write; a goal the evaluator
judges met is a `goal_status` record with `met: true` and sweeps nothing, and so does a `/goal clear <words>`, which
sets a goal. No hook runs on the clear itself, so the dispatcher, this hook's entry and the prompt hook each call
the sweep before they judge anything, and the first hook call after a clear deletes `goal_bound_paths`. The clear's
uuid is latched in `<session>.goal-cleared.json`, which no sweep deletes, so the same clear never sweeps a later goal's
state; a path it could not delete leaves the latch unwritten and the next call tries again, and a path last written
after the clear belongs to a later goal, so a retry never deletes it. A folder `claude_temp.remove_tree_with` leaves
gets a plain recursive delete, because a file system without POSIX delete semantics refuses it. Every function takes a
`Sweep` (the roots, the files, the transcript reader, the clock); `process_sweep` builds the live one, and a
`--state-directory` run never sweeps, so a fixture cannot reach the live root. `tests/hooks/test_goal_clear.py` pins
what is deleted and what is kept, on `FakeFiles`.

### `QUEUED:`, the stop while waiting on another session

`QUEUED:` covers a wait on anything another session started, and `WAITING:` a wait on anything this session
started; the operator set that split. Without these tokens a session whose own work is finished and whose next
step waits on running work has no exit: `NEEDED:` is for something only the operator can supply, a question
would be contrived, and `DONE:` is false while that work runs. Each token turns the wait into a conditioned,
logged stop (`allow:queued-for-gate`, `allow:waiting-on-own-gate`).

A stop idle behind a peer is safe because a cross-session message wakes the session, so the requirements
are about making sure that message comes, and about the work really being finished:

1. **A line beginning `QUEUED:`**, fences stripped (`queued_claims`). The payload names what it waits on.
2. **A `SendMessage` with a recipient in the same turn** (`facts["messaged"]`, read from the turn's
   `tool_use` blocks). The scan window ends at the newest prose user record, and a peer's message is one,
   so a session woken by a peer and re-queuing must message someone again in that turn. A message sent
   in an earlier turn does not count.
3. **Another session's work live on this machine**: a peer's gate, judged by the cadence hook's own
   `live_peer_gate()`, the same check that denies a second gate; or a session the line names by its id, that this
   turn's `SendMessage` addressed by its socket (`facts["messaged_to"]`), and whose session-registry entry is running
   here (`queued_on_a_messaged_peer`, through `reachable_peers()`), and whose own worktree under
   `%USERPROFILE%\source\worktrees\<its session id>\` of a repo this session's declaration names holds a change origin
   lacks (`peer_unlanded_checkouts`), or, with no worktree of that repo, whose recorded writes in the main checkout
   origin lacks (`main_checkout_held`). A
   message proves only that a wake-up will come; without the measured work in a repo of this session's, a session
   could queue behind work that was announced or planned but never started, behind a peer's unrelated dirt, or send a
   message for the sake of this check.
   **A turn in the gate queue needs no message either** (`queued_behind_a_turn`): this session is in the account's
   `gate-queue.json` and `queue_turn_holder` names a peer whose turn comes first. It reads the queue in order and
   passes over each entry the way the gate library's `Get-GateQueueRefusal` does: a session not running here
   (`reachable_peers`), and a head stamped `headSince` longer ago than `HARNESS_QUEUE_HEAD_EXPIRY_SECONDS`, a Harness
   setting in settings.json's env that matches the budget Gates' queue expires a head by; with none set, no head
   expires. A head waiting on the operator (a plan approval or a permission prompt) keeps its turn until that expiry,
   as it does in Gates. Every read goes through a `Handovers` bundle (`process_handovers()` the live one), whose rows
   are in `tests/hooks/test_stop_queue_handovers.py`. That covers the window after a released slot's handover, before the
   head takes it, when a gate this session launched would be refused.
   **A released slot's handover is owed at the next tool call, not only at the next stop.** A stop that only answers
   the operator never reaches `owed_handover`, so `handover_owed` asks it first (`released`): while `gate-handover.json`
   names this session as `from`, is not `delivered`, its `to` is another session still queued, the slot is
   free and nothing was sent to that head since, `card_owed_check.py` refuses every tool but a SendMessage, naming the head and its address.
   **A gate stopped before it released the slot hands over through the hooks, never through Gates.** Only
   `Exit-GateSlot` writes a handover, and a killed process (TaskStop, the low-memory reaper, a crash) never reaches
   it, while the gate's own launch already took its session out of the queue. So `harness/hooks/gate_turn.py` covers
   both ends of that gap. With no released handover owed, `handover_owed` reads `gate-slot.json` and, while the record still names this
   session and no live process holds the slot, asks `killed_gate_broadcast`. A cancelled gate owes every running
   session on this machine (`reachable_peers`: registered, same pid domain, process alive) one message needing no
   reply, queued or not, since a peer can hold its own edits for the run without ever joining the queue. Each peer is owed until a SendMessage named it, by its
   `uds:` socket or its session id, after the slot record's `acquiredAt`. `card_owed_check.py` refuses every tool but a
   SendMessage, one line per owed peer with its address, so the tell lands at the next tool call rather than the next
   stop, and the Stop hook's `killed_gate_handover` names the first peer still owed. Expiry is the same gap: nothing is written when a queue head's turn expires, and a reader
   judges expiry only when it reads the queue, so the party awake is the expired head itself. With no killed gate
   owed, `handover_owed` asks `expired_head_handover`, which owes the next live entry a message while this session
   is the first live entry, first past `HARNESS_QUEUE_HEAD_EXPIRY_SECONDS` by its `headSince`, the slot is free, and
   nothing was sent to that entry since. `turn_notice`, a PostToolUse reminder, tells a session in the queue that its turn is open
   (the slot free, no gate this session launched still live before it takes the slot, and `queue_turn_holder` naming
   nobody ahead) once per slot transition, keyed by its queue entry's
   `joinedAt` and the slot record's `acquiredAt` and latched under the account root's `gate-turn` folder. While that
   turn is open the Stop hook refuses every hand-off but the grant and `REFUSING:` (`open_gate_turn`,
   `gate_turn_refusal`, block code `gate-turn:`), so a queued session cannot stop beside a free slot. A session asleep
   on `QUEUED:` hears only the message. Rows: `tests/hooks/test_gate_turn.py`, `tests/hooks/test_stop_gate_turn.py`
   and two in `tests/hooks/test_card_owed_check.py`.
4. **Every item in this session's work-product declaration done**, judged by the cadence hook's
   `work_product_problem()`: the file
   exists, parses, holds no open item, and has lost no item without the operator's verified approval.
   Requirements 3 and 4 fail CLOSED like every allow path: an error earns nothing. On the messaged-peer path the
   closure check excuses an ungated checkout while that peer's own worktree of the repo,
   `%USERPROFILE%\source\worktrees\<its session id>\<repo>`, holds a change origin lacks, either dirty or
   committed and unpushed (`peer_change_blocks`), or while the main checkout both sessions change holds such a change
   that peer wrote. Its landing will change the tree this session's gate would
   judge, so the stop queues behind it. A peer whose worktree has landed excuses nothing.
   **The operator's landing is a queue too** (`queued_on_operator_landing`): a `QUEUED:` line waiting on it ("until
   you commit") needs no message and no peer, because landing is the operator's alone. It still owes requirement 4
   and the closure check with no excuse, so every repo it covers is GREEN-CURRENT, and the commit-ask and
   unparked-commit vetoes hold it to the commit message block in the reply and a current message on the page. A
   session whose part is finished stops this way, never with `DONE:` and never with a question.
   **A declared peer wait is a queue with open items** (`queued_on_peer_waits`, `allow:queued-on-peer-wait`). An
   open item may carry `"waitsOn": {"peer": "<session id>", "files": [...]}`. `work_product_closure.verify_peer_wait`
   reads it as WAITING only when every part is measured: the item names no files, as every item does, or names a
   waited one; the peer runs here (`reachable_peers`), and its gate holds the slot when it works in its own worktree of the
   repo, since only a repo changed in worktrees gives this session a tree of its own to work in; the peer's own declaration (`session_home.declaration_path`) holds an item naming one of those
   files that is open, or a waited file is still uncommitted or unpushed where the peer works: in its worktree
   (`peer_changed_files`), or, when it has none for that repo, in the main checkout, counting only the files the
   hooks recorded that peer writing (`peer_held_files`), so another session's edit there holds nothing; and a
   waited file changed within `HARNESS_PEER_WAIT_MAX_SECONDS`, the Harness setting in settings.json's
   `env` (`work_product_closure.peer_wait_max_in`). A peer's unrelated edit holds nothing, since its declaration must
   name the files, and a missing or non-positive setting verifies nothing. A wait whose
   cause is gone is EXPIRED, and anything unmeasurable is INVALID. When every open item's wait reads WAITING and the
   line names each peer by id, the stop is earned with no message, since the peer's files are the evidence, and the
   closure check excuses the waited repos' gate. The cadence hook still refuses a gate while the item is open. Rows:
   `tests/hooks/test_closure_peer_wait.py`, `tests/hooks/test_stop_peer_waits.py`.
   **A wait on a peer's answer names its board row** (`"waitsOn": {"peer": ..., "handoff": "<handoffs row id>"}`).
   No hook can read the board, so `handoff_rows_read` takes the row from a `db_get`, `db_list` or `db_query` of the board's
   `handoffs` collection in this turn (since the operator's newest message, typed or queued, or the record that woke
   the turn; a refused stop carries nothing about any row, so it does not start the reads over), and `work_product_closure.verify_handoff_wait` reads it as WAITING only
   while that row is open, from this session to the peer, and written within `HARNESS_PEER_WAIT_MAX_SECONDS`, and the peer runs
   here. A closed or aged-out row is EXPIRED: its answer is in, or the reason to wait may be gone, so the item is the
   next step. Rows: `tests/hooks/test_stop_handoff_wait.py`.
   **An open item that waits on nothing refuses a `QUEUED:` first** (`open_unwaited_items`, `queued-open-item:`): an
   item with no `pending` and no `waitsOn` keeps both queue allow paths from running their closure checks, and the
   refusal's one line names the item's file. Every queue path already needs a closed declaration, so this refuses
   nothing they would accept; it only refuses sooner and says where the work is. Unit tests:
   `test_stop_queued_open_item.py`.
   **A refusal names work the session can do** (`first_workable_item`): its remedy skips an item whose wait reads
   WAITING, and names an EXPIRED one with "fetch origin, rebase onto it, and work the item now"
   (`EXPIRED_WAIT_ACTION`).
5. **The goal veto judges it like `DONE:`; the commit-block veto does not.** The goal veto reads
   `completion_claims` and `queued_claims` together, so a pinned goal must be restated on the `QUEUED:`
   line. The commit-block veto reads `completion_claims` alone, because a queued session re-posting its
   blocks on every wait turn is the re-paste the content check exists to stop, and the blocks are owed
   once, on the completion turn.

**The account's gate slot is the one queue with no session to message.** A gate launched outside any Claude
Code session under the same account holds the per-user slot in
the gate library's `GateSlot.ps1` and has no inbox, so requirements 2 and 3 are replaced, not relaxed: a `QUEUED:`
naming the gate earns the stop without a message while the cadence hook's `gate_slot_holder()` finds the
slot's file lock held, and requirement 4 still applies. The lock is the only evidence read; the record
beside it is written by the holder and never counts. Nothing wakes such a session when the slot frees, so
it waits for the operator. Rows: `tests/hooks/test_stop_queued_gate.py`.

What it cannot see: whether an item marked done really is (as for `DONE:`), and whether the peer is past
its own estimate. The latter stays a rule of the workspace's gate protocol: message the peer once, act on a written handover, or ask the operator.

Rows: `tests/hooks/test_stop_queued_gate.py`, `tests/hooks/test_stop_peer_waits.py`,
`tests/hooks/test_stop_queue_handovers.py`.

### `WAITING:`, the stop while this session's own work runs

`QUEUED:` covers a session waiting on another session; `WAITING:` covers a session waiting on something it
started. The task-notification the platform sends when a background task exits wakes the session, so that
notice plays the part the peer's reply plays for `QUEUED:`. Logged as `allow:waiting-on-own-gate`.

1. **A line beginning `WAITING:`**, fences stripped (`waiting_claims`). The payload names what it waits on.
2. **Something this session started still running** (`own_work_running`), any one of:
   - a background shell call, gate or not, judged by the cadence hook's own `open_gates()` and `is_live()`, so
     the two hooks cannot disagree on when it has finished: launched in the background, with no
     task-notification for its task id, no `TaskStop`, and an output file modified within
     `BACKGROUND_STALE_SECONDS`. It reads only the launches whose task is still open, over the main transcript
     and its subagent transcripts, and only when a `WAITING:` line is present;
   - its own gate holding this account's gate slot under this session's id (`own_gate_holds_slot`), which
     covers a gate whose launching tool call came back rejected after the process had started, since the
     slot's file lock is held only while that process lives;
   - a permission matrix it requested (`own_matrix_open`): the newest `requested the permission matrix in
     <state>\dispatch\matrix-<utc>.json` line in its transcripts, while that request file still waits or
     `<state>\matrix-run.json` records a start at or after the request. The poll deletes the run file once it
     scores the run, so a finished matrix holds nothing open, and a start time with an offset other than UTC
     fails closed.
   Unlike a veto it fails CLOSED: an error earns nothing.
3. **Every item in this session's work-product declaration done**, exactly as for `QUEUED:`.
4. **The goal veto judges it like `QUEUED:`; the commit-block veto does not**, for the same reasons.

**The launching turn reads the transcript as written.** A `WAITING:` in the turn that launched the run is judged
on the transcript file, which can lag the conversation: when the launch's `tool_result` has not reached it, no run
is seen and the stop is refused, never bought. The same line at the next stop earns it. Rows:
`tests/hooks/test_stop_own_wait.py`, `tests/hooks/test_stop_work_reads.py`.

### `IDLE:`, the master session's stop between cycles

A master session works an open-ended goal, so no `DONE:` ever fits, and
between cycles it waits on nobody, so no `QUEUED:` or `WAITING:` fits either. `master_idle` allows its
stop on four conditions: a line beginning `IDLE:` (fences stripped), `MASTER_SESSION=1` in the hook's
environment, a closed declaration, and `wake_task_scheduled`
finding the task `HARNESS_MASTER_WAKE_TASK` names neither disabled nor without a next run time (`schtasks /Query
/FO CSV /V`); with the setting unset no idle stop is earned. The master's launcher sets the variable in the claude
process it starts, never at user or machine scope, so no other session carries it and no tool call can add it. The wake task's process gets `MASTER_WAKE=1` and
earns its stop by the turn's `SendMessage` (`master_wake_sent`). It is a headless `claude -p` with no operator
message, goal, page or board row, so the no-page, peer-owed and registration vetoes skip that signal.

A `DONE:` from the master is refused every time (`master-done`, `master_claims_done`): a line beginning `DONE:`, fences
stripped, under the same `runs_as(MASTER_SESSION_VARIABLE)` test. It is the second row of the refusal table, so no
other check decides first. Rows (`tests/hooks/test_stop_decide_master.py`): the master's `DONE:` blocks with that tag, another
session's `DONE:` never carries it, and `MASTER_SESSION` on another machine, a fenced `DONE:` and a message with no
`DONE:` line claim nothing.

An `IDLE:` is refused while the daily audits are unworked (`idle-audits`). The audit drivers, outside Harness,
write each one's open rows to `<claude temp>\audits\open-findings\<skill>.json`, keyed `<skill>:<host>:<check>`, and
`audit_findings.uncovered_rows` names each of `fleet-audit` and `version-audit` with no run in the last day, and each
row of a fresh run whose key the declaration does not hold in an item, a dropped entry, or a `deferred` entry
(`{"key": ..., "reason": ...}`) whose reason names a board hand-off (`handoff:<row id>`) or a parked question (`qN`)
that is live: a board read in this turn shows that hand-off row open (`handoff_rows_read`), or the question is one
the session parked and did not withdraw and no page read shows answered or withdrawn (`unsettled_of`), as
`deferral_holder_check` judges it. No page read is owed. A withdrawn hand-off, an answered or withdrawn question, an
id the session never parked and a hand-off no board read showed cover nothing.
A report alone is no fix: an audit row nothing reads at the stop never gets worked. Only a master `IDLE:` reads the
files. Rows: `tests/hooks/test_audit_findings.py`, `tests/hooks/test_stop_idle_audits.py`,
`tests/hooks/test_stop_master_stops.py`.

A poke process (an optional utility, outside Harness, that messages a session on any machine) is the same kind of
messenger: a headless `claude -p` that delivers one read-the-board message and exits. Its launcher sets
`HARNESS_SESSION_POKE=1` in the claude process's environment, and `poke_sent` earns its stop by the turn's
`SendMessage`. It never registers on the board, so the registration veto skips that signal along with the no-page
and peer-owed vetoes. Rows: `tests/hooks/test_stop_master_stops.py`.

### The master's questions reach the operator by push

Nobody watches the master's conversation, and a question parked on its page raises no notification, so every stop
the master earns (any allowed signal but the operator's grant, an empty message and the wake process's) is
refused while `unpushed_parked_ids` finds a parked question open that no `PushNotification` has named by its `qN`
id. Every question it parked counts as open, less those the session withdrew and those a read of the page this turn
shows answered or withdrawn (`page_reads_this_turn`); no read is owed, so with none the push names each of them. A
push counts whatever its
result: "not sent" means the operator was already looking. An id matches only whole, so `q70` does not name `q7`.

Rows: `tests/hooks/test_session_obligations.py`.

### A done flag is a claim: the work product must be closed in fact

`work_product_problem` reads each item's `done` flag, which the session sets itself. `work_product_closure.py`
checks what the flags claim, from the transcript's edits and `git status` of the checkout each edit targeted. Every
stop that hands off calls it after the declaration reads closed: `QUEUED:`, `WAITING:`, `DONE:`, and, through
`handoff_problem`, a `NEEDED:`, a closing question and the quiet line on a wake:

| Check | Refuses | Excused |
|---|---|---|
| uncovered | a file the session edited that is still uncommitted in a repo with no item, while no item tied to no repo is declared (no item lists its files ahead); a file a repo-changing command of the session wrote (`git -C <checkout> apply`, `checkout`, `restore`, `merge` and the like, or `npm ci`/`install --prefix <checkout>`; `session_command_checkouts`) counts as edited when it is dirty in the session's own worktree, or dirty elsewhere and named by one of its items (`command_changed_files`), and the Stop hook's owed commit message takes the same files (`command_written_files`) | an edit since landed, which is clean in its checkout; a dry run (`--check`); mid-merge (`MERGE_HEAD`), a file whose bytes equal the merged commit's (`merged_in`), which the merge brought |
| ungated | a hand-off while a done item's repo holds session-written, gate-covered dirty files (the paths the record's `treeExcludedPathspecs` name are not covered) in a checkout whose record is not GREEN-CURRENT (`parking_lot_commits.landing_state`) | a `QUEUED:`/`WAITING:` that waits on a gate (the slot, a peer's live gate, its own gate running) with nothing else open, since one slot serializes every gate, for the repo that gate runs in, the repo this session has queued, a repo with an item still open, and, once the session's one queue place is taken, a repo the stop's own line names (`lined_up_in`); any hand-off for a repo `gate_blocked` measures as blocked: one of its items waits on a parked question (the cadence hook refuses a gate while an item is open), or a peer's PASSED change is not on origin (`peer_green_unlanded`) and the ask names that checkout; a `QUEUED:` on the operator's landing, the stop for finished work, whose parked message's UNGATED line discloses what is unproven (`landing_discloses_the_gate`), only while a live peer is ahead of the session in the gate queue (`peer_ahead_in_queue`); with the slot free and the session first or alone, the repo's gate is work it can start now (`gate_can_start_now`) and the stop is refused. Never a repo whose last gate failed on exactly its current tree (`failed_on_this_tree`): its next step is a fix |
| standing | an open item in the declaration's top-level `standing` list: `DONE:` always, any other hand-off unless the line names its `peer` by the full session id the item records (a session name is neither unique nor stable) | a `WAITING:` on the session's own running gate names no peer for an item its `after` link holds (`own_gate_runs`), since the gate comes before the landing that item follows; otherwise `"done": true` only; a ledger under the cadence cache keeps every standing item seen, so deleting one leaves it open |
| audited | an operator message the session's audit has no verdict for (the newest excepted), an open verdict whose evidence quotes no open item (`declared_items.py`), and, once the audit's page url is recorded, a verdict newer than the page's last successful publish in the transcript (`stale_page`, reading only the tail after that verdict, and skipping an untimestamped api-request-blob copy of a call) | a session never audited here; a page never published; every stop but `DONE:`, the one claim that every ask was met: the audit is judged in `done_problem` alone, so no other stop owes a sync, a verdict or a republish |
| leftover | the session's worktree folder (`%USERPROFILE%\source\worktrees\<session id>`) or branch outliving its work (`leftover_problem`): a worktree the session wrote in, or ran a repo-changing command in, that is clean with every commit on origin (`checkout_unlanded`); anything else in the folder, such as a scratch file; the folder left empty; a branch named for the session in a workspace repo, loose or packed, with no worktree of it left | a worktree holding an uncommitted file or a commit origin lacks; one the session has not written in yet |

A standing item carries the approval `harness/hooks/declaration.py` bound when it was added: the operator's words or a page
answer read back, checked once at that write and stored with the message it bound to (`standing_approved` reads the
binding, never the transcript). An item with no binding refuses every hand-off but one: the `NEEDED:` naming, by its qN id,
the parked question its `pending` holds while a read shows that question open (`needed_names_pending`), since that
ask for the missing approval is the one stop the item leaves. The declaration-edit check judges only `repos` items, so this check is the standing items' own. An open one cancels the gate-wait excuse for an ungated repo
unless it carries `pending`, naming a parked question no read shows answered or withdrawn (`parked_standing`, judged by
`waits_on_open_question`). The id must be known (`known_lookup`): a question the session parked on its own page, or
one a read in this stop attempt shows open on any page, another session's included. An id never parked and shown open
by no read this attempt waits on nothing, for a repo item as for a standing one, since a made-up id, or another
session's question nobody re-read, would otherwise excuse the item for good. Pending that way, the work waits on the operator, so a `WAITING:` on the session's own running gate beside it still earns its stop. Or it carries `after`, quoting four or more words of one declared repo item that is done while a file of the session's that the item names is still uncommitted (`after_held_standing`): its next step is that item's gate and landing, so it leaves the excuse standing too, and once those files land it waits on nothing. Beside a wait on a gate, a standing item whose `peer`, by session id, runs on this machine (`reachable_peers`) and whose own declaration holds items, every one done, leaves the excuse standing as well (`standing_peer_gate_bound`, `gate_bound_standing`): that peer's only next step is its gate, which the same held slot blocks, so the standing work waits on the slot and nothing else. Both facts are read from the registry and the peer's declaration, never from a message. In the session's own worktree (`worktrees\<session id>\<Repo>`) every dirty file counts as the session's edit, since no other session writes there, so a commit it fast-forwarded onto never hides its reapplied bytes (`own_worktree`). Rows: `tests/hooks/test_closure_edits.py`, `tests/hooks/test_closure_ungated.py`,
`tests/hooks/test_closure_standing.py`, `tests/hooks/test_closure_decision.py`, `tests/hooks/test_stop_closure_vetoes.py`.

**A peer's landing is the peer's hand-off.** A `NEEDED:` or closing question asking to commit, push or check in
(`landing_asks`) that names another session, by a registered session's id (full or its first eight characters) or by a
<workspace>-* name that is not this session's (`peer_landing_asked`, `PEER_LANDING_REASON`, tag `peer-landing:`), is
refused with or without a commit block: that session's message is parked on its own page, so the ask hands the operator
nothing, and the line to write while the gate waits on that change is a `QUEUED:` naming the session by id, which the
measured-worktree rule above judges. **A landing claim is a read of origin.** A `QUEUED:` or `NEEDED:` line saying a
change is not on origin, landed, pushed or merged (`RE_UNLANDED_CLAIM`) is refused unless a command of this turn ran a
git fetch or pull (`unlanded_claim_without_fetch`, `STALE_LANDING_REASON`, tag `stale-landing:`): origin as last fetched
is the only origin the session can speak for. Rows: `tests/hooks/test_landing_claims.py`.

**A parked question a read showed settled is never called open.** A clause of the final text, or of any `SendMessage` body
sent this turn (`facts["messages"]`), that names a parked question by its short id and calls it open, unanswered,
pending or awaited (`RE_OPEN_CLAIM_WORDS`) is refused while `settled_question_ids` holds that question, answered or
withdrawn in a read of the page (`answered_question_claimed_open`, `ANSWERED_CLAIM_REASON`, tag `answered-claim:`).
A clause is a sentence split at commas, semicolons and "and" (`split_clauses`), so an open word charges only the ids
in its own clause: "q6 answered, and q8 is the open follow-up" charges q8 alone. A clause that negates the open word
("not open", "no longer open") or reports the question answered or withdrawn (`RE_CLAIM_CLEARED`) charges nothing,
while "not yet answered" is still an open claim. A clause naming the newest answered question ("no answer newer
than q6") or reporting that something called it open ("calling q6 open") reports a status and charges nothing
(`RE_OPEN_REPORTED`). Words sent earlier in the turn cannot be rewritten, so the refusal names their remedy: a clause
of the final message saying the question is answered settles them (`corrected_ids`). A double-quoted span whose words appear verbatim in a tool result or
a peer message since the operator's newest message (`quoted_sources`, `without_quoted_sources`) is someone else's
words, so it is dropped before the clauses are read; a quote of the session's own text is no such source and stays
charged.
No read is owed for the claim: with none, nothing is settled and no clause is charged. Rows:
`tests/hooks/test_answered_claim_reports.py`, `tests/hooks/test_stop_open_claims.py`.

**Landing is the last step.** A `NEEDED:` or closing question asking to commit or push (`landing_asked`, the same
reading the commit-ask rule uses) is refused while an open item waits on no parked question (`LANDING_WORK_REASON`),
since the operator landing work the session is still changing lands a tree nobody gated. An item waits on its
`pending` question only while no read shows that question settled (`settled_question_ids`: answered in any read of
the session's own page, answered or withdrawn in this stop attempt's reads, or withdrawn by the session's own landed
write; computed once per stop), so a stale `pending` left after the
operator answered excuses neither a landing ask nor an ungated repo. An item is held, and
counts for neither the landing ask nor the hand-off closure, while its repo's main checkout holds another session's
PASSED record completed after origin's newest commit and not on origin, and the ask names that checkout
(`held_by_a_peer_green`): any edit there would stale that record, so the item truly waits on the landing asked for.
The ask names a path only whole (`names_path`, either slash): `...\Repo` is not named by `...\RepoArchive` or
`...\Repo\x`.

### A rejected `QUEUED:` or `WAITING:` names the requirement it missed

When a message carries a `QUEUED:` or `WAITING:` line and still blocks, the block opens with one line
naming the first requirement the line missed (`unaccepted_wait_claim`). A `QUEUED:` line whose declared peer
waits all measure true and are all named is judged by the check that accepts such a line
(`measured_wait_problem`), so the refusal names the repo that failed it, never one of the repos those waits
excuse. Any other line is checked in the order the two sections above list the requirements: the work-product
declaration open, quoting the repo and reason `work_product_problem()` returns; then for `QUEUED:` the gate slot free and either no `SendMessage` this turn,
or no peer gate live and no named, messaged session running here; and for `WAITING:` nothing this session
started still running, with a pointer to `QUEUED:` for a wait on another session's work. The
generic reason follows unchanged, and the decision row reads `block:wait-claim:<n>`. `QUEUED:` is judged
when both tokens appear, since it is the allow path checked first.

It never decides a verdict: it is computed only on a block, so a stop is earned or refused exactly as
without it, and a gate state it cannot read names that rather than a requirement, with the type and message of
the exception that stopped the reading, so the refusal says which call failed.

**No hook discards an exception it catches.** A check that cannot decide falls back to a fixed verdict, since a hook
that raises blocks or ejects the call it judges, and every such handler passes the exception to the recorder its
bundle was handed (`Adapters.record`, the entry's `live_adapters.record` over `hook_errors.record_with`): its type,
message, traceback and the line that caught it go to `<account root>\hook-errors\hook-errors-<UTC date>.log`, and the
summary comes back for the reason. A launcher, which runs with no hooks beside it, hands its exception on into the
reason instead. The `Hook source lint` step fails on any broad handler in a hook module that neither uses its
exception nor raises again. Without it every
rejection reads as the generic "nothing in your last message shows that continuing is impossible", and a
session re-posts the same line instead of fixing the one requirement it missed, or claims `WAITING:` on
another session's run or on CI, none of which this session started.

Rows: `tests/hooks/test_stop_queued_gate.py`, `tests/hooks/test_stop_own_wait.py`.

### Own work before a hand-off: an open declared item vetoes a `NEEDED:` or question about something else

A `NEEDED:` or closing-question stop is refused while this session's work-product declaration
holds an open item that the stop does not
name (`unworked_open_items`, block row `block:open-item:<n>`). The block lists the open items. A stop names an
item when its `NEEDED:` lines or closing question carry four consecutive words of it, or the whole item when
it is shorter (`OPEN_ITEM_NAMING_WORDS`), matched as whole words read the way the operator's words are
(`plain_words.normalised_words`), so a mark on a word ("bump redis?") never hides it and a real blocker on the session's own
deliverable still ends the turn. `REFUSING:`, the operator's grant, a session with no declaration, and a declaration with every item done
are untouched, and the check fails open on an error like every veto. This veto, the remedy below and every other
reader of the declared items (the unwaited items, a landing ask's open items, the repos waiting on an answer, the
settled and known question ids, a standing peer's gate bound) read through one `Items` bundle (`process_items()` the
live one); their rows are in `tests/hooks/test_stop_declared_items.py` and `tests/hooks/test_stop_item_remedy.py`.

The trap it closes: a session whose own deliverable is unfinished ends the turn on someone else's pending
answer (a peer's question to the operator, a peer's matrix, a gate it chose to sequence after), because a
`NEEDED:` naming any pending decision reads as a blocker. The declaration is the session's own list of work,
so a stop that is not about it is a hand-off, and an order the session chose itself is not a dependency.

**A refusal answers first, then works the item.** A refused stop that names the first open item tells the session
to work it (`next_item_action`), since every item it names carries the operator's approval: the remedy never names an
item whose `pending` holds a parked question no read shows answered (`open_question_waits`), which has no approval until the
operator answers. When every open item is held that way, the remedy names those question ids instead
(`PENDING_WAIT_ACTION`): do any other work there is, and only then end on a `NEEDED:`
naming them. A refused `WAITING:` or `QUEUED:` line gets its own requirement as the remedy instead, never that
`NEEDED:`, since a wait on a run the session started can still earn the stop. When the operator's
newest message only asks, the remedy says to answer it in the reply first, then work the item with a tool call
(`ASKED_ITEM_ACTION`), never to park a question asking leave for work the operator already directed. It says so only
while no stop has followed that message (`operator_ask_open`: the operator record's offset is past the stop before
this one, `answer_owed.stopped_before`), since a stop after the ask carried the answer, and asking for it again sends
the session to write an answer the operator already has. A message
only asks when it invokes a skill `READ_ONLY_SKILLS` names (`read_only_skills`), or
holds a sentence ending in `?` and no other sentence opening with a verb that directs work (`operator_asked_no_work`,
`DIRECTIVE_VERBS`). Undeclared work stays unstarted: the declaration refuses an item without the operator's
directing words. Rows: `tests/hooks/test_stop_operator_asks.py`, `tests/hooks/test_stop_item_remedy.py`.

### A read-only ask declares no items, and the hook checks that it edited nothing

An item names a file it changes, so a goal that changes no file in any
repo (a review, an audit, a report) has no item to declare and nothing to gate. Its declaration is the one
`harness/entries/declaration_cli.py --path <declaration> declare` writes, with no item added; `{"repos": {}}` is only the
hooks' view of it (`declaration.read_view`), and a file written in that shape is refused as holding no items object
(`declaration.load`). A declaration with no items passes the `DONE:`, `QUEUED:` and `WAITING:` checks only when the
session's transcripts, its subagents' included, hold no `Edit`, `Write`, `MultiEdit` or `NotebookEdit` whose
file lies in a workspace repo's checkout or in one of its worktrees (`session_repo_edits`, the checkouts from
`gate_status.checkouts`). A call whose tool result is an error, a rejected or failed edit, changed nothing and
counts for nothing. A session that did edit a repo is refused (`block:done-open:`) naming the repo and the file,
with the instruction to declare each deliverable as an item. A missing declaration is still refused: the
read-only claim is made explicitly, never by omission. The trap this closes is an empty declaration judging no
repo at all, so that a session that had edited a repo could write one and claim `DONE:` unexamined, while the
block reasons told a read-only session to list deliverables it did not have. A write made through the shell is
outside this check; the commit-block and gate-claim vetoes still judge the repo's state.

Rows: the empty-declaration rows in `tests/hooks/test_cadence_landed_calls.py` and
`tests/hooks/test_cadence_launch_declaration.py`.

### A `DONE:` owes the declaration's acceptance checks, not only its items

The declared items are the edits a session chose to write down, so every item done says nothing about whether
the goal holds: a session can finish all of its edits while the system the goal names is still off. A
declaration may therefore carry an `acceptance` list, each entry `{"check": text, "command": [argv],
"expect": regex, "approval": operator words}`, stating in live terms what finished means (a scheduled task
reads `Ready`, a gate record reads `GREEN-CURRENT`). The finish line is the operator's, so an entry counts
only when its `approval` quotes at least `ACCEPTANCE_APPROVAL_MIN_WORDS` of the operator's own words: a session
cannot satisfy its own `DONE:` with a check it wrote to pass. A `DONE:` that the item check allows then runs
each command (`acceptance_problem`) and is refused as `block:done-unaccepted:<n>` naming the first check that is
unapproved or does not exit 0 with stdout matching its pattern. Each command runs to its end: no hook gives a
command or a git call a timeout, since a timeout only turns a slow machine into a refusal (CODE-STYLE.md rule 17).
A launch failure, more than `ACCEPTANCE_MAX_CHECKS` entries or a malformed entry fails the check rather than the
open way, because a `DONE:` rests on the check having passed. The commands run only on a `DONE:`, so ordinary
stops pay nothing. A declaration with no `acceptance` key owes none. `declaration_cli.py drop "<check>"` removes a
check by its name under the rule that drops an item: the approval quotes an operator message newer than the one that
approved the check, and the dropped check stays on record under `droppedAcceptance`.

Rows: `tests/hooks/test_stop_acceptance.py`, `tests/hooks/test_declaration_commands.py`.

### A merged branch is cleaned up before the turn ends

The session that makes a branch removes its worktree and deletes the branch once the change is on `origin/main`. `merged_branches.py` enforces that for every stop but the operator's grant and a
`REFUSING:`, refusing it as `block:merged-branch:<n>` with the exact commands: the landing
(the Gates checkout's `Write-GateLanding.ps1`, found beside the library `GATE_LIBRARY` names) first, while the
worktree whose green gate it keeps still exists, then
`worktree remove` and `branch -d`.
It reads only this session's own `git -C <repo> worktree add -b`, `checkout -b` and `switch -c` shell calls
(`session.tool_calls`), latched into `<session>.branches.json`, which answers while the transcript or its store
cannot be read, so another session's branch never
blocks this one and a session that made no branch runs no git at all. A branch counts only while all of these
hold:
- it still exists, and has a commit since it was made (its reflog's first entry is not its tip), so a fresh or
  abandoned branch never blocks;
- its worktree holds no uncommitted work;
- `origin/main` contains its tip, or `git cherry` finds every branch commit's patch there, which covers a squash
  merge;
- it is not the session's own worktree, unless the stop is a `DONE:`. A session keeps one worktree for its
  changes, on the branch named by its session id at `worktrees\<session-id>\<Repo>`, across its loop of
  gate, operator commit and push, and merging main back in. Any message carrying a `DONE:` line demands its
  teardown, whichever token earned the stop; a session that ends on `NEEDED:`, `QUEUED:` or the operator's grant
  keeps it. The exemption is that exact pair: a branch named for the session in any other folder, or another
  session's id worktree, still blocks every stop.

Deleting the branch on origin is left to the operator, because sessions cannot push.

### A session's worktree at its last stop

Every rule above skips a branch that is unmerged or whose worktree is dirty, so on its own it lets a `DONE:` stand
over work that never landed. The leftover check (`work_product_closure.leftover_problem`) is the one reader of the
session's worktree folder for every hand-off; for a `DONE:` (`done_problem` passes `finishing=True`) it also refuses
a checkout under `%USERPROFILE%\source\worktrees\<session-id>` with uncommitted work or a commit origin lacks, since
that work has not landed.

The master session is exempt. It runs for good and makes its next change in the same worktree, so its worktree
folder, landed worktree and branch are never leftovers: `leftover_problem` returns nothing when the `Closure`'s
`master` is set, which the live Closure reads from `master_session.runs_as(MASTER_SESSION_VARIABLE)`, the same test
that lets only the master stop on `IDLE:`. Verified by the master row in `tests/hooks/test_closure_leftovers.py`,
beside the leftover rows a session without the role still meets.

The session scratchpad, `<raw Claude temp root>\<project>\<session-id>\scratchpad`, is never a leftover. Temp cleanup
removes it; Claude Code refuses a bulk removal of it, and a removal per file asks the operator to approve each one.
A rule demanding it empty can only be met by moving files out of the temp tree, which defeats that cleanup.

A change that waits on the operator's commit is not done. The stop is a `QUEUED:` line waiting on the landing,
with the message block (requirement 4 of the `QUEUED:` rules above). Rows: `tests/hooks/test_closure_leftovers.py`,
`tests/hooks/test_closure_decision.py`, and for the merged branch `tests/hooks/test_merged_branches.py`.

## Unreadable input fails open; a crashing hook fails closed

A missing transcript, a corrupt transcript or a malformed payload gives the hook nothing to judge, and the stop
proceeds.

An unhandled error inside the hook is different: `failed_stop` blocks the stop as `block:error:<exception>` on
every call, retries included, because an unjudged stop must not pass as an earned one. The only exit is Claude
Code's own consecutive-block cap, so a crashing hook shows the operator a block loop naming the exception. Rows:
`tests/hooks/test_stop_entry.py`, `tests/hooks/test_stop_failed.py`.

## The suites

Each rule's logic is a unit row in a `tests/hooks/test_stop_*.py` file, called directly with every collaborator handed
in: a phase takes its bundle of ports (`Allows`, `Queues`, `Waits`, `Items`, `PeerWaits`, `Handoffs`, `Refused` and the
rest), and a row hands one of fakes, so no row patches the hook's own names, starts a process or touches disk. The
shared fakes are `tests/hooks/stop_bench.py`, the record builders `tests/transcript_records.py`. `decide()` takes a
`Decision` of bundle overrides and `judged_stop` a `Judging`, so a row of either judges the wiring without the live
readers. What only a real process proves (the launcher, the entry's stdin and stdout, a legacy encoding, the import
cost) is wiring under `integration/hooks/`.

The allow/block distinction is the whole point, and is the same one `PRETOOLUSE-HOOK.md` records: a row that cannot
separate "the hook blocked this" from "the hook said nothing" cannot verify the hook at all, so every row asserts the
signal or the reason, never only that the hook returned.

## Wiring

The Stop hook is registered by the project settings file the sample (`settings/settings.sample.json`) shows, with
the `STOP_LAUNCHER` constant, a `python -c` bootstrap that finds the clone through
`CLAUDE_PROJECT_DIR` and `HARNESS_ROOT`, so no profile path is written into a synced file. The plugin form
(`hooks/hooks.json`) runs `harness/launch_stop.py` by path. A hook's cost is read from the shared timing log and the
latency report (`python -m harness.entries.hook_latency_report_cli`), which takes timings over successful runs only
and charges a timed-out run its budget, since a timed-out record logs wall-clock until the cancellation was
recorded. A timed-out Stop hook emits nothing, so the stop proceeds: a read path that grows with the session fails
open on exactly the longest sessions, which is why every transcript read goes through the transcript's store and
reads only the rows past the ones it already holds.

## It must not suppress reporting

A block does not erase anything. The turn's text is delivered before `Stop` fires, so a finding stated in
a blocked message stays on screen; the continuation appends work after it. Findings are not lost by the
hook.

The real risk is behavioral: an agent that knows report-shaped turns get blocked can learn to stop writing
findings down and work silently instead, a worse failure than the idling this hook targets. The block
reason says so explicitly, and directs durable findings into the doc that owns the subject
(the repo's agent guide) before continuing, so that continuing cannot bury them.

It deliberately names no working document. Pointing agents at a temporary one teaches them to file
durable findings somewhere designed to be thrown away, and the hook reason is read by every agent on
every blocked turn, so whatever it names becomes the default destination.

## Checklist when changing the hook

1. Run Harness's gate; the Stop hook's unit rows, its wiring rows and the `Stop hook card lint` step are its steps.
2. A launcher change is registered only once every machine's checkout holds the new file, since `settings.json`
   syncs at once; read the settings reload lag in `PRETOOLUSE-HOOK.md` before judging a live change.
3. **Ask what each detector is scoped to, not just what it matches.** Every allow-granting check needs a defensible
   answer to "where in the message does this signal live?": questions are terminal, refusals are initial, tokens are
   line-anchored. A whole-message scan turns any long report into a search space and one subordinate clause into an
   exit. When a detector produces a false positive, fix its scope before its vocabulary: vocabulary only closes the
   phrasings you thought of.
4. **Pin a detector with a pair that differs only in the property you rely on, then break it and count the red.**
   For a scope change that property is position; for a vocabulary change it is the object or the verb. A narrowing
   removes matches, so the half that still matches cannot discriminate it: that half catches only a narrowing that
   went too far, one row per branch the constraint kept. Predict the number of failures before breaking it, and
   treat a different count as the finding.
5. **Run the change against a real transcript before trusting it**, a copy in scratch, and check both directions:
   the decision you expect and a control, an ordinary instruction holding the same words as the signal in the same
   position, which must still block.
6. **When adding a signal, write its negatives first** and measure its false positives over real operator messages.
7. **If a signal is corroborated by transcript evidence, add the row where the evidence is absent**, and its mirror
   where the evidence is stuck present; a corroborating signal without both is untested by construction.
8. **After editing a reason, check the wording both ways.** It must not contain a trigger at a line start (quoting
   the hook becomes a bypass), and what it instructs must still route into something a detector matches (a compliant
   agent gets blocked for obeying). That is why the reasons name the tokens inline, mid-sentence.
9. **Read the decision log first.** Every exit path appends `<timestamp>\t<session>\t<signal>` to `decisions.log`
   in the state directory: an `allow:<signal>`, a `block:<tag><n>` (prefixed `past-budget:` past `--max-blocks`),
   `block:error:<exception>` when the hook itself raised (`write_error` appends the traceback to `errors.log`), or an
   `eject:` signal. `facts.log` adds what the commit-state veto owed and called stale (`repos=`).
   `continuing_is_impossible` returns the signal's name rather than True, so a row asserts the signal that fired,
   never only the verdict: when two detectors share vocabulary, a verdict proves only that something allowed the stop.
10. **To audit past decisions, run the hook; never reimplement it.** A rewrite of the detectors measures the
    rewrite. Two traps in the transcript records: `preventedContinuation` is false for both outcomes and is not the
    discriminator, and the hook's own feedback is a meta user record, so a walk back to the operator's last turn
    skips it.
