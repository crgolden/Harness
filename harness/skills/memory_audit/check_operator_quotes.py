import argparse
import os
import re
from collections.abc import Callable
from typing import Protocol

from harness import ports
from harness.shared import claude_code_protocol, exit_codes, plain_words, text_lines, utc_marks, workspace_names
from harness.shared.plain_words import normalised_words
from harness.transcripts import handle, session

KEY_GROUP = "key"
VALUE_GROUP = "value"
LINE_START = 0
NOT_FOUND = -1
QUOTE_MARK_WIDTH = 1
SENTENCE_END_WIDTH = 1
MEMORY_HELP = "the memory folder whose quotes to check"
PROJECTS_HELP = "the folder whose transcripts hold the operator's words"

MEMORY_ARGUMENT = "memory_dir"
PROJECTS_ARGUMENT = "projects_dir"
QUOTE_MARKS = plain_words.DOUBLE_QUOTE + plain_words.CURLY_OPEN + plain_words.CURLY_CLOSE
QUOTE_MARK = re.compile("[" + QUOTE_MARKS + "]")
MIN_QUOTE_LENGTH = 8
ATTRIBUTION_WINDOW = 16
DATE = utc_marks.CENTURY + r"\d\d" + utc_marks.DATE_SEPARATOR + r"\d\d" + utc_marks.DATE_SEPARATOR + r"\d\d"
DATED = re.compile(r"(?:,\s*)?" + DATE)
DATE_ANYWHERE = re.compile(r"\b" + DATE + r"\b")
OPERATOR_WORD = "operator"
OPERATOR = re.compile(r"\b" + OPERATOR_WORD + r"\b", re.IGNORECASE)
SENTENCE_END = "."
OPEN_PARENTHESIS = "("
CLOSE_PARENTHESIS = ")"
MIN_WORDS = 1
ELLIPSES = ("...", "…")
ELLIPSIS = re.compile("|".join(re.escape(mark) for mark in ELLIPSES))
PASTED = re.compile(
    "<" + claude_code_protocol.PASTED_CONTENT + r"\b[^>]*>.*?</" + claude_code_protocol.PASTED_CONTENT + r"\b[^>]*>",
    re.IGNORECASE | re.DOTALL,
)
YAML_QUOTED = re.compile(r'^(?P<key>\s*[\w-]+:\s*)"(?P<value>.*)"\s*$')
ESCAPED_QUOTE = '\\"'

UNSOURCED = 'UNSOURCED OPERATOR QUOTE: {name}:{number} "{quote}"'
NO_OPERATOR_TEXT = "NO OPERATOR TEXT: no human-origin record under {projects}; nothing could be checked"
FLAGGED = "{count} attributed quote(s) found in no human-origin record; ask the operator about each"
OK = "OK: every attributed operator quote appears in a human-origin transcript record"
UNREAD = (
    "UNREAD TRANSCRIPT of session {session}: {why}; its operator words are missing, so no quote could be cleared"
    " against them"
)

type OperatorTexts = Callable[[handle.Session], list[str] | session.Unavailable]


class QuoteFiles(session.WalkedFiles, ports.ByteLines, Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def read_text(self, path: str, *, errors: str) -> str: ...


def readable(line: str) -> str:
    scalar = YAML_QUOTED.match(line)
    return (
        scalar.group(KEY_GROUP) + scalar.group(VALUE_GROUP).replace(ESCAPED_QUOTE, plain_words.DOUBLE_QUOTE)
        if scalar
        else line
    )


def dated_parenthetical(line: str, opening: int, closing: int) -> bool:
    start = line.rfind(OPEN_PARENTHESIS, LINE_START, opening)
    if start == NOT_FOUND or line.rfind(CLOSE_PARENTHESIS, start, opening) != NOT_FOUND:
        return False
    end = line.find(CLOSE_PARENTHESIS, closing)
    return end != NOT_FOUND and bool(DATE_ANYWHERE.search(line[closing:end]))


def attributed_quotes(text: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for number, raw in enumerate(text.splitlines(), text_lines.FIRST_LINE):
        line = readable(raw)
        marks = [match.start() for match in QUOTE_MARK.finditer(line)]
        paired = iter(marks)
        for opening, closing in zip(paired, paired, strict=False):
            quote = line[opening + QUOTE_MARK_WIDTH : closing]
            if len(quote) < MIN_QUOTE_LENGTH:
                continue
            after = line[closing + QUOTE_MARK_WIDTH : closing + QUOTE_MARK_WIDTH + ATTRIBUTION_WINDOW]
            sentence = line[
                max(LINE_START, line.rfind(SENTENCE_END, LINE_START, opening) + SENTENCE_END_WIDTH) : opening
            ]
            if DATED.match(after.lstrip()) or dated_parenthetical(line, opening, closing) or OPERATOR.search(sentence):
                found.append((number, quote))
    return found


def fragments(quote: str) -> list[str]:
    parts = [normalised_words(part) for part in ELLIPSIS.split(quote)]
    return [part for part in parts if len(part.split()) >= MIN_WORDS]


def operator_said(transcript: handle.Session, *, files: ports.ByteLines) -> list[str] | session.Unavailable:
    found = session.swept_operator_messages(transcript, files=files)
    return found if isinstance(found, session.Unavailable) else [message.text for message in found]


def operator_corpus(projects_dir: str, files: QuoteFiles, operator_texts: OperatorTexts) -> tuple[str, list[str]]:
    said: list[str] = []
    unread: list[str] = []
    for listed in session.transcripts_under(projects_dir, files=files):
        found = operator_texts(listed.transcript)
        if found is session.Unavailable.MISSING:
            continue
        if isinstance(found, session.Unavailable):
            unread.append(UNREAD.format(session=session.session_id(listed.transcript), why=found.value))
            continue
        said += [PASTED.sub(plain_words.SPACE, text) for text in found]
    return text_lines.LINE_END.join(normalised_words(text) for text in said), unread


def unsourced(memory_dir: str, corpus: str, files: QuoteFiles) -> list[tuple[str, int, str]]:
    flags: list[tuple[str, int, str]] = []
    for name in sorted(name for name in files.list_dir(memory_dir) if name.endswith(workspace_names.MARKDOWN_SUFFIX)):
        text = files.read_text(os.path.join(memory_dir, name), errors=text_lines.REPLACE)
        for number, quote in attributed_quotes(text):
            parts = fragments(quote)
            if parts and any(part not in corpus for part in parts):
                flags.append((name, number, quote))
    return flags


def run(memory_dir: str, projects_dir: str, files: QuoteFiles, operator_texts: OperatorTexts) -> tuple[int, list[str]]:
    corpus, unread = operator_corpus(projects_dir, files, operator_texts)
    flags = unsourced(memory_dir, corpus, files)
    lines = [UNSOURCED.format(name=name, number=number, quote=quote) for name, number, quote in flags]
    if unread:
        return exit_codes.FAILED, [*lines, *unread]
    if not corpus:
        return exit_codes.FAILED, [*lines, NO_OPERATOR_TEXT.format(projects=projects_dir)]
    if flags:
        return exit_codes.FAILED, [*lines, FLAGGED.format(count=len(flags))]
    return exit_codes.SUCCEEDED, [OK]


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser()
    command.add_argument(MEMORY_ARGUMENT, help=MEMORY_HELP)
    command.add_argument(PROJECTS_ARGUMENT, help=PROJECTS_HELP)
    return command
