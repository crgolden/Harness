import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from harness.hooks.mid_turn import ABSORBED_NEEDLES, MID_TURN_NEEDLES, absorbed_text, surfaced_texts
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import queries, store

NEVER_SAID = 0.0

OPERATOR_NEEDLES = (json.dumps(protocol.HUMAN).encode(),)
GOAL_NEEDLES = (json.dumps(protocol.GOAL_STATUS).encode(),)
REJECTION_NEEDLES = (protocol.REJECTION_SAID.encode(),)
JSON_OPEN = "{"
ANSWER_NEEDLES = (
    (
        json.dumps(protocol.TOOL_USE_RESULT)
        + protocol.RECORD_KEY_SEPARATOR
        + JSON_OPEN
        + json.dumps(protocol.QUESTION_PROMPTS)
    ).encode(),
)
RIDER_NEEDLES = (
    json.dumps(protocol.TOOL_RESULT).encode(),
    (json.dumps(protocol.TYPE) + protocol.RECORD_KEY_SEPARATOR + json.dumps(protocol.TEXT)).encode(),
)
RIDER_TAG_OPENING = "<"
LAST_PROMPT_NEEDLES = (json.dumps(protocol.LAST_PROMPT_RECORD).encode(),)
AUTO_CONTINUATION_NEEDLES = (json.dumps(protocol.AUTO_CONTINUATION).encode(),)
REJECTION_PREFIX = "Error: The user doesn't want to proceed with this tool use."
REJECTION_NOTE = "\n\nNote: The user's next message"
COMMAND_LEADS = ("/", "<")
WORD_JOIN = " "
FOLD_KIND = "operator words"
HUMAN = "human"
REJECTION = "rejection"
GOAL = "goal"
HARNESS = "harness"
ABSORBED = "absorbed"
SURFACED = "surfaced"
SAID_TYPED = "said typed"
SAID_REJECTED = "said rejected"
SAID_ANSWERED = "said answered"

type SaidRecord = tuple[str | None, str | None, str]
type Timed = list[tuple[float | None, str]]
type Scan = tuple[Timed, Timed, Timed]
type Folded = dict[str, list[Any]]
type Step = Callable[[Folded, bytes, int], Folded]

OPERATOR_TEXT_SCANS: dict[tuple[str, int, int], Scan] = {}


@dataclass(frozen=True)
class Words:
    stamp: Callable[[str], tuple[int, int] | None]
    chain: Callable[[str | None], list[str]]
    fold: Callable[[str, str, Callable[[], Folded], Step, list[bytes]], Folded]
    answers: Callable[[str | None], list[tuple[str, Any]]]
    scans: dict[tuple[str, int, int], Scan] = field(default_factory=dict)


def process_words(adapters: Adapters) -> Words:
    def chain(transcript: str | None) -> list[str]:
        return [transcript] if transcript is not None else []

    def fold(transcript: str, kind: str, initial: Callable[[], Folded], step: Step, needles: list[bytes]) -> Folded:
        from harness.transcripts import folding

        groups = folding.as_groups(needles)
        folded = folding.fold_lines(transcript, kind, WORD_LINES, initial, step, transcripts=adapters, groups=groups)
        return initial() if folded is None else folded

    def answers(transcript: str | None) -> list[tuple[str, Any]]:
        from harness.hooks import artifact_check

        return artifact_check.page_answers(transcript, adapters)

    return Words(
        stamp=adapters.files.stamp,
        chain=chain,
        fold=fold,
        answers=answers,
        scans=OPERATOR_TEXT_SCANS,
    )


def said_records(transcript: str | None, names: Sequence[str], *, words: Words | Adapters) -> list[SaidRecord]:
    words = built(words, process_words)
    folds = [operator_fold(found, words=words) for found in words.chain(transcript)]
    return [(uuid, at, text) for name in names for folded in folds for uuid, at, text in folded[name]]


def typed_records(transcript: str | None, *, words: Words | Adapters) -> list[SaidRecord]:
    return said_records(transcript, (SAID_TYPED, SAID_REJECTED), words=words)


def answered_records(transcript: str | None, *, words: Words | Adapters) -> list[SaidRecord]:
    return said_records(transcript, (SAID_ANSWERED,), words=words)


def parse_timestamp(value: object) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return None


def record_time(record: dict[str, Any]) -> float | None:
    return parse_timestamp(record.get(protocol.TIMESTAMP))


