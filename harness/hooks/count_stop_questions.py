from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator, Sequence
from typing import Any, Protocol

from harness.shared import (
    claude_code_protocol,
    claude_temp,
    exit_codes,
    json_fields,
    path_parts,
    plain_words,
    text_lines,
)

EXCERPT_CUT = "..."
FIRST_MESSAGE = 1
NONE_FOUND = 0
ONE_MATCH = 1

SUMMARY = "--summary"
OPTION = "--"
PROJECT_FOLDER_CHARACTER = re.compile(r"[^A-Za-z0-9]")
NO_FOLDER = "no transcript directory at {}"
MATCH_LINE = "[{stem} msg {position:>3}] ({labels})\n    {excerpt}\n"
TOTAL_LINE = "{label:<34} {count}"
DISTINCT_LABEL = "distinct messages matching any"
RULE = "=" * 70
STEM_LENGTH = 8
PREFIX_LENGTH = 200
EXCERPT_LENGTH = 160
FAILED = 1


class TranscriptFolder(Protocol):
    def is_dir(self, path: str) -> bool: ...

    def list_dir(self, path: str) -> list[str]: ...

    def modified(self, path: str) -> float: ...

    def read_text(self, path: str, *, errors: str = text_lines.STRICT) -> str: ...


def project_transcripts(home: str, workspace: str) -> str:
    return os.path.join(
        home,
        claude_temp.CLAUDE_FOLDER,
        claude_code_protocol.PROJECTS_FOLDER,
        PROJECT_FOLDER_CHARACTER.sub("-", workspace),
    )


ASKED_WHY = "asked why I stopped"
KEEP_GOING = "told me not to stop / keep going"
WAS_IT_A_QUESTION = "'was that a question?'"
ASKED_WHY_PHRASES = (
    "why did you stop",
    "why did you stopped",
    "why did you paused",
    "why are you stop",
    "why are you stopped",
    "why are you paused",
    "you stopped",
    "you just stopped",
    "stopped again",
    "why you stopped",
    "you seem to have stopped",
    "why'd you stop",
)
DO_NOT_PHRASES = tuple(
    negation + plain_words.SPACE + verb
    for negation in ("don't", "dont", "do not")
    for verb in ("stop", "pause", "wait", "idle")
)
KEEP_GOING_PHRASES = (
    "stop stopping",
    "keep going",
    "keep working",
    "without stopping",
    "without pausing",
    "don't bug me",
    "dont bug me",
    "continue with the remaining",
)
QUESTION_PHRASES = ("was that a question", "is there a question for me", "any question")
PATTERNS = {
    ASKED_WHY: re.compile(plain_words.alternation(ASKED_WHY_PHRASES), re.I),
    KEEP_GOING: re.compile(
        r"\b" + plain_words.either(DO_NOT_PHRASES) + "|" + plain_words.alternation(KEEP_GOING_PHRASES), re.I
    ),
    WAS_IT_A_QUESTION: re.compile(plain_words.alternation(QUESTION_PHRASES), re.I),
}

INJECTED_MARKERS = ("<system-reminder>", "<local-command", "This session is being continued from")


TRANSCRIPTS_SCANNED_LINE = "transcripts scanned: {}"


def record_chunks(record: dict[str, Any]) -> list[str]:
    content = record.get(claude_code_protocol.MESSAGE, {}).get(claude_code_protocol.CONTENT)
    if isinstance(content, str):
        return [content]
    parts = content if isinstance(content, list) else []
    return [
        text
        for part in parts
        if json_fields.text(part, claude_code_protocol.TYPE) == claude_code_protocol.TEXT
        and (text := json_fields.text(part, claude_code_protocol.TEXT)) is not None
    ]


def authored(chunk: str) -> bool:
    return bool(chunk.strip()) and not any(marker in chunk for marker in INJECTED_MARKERS)


def user_texts(path: str, files: TranscriptFolder) -> list[str]:
    texts: list[str] = []
    for line in files.read_text(path, errors=text_lines.REPLACE).splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get(claude_code_protocol.TYPE) == claude_code_protocol.USER:
            texts += [chunk.strip() for chunk in record_chunks(record) if authored(chunk)]
    return texts


def excerpt_of(text: str) -> str:
    excerpt = " ".join(text.split())
    return excerpt[: EXCERPT_LENGTH - len(EXCERPT_CUT)] + EXCERPT_CUT if len(excerpt) > EXCERPT_LENGTH else excerpt


def distinct_matches(
    paths: list[str], seen: set[str], files: TranscriptFolder
) -> Iterator[tuple[str, int, str, list[str]]]:
    for path in paths:
        for position, text in enumerate(user_texts(path, files), start=FIRST_MESSAGE):
            labels = [label for label, pattern in PATTERNS.items() if pattern.search(text)]
            if labels and text[:PREFIX_LENGTH] not in seen:
                seen.add(text[:PREFIX_LENGTH])
                yield path, position, text, labels


def transcript_paths(root: str, files: TranscriptFolder) -> list[str]:
    paths = [
        os.path.join(root, name)
        for name in files.list_dir(root)
        if name.endswith(claude_code_protocol.TRANSCRIPT_SUFFIX)
    ]
    return sorted(paths, key=files.modified)


def run(arguments: Sequence[str], default_root: str, files: TranscriptFolder) -> tuple[int, str]:
    named = [argument for argument in arguments if not argument.startswith(OPTION)]
    summary_only = SUMMARY in arguments
    root = next(iter(named), default_root)
    if not files.is_dir(root):
        return FAILED, NO_FOLDER.format(root)
    paths = transcript_paths(root, files)
    totals = dict.fromkeys(PATTERNS, NONE_FOUND)
    seen: set[str] = set()
    lines: list[str] = []
    for path, position, text, labels in distinct_matches(paths, seen, files):
        for label in labels:
            totals[label] += ONE_MATCH
        if not summary_only:
            stem = path_parts.stem(path)[:STEM_LENGTH]
            lines.append(
                MATCH_LINE.format(stem=stem, position=position, labels=", ".join(labels), excerpt=excerpt_of(text))
            )
    lines.append(RULE)
    lines += [TOTAL_LINE.format(label=label, count=count) for label, count in totals.items()]
    lines.append(TOTAL_LINE.format(label=DISTINCT_LABEL, count=len(seen)))
    lines.append(TRANSCRIPTS_SCANNED_LINE.format(len(paths)))
    return exit_codes.SUCCEEDED, "\n".join(lines)
