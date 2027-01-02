# Harness architecture

How the Harness code is laid out and the rules each part holds. The hooks' own designs are
[STOP-HOOK.md](STOP-HOOK.md) and [PRETOOLUSE-HOOK.md](PRETOOLUSE-HOOK.md); each skill's is its `SKILL.md`.

## Layout

| Path | What it holds |
|---|---|
| `harness/adapters/` | Every `*_io` module: the only code that touches the filesystem, a process, the network, a database or a module loader |
| `harness/entries/` | Hook entries, launcher targets and skill CLIs: thin, and the only importers of an adapter |
| `harness/ports.py` | The `Protocol`s logic takes; an adapter module satisfies them structurally |
| `harness/hooks/`, `harness/shared/`, `harness/skills/<skill>/` | Logic: it takes data or a port, never an adapter |
| `harness/launch_*.py` | The launchers settings.json names; each loads with the standard library alone, so a broken checkout still fails closed |
| `harness/failed_launches.py` | The line a launcher logs when its hook cannot load |
| `harness/started_version.py` | Which commit a running hook started on, and which modules it loads from that commit |
| `skills/<skill-name>/` | `SKILL.md` and thin `scripts/<cli>.py` bootstraps that put the clone on `sys.path` and call an entry |
| `tests/` | The unit tier, mirroring the package: generated data and in-memory fakes (`tests/fakes.py`), no disk |
| `integration/` | Adapters against their real dependency and entry wiring over checked-in data (`integration/data/`) |
| `settings/settings.sample.json` | The hook entries and `env` values for a project settings file, each hook a `-c` launcher finding the clone at `HARNESS_ROOT`; the gate's `Settings sample lint` step fails while it lacks a committed launcher or `HARNESS_ROOT` |
| `.claude-plugin/plugin.json`, `hooks/hooks.json` | The plugin form; `hooks.json` is written from `harness/shared/plugin_hooks.py`'s table by `python harness/entries/plugin_hooks_cli.py --write`, and the gate's `Plugin hooks check` step (`--check`) fails while the shipped file differs, a launcher it names is missing, or the manifest offers no messages option |

Two import-linter contracts in `pyproject.toml` hold the split: logic reaches no adapter and no entry, and a unit test
reaches no adapter and no entry.

**No docstrings.** A fact about a module lives here, in a hook's design doc or in a skill's `SKILL.md`; a rule a
test can hold is a named row; what a name cannot carry is a rename. The comment catalog's `docstring` rows enforce it.

## Adapters

- **Each function is one call that decides nothing.** A read or write raises what the operating system raised
  (`OSError`, and `ValueError` for text that is not JSON), so the caller keeps every recovery it had; a query
  (`is_file`, `is_dir`, `exists`, `stamp`) answers False or None for a path it cannot read. Any composition of steps
  is logic over primitive ports (`harness/shared/atomic_write.py`), unit-tested on `FakeFiles`.
- **A reader and a writer never refuse each other.** Every read-only open in `file_io` passes `READER`, which shares
  read, write and delete on Windows. A record is written to a staging file, and `replace` renames it over the old one
  with POSIX semantics (`FileRenameInfoEx`): a reader sharing delete never refuses that, and the name always leads to
  a whole file. `os.replace` is refused while any reader holds the target, and `ReplaceFileW` opens the new file with
  no sharing, so a read at that moment fails. Nothing retries a refused read or write: a reader that shares no delete
  is the defect.
- **`process_io` never raises.** A process that cannot start (no such program, an argument holding a NUL) comes back
  with `returncode` None and the start error as its stderr, so every caller judges one result shape. `git()` starts
  git with no fsmonitor daemon, no credential prompt, no console window and stdin closed.

## Path confinement

`allowed_paths` names the folders a command may open a path it was handed in: the workspace, the session worktrees,
`~/.claude` and the account's state roots (scratch, the account root and Gates' own). A path an argument or a file
names is resolved and refused when it lies outside every one. `allowed_paths.within` and `beneath` are the one test of
whether a resolved path lies under a folder; resolving stays the file port's. A transcript path is confined by the
transcript handler (`session.confined`), so no hook resolves one itself.

Confine a value where it enters: a hook's payload, a command's arguments, a path read out of a file. Never inside a
function other checks call with a path they already hold: `payload_path` reads a refused path as absent, so a check
there that finds nothing switches off, failing open.

## Messages

