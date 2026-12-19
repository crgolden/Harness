# Transcript reads

Every read of a session transcript in a hook goes through one entry point, `harness/transcripts`. This file lists
who reads, what each one asks for, and what the rule enforcing it cannot see. The design is in STOP-HOOK.md, "No stop
re-reads the whole transcript".

## The entry point

| Module | Holds |
|---|---|
| `harness/transcripts/columns.py` | `row_of(line, start)`: one line's indexed columns and the tool calls it carries |
| `harness/transcripts/store.py` | All SQL; `Query`, `records`, `since`, `fold`, `Boundary`; the cursor and its fingerprints |
| `harness/transcripts/folding.py` | `fold`, `fold_lines`, `records_since`, `first_record` and `parsed_records` over the store |
| `harness/transcripts/queries.py` | The shared queries the readers below compose |
| `harness/transcripts/transcript_file.py` | The raw primitives the store uses to read lines by offset |
| `harness/adapters/store_io.py` | The only `sqlite3` user |

A call costs the bytes appended since the store's cursor, plus the rows its query selects past the state it saved.
A store is built in one read of its transcript, and only when there is none: a transcript no hook call has indexed
on this machine, a store `cache_sweep` removed as stale, and a rewritten transcript, whose head or tail differs
from the fingerprints its store holds. A store that cannot be read answers `None`, records the error, and the reader judges
as it would with no transcript; a store found corrupt is removed and built again once.

## The hook readers

Each reader names its query as a module constant; the query is what it reads.

| Reader | Query |
|---|---|
| `agents_doc_check` | `SUMMARIES`, `DOC_READS` |
| `answer_owed` | `ANSWER_LINES` |
| `audit_report` | `REPORT_LINES` |
| `coordination` | `BOARD_LINES` |
| `declared_items` | `AUDITED_LINES` |
| `gate_cadence_check` | `RECENT_LINES`, `RUNNING_LINES` |
| `goal_check` | `START_LINES`, `OPENING_LINES` |
| `goal_pin` | `GOAL_LINES`, `VERDICT_LINES` |
| `held_records` | `WORK_LINES`, `OPERATOR_LINES` |
| `merged_branches` | `BRANCH_LINES` |
| `operator_words` | `WORD_LINES` |
| `peer_message_check` | `PEER_LINES` |
| `rejection_hold` | `HOLD_LINES`, bounded by `RESTART_LINES` |
| `session_quarantine` | `EJECTS` |
| `stop_bugged` | `REVIEWER_LINES`, over the reviewing session's own transcript |
| `stop_check` | `WORKED_REQUEST_LINES`, `PARK_MARK_LINES`, `HANDOFF_LINES`, `AGENT_LINES`, `MATRIX_REQUEST_LINES`, `OPERATOR_TIME_LINES`, `SOURCE_LINES`, `SENT_MESSAGE_LINES`, `AUTO_REACT_LINES` |
| `transcript_scan` | `SCAN_LINES` |
| `transcript_view` | `VIEW_LINES` |
| `triage_stop_check` | `STOP_LINES` |
| `folding.first_stamped_record` | `STAMPED`, the oldest rows only |

## Whole-history readers

These read whole transcripts by design: they are reports and skills an operator runs, never a hook on a tool call or
a stop. Each one is named in `transcript_read_lint.LISTED_READERS`.

| Reader | Reads |
|---|---|
| `hooks/count_stop_questions.py:user_texts` | every transcript in a project folder, for the stop-question report |
| `hooks/find_stop_hook_misfires.py:newest_assistant_text_before`, `replay` | one transcript, replayed against the Stop hook |
| `hooks/hook_latency_report.py:transcript_lines` | every transcript of the last days, for hook timings |
| `shared/recover_claude_files.py:build_index` | every transcript, for file contents a tool wrote |
| `skills/hook_status/hook_status.py:tail_records` | each live session's transcript tail |
| `skills/memory_audit/check_operator_quotes.py:tool_result_operator_texts` | every transcript, for operator quotes |
| `skills/session_audit/session_audit.py` (ten functions) | the audited session's chain, from its cached byte offsets |

## The rule

`transcript_read_lint` runs in the `Hook source lint` step over every module under `harness`, except
`harness/transcripts` and `harness/adapters`. It fails on:

- a function that reads a transcript and is not listed above;
- a listed function that reads none;
- a store query whose `types` name a bookkeeping line type, which the store never indexes.

A path is a transcript's when it starts as one of these: a name or attribute containing `transcript`, a path built
or tested with `TRANSCRIPT_SUFFIX`, or the value returned by a function that returns such a path. The rule follows it
through assignments, `for` targets, comprehensions, `with ... as`, the path wrappers in `PATH_KEEPERS`, the last part
of a `join`, and into the parameters of the function a call names: a bare name in its own module or the module it was
imported from, or `module.function`. Any file read of such a path is a read, and so is any call of the raw transcript
primitives or a seek to a file's size. Its planted controls (`transcript_read_lint.control_problems`) fail the step
if any of these stops being seen.

The rule cannot see:

- a path carried through an object's field or a dictionary value, or bound in an enclosing function under a name
  that does not say transcript;
- a call through a function held in a variable, a lambda, or a method on an instance;
- a path read from a file or a setting under a name that does not say transcript.

Two modules with the same file name in different packages share one call key. A reader hidden by any of these is
still a defect: move it onto the store.
