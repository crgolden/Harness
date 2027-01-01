import re
from collections.abc import Iterable, Iterator
from typing import Any

from harness.hooks import landing_words, parking_lot_fields, question_authority
from harness.shared import deferred_pattern, json_fields, messages, plain_words
from harness.shared.plain_words import alternation

GOAL = "goal"
LOG = "log"
SUMMARY = "summary"
EVIDENCE = "evidence"
REPLY = "reply"
REPLIEDAT = "repliedAt"
ASKEDAT = "askedAt"

ONE_SPLIT = 1
INCLUSIVE_END = 1
LOG_ID_DIGITS = 2
REPEAT_RUN_WORDS = 8
GATE_ASK_SPAN = 50
LIST_JOIN = ", "
MEANING_SEPARATOR = "; "

QUESTION_TEXT_FIELDS = (
    parking_lot_fields.QUESTION,
    parking_lot_fields.CONTEXT,
    parking_lot_fields.RECOMMENDATION,
)
QUESTION_ASK_FIELDS = (
    parking_lot_fields.QUESTION,
    parking_lot_fields.RECOMMENDATION,
    parking_lot_fields.OPTIONS,
)
LOG_TEXT_FIELDS = (SUMMARY, EVIDENCE)

GATE_ASK_VERBS = (
    "run",
    "runs",
    "running",
    "rerun",
    "re-run",
    "start",
    "launch",
    "kick off",
    "hold",
    "holding",
    "pause",
    "wait to run",
)
STOP_VERB = "stop"
STOP_DETERMINERS = ("every", "each", "the", "a", "this", "that", "any")
STOP_NOUNS = ("gate", "hook")
HOOK_NOUN = "hook"
GATE_OBJECTS = ("gate.ps1", "gates", "gate", "probes", "probe")

SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
RE_QUESTION_ID = deferred_pattern.deferred(
    parking_lot_fields.QUESTION_LETTER + r"\d+" + parking_lot_fields.ID_JOIN + SLUG
)
RE_LOG_ID = deferred_pattern.deferred(r"\d{" + str(LOG_ID_DIGITS) + ",}" + parking_lot_fields.ID_JOIN + SLUG)
RE_SPACE = deferred_pattern.deferred(r"\s")
RE_PLAIN_WORD = deferred_pattern.deferred(r"[a-z0-9]+")
RE_GATE_RUN_ASK = deferred_pattern.deferred(
    r"\b(?:"
    + alternation(GATE_ASK_VERBS)
    + "|"
    + "".join(r"(?<!\b" + re.escape(word) + r"\s)" for word in STOP_DETERMINERS)
    + re.escape(STOP_VERB)
    + r"(?!\s+(?:"
    + alternation(STOP_NOUNS)
    + r")))\b[^.?!\n]{0,"
    + str(GATE_ASK_SPAN)
    + r"}?\b(?:"
    + alternation(GATE_OBJECTS)
    + r")\b(?!-)(?!\s+"
    + re.escape(HOOK_NOUN)
    + ")",
    re.IGNORECASE,
)
LANDING_VERB_FORMS = tuple(
    (verb, re.compile(r"\A" + landing_words.inflected(verb) + r"\Z", re.IGNORECASE))
    for verb in landing_words.LANDING_VERBS
)

