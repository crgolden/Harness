# Transcript reads

Every read of a session transcript goes through one handler, `harness/transcripts`, and everything outside it asks
one module, `harness.transcripts.session`, a question and gets typed values back: no raw line, record dict, byte
offset, store query or boundary crosses out, and no transcript path either. Code outside holds a transcript only as
an opaque `handle.Session`. This file lists the handler's parts, how its questions read, and what the rules
enforcing it cannot see. The design is in STOP-HOOK.md, "No stop re-reads the whole transcript".

## The handler

| Module | Holds |
|---|---|
| `harness/transcripts/session.py` | The handler: every question and its typed answer; every other definition in it opens with an underscore |
| `harness/transcripts/handle.py` | The one other module reached from outside: `Session`, the opaque handle every question takes first, holding its transcript's path in a private field; `split` gives a hook payload's handle and the payload without its transcript key, `of` the handle alone, `named` one from a command line's path, `EMPTY` the handle of no transcript. It alone spells that key, and it imports no other part, so importing it loads nothing else |
| `harness/transcripts/store.py` | All SQL: `Query`, `Boundary`, `records`, `since_stored`, `indexed_rows`, `goal_reads`, `input_reads`, `pending_peer_asks`; each rule flag's partial indexes; the cursor and its fingerprints |
| `harness/transcripts/columns.py` | `native_of(record)`: a record's own fields, stored once at append; `row_of(line, start)`: its row, parsed once, whose every rule flag is judged from the stored line only when a question asks for it |
| `harness/transcripts/audit_rows.py` | The session-audit catalog's parsers and its independent recount route |
| `harness/transcripts/transcript_file.py` | The raw primitives: `placed_lines`, `scan`, the fingerprints |
| `harness/adapters/store_io.py` | The only `sqlite3` user |

A place in a transcript crosses out only as a value session handed out: `TranscriptMark` (a byte place, persisted as
a plain integer), `TranscriptOrder` (a row's order), `InputMarker` (which operator input a deferred refusal was
made against, persisted as text) or `TranscriptStamp` (the file's size and modified time, telling a caller whether
the transcript changed since it last asked). A caller may hold, persist and compare them, and reads a persisted mark back
through `persisted_mark`; only session builds one, sizes a transcript (`end_mark`) or does arithmetic on its bytes.
A transcript file's path is built only by session too (a caller may name a folder to list): `in_project` resolves a
session id inside a project folder, refusing one that leaves it, `chain_link` does so in the folder of a transcript in
hand, and `by_id` finds a session's newest transcript across the project folders. `confined` holds a handle to the
allowed roots (the empty handle outside them), `transcript_identity` resolves one to the file it names, and
`projects_folder` and `workspace_projects` name the projects folder and a workspace's project folder in it, and
`memory_folder` the memory folder beside a transcript, so a caller never spells any of them. Nothing a caller persists or prints
holds a path: a persisted reference is the session id (`session_id`, or `known_session_id` when a payload may name it
first), resolved back through `in_project` or `chain_link`, and a message names the session id.

Every question takes its subject by position and its port by keyword: `transcripts=` for a question read through the
store, `files=` for one that reads the file itself.

## How a question reads

