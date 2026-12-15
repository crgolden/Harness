import argparse
import os
import re
from typing import Protocol

from harness.ports import PathChecks
from harness.shared import argparse_words, exit_codes, plain_words, text_lines, workspace_repos


def alternatives(words: tuple[str, ...]) -> str:
    return "|".join(re.escape(word) for word in words)


DATE = "date"
SHA = "sha"
EMDASH = "emdash"
FIRST_PERSON = "first-person"
TELL = "tell"
SHOUTED_STATUS = "shouted-status"
BRITISH = "british"
LONG_SENTENCE = "long-sentence"
REASONING = "reasoning"
FIGURE = "figure"
REPO_NAME = "repo-name"

EM_DASH = "—"
FIRST_PERSON_SUBJECTS = ("I", "we", "We")
FIRST_PERSON_VERBS = (
    "wrote",
    "found",
    "ran",
    "measured",
    "caught",
    "had",
    "did",
    "checked",
    "verified",
    "fixed",
    "tried",
)
TELL_WORDS = (
    "load-bearing",
    "used to",
    "previously",
    "no longer",
    "which is why",
    "this is why",
    "earned by",
    "was measured",
    "was verified",
    "was confirmed",
)
TELL_PATTERNS = (
    r"\bhonest(?:ly)?\b",
    r"\bincident\b(?! logs?\b)",
    r"\bfound (?:that|by|the)\b",
    r"\bin one (?:run|pass|session)\b",
    r"\bthe (?:founding|last|previous) (?:audit|session|pass|run)\b",
    r"\bcaught (?:live|in the wild)\b",
)
SHOUTED_WORDS = ("DONE", "SHIPPED", "STILL OPEN", "HAS OPENED", "RESOLVED", "WITHDRAWN")
BRITISH_PLURALS = ("behaviour", "colour", "honour", "favour")
BRITISH_WORDS = ("licence", "catalogue", "grey", "whilst", "defence", "centre", "programme", "judgement", "fulfil")
BRITISH_ISE_STEMS = (
    "organ",
    "recogn",
    "priorit",
    "initial",
    "minim",
    "maxim",
    "optim",
    "serial",
    "final",
    "util",
    "categor",
    "summar",
    "author",
    "real",
    "visual",
    "special",
    "custom",
    "standard",
    "synchron",
    "item",
    "token",
    "sanit",
    "neutral",
    "central",
    "general",
    "local",
    "capital",
    "material",
)
PLURAL_ENDING = "s"
ISE_ENDING = "ise"
AMERICAN_IZE_ENDING = "ize"
REASONING_WORDS = ("because", "so that", "the reason", "in order to")
UNITS = ("ms", "s", "min", "minutes?", "hours?", "days?", "KB", "MB", "GB", "%")
LONG_SENTENCE_WORDS = 40

FENCE = re.compile(r"^\s*" + plain_words.FENCE_ALTERNATION)
CODE_SPAN = re.compile(r"`[^`]*`")
QUOTED = re.compile(r'"[^"]*"')
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
DEFINITIVE = (
    (DATE, re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")),
    (SHA, re.compile(r"\b[0-9a-f]{7,40}\b")),
    (EMDASH, re.compile(EM_DASH)),
    (
        FIRST_PERSON,
        re.compile(
            r"(?<![A-Za-z])(?:"
            + alternatives(FIRST_PERSON_SUBJECTS)
            + r") (?:"
            + alternatives(FIRST_PERSON_VERBS)
            + r")\b"
        ),
    ),
    (TELL, re.compile(plain_words.WORD_GROUP + alternatives(TELL_WORDS) + r")\b|" + "|".join(TELL_PATTERNS), re.I)),
    (SHOUTED_STATUS, re.compile(plain_words.WORD_GROUP + alternatives(SHOUTED_WORDS) + r")\b")),
)
BRITISH_PATTERNS = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        plain_words.WORD_GROUP + alternatives(BRITISH_PLURALS) + r")" + PLURAL_ENDING + r"?\b",
        plain_words.WORD_GROUP + alternatives(BRITISH_WORDS) + r")\b",
        r"\b\w+isation\b|\bnormalis\w*",
        r"\b\w+yse[sd]?\b|\b\w+ysing\b",
        plain_words.WORD_GROUP + alternatives(BRITISH_ISE_STEMS) + r")" + ISE_ENDING + r"[sd]?\b",
    )
)
ADVISORY = (
    (REASONING, re.compile(plain_words.WORD_GROUP + alternatives(REASONING_WORDS) + r")\b", re.I)),
    (FIGURE, re.compile(r"\b\d+(?:\.\d+)?\s*(?:" + "|".join(UNITS) + r")\b")),
)

