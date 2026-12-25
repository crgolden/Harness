---
name: artifact-usage
description: The rules for writing to a parking-lot page (the per-session artifact holding the session's parked questions and the operator's answers, the operator's own questions for the session and the session's replies in asks, the ledger and commit messages) and to any artifact store an agent shares with the operator. Loaded into every session at start. Use before any db_write (set, merge, update, delete) or db_str_replace, before publishing or republishing a parking-lot page, when a write is refused by the artifact check ("Blocked: ... The artifact-usage skill holds the rules"), when unsure which status a question may take ("addressed", "resolved", "done" are not statuses), when the operator answered in chat and the page still shows the question open, when a write is refused as "another session's parking-lot page", when a commit message or ledger entry does not show on your page, when the Stop hook refuses with block:unconsented, when the operator asks a question in chat (record it in asks with its answer), or when the operator says "I asked you on the page", "answer my question on the parking lot", "your answer scrolled away", "you marked it answered yourself", "use the artifact correctly", "that status is wrong", "don't answer your own question".
---

# Artifact usage

The operator answers questions on the page with its own controls, and an agent never does. An agent writes the
store as the operator does (both are the owner), so the store cannot tell their writes apart; the artifact check
(`harness/hooks/artifact_check.py`) can, because every agent write is a tool call it sees first. It holds every
write to a recorded parking-lot page to the rules below, so every answer on a page is the operator's, and the hooks
count an answer this session read back from its own page the same as a message typed in chat.

**Write only your own page.** Its URL is the one `parking_lot.py show` prints. A peer's page (the master's, when
monitoring its questions) is read, never written: a question, ledger entry or commit message sent there lands on
the peer's page while yours stays stale, so the check refuses any write to a recorded page that is not this session's.

## Questions (`questions`)

- **Park:** `set` a new document whose id is `qN-slug` (such as `q12-dispatcher-wiring`), carrying `question`,
  `context`, `recommendation`, `options` (non-empty, the recommended one first), `authority`, `askedBy`, `askedAt`
  (measured with `Get-Date -AsUTC -Format o`, never typed) and `status: "open"`.
- **A question names the authority only the operator holds.** Its `authority` is one of `credential` (a credential or
  access the session cannot get), `production-tradeoff`, `scope` (work the operator did not direct), `outward-action`,
  `operator-fact` (a fact only the operator has) or `design-choice` (between complete designs, none of which leaves a
  defect); the artifact check refuses any other (`harness/hooks/question_authority.py`).
- **A defect in the work is never a question.** Declare it, fix it at its cause, and report what the fix cost in the
  reply and the commit message. No `question`, `recommendation` or option offers to defer, accept or work around a
  defect (leave it, keep it as it is, wait for, separate work, the doc instead, live with, by hand): a misread or a
  misclick on such an option records the operator's approval of damage the session already knew about, so the check
  refuses it, and reaching for a synonym to get past it is the violation.
- **Never park a question about made work.** A question quoting a declared item whose every named file this session
  already edited asks approval of edits that exist: it blocks nothing, so the artifact check refuses it. Declare the
  item with the operator's words that directed the work, or revert it, and keep working.
- **The page's statuses are the ones `QUESTION_STATUSES` names** (`harness/hooks/artifact_check.py`).
  Nothing else renders: a question set to any other value stays in the open list.
- **Never write a field `ANSWER_FIELDS` names** (`harness/hooks/artifact_check.py`), and never set the
  answered status. Only the page's controls do. An agent may change an open question's wording, context or
  options, or withdraw it: the withdrawn status with a withdrawal reason (`harness/hooks/parking_lot_fields.py`
  names each field; for an answer the operator gave in chat, quote it there).
- **Never delete a question**, and never `str_replace` its `answer`, `answeredAt` or `status`.
- **A question never asks about putting a change on origin, in any word for it.** Its `question`, `recommendation`
  and `options` never contain a verb from `harness/hooks/landing_words.py` (`LANDING_VERBS`), in any form or case (a
  push notification, `PushNotification` included, is no push): those acts are the operator's, and a green, dirty
  repo owes its message in `commits`, never a question. A synonym is the same ask, so reaching for one to get past
  this rule is the violation, not a way around it. `context` may still cite a commit or a push as evidence.
- **Pin every write** to the version last read (`ifVersion`); a mismatch means someone else wrote it, so re-read.

## The operator's questions for the session (`asks`)

The operator asks the session questions on the page, so the answer stays there instead of scrolling away in chat.

- **Reply to every open ask you read.** A `query` on `asks` where `status == "open"`, or a `list`, shows the ones
  waiting. No stop and no tool call owes that read.
- **Reply:** `update` the ask with `reply`, `repliedAt` (measured) and `status: "replied"`, nothing else; a
  `str_replace` may edit only `reply`. The `question`, `askedAt`, `source` and `readAt` are the operator's, and an
  ask is never deleted.
- **A question the operator asks in chat** is answered in chat and never copied to the page: a copy costs a write
  per question and tells the operator nothing they did not just read. Only the page creates an ask (`p-<ms>` ids).

## The rest of the page

- **Ledger (`log`):** `set` with id `NN-slug`, a measured `at`, `summary` and `evidence`. Entries are never deleted.
- **Commit messages (`commits`):** only the object `parking_lot.py commit` wrote (it prints it), sent inline as
  `data`, unchanged. Once committed, the landed copy `parking_lot.py committed` prints, sent as an `update`, folds the
  card into the page's committed section, as answered questions fold.
- **Consent is asked at session start.** Claude Code can ask the operator to allow an artifact write in any turn,
  and records the answer on the write's result (`permissionDecision`). The Stop hook gets that approval at session
  start (`block:unconsented`, the coordination skill), so an unattended turn never stalls on the first prompt.
- **The hooks count an answer only once you read it back**, from a `db_get`, `db_list` or `db_query` result.
- **Never park a question the operator already answered.** A new question sharing eight words in a row with an
  answered question's question, context or answer is refused, naming that answer: act on it. When the answer truly
  does not decide the new question, the context says why in a sentence opening `Not settled by qN:`.
- **Goal (`session/goal`):** `goal`, `session`, `status` and the goal record's own `setAt`.
- **No other collection.** The page reads only the collections `PAGE_COLLECTIONS` names
  (`harness/hooks/artifact_check.py`).
- **The page itself** is published only as the file `parking_lot.py render` wrote, unchanged: no edited template,
  no assets, no extra files, and never deleted. A session keeps one page; `parking_lot.py record-url` never
  replaces a recorded URL, and no file tool edits a page's `state.json`.

## Checking a write first

`python "<this skill's base directory>\scripts\artifact_usage.py" check <tool-input.json>` runs the check's own
rules on a saved `db_write` input and prints `OK` or the reason it would be refused; `--tool` names another
claude-artifacts tool the input is for.