A hook's refusal is a fixed head and an overridable body. The body is a `messages.Message`, a string keyed
`<module>.<NAME>` whose text is the default, so a test reads it as the constant it is. An override file maps keys to
replacement text: the settings value `HARNESS_MESSAGES` names it (relative to the workspace), else a plugin's
`CLAUDE_PLUGIN_OPTION_MESSAGES`. A key the override lacks, a value that is not text or a template whose placeholders
differ from the default's renders the default, so no override changes a decision. The head, and any text a hook
matches when it reads its own output back (`STOP HOOK:`, the Stop hook's reason head, the gate protocol heads
`Blocked by the gate protocol` and `Gate protocol`), stays in code and is never a message. Text a body shares with
other bodies is a message of its own filled into a slot (`{opt_out}`, `{approval_route}`), as are values the module
owns (`{marker}`, `{plant}`, `{until_words}`): `gate_cadence_check.protocol_reason` fills them, so an override moves
them but never drops them. An override file may carry a `$schema` key; it is no message key.

A check never renders. It returns a `messages.Text`: `messages.text(message, **values)` for one message (a value may
itself be a `Text`), `messages.joined(separator, parts)` for several, `messages.concatenated(first, *rest)` for parts
with nothing between them (an absent part, None, is left out), and None for no reason: absence is null, never a blank
(CODE-STYLE rule 1), so an allow or defer carries None, and `is_verdict` refuses None beside a deny or an ask and a blank
reason anywhere. A `Text` reads as
its default rendering, so a test compares it with the default text, and it carries the message, values and parts, so
the output builder renders it once with the catalog it loaded (`messages.render`): the dispatcher's `respond`,
`post_tool_use`, `halt_output` and `unreadable_output` render through `Dispatch.catalog`. The dispatcher takes only a
`Text` as a verdict's reason or a reminder (`is_verdict`, `is_reminder`), so a check returning a plain string fails
closed. A message whose words a hook reads back and that no override may change is a `messages.Fixed` (the
dispatcher's failure tail, holding "end the turn with a NEEDED:", and the quarantine's stop reason): it renders its
default whatever the catalog holds, and the exported template leaves it out. A reader asks which message a reason
holds by key (`messages.holds`), never by its rendered words, so `ask_exit` finds a stopped gate's exit under any
override. Text kept on disk is stored as data (`messages.as_data`) and rebuilt against the module's messages
(`messages.from_data`), so a cached reason still renders under the catalog; a record naming a message the module
does not hold is computed again.

- `python harness/entries/messages_cli.py export <file>` writes every hook message's default, by key, as the
  template an override starts from, its `$schema` naming `messages.schema.json` beside it. The shipped copy is
  `messages/defaults.json`, beside that schema (`messages/messages.schema.json`: every key `<module>.<NAME>`, every
  value text), which an editor reads to check a copy's shape; `check` judges the keys and placeholders.
- `python harness/entries/messages_cli.py current <file>` fails while the shipped copy differs from a fresh export;
  the gate's `Hook messages export current` step runs it, so a message changed without its export fails the gate. A
  path to either command resolves inside this clone.
- `python harness/entries/messages_cli.py check [<file>]` names each override key no message holds, each value that
  is not text or no template, each placeholder set that differs, and each message keyed for another module; with no
  file it checks the one the settings name. SessionStart checks the file the settings name against the shipped
  export (`messages.problems_against_export`), so a session starts without loading every hook module.
