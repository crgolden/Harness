---
name: parking-lot
description: Keep this session's record, which the operator's app shows - the goal, every open question parked with its full context and a recommendation, the commit message of every repo still uncommitted, and an evidence-cited log of what the session has done. Use at session start (session_record_cli.py start, or when the goal check says "this session has no session record"), the first time a question for the operator comes up, whenever a decision only the operator can make blocks one piece of work, before restating any earlier question, after finishing any piece of work (log it), after any gate on a dirty repo (write its commit card), after a commit lands (close the card), when a tool result says something new arrived (read answers), when handing over a report page, when the operator asks a question in chat (answer it there, then record both with chat), or when the operator asks for commit messages, where a question is, where your answer is, what was asked before, what has been done so far, or says "park it", "parking lot", "don't make me scroll back", "needle in a haystack", "you asked that already, where is it".
---

# Parking lot

Each session keeps one record. The operator reads it in their own app: they answer questions there, ask the session
their own, and see what it did, so no question, context or answer is buried in scrollback.

## The record

Every step is one command: `python "<Harness checkout>\harness\entries\session_record_cli.py"` and

| Step | Verb |
|---|---|
| Start the record, once, right after the goal is set | `start` |
| Park a question | `park <qN-slug> <JSON file> --blocks <item id>`, with `--blocks` repeated for each item the answer decides |
| Withdraw one | `withdraw <qN-slug> "<reason>"` |
| Log finished work | `log "<summary>" "<evidence>"` |
| Read what the operator and other sessions sent | `answers` |
| Reply to the operator's own question | `reply <id> "<text>"` |
| Record one they asked in chat, once it is answered there | `chat "<their question, word for word>" "<your answer>"` |
| Hand over a report page | `report <kind> "<title>" "<summary>" <HTML file> [--findings <JSON file>]`; a later report of the same kind replaces it. The page is one HTML file of its own, and the findings file is an audit's open-findings file |
| See the record | `show` |

Claims and hand-offs between sessions are the coordination skill's.

**Where no sync service carries records to the operator's app, or no operator key is set, `start` still makes the record,
on this machine alone, and names the cause.** The operator sees none of it there until the sync works again, so tell them
what it said and ask each question in chat too. No work runs without a record. A restarted or compacted session keeps
its record.

## While working

- **Park a question** when only the operator can make a decision that blocks a piece of work. The JSON file holds
  `question`, `context` (everything needed to answer it), `recommendation`, `options` (the recommended one first) and
  `authority`, the reason only the operator can decide (`harness/hooks/question_authority.py` lists them). Then ask it
  in chat once, with its context and id, and go on with the work it does not block. The command refuses a question about landing a
  change, running the session's own gate or putting off a defect: a defect is fixed at its cause and its cost reported.
- **Log finished work** when a commit is on origin, or when work that changes no repo is done for good. The summary says
  what was done in plain words, failures included. The evidence is a file and line, a command and what it printed, or a
  transcript record. Progress, a probe, a gate run and open work are not entries.
- **Record every question the operator asks in chat**, with `chat`, in the next step after the answer, so it can be
  found later. The answer goes in chat first. The command takes the time from their message and refuses words they never
  wrote.
- **Read `answers` when a tool result, or the message that wakes an idle session, says something is new.** A hook watches
  for it, so run nothing in the background to wait. No stop and no tool call owes a read before that.

| Line | Meaning |
|---|---|
| `ANSWERED` | the operator's answer. It binds the work after it |
| `ASKED` | the operator's own question. Send its answer with `reply` |
| `LANDED` | everything in the card's checkout is on origin: run `parking_lot.py committed <Repo>` |
| `MOVED` | origin moved and the checkout still holds uncommitted work, so the card is out of date: fetch, then run `parking_lot.py commit <Repo>` for what is left, or `committed <Repo>` when none of it is yours |
| `MARKED`, `UNMARKED` | the operator marked a commit message as committed, or took the mark back. A mark is not a landing |
| `TURN` | the operator's change to the run queue put this session first: start that run |
| `HANDED OVER`, `TAKEN` | another session's words, never the operator's (the coordination skill) |

## Commit messages

`python "<this skill's base directory>\scripts\parking_lot.py"` keeps one card per checkout, and the record shows it.
Its verbs are `commit`, `committed`, `show` and `check`.

- **A card is owed for every repo this session wrote a file in and left dirty**, gated or not, once the work is handed over
  to land. A message that exists only in the console is a violation.
- **The message is a subject line and a description**, as the operator writes one: no file list, no gate state, no
  attribution trailer. Write it to a file, then run `commit <Repo> <message file>`, with `--checkout <path>` when it
  covers a worktree. Write the text once, after the last edit; run the same command again after a gate to refresh the
  card's readiness.
- **The card covers this session's files** and every other uncommitted file there that no running session wrote or
  declared, since the operator commits them together. A running peer's files are left out and named.
- **Readiness is computed.** A card is never ready while an item of the repo is being edited, a gate runs on the
  checkout, or files the gate covers lack a pass on the current tree. `--not-ready "<reason>"` only adds a reason. A card
  that a later edit or gate outgrew reads as not ready in the record until `commit` runs again.
- **`committed <Repo>` closes the card** once the commit has landed. It refuses while the checkout still holds
  uncommitted files, and names them: report them to the operator.
- **`check` exits nonzero while a card is owed**, or is held for a repo already committed.

## Rules

- **Only the operator answers.** An answer counts only with the app's signature, so one written by a script or an agent is
  no answer. The hooks count a signed answer the same as a chat message.
- **Every decision the operator makes for a session is a parked question.** A report page shows findings and names the
  question ids; it never carries a decision control of its own.
- **Parking earns no stop.** Work the question does not block continues. A turn may end on a question only when nothing
  else is left that the answer does not block.
- **Restate a question by its id**, in one line. Asking it again in full earns no stop: the Stop hook blocks a repeated ask
  until the operator writes.
- **A question the record shows answered or withdrawn is never called open.** The Stop hook refuses such a line
  (`answered-claim:`). Act on the answer instead.