AN_OPTION = messages.Message("record_rules.AN_OPTION", "an option")
FIELD_PHRASE = messages.Message("record_rules.FIELD_PHRASE", "the {field} field")
COMMIT_QUESTION_PROBLEM = messages.Message(
    "record_rules.COMMIT_QUESTION_PROBLEM",
    'a parked question never asks about putting a change on origin, and found "{verb}" in "{word}" in '
    "{where}: none of the words landing_words.py lists ({verbs}) may appear there, since those acts are the "
    "operator's, and a repo gated green owes its commit card (parking_lot.py commit), never a question",
)
GATE_QUESTION_PROBLEM = messages.Message(
    "record_rules.GATE_QUESTION_PROBLEM",
    "a parked question never asks leave to run, rerun, start, hold or stop the session's own gate or probe: "
    "running its gate is the session's own work, never the operator's decision, so do it, or end on WAITING: or "
    "QUEUED: while one runs",
)
NO_AUTHORITY_PROBLEM = messages.Message(
    "record_rules.NO_AUTHORITY_PROBLEM",
    "a parked question names the authority only the operator holds, in its authority field, one of: {meanings}. "
    "Found {found!r}. A defect inside the work product is never a question: declare it, fix it at its cause and "
    "report what the fix cost",
)
DEFECT_WORDING_PROBLEM = messages.Message(
    "record_rules.DEFECT_WORDING_PROBLEM",
    'a parked question never offers to defer, accept or work around a defect, and found "{phrase}" in {where}: a '
    "misread or a misclick on such an option records the operator's approval of damage the session already knew "
    "about. Fix the defect at its cause and report its cost; reaching for a synonym to get past this rule is the "
    "violation, not a way around it (question_authority.py)",
)
BAD_QUESTION_ID = messages.Message(
    "record_rules.BAD_QUESTION_ID",
    "a question's id is qN-slug (such as q12-dispatcher-wiring), not {id}",
)
MISSING_QUESTION_FIELDS = messages.Message(
    "record_rules.MISSING_QUESTION_FIELDS",
    "a parked question carries its {fields}",
)
NOT_SETTLED = messages.Fixed("record_rules.NOT_SETTLED", "Not settled by")
ALREADY_ANSWERED = messages.Message(
    "record_rules.ALREADY_ANSWERED",
    'the operator already answered this as {doc_id}: "{answer}". Act on that answer instead of asking again. If it '
    'truly does not decide this question, say why in its context, opening a sentence with "{not_settled} {short}:"',
)
NO_REPLY = messages.Message("record_rules.NO_REPLY", "a reply carries its reply text")
BAD_LOG_ID = messages.Message(
    "record_rules.BAD_LOG_ID",
    "a ledger entry's id is NN-slug (such as 40-goal-command-pin), not {id}",
)
MISSING_LOG_FIELDS = messages.Message("record_rules.MISSING_LOG_FIELDS", "a ledger entry carries its {fields}")

type AnsweredRows = Iterable[tuple[str, dict[str, Any]]]


def text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def landing_word_in(value: object) -> tuple[str, str] | None:
    if not isinstance(value, str):
        return None
    found = landing_words.RE_LANDING_WORD.search(value)
    if found is None:
        return None
    before = next(reversed(RE_SPACE.split(value[: found.start()])))
    after = next(iter(RE_SPACE.split(value[found.end() :], maxsplit=ONE_SPLIT)))
    word = before + found.group() + after
    verb = next((verb for verb, form in LANDING_VERB_FORMS if form.match(found.group())), found.group())
    return verb, word


def where(field: str) -> messages.Text:
    if field == parking_lot_fields.OPTIONS:
        return messages.text(AN_OPTION)
    return messages.text(FIELD_PHRASE, field=field)


def committing_problem(verb: str, word: str, field: str) -> messages.Text:
    return messages.text(
        COMMIT_QUESTION_PROBLEM,
        verb=verb,
        word=word,
        where=where(field),
        verbs=LIST_JOIN.join(landing_words.LANDING_VERBS),
    )


def defect_wording_problem(phrase: str, field: str) -> messages.Text:
    return messages.text(DEFECT_WORDING_PROBLEM, phrase=phrase, where=where(field))


def asked_parts(asked: dict[str, Any]) -> Iterator[tuple[str, object]]:
    for name in QUESTION_ASK_FIELDS:
        value = asked.get(name)
        for part in value if isinstance(value, list) else [value]:
            yield name, part


def offers_a_defect(asked: dict[str, Any]) -> messages.Text | None:
    for name, part in asked_parts(asked):
        phrase = question_authority.defect_wording(part)
        if phrase is not None:
            return defect_wording_problem(phrase, name)
    return None


def authority_problem(asked: dict[str, Any]) -> messages.Text | None:
    found = asked.get(parking_lot_fields.AUTHORITY)
    if found in question_authority.AUTHORITIES:
        return None
    return messages.text(
        NO_AUTHORITY_PROBLEM, meanings=MEANING_SEPARATOR.join(question_authority.AUTHORITY_MEANINGS), found=found
    )