SPACE = " "
EMPTY_QUOTES = '""'
TEXT_WIDTH = 120
WORDS = "{count} words"
DEFINITIVE_ROW = "{doc}:{number}: [{label}] {found}  <- {text}"
ADVISORY_ROW = "{doc}:{number}: advisory [{label}] {found}"
SUMMARY = "definitive: {definitive}, advisory: {advisory}"
RECEIPT_NAME = "lint.ok"
RECORDED = "recorded lint.ok in {record}"
DEFINITIVE_EXIT = 1

DOC = "doc"
FLEET = "--fleet"
RECORD = "--record"

type Hit = tuple[str, str]
type DefinitiveRow = tuple[int, str, str, str]
type AdvisoryRow = tuple[int, str, str]


class LintFiles(PathChecks, Protocol):
    def read_text(self, path: str) -> str: ...

    def make_dirs(self, path: str) -> None: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...


def strip(text: str) -> str:
    return QUOTED.sub(EMPTY_QUOTES, CODE_SPAN.sub(SPACE, text))


def british_hit(text: str) -> str | None:
    found = [match for pattern in BRITISH_PATTERNS for match in pattern.finditer(text)]
    if not found:
        return None
    return min(found, key=lambda match: match.start()).group().lower()


def scan_line(text: str) -> list[Hit]:
    probe = strip(text)
    hits = [(label, match.group()) for label, pattern in DEFINITIVE if (match := pattern.search(probe))]
    word = british_hit(probe)
    return [*hits, (BRITISH, word)] if word else hits


def advisory_line(text: str, repos: re.Pattern[str] | None) -> list[Hit]:
    probe = strip(text)
    hits = [
        (LONG_SENTENCE, WORDS.format(count=len(sentence.split())))
        for sentence in SENTENCE_END.split(probe)
        if len(sentence.split()) > LONG_SENTENCE_WORDS
    ]
    hits += [(label, match.group()) for label, pattern in ADVISORY if (match := pattern.search(probe))]
    if repos:
        hits += [(REPO_NAME, name) for name in sorted(set(repos.findall(probe)))]
    return hits


def lint(doc: str, repos: re.Pattern[str] | None, files: LintFiles) -> tuple[list[DefinitiveRow], list[AdvisoryRow]]:
    definitive: list[DefinitiveRow] = []
    advisory: list[AdvisoryRow] = []
    in_fence = False
    for number, raw in enumerate(files.read_text(doc).split(text_lines.LINE_END), start=text_lines.FIRST_LINE):
        if FENCE.match(raw):
            in_fence = not in_fence
        elif not in_fence and raw.strip():
            definitive += [(number, label, found, raw.strip()) for label, found in scan_line(raw)]
            advisory += [(number, label, found) for label, found in advisory_line(raw, repos)]
    return definitive, advisory


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(DOC)
    found.add_argument(FLEET, action=argparse_words.STORE_TRUE)
    found.add_argument(RECORD)
    return found


def run(options: argparse.Namespace, manifest: str | None, files: LintFiles) -> tuple[int, list[str]]:
    repos = workspace_repos.pattern(workspace_repos.names_in(manifest, files)) if options.fleet else None
    definitive, advisory = lint(options.doc, repos, files)
    lines = [
        *(
            DEFINITIVE_ROW.format(doc=options.doc, number=number, label=label, found=found, text=text[:TEXT_WIDTH])
            for number, label, found, text in definitive
        ),
        *(
            ADVISORY_ROW.format(doc=options.doc, number=number, label=label, found=found)
            for number, label, found in advisory
        ),
        SUMMARY.format(definitive=len(definitive), advisory=len(advisory)),
    ]
    if definitive:
        return DEFINITIVE_EXIT, lines
    if options.record:
        files.make_dirs(options.record)
        files.write_bytes(os.path.join(options.record, RECEIPT_NAME), (options.doc + text_lines.LINE_END).encode())
        lines.append(RECORDED.format(record=options.record))
    return exit_codes.SUCCEEDED, lines