A question taking `transcripts` reads through the transcript's store. A call costs the bytes appended since the
store's cursor, plus the candidate rows its query's indexes name, from the newest boundary row when it names one: a
seek costs the candidates it passes before its match, and a question for a set costs the rows of its answer
(`tests/transcripts/test_store_plans.py` holds each flag's seek to the same SQLite steps over a grown
transcript). A store is built in one read of its transcript, and only when there is none: a transcript no hook call
has indexed on this machine (a build a killed process left goes on from its last saved chunk), a corrupt store, a
store `cache_sweep` removed (one unused for `STALE_AFTER_SECONDS` whose transcript no longer exists: a store names
its transcript, and one whose transcript exists is kept), a rewritten transcript (its head or tail
differs from the fingerprints its store holds, and every table's rows are deleted), or a store whose `records` or
cursor table is missing or differs from the code's definition (`store.KEPT_TABLES`). Every read compares each stored
table's definition with the code's, so a changed column is never missed. `harness/transcripts/landed-tables.json` holds
every table's definition as it landed, and the `Hook source lint` step fails when the code's differs: changing `records` or the
cursor table would read every transcript again on every machine. A derived table that is missing or differs
(`store.REFILLED_TABLES`) is laid out again with every other derived table and refilled from the stored `records`
bodies, reading no transcript byte; a progress row in the cursor table lets a refill a killed process left resume
where it stopped. A changed rule or index set reads no transcript byte: every read
compares the store's indexes with the ones the code names, drops a differing one and creates a missing one from the
stored rows, and lays out every judged table again when one is missing or differs (a floor without its answers would read as
nothing said), so those verdicts are judged again from the stored rows. A flag index is named by its branch (`store.Branch.name`), never by its place among a flag's branches, so a
changed branch rebuilds its own index and no other. A question that cannot answer returns an
`Unavailable` member saying why: `MISSING` for a transcript never written (only a `FileNotFoundError` on its open)
or a folder `transcripts_in` is asked to list that does not exist,
`STORE` for a store that cannot be read, `UNREADABLE` for a transcript `swept_operator_messages` could not read (the
other store-less questions raise the `OSError`).
`session.known` raises any of them as `Unreadable`, `session.otherwise` gives the caller's stated default, and
`session.known_unless_missing` gives the default for `MISSING` alone. A caller judging one answer takes the
missing case from that answer; only a caller whose own result is the report of a missing transcript, ahead of
several questions, asks `session.transcript_present`. A store found corrupt is removed and built again once.

Every question asked inside one `session.one_read()` (the dispatcher's whole call, its quarantine check and goal
sweep included, the Stop hook's sweep and judgment, the prompt and triage Stop hooks) shares one read of each store: the first question takes the store's lock, opens the transcript,
appends its new lines, pins a read snapshot, keeps the unended tail line's bytes (the ones that same read found after
the last line end, since Claude Code writes the transcript while a hook reads it) and lets the lock and the transcript
go; every later question, from any thread, reads that snapshot, so one hook call costs one advance and its questions
agree on one transcript state. A question asked outside one is its own scope. A write (a judge's verdict) takes the
lock on a connection of its own and reads its result back there, since the snapshot cannot see it; the pin keeps the
verdicts written in its scope, so a later question in that scope reads them too. The snapshot is
closed under its turn when the scope ends, leaving the write-ahead log beside the store, so a closing hook neither
waits for the lock nor writes to disk while the calls beside it wait; one that finds the log at
`CHECKPOINT_LOG_BYTES` takes the lock and folds it into the store. A question reads only through its pin's own snapshot: one that
finds that snapshot closed or replaced (`StoreError.stale`) drops that pin and takes a new one, keeping the store, where a corrupt
store is removed and built again. Where a transcript's store is, and which subagents a session has, are worked out once
in that scope.

A caller asks about a session, never about its files: the questions whose answer spans a session's work
(`edited_files` and its narrower forms, `judged_targets`, `judged_targets_since`, `edits_named`, `edits_since`,
`running_tasks`, `open_launches`, `task_launch`, `known_uses`, `newest_history_gates`, `matrix_requests`) cover its
subagents themselves, and one that can be asked about the session alone takes `alone=True`. A session's store keeps
what each subagent answered, in `answers`, by the statement and its values under the stored layout, beside the
subagent file's size and modified time in `subagents`. While that file is unchanged its answers come from the
session's store, and a name, call or task it never held is ruled out from a kept listing, so a finished subagent's store
is not opened again. A changed file drops its answers and it is asked again; a judge's verdicts written to a
subagent's store drop them too, under a generation number, so an answer read before the write is never kept after it.

A question keeps no state between calls. A store keeps four kinds of judgment, each by the judge's name
(`judge_names.judge_name`: its module and qualified name), so a renamed rule starts a new judge:

- a classifier's verdict on a tool call: `session.judged_calls` stores it by the call's id in the `verdicts` table,
  the first verdict standing, and judges only the ids it holds none for;
- the leads of every operator record's words: `store.phrase_matches` keeps, in `phrases`, the record's normalized
  words from each start of a letter-and-digit run, cut to `columns.LEAD_CHARS`, and the offset read through in
  `judged`, so each record is read once whatever is asked of it, and a later ask reads only the records appended
  since. An operator-message question (`operator_messages_saying`, a test and the words it looks for) seeks the leads
  the key's normalized words open and runs the test only on those records, so a key never asked before costs a seek,
  not a walk. The test must accept only texts holding the key at the start of such a run: a phrase found only inside a
  longer word is never answered. A positive mid-turn removal brings the attachment its command sourced, so a mid-turn
  message and its attachment still count as one;
- a running tally of a weight per record, asked with a key: `store.judged_tally` keeps the sum and the offset summed
  through in `tallies`, and a later ask adds only the records appended since. `marked_feedback_count` (the marker)
  and `reviewer_session`'s tool-use count ask this way;
- the records a test accepts, asked for the newest one: the test's positives go in `asks` and the offset judged
  through in `judged`, so a later ask judges only what was appended since and the newest is one seek, never a walk
  back past records the test refuses. `newest_write`, `newest_write_on_any_page` and `newest_doc_writes` judge
  document writes this way, `page_calls` judges which page read starts its window (the newest full read; with none,
  only this turn's calls), and the peer-message check judges deliveries. The page reads and
  writes are judged in the order their results landed (`store.SETTLED_USES`), each once, so a call with no result yet
  is not judged, holds back no later call, and is judged whenever its result lands.

A rewritten transcript drops every one with its rows.

These questions read the file itself, with no store, because they serve reports and skills that read every
transcript in a project folder or a synced copy, where building a store per file would cost a full read each:

| Question | Reads |
|---|---|
| `audit_lines`, `WindowWalk.lines` (one walk per chain, so a failed result names a call an earlier transcript made), `prompt_lines`, `uuid_line`, `first_reply_after`, `question_events`, `recount`, `compacted_from`, `tail_digest` | the session audit's chain, from its persisted marks |
| `transcript_tail` | the last `_TAIL_BYTES` of a live session's transcript, for hook status |
| `user_text_chunks`, `hook_activity`, `files_seen` | whole transcripts, for the stop-question report, hook timings and file recovery |
| `swept_operator_messages` | whole transcripts, through the same classifier as `operator_messages_saying`, for the memory audit's quote check |
| `write_tail_cut` | the last `_REPLAY_TAIL_BYTES` before a stop, copied out for the misfire replay |
| `transcripts_in`, `transcripts_under`, `transcripts_beside`, `with_subagents`, `recent_peers`, `by_id`, `transcript_for` | a folder's listing: each transcript's handle and modified time (`transcripts_in` answers `MISSING` for a folder that does not exist), the transcripts beside one in its project folder, a session with its subagents, the peers written within a window, a session's newest transcript across project folders, and the transcript a command line names by path or by session id |
| `transcript_stamp`, `end_mark` | the transcript's stamp and size, never its bytes |

## The rules

`transcript_read_lint` runs in the `Hook source lint` step. It learns the handler from the source it parses, never
by importing it: the handler is the one module of `harness/transcripts` that no other module of it imports. From
that module's source it takes its public names; its marks, every public class whose one base is `int`, `str` or a
`tuple`; and its mark readers, every public question whose return annotation names a mark and that takes no port (a
question asking the transcript, such as `end_mark`, takes its port by keyword, and a path is no persisted value).
The handle module is the one other module of the package, importing no other part, whose public class a public
question of the handler takes as its first parameter (`handle.Session`). From its source the rules take its public
names, its classes, their private fields, and the values of its private top-level string constants. A package
holding no handler or more than one, a handler missing marks or mark readers, or a handler taking no handle module
or more than one, fails the step.

Over every module under `harness` outside `harness/transcripts`, and every skill script under `skills`, it fails on:

- a store `Query` or `Boundary` built outside the handler;
- a mark built outside the handler, or a computed value handed to any handler question (in an argument by position or
  keyword, or in a local the function assigned it to): a place in a transcript is the handler's to compute, and
  `persisted_mark` reads back only what was persisted. Text joined with `+` is not arithmetic.

Every source is read with its relative imports resolved to absolute module names first (`from ..transcripts import
store` is judged as `from harness.transcripts import store`), so each rule below sees one spelling of a module.

Over those modules and every module under `tests` outside `tests/transcripts` and under `integration`, it fails on:

- a reach of `session` or `handle` past its public names, through `session.X`, an import under another name, the
  module imported whole or its full dotted name, or `from harness.transcripts.session import X`; the public names are
  the module's own top-level definitions without a leading underscore, read from its source, so a name it imports
  and every module attribute (`__dict__`) are off the surface; a parameter or local that shadows the name is not a
  reach;
- `session` or `handle` handed on as a value (assigned, passed, or read through `getattr`), past which no rule can
  follow it;
- an import of any other module of `harness.transcripts`, or of the package whole (`from harness import
  transcripts`, `import harness.transcripts`);
- a reach of a handler name through another module that imports it (`goal_pin.session.X`, `from harness.hooks.goal_pin
  import session`), or a dotted `harness.transcripts.<part>` other than the handler's or the handle's own spelling; a
  name the other module defines itself is its own, not a relay;
- a string naming the handler package or a module in it, or strings added together that do
  (`"harness." + "transcripts.store"`), which `importlib` or `sys.modules` would load past every import rule;
- a handle class named anywhere as a value, which is how one is built or handed on (`handle.Session(path)`,
  `map(handle.Session, paths)`, `handle.Session.__new__`, `Maker = handle.Session`, a default argument, a return, a
  list element, a conditional, a walrus, a `for` target's iterable, `a or handle.Session`, through the module under
  another name, or the class imported under another name), when only a public function of `handle` or a question of
  the handler builds one; naming the class as a type (an annotation, a `type` alias, a type parameter's bound or
  default, a subscript such as `Callable[[handle.Session], ...]`) is no build, and a same-named class of another module is not a handle;
- a read of a private field of a handle class (`transcript._path`);
- a string, or strings added together, spelling a private value of `handle` (the hook payload's `transcript_path`
  key), so a payload's transcript is read only through `handle.of`.

Over every module under `harness`, the handler included, it fails on a store query whose `types` name a bookkeeping
line type: those lines are Claude Code's own file bookkeeping, never part of the session's conversation. The store
keeps them like any other line, and a query naming no type leaves them out.

With no path outside the handler, no rule follows one: a transcript crosses out only as a handle, and the rules hold
every way past it (building one, opening one, spelling the key a payload carries it under, reaching a private name
of `handle` or `session`, importing another part). Its planted controls (`transcript_read_lint.control_problems`),
one of each sign per rule, fail the step if any of these stops being seen or starts flagging what it should not.

The rules cannot see:

- a handle built from an instance's own class (`type(transcript)(path)`, `transcript.__class__(path)`);
- a handle opened without attribute syntax: `getattr` with a computed name, `vars()`, `transcript.__dict__`,
  `object.__getattribute__`, `dataclasses.replace`, `dataclasses.asdict`, `dataclasses.astuple`;
- a path composed outside the handler and handed to `handle.named`, which takes a command line's path as given;
- the payload key spelled by anything but a literal or literals added together (an f-string, a `join`, a
  `.format`, a value read from a file or a setting);
- a transcript path a caller reads from a file, a setting or a command line itself and opens without a handle;
- arithmetic on a mark a caller holds and never hands to a handler question (`mark - 1` compared or persisted), or a
  computed value carried through anything but a local name into a question.

Any of these is still a defect: ask the handler a question instead. The runtime guard below catches a read the
rules miss.

## The runtime guard

The unit suite catches at run time what the rule cannot see. `tests/fakes.py` records, for every use of a file in
`FakeFiles` (`stored`, which every content read goes through, the file probes `exists`, `is_file`, `modified` and
`attributes`, `real_path`, every write and removal, and both ends of a `replace` or a copy; a folder listing, and
any use of a path the fake holds as a folder, is no transcript use), the nearest module under `harness` on the call stack, unless a frame under `tests` that is not
`fakes` itself and not a method of a `FakeFiles` (a subclass a test defines included) comes first (a bench's fake
that harness code calls is the test's own use), and
`fakes.reads_held_to_the_handler`, which `tests/conftest.py` wraps around every unit test, fails a test in which a
path the handler read was also read, written or removed by a module under `harness` outside `harness/transcripts`
(`reads_outside_handler`). A path counts as a transcript once the handler reads it, so no test names its transcripts;
a test's own read is no reader. `tests/transcripts/test_transcript_guard.py` holds a planted read of each sign, a
row of each sign driving `reads_held_to_the_handler` itself, and a row that fails when the conftest fixture stops
wrapping every test.