- The `Hook source lint` step holds every message to its key, to one owner of each key, to being rendered, to
  holding no text a hook matches unless it is `Fixed`, to never being formatted directly (`.format` on the message by
  its own name or through its module's import alias), since only `messages.render` reads the override, and to never
  handing `messages.text` a module's prose constant that is no message, since an override would never reach its words.

## Session records

`harness/hooks/session_record.py` keeps one JSON record per session on its own machine, and
`python harness/entries/session_record_cli.py <verb>` is the only writer an agent uses. The verbs are `start`, `park`,
`withdraw`, `log`, `reply`, `chat`, `claim`, `release`, `handoff`, `taken`, `report`, `answers` and `show`. Nothing here calls the network: a sync service on the machine
sends the record to a store and brings back what the operator wrote.

| File under the records folder | Writer | Holds |
|---|---|---|
| `<session id>.json` | the command; the permission hook and the session states command for its permission requests | the goal, items, questions, replies, log, commit messages, claims, hand-offs, reports and permission requests, in the shape the store takes |
| `reports/<session id>/<kind>.html` | the command | the page of a report the record lists |
| `operator/<session id>.json` | the sync service | `answered` questions, what the operator `asked`, each parked commit message whose work is on origin (`committed`), under which origin `moved`, or `marked` as committed by the operator, the `handoffs` this session gave or was given, and the permission requests they `decided` |
| `read/<session id>.json` | the command | which of those the session has printed |
| `told/<session id>.json` | the activity hook | which of those the session has been told of, and the operator file's stamp then |
| `waiting/<session id>.json` | the permission hook | the process waiting on each open permission request |
| `restore/<session id>.json` | `start` | a request for the record the store holds; the sync service deletes it once it has restored that record, or found none |
| `sync/status.json` | the sync service | `checkedAt`, when it last ran, `failure`, why nothing could be carried or null, and `problems`, what alone could not be or null |
| `sync/turn.json` | the sync service | the queued run whose turn came because the operator changed the run queue: `sessionId`, `repository`, `headSince` |

- **The records folder is `agent-sessions` under the account root** (`claude_temp.account_root_of`), with the rest of
  the machine's state.
- **A session opts in with `start`**, which first asks the sync service for the record the store holds and keeps it if
  there is one. Where the sync is failing, stopped or never ran, it starts the record on this machine alone and says
  so, and the sync sends it once it works again: a store only adds and updates rows, so nothing it holds is lost. With
  no operator key set it also starts, and says that no answer given in the operator's app counts. Until a session has a record, the goal check lets it do no work, and `refresh` writes nothing.
- **Items and commit messages are projections**, never typed twice: each write rebuilds them from the declaration (its
  archive included) and the commit cards. The declaration and parking-lot commands refresh the record after they run. A
  refresh that fails is recorded as a hook error and fails neither command.
- **A parked question names the items it blocks**, and only those become pending. Printing its answer, or withdrawing
  it, frees them. The question, log and reply rules are `record_rules.py`'s. A question states its context,
  recommendation, options and the authority only the operator holds. It never asks about landing a change, running
  the session's own gate or putting off a defect, and never repeats an answered one unless its context says why that
  answer does not settle it.
- **Every hook that judges a question reads the record** (`recorded_questions.py`), which gives each question its
  status: the Stop hook, the approval and declaration checks, the pending-item notice and the display mark.
- **A signed answer counts as the operator's words** (`operator_words.operator_texts`), so an approval, an acceptance
  check or a dropped item can quote it exactly as it quotes a chat message.
- **A commit message keeps its time while its text stays the same**, however often its card is written again, so the
  operator's mark on it holds. The same text used again after it landed is a new message.
- **Any commit puts an open card out of date**, whatever its message or the card's readiness said. Where the checkout
  still holds uncommitted work, `answers` says origin moved, and the session writes the card again for what is left.
- **A question asked in chat is recorded with its reply** (`chat`, the record's `chatAsks`). It must quote a chat message
  of the operator, whose time it takes, and the same question of one message is recorded once. `goalAskedAt` is when the
  goal in force was set. Both keys are absent until there is something to say, so a store that does not know them still
  takes the record.
- **The operator's mark is not a landing.** `answers` tells them apart, and tells when a mark was taken back.
- **Known credentials are removed from everything a record holds**, a report's page included (`redaction.py`), and from
  run results and a caretaker run's outcome.
- **A commit card its checkout has outgrown reads as not ready, with the reason** (`card_owed.outdated`): a file was
  edited after the card read ready, or its gate record no longer matches the card.
- **Words count as the operator's only with a signature** (`signed_words.py`). A row's `signature` holds `signed`, the
  exact JSON text of its kind, session id, row id, words and time, and for an answer what was asked, and `value`, the
  RSA-PSS signature of that text (SHA-256, 32-byte salt, `rsa_pss.py`). Every reader takes the words and the question
  from the signed text, never from the row beside it, so an answer written by a script, or moved to another question
  or session, is no answer. `HARNESS_OPERATOR_PUBLIC_KEY` holds the public key. `committed` and `moved` are unsigned:
  they only tell a session what reached origin. `protected_path_check` also refuses a file tool's write under `operator/`.
- **A lost declaration is rebuilt from the record.** When the declaration and its archive are both gone, the next
  save, declaration command or session start writes them back from the record's items before projecting them.
- **Claims, hand-offs and reports are `session_board.py`'s.** Each list appears in a record only once the session uses it,
  so a record still suits a store that does not know them. A claim is never refused: it names the other sessions on this
  machine whose claims overlap, because a checkout is shared only on its own machine.
- **A hand-off is unsigned, since another session wrote it.** Its printed line says so, and nothing reads it as the
  operator's words. Only the session it names can take it, once.
- **A report's page is written before the record that lists it**, so a page that could not be written leaves no row. The
  sync service keeps a page the store has no row for yet and sends it on a later pass. The audit's staleness check
  reads the time of the record's `session-audit` report (`declared_items.stale_report`).
- **A working session is told of activity at its next tool result** (`invoke_session_activity.py`), once per entry. An
  idle one is woken: SessionStart hands Claude Code the operator file and the turn file to watch (`watchPaths`), and
  the `FileChanged` hook, registered with `asyncRewake`, exits 2 with whatever is new. Nothing runs while the session
  is idle. Claude Code documents both halves but not their use together, so test it again after an upgrade.
- **Only `answers` marks an entry read, and only once it is printed**, so a lost notice or a broken pipe loses nothing.
- **SessionStart reads these files** to restore a session's open work after a compaction or a resume (`open_work.py`)
  and to report a sync that is failing, partly failing, stopped or never ran (`record_sync.py`). It marks nothing as read.

## Permission requests

When Claude Code is about to ask for permission in a session with a record, `permission_requests.py` adds the call to
the record's `permissions` and waits for the operator's decision in `operator/<session id>.json`. The terminal's own
prompt stays usable, and the first answer wins.

- **A decision counts only for the call it was signed for.** The signed text holds the request's id, tool and detail, and
  all three must equal the waiting request's own.
- **The operator sees the whole call or is not asked.** The detail is every field of the tool's input, with known
  credentials removed. A call longer than `LARGEST_DETAIL` is left to the terminal, never cut. So are `AskUserQuestion`
  and `ExitPlanMode`, which need more than an allow.
- **A request closes in one of four ways**: the hook ends with its decision, a result for the same call arrives (the
  terminal allowed it), the transcript shows the call ended (the terminal denied it, which runs no hook), or its waiting
  process is gone. The session states command checks the last two.
- **The operator's time is not the hook's.** The wait for a decision is left out of the time the hook logs and is held
  to its budget by.

## Session states

`python harness/entries/session_states_cli.py` prints, as one JSON array, each session with a record on this machine that
is running or was seen in the last week: when it stopped, or null while its process runs, and its newest steps from
the end of its transcript (`harness/hooks/session_states.py`).

- **Running is read from the process**, never from the record, because no hook runs when a terminal is closed. The
  session registry may hold other machines' files, so only an entry of this machine's process domain counts.
- **Credentials are removed before anything is cut or printed** (`redaction.py`): the value of every setting whose name says
  it is one, in this process's environment and the settings files, and text in the shape of a key, token or password. A
  settings file that cannot be parsed fails the command, since its credentials would be unknown.
- It needs `HARNESS_WORKSPACE`, as the run results command does.

## Caretaker runs

`python harness/entries/caretaker_run_cli.py run` works one event with nobody watching. It reads the event as JSON on
standard input, starts or resumes a headless `claude -p` session for it, and prints how that ended as JSON
(`harness/hooks/caretaker_run.py`). A service that keeps the events runs it, one process per attempt.

| Outcome | When |
|---|---|
| `completed` | the run ended, every declared item is closed and every declared acceptance check passes; carries its `reply` and `followUps` |
| `waiting` | the run deferred a question, or every open item waits on one; carries the `question` |
| `postponed` | the session is still running, or a usage limit, sign-in or server failure ended it |
| `failed` | anything else, a run that says it is finished with an item open included; carries the `failure` |

- **The caller judges nothing.** Each event is one declared item, and the outcome is read from the declaration, never
  from what the run says about itself.
- **A question ends the run and keeps its place.** The agent parks it, then calls `AskUserQuestion` with the parked id
  first. `caretaker_hooks.py` defers the call while the question is open. The next run resumes with no prompt, the
  hook fires again, and it hands over the operator's signed answer. A question never parked is denied, and so is one asked while another item
  can still be worked.
- **Two processes never write one transcript.** A run is postponed while the session's process, or the command that
  started its latest run, is alive.
- **An outside event's text is data.** Unless the source is `operator` or `timer`, the text goes to a file the prompt
  names, and never into the prompt. What to do with it comes from the section `Events from <source>` of the
  instructions file, where there is one. A `follow-up` is such text too, because the run that wrote it had read outside
  words. It can only name a section of the file `HARNESS_CARETAKER_INSTRUCTIONS` names (`--section`), which the later
  run follows as it stands on origin's default branch (`caretaker_instructions.py`). The rest stays data.
- **A run needs no sync service in its own account.** Where none carries its record, the record starts on this machine
  alone, as an interactive session's does.
- **Nothing waits for a permission prompt.** The run names an MCP tool as its permission host (`permission_host.py`)
  that denies every request. A headless session is offered `AskUserQuestion` only when it has one.
- **The run gets its hooks on its command line**: the dispatcher and tool-result hooks, the question hook, its own Stop
  hook and a `StopFailure` hook. The interactive Stop hook, prompt check and permission hook are left out. The
  user's settings load, and the workspace's shared ones, without which no workspace skill is offered. The
  workspace's `settings.local.json` does not, so hooks registered there never run a second time. Register none in the
  other two, and put what the hooks need in the user's settings or the calling service's environment.
- **Its Stop hook refuses while an item can be worked**, `MAX_BLOCKS` times. After that the outcome is `failed` and the
  caller decides on another attempt.
- **`follow-up <name> <due> <body>`** queues later work from inside a run. It leaves with the outcome of the completed
  run, so a run needs no credential to set one.

## Session commands

`python harness/entries/session_command_cli.py` carries out one command the operator gave from the service's app. It reads
`id`, `sessionId`, `action` (`start`, `resume`, `stop`) and `message` as JSON on standard input and prints `outcome`
(`done`, `refused`) and `detail` (`harness/hooks/session_command.py`).

- **A session started or resumed this way is an ordinary one**, run by `caretaker_run_cli.py` with every settings source,
  so the workspace's own hooks judge it: SessionStart, the prompt check, the goal check, the permission hook and the
  Stop hook. The command answers once the session is open, and the run goes on without it. A run that ends before
  that is refused with its reason.
- **The message opens the goal where none is in force**: it is sent as `/goal <message>`, which Claude Code records
  itself. Where one is in force it is sent as written. A headless prompt carries no human origin, so no check takes
  its words for the operator's approval: that needs a signed answer.
- **The operator can answer its permission prompts.** The permission host waits as long as the permission hook does
  (`permission_host.UNANSWERED_AFTER_SECONDS`) and denies only then. Whichever answers first decides.
- **A session that already works a service's events stays a caretaker run** when a message reaches it.
- **An open session is never resumed**, for the reason a caretaker run is postponed. The operator sends it a message instead.
- **A message sets a caretaker run's deferred question aside.** The run resumes with the message as its prompt; the question stays parked, and
  its answer still arrives as activity.
- **Stop ends the session's process and everything it started.** Nothing gentler exists for a session in a terminal. The
  process comes from the session registry and is matched by its start time, so a reused process id is never ended. Stopping
  a run that works a service's event counts as a failed attempt at it.

## Run queue

`python harness/entries/run_queue_cli.py <verb>` sends one action to the service that keeps this machine's run queue and
prints its answer, one line of JSON. The verbs are `list`, `join`, `leave`, `expire`, `start` and `hand-over`
(`harness/shared/run_queue.py`). There is no verb that reorders the queue: only the operator does that, in the service's
app.

- **It speaks over the named pipe `HARNESS_RUN_QUEUE_PIPE` names**, and only to a pipe this account owns. The service
  holds the credential for the app, so no session does.
- **It exits nonzero when no answer came**: no pipe named, nobody listening, another account's pipe, or a pipe closed
  early. Its caller then uses its own queue.
- **A turn the operator's change caused arrives as a session's activity**: `answers` and the activity hooks read
  `sync/turn.json` with what the operator wrote. It is unsigned, since it only says that a run may start.

## Run results

`python harness/entries/run_results_cli.py` prints the latest run of every checkout of every gated repository as one JSON
array (`harness/shared/run_results.py`), for the service that sends it to the app. Whether a run is `current` is
`gate_status`'s own judgment, made here because only this machine holds the checkout. A checkout with no record is left out,
and a verdict the module does not know fails the command, so a new one is never sent as something else.

It needs `HARNESS_WORKSPACE`, `GATE_LIBRARY` and `GATE_STATE_ROOT`. A service started outside a session has none of them
and must set them for it.

## Docs checks

Each is a fast manifest step of its own, in no test tier. Its matchers are unit-tested over generated data, and its
entry judges the shipped files:

- **`Hook source lint`** (`hook_source_lint`): the modules the Stop hook loads first import no part of it; the Stop
  hook binds no module-level name twice; every row of its refusal table names a value a decide phase assigns; no function outside `harness/transcripts` reads a session
  transcript, builds a store query, boundary or transcript mark, reaches `harness.transcripts.session` past its
  public names or imports another part of the package, and no store query asks for a bookkeeping line type, which is
  Claude Code's own file bookkeeping (`transcript_read_lint`, whose rules are in [TRANSCRIPT-READS.md](TRANSCRIPT-READS.md)); every `python` or `pwsh -File`
  command a hook message backticks for the agent to run passes the shell rule where its program is allowed
  (`shell_command_rules.refused_message_commands`, each template slot filled first); no hook handler catches
  `Exception` and discards it; no module the dispatcher reaches in process exits (`sys.exit`, `raise SystemExit`,
  a parser's `error`) outside its `__main__` block; and every table of the transcript store is defined as
  `harness/transcripts/landed-tables.json` holds it, since a changed one is laid out again on every machine.
- **`Stop hook card lint`** (`stop_hook_card_lint`): judges the Stop hook's code, never a document: every refusal
  and help line `stop_check.py` defines says the hook helps and names `BUGGED:`, and no refusal runs past its line
  limit.
- **`Hook-status data lint`** (`hook_status_data_lint`): `hooks.json` names every dispatcher check and hook module,
  only modules that exist and only test files some test file matches, with a Stop and a SessionStart row; every check
  the report names a denial by carries a reason long enough to find it by; each flowchart is a top-down `.mmd`;
  `page.html` holds every slot the report fills.

A doc never restates a fact the code owns: it names the constant or file that holds it, so no step compares a
document with code. The `Tree source lint` step (`markdown_read_lint`) enforces that: no file under `tests/` or
`integration/`, no step entry `gate.steps.psd1` names and no module such an entry imports joins the repository's own
root (`harness_root`, `__file__`) with a markdown file name, following module constants and imports to find either;
its planted readers prove each run that the rule still finds both shapes and passes a JSON file and a fixture root.

## Verdict ledgers

`verdict_ledger` is the one ledger every audit skill configures with its rows file, its verdicts, the proof each
needs, an optional extra column and checks of its own. A ledger folder holds the rows file the audit's inventory
writes (its first column the row id, under one header line) and `verdicts.tsv`, which only the ledger appends: stamp,
id, verdict, evidence, then the extra column. The latest verdict per id wins, only ids in the current rows file
count, and `bulk` validates every row before appending any, so one bad row leaves the ledger unchanged.

## Operator tools

- **`python -m harness.entries.span_report_cli`** reads every hook's day logs, prints each registered event's times and
  its runs over budget, and exits 1 naming any registered event with no timed run since the start. It then takes each
  span's median, 95th percentile and maximum over the lines stamped at or after the start, prints every span whose
  95th percentile is over `--threshold-ms`, then a line counting them. `--since-landed <file>` starts at the commit
  that added that file, and fails in a checkout that has not landed it.
- **`python -m harness.entries.recover_claude_files_cli`** (`--sources`, `--list [--filter]`, `--recover <substring>
  --out <dir> [--dry-run]`) rebuilds a lost file's text from the Read, Write and Edit records of session transcripts.
  Claude Code's `cleanupPeriodDays` ages transcripts out, so copy what matters out early.
- **`python -m harness.entries.apply_instruction_proposals_cli <export folder>`** checks the master's `audit-edit`
  hand-off rows an attended session exported, one row at a time, and writes nothing: `READY` (the target's sha256
  matches and `old` occurs once), `STALE`, `NOT-FOUND`, `AMBIGUOUS`, `MISSING`, `OUTSIDE` (beyond every allowed
  folder, never read), `BY-HAND` (free-text edit) or `SKIPPED`, with the diff of a structured edit. A target's `%NAME%`
  expands from the environment handed in; a name it lacks stays unexpanded and reads `MISSING`.