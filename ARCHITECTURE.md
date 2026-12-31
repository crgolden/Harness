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
- **A reader shares delete, and a writer replaces in place.** Every read-only open in `file_io` passes `READER`, which
  shares read, write and delete on Windows. A record is written to a staging file that `replace_existing`
  (ReplaceFileW on Windows) puts in place of the old one, and a reader sharing delete never refuses that; `os.replace`
  is refused while any reader holds the target, so it only moves a staging file to a path nothing is there yet
  (`atomic_write.move_over`). Nothing retries a refused write: a reader that shares no delete is the defect.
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

## Artifact tool calls

Pages are read and written with the claude-artifacts MCP server's tools (`db_write`, `db_str_replace`, `db_get`,
`db_list`, `db_query`, `publish_files`, `publish_version`, `edit_version`). `harness/shared/artifact_db_calls.py` turns
each call into one internal form, an `ArtifactData` input for the db tools and an `Artifact` call for the page tools
(`publish_files`, `publish_version` and `edit_version` a publish, `delete_artifact` a delete, and `upload_asset`,
`copy_asset`, `copy_file`, or a `publish_files` carrying any file but the page or removing one, a publish with
assets), so every check judges one shape. The dispatcher turns the payload once, before any check runs; every transcript
reader turns the tool-use parts it reads. A page named by its UUID, bare id or URL is spelled as its short-id URL, so
the slug forms compare equal. The same module parses a result: its JSON summary, and the documents one per line
inside the `untrusted-document-*` tag (a `db_get` result holds the bare document, keyed by the path it asked for).

Every hook that judges page reads and writes asks `harness.transcripts.session` a keyed question about the page's
documents: the newest write of one document, whether a read of a collection succeeded after a point, the distinct
versions of the documents a read returned, the writes naming a field, the pages this session published. When a line is
appended, the transcript's store keeps one row per document a call writes, reads, publishes or gets back. Each
question is one index seek, or one step per distinct key, so its cost follows the rows and keys it asks about, never
the transcript's length. Every rule (an answered status, an unchanged write, a refusal's marker) runs on those rows at
read time. A call counts as landed only when its result has a success shape (`landed`).

## Session records

`harness/hooks/session_record.py` keeps one JSON record per session on its own machine, and
`python harness/entries/session_record_cli.py <verb>` is the only writer an agent uses. The verbs are `start`, `park`,
`withdraw`, `log`, `reply`, `answers`, `wait` and `show`. Nothing here calls the network: a sync service on the machine
sends the record to a store and brings back what the operator wrote.

| File under the records folder | Writer | Holds |
|---|---|---|
| `<session id>.json` | the command | the goal, items, questions, replies, log and commit messages, in the shape the store takes |
| `operator/<session id>.json` | the sync service | `answered` questions, what the operator `asked`, and each parked commit message seen on origin (`committed`) |
| `read/<session id>.json` | the command | which of those the session has printed |
| `told/<session id>.json` | the activity hook | which of those a tool result has announced, and the operator file's stamp then |
| `restore/<session id>.json` | `start` | a request for the record the store holds; the sync service deletes it once it has restored that record, or found none |
| `sync/status.json` | the sync service | `checkedAt`, when it last ran, and `failure`, what went wrong then or null |

- **The records folder is `agent-sessions` under the account root** (`claude_temp.account_root_of`), with the rest of
  the machine's state.
- **A session opts in with `start`**, which first asks the sync service for the record the store holds and keeps it if
  there is one. It is refused with no operator key set, or where the sync is failing, stopped or never ran, since a
  question parked there would reach nobody. Without a record, `refresh` writes nothing, so a session that began on its
  parking-lot page is unaffected.
- **Items and commit messages are projections**, never typed twice: each write rebuilds them from the declaration (its
  archive included) and the commit cards. The declaration and parking-lot commands refresh the record after they run. A
  refresh that fails is recorded as a hook error and fails neither command.
- **A parked question names the items it blocks**, and only those become pending. Printing its answer, or withdrawing
  it, frees them. The question, log and reply rules are `artifact_check`'s own.
- **A session with a record owes no page.** `recorded_questions.py` turns its questions into the documents a page would
  hold, each with its status, and every hook that judges a question reads those first: the Stop hook, the approval and
  declaration checks, the pending-item notice and the display mark. A session without a record is judged from its page's
  documents in the transcript. Answers already read from a page keep counting after `start`.
- **A commit card counts as shown once the record holds it**, so each save writes the card's published stamp
  (`card_owed.stamp_published`) that a page write otherwise earns.
- **Words count as the operator's only with a signature** (`signed_words.py`). A row's `signature` holds `signed`, the
  exact JSON text of its kind, session id, row id, words and time, and for an answer what was asked, and `value`, the
  RSA-PSS signature of that text (SHA-256, 32-byte salt, `rsa_pss.py`). Every reader takes the words and the question
  from the signed text, never from the row beside it, so an answer written by a script, or moved to another question
  or session, is no answer. `HARNESS_OPERATOR_PUBLIC_KEY` holds the public key. `committed` is unsigned: it only
  tells a session its commit landed. `protected_path_check` also refuses a file tool's write under `operator/`.
- **A lost declaration is rebuilt from the record.** When the declaration and its archive are both gone, the next
  save, declaration command or session start writes them back from the record's items before projecting them.
- **A working session is told of activity at its next tool result** (`invoke_session_activity.py`), once per entry. An
  idle one is woken by `wait`, which needs no open question.
- **`wait` prints what arrived and leaves it unread**, so `answers` still prints it if the waiting process's output is
  lost.
- **SessionStart reads these files** to restore a session's open work after a compaction or a resume (`open_work.py`)
  and to report a sync that is failing, stopped or never ran (`record_sync.py`). It marks nothing as read.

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
  and help line `stop_check.py` defines says the hook helps and names `BUGGED:`, no refusal runs past its line
  limit, and the consent reason assumes no turn.
- **`Hook-status data lint`** (`hook_status_data_lint`): `hooks.json` names every dispatcher check and hook module,
  only modules that exist and only test files some test file matches, with a Stop and a SessionStart row; every check
  the report names a denial by carries a reason long enough to find it by; each flowchart is a top-down `.mmd`;
  `page.html` carries its title and its dark tokens both ways.
- **`Parking-lot page lint`** (`parking_lot_page_lint`): the page template carries the session's name in its title and
  its id in the header as slots, the commit cards with their readiness (never ready beside a running gate) and written
  time, the withdrawn and answered questions, the ledger and the asks each with its fold, the Committed button and
  section, and no folded section that starts open.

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