def operator_texts(
    transcript_path: str | None,
    since: float | None = None,
    goals: bool = True,
    until: float | None = None,
    *,
    words: Words | Adapters,
) -> list[str]:
    def within(at: float | None) -> bool:
        if since is not None and (at or NEVER_SAID) <= since:
            return False
        return until is None or (at is not None and at <= until)

    said, pinned, answered = timed_operator_texts(transcript_path, words=words)
    texts = [text for at, text in said if within(at)]
    if goals:
        for at, condition in pinned:
            if within(at) and condition not in texts:
                texts.append(condition)
    texts += [answer for at, answer in answered if within(at)]
    return texts


def timed_operator_texts(transcript_path: str | None, *, words: Words | Adapters) -> Scan:
    words = built(words, process_words)
    key: tuple[str, int, int] | None = None
    if transcript_path is not None:
        stamp = words.stamp(transcript_path)
        key = (transcript_path, *stamp) if stamp is not None else None
    if key is not None and key in words.scans:
        return words.scans[key]
    folds = [operator_fold(transcript, words=words) for transcript in words.chain(transcript_path)]
    said: Timed = [(at, text) for folded in folds for at, text in folded[HUMAN]]
    said += [(at, text) for folded in folds for at, text in folded[REJECTION]]
    said += mid_turn_texts(
        [(at, text) for folded in folds for at, text in folded[ABSORBED]],
        [text for folded in folds for text in folded[SURFACED]],
        [text for _, text in said],
    )
    pinned: Timed = [(at, text) for folded in folds for at, text in folded[GOAL]]
    harness = [text for folded in folds for text in folded[HARNESS]]
    known = [text for _, text in said + pinned] + harness
    said += [
        (None, prompt)
        for prompt in prompt_only_texts([text for folded in folds for text in folded[protocol.PROMPT]], known)
    ]
    answered = [(parse_timestamp(answered_at), answer) for answered_at, answer in words.answers(transcript_path)]
    scan = (said, pinned, answered)
    if key is not None:
        words.scans[key] = scan
    return scan


def empty_fold() -> Folded:
    return {name: [] for name, *_ in READERS}


def fold_step(state: Folded, line: bytes, _offset: int) -> Folded:
    matched = [
        (name, needles, read, timed)
        for name, needles, read, timed in READERS
        if any(needle in line for needle in needles)
    ]
    record = line_record(line) if matched else None
    if record is not None:
        for name, _needles, read, timed in matched:
            fold_read(state[name], read(record), record_time(record) if timed else None, timed)
    return state


def operator_fold(transcript: str, *, words: Words | Adapters) -> Folded:
    needles = list(dict.fromkeys(needle for _name, needles, *_ in READERS for needle in needles))
    return built(words, process_words).fold(transcript, FOLD_KIND, empty_fold, fold_step, needles)


def line_record(line: bytes) -> dict[str, Any] | None:
    try:
        record = json.loads(line.decode(errors=text_lines.REPLACE))
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def fold_read(held: list[Any], read: object, at: float | None, timed: bool) -> None:
    if isinstance(read, list):
        held.extend(read)
    elif read is not None:
        held.append([at, read] if timed else read)


def origin_kind(record: dict[str, Any]) -> object:
    attachment = json_fields.mapping(record, protocol.ATTACHMENT)
    origin = record.get(protocol.ORIGIN) or attachment.get(protocol.ORIGIN)
    return origin.get(protocol.ORIGIN_KIND) if isinstance(origin, dict) else None


def human_text(record: dict[str, Any]) -> str | None:
    if origin_kind(record) != protocol.HUMAN:
        return None
    content = json_fields.mapping(record, protocol.MESSAGE).get(protocol.CONTENT)
    if record.get(protocol.TYPE) == protocol.USER and isinstance(content, str):
        return content
    attachment = json_fields.mapping(record, protocol.ATTACHMENT)
    prompt = attachment.get(protocol.PROMPT)
    if attachment.get(protocol.TYPE) == protocol.QUEUED_COMMAND and isinstance(prompt, str):
        return prompt
    return None


def mid_turn_texts(absorbed: Timed, surfaced: Iterable[str], known: Iterable[str]) -> Timed:
    shown, seen = set(surfaced), set(known)
    return [(at, text) for at, text in absorbed if text in shown and text not in seen]


def rejection_text(record: dict[str, Any]) -> str | None:
    result = record.get(protocol.TOOL_USE_RESULT) if record.get(protocol.TYPE) == protocol.USER else None
    if not isinstance(result, str) or not result.startswith(REJECTION_PREFIX) or protocol.REJECTION_SAID not in result:
        return None
    text = plain_words.before(plain_words.after(result, protocol.REJECTION_SAID), REJECTION_NOTE).strip()
    return text or None


