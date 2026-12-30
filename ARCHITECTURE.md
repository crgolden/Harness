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
  its id in the header as slots, the withdrawn and answered questions, the ledger and the asks each with its fold,
  and no folded section that starts open.

## The page of changes

The operator commits and pushes every change, so one page lists each checkout of the workspace with something left
to commit or push, and says for each `Commit and push this`, or `Nothing to do yet` and why. No session writes it or
keeps it true: every load reads git, the gate records, the gate slot and queue, the sessions running on the machine
and the saved commit messages, and a change leaves the page once it is on origin.

- `harness/shared/commit_page.py` decides what each checkout is told and builds the markup from the `Reads` it is
  handed; `harness/hooks/commit_page_reads.py` makes the live ones. A checkout whose files or commits git could not
  read is listed with the error, never left out.
- `harness/entries/commit_page_cli.py serve` listens on the loopback address alone, at the port
  `HARNESS_COMMIT_PAGE_PORT` names, and answers only a request whose `Host` is its own address, so a page from
  another site cannot read it through a name that resolves here (`harness/shared/commit_page_server.py`). It has no
  control and takes no input. Each load renders in a process of its own (`render`), so an edit to the code shows on
  the next load.
- SessionStart starts it and gives the operator its address (`session_start.commit_page_step`); a second start finds
  the port in use and ends. With the variable unset there is no page.
- `parking_lot.py commit <Repo> <message file>` saves the message the page shows. The newest message any session
  saved for the checkout is shown, unless the checkout has a commit made since.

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