def asks_about_committing(asked: dict[str, Any]) -> messages.Text | None:
    for name, part in asked_parts(asked):
        found = landing_word_in(part)
        if found is not None:
            return committing_problem(*found, name)
    return None


def asks_to_run_a_gate(asked: dict[str, Any]) -> bool:
    return any(isinstance(part, str) and RE_GATE_RUN_ASK.search(part) for _, part in asked_parts(asked))


def lowered_words(value: object) -> list[str]:
    return RE_PLAIN_WORD.findall(value.lower()) if isinstance(value, str) else []


def padded(words: Iterable[str]) -> str:
    return plain_words.SPACE + plain_words.SPACE.join(words) + plain_words.SPACE


def shares_run(first: object, second: object, length: int = REPEAT_RUN_WORDS) -> bool:
    words = lowered_words(first)
    haystack = padded(lowered_words(second))
    return any(
        padded(words[start : start + length]) in haystack for start in range(len(words) - length + INCLUSIVE_END)
    )


def short_id(question_id: str) -> str:
    return plain_words.before(question_id, parking_lot_fields.ID_JOIN)


def answered_repeat(asked: dict[str, Any], answered: AnsweredRows) -> tuple[str, Any] | None:
    for doc_id, row in answered:
        settled = plain_words.SPACE.join(
            held
            for name in (parking_lot_fields.QUESTION, parking_lot_fields.CONTEXT, parking_lot_fields.ANSWER)
            if (held := json_fields.text(row, name))
        )
        if not shares_run(asked.get(parking_lot_fields.QUESTION), settled):
            continue
        escape = r"\b" + re.escape(NOT_SETTLED + plain_words.SPACE + short_id(doc_id)) + r"\b:"
        context = json_fields.text(asked, parking_lot_fields.CONTEXT)
        if context and re.search(escape, context, re.IGNORECASE):
            continue
        return doc_id, row.get(parking_lot_fields.ANSWER)
    return None


def question_problem(question_id: str, asked: dict[str, Any], answered: AnsweredRows) -> messages.Text | None:
    committing = asks_about_committing(asked)
    if committing is not None:
        return committing
    if asks_to_run_a_gate(asked):
        return messages.text(GATE_QUESTION_PROBLEM)
    return offers_a_defect(asked) or shape_problem(question_id, asked) or repeat_problem(asked, answered)


def shape_problem(question_id: str, asked: dict[str, Any]) -> messages.Text | None:
    if not RE_QUESTION_ID.fullmatch(question_id):
        return messages.text(BAD_QUESTION_ID, id=question_id)
    missing = [name for name in QUESTION_TEXT_FIELDS if not text(asked.get(name))]
    options = asked.get(parking_lot_fields.OPTIONS)
    if not isinstance(options, list) or not options or not all(text(option) for option in options):
        missing.append(parking_lot_fields.OPTIONS)
    if missing:
        return messages.text(MISSING_QUESTION_FIELDS, fields=LIST_JOIN.join(missing))
    return authority_problem(asked)


def repeat_problem(asked: dict[str, Any], answered: AnsweredRows) -> messages.Text | None:
    repeat = answered_repeat(asked, answered)
    if repeat is None:
        return None
    doc_id, answer = repeat
    return messages.text(
        ALREADY_ANSWERED,
        doc_id=doc_id,
        answer=answer,
        not_settled=messages.text(NOT_SETTLED),
        short=short_id(doc_id),
    )


def reply_problem(reply: str) -> messages.Text | None:
    return None if text(reply) else messages.text(NO_REPLY)


def log_problem(entry_id: str, entry: dict[str, Any]) -> messages.Text | None:
    missing = [name for name in LOG_TEXT_FIELDS if not text(entry.get(name))]
    if missing:
        return messages.text(MISSING_LOG_FIELDS, fields=LIST_JOIN.join(missing))
    return None if RE_LOG_ID.fullmatch(entry_id) else messages.text(BAD_LOG_ID, id=entry_id)