def rider_text(record: dict[str, Any]) -> str | None:
    if record.get(protocol.TYPE) != protocol.USER or origin_kind(record) not in (None, protocol.HUMAN):
        return None
    content = json_fields.mapping(record, protocol.MESSAGE).get(protocol.CONTENT)
    blocks = [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    if not any(block.get(protocol.TYPE) == protocol.TOOL_RESULT for block in blocks):
        return None
    texts = [block.get(protocol.TEXT) for block in blocks if block.get(protocol.TYPE) == protocol.TEXT]
    said = text_lines.LINE_END.join(text for text in texts if isinstance(text, str)).strip()
    return said if said and not said.startswith(RIDER_TAG_OPENING) else None


def answer_texts(record: dict[str, Any]) -> list[str]:
    result = record.get(protocol.TOOL_USE_RESULT) if record.get(protocol.TYPE) == protocol.USER else None
    if not isinstance(result, dict) or not isinstance(result.get(protocol.QUESTION_PROMPTS), list):
        return []
    answers = result.get(protocol.QUESTION_ANSWERS)
    if not isinstance(answers, dict):
        return []
    return [text for text in answers.values() if isinstance(text, str) and text.strip()]


def last_prompt_text(record: dict[str, Any]) -> str | None:
    prompt = record.get(protocol.LAST_PROMPT) if record.get(protocol.TYPE) == protocol.LAST_PROMPT_RECORD else None
    if not isinstance(prompt, str):
        return None
    return WORD_JOIN.join(prompt.split()).removesuffix(protocol.LAST_PROMPT_ELLIPSIS).rstrip() or None


def auto_continuation_text(record: dict[str, Any]) -> str | None:
    if origin_kind(record) != protocol.AUTO_CONTINUATION:
        return None
    prompt = json_fields.mapping(record, protocol.ATTACHMENT).get(protocol.PROMPT)
    return prompt if isinstance(prompt, str) else None


def prompt_only_texts(prompts: Iterable[str | None], known: Iterable[str]) -> list[str]:
    folded = [WORD_JOIN.join(text.split()) for text in known]
    kept: list[str] = []
    for prompt in prompts:
        if (
            not prompt
            or prompt.startswith(COMMAND_LEADS)
            or prompt in kept
            or any(text.startswith(prompt) for text in folded)
        ):
            continue
        kept.append(prompt)
    return kept


def pinned_condition(record: dict[str, Any]) -> str | None:
    attachment = json_fields.mapping(record, protocol.ATTACHMENT)
    if attachment.get(protocol.TYPE) != protocol.GOAL_STATUS or not attachment.get(protocol.GOAL_SENTINEL):
        return None
    condition = attachment.get(protocol.GOAL_CONDITION)
    return condition if isinstance(condition, str) and condition.strip() else None


def said_entries(record: dict[str, Any], texts: Iterable[str | None]) -> list[list[Any]]:
    return [[record.get(protocol.UUID), record.get(protocol.TIMESTAMP), text] for text in texts if text is not None]


def typed_entries(record: dict[str, Any]) -> list[list[Any]]:
    return said_entries(record, [human_text(record)])


def rejected_entries(record: dict[str, Any]) -> list[list[Any]]:
    return said_entries(record, [rejection_text(record)])


def answered_entries(record: dict[str, Any]) -> list[list[Any]]:
    return said_entries(record, answer_texts(record))


type Reader = tuple[str, tuple[bytes, ...], Callable[[dict[str, Any]], Any], bool]

WORD_LINES = store.Query(
    either=(
        queries.OPERATOR,
        queries.REJECTIONS,
        queries.tools(protocol.ASK_USER_QUESTION),
        queries.GOAL_STATUS,
        store.Query(origin_kinds=frozenset({protocol.AUTO_CONTINUATION})),
        store.Query(types=frozenset({protocol.LAST_PROMPT_RECORD, protocol.API_REQUEST_BLOB})),
        queries.QUEUE,
    )
)
READERS: tuple[Reader, ...] = (
    (HUMAN, OPERATOR_NEEDLES, human_text, True),
    (REJECTION, REJECTION_NEEDLES, rejection_text, True),
    (SAID_TYPED, OPERATOR_NEEDLES, typed_entries, False),
    (SAID_REJECTED, REJECTION_NEEDLES, rejected_entries, False),
    (SAID_ANSWERED, ANSWER_NEEDLES, answered_entries, False),
    (GOAL, GOAL_NEEDLES, pinned_condition, True),
    (HARNESS, AUTO_CONTINUATION_NEEDLES, auto_continuation_text, False),
    (protocol.PROMPT, LAST_PROMPT_NEEDLES, last_prompt_text, False),
    (ABSORBED, ABSORBED_NEEDLES, absorbed_text, True),
    (SURFACED, MID_TURN_NEEDLES, surfaced_texts, False),
)
