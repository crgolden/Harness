import argparse
import json
import os
import re
from collections.abc import Callable, Iterator
from typing import Any, Protocol

from harness.shared import claude_code_protocol, exit_codes, plain_words, text_lines, utc_marks, workspace_names
from harness.shared.plain_words import normalised_words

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
TYPE = "type"
TEXT = "text"
KIND = "kind"
HUMAN = "human"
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
BLANK = " "
REJECTION_LEADS = ("The user doesn't want to proceed with this tool use.",)
REJECTION_TRAILER = "Note: The user's next message"
ANSWER_LEADS = ("Your questions have been answered", "The user answered", "User has answered")
TOOL_RESULT_NEEDLE = '"' + claude_code_protocol.TOOL_RESULT + '"'
YAML_QUOTED = re.compile(r'^(?P<key>\s*[\w-]+:\s*)"(?P<value>.*)"\s*$')
ESCAPED_QUOTE = '\\"'
HARNESS_NOTICE = "<"

UNSOURCED = 'UNSOURCED OPERATOR QUOTE: {name}:{number} "{quote}"'
NO_OPERATOR_TEXT = "NO OPERATOR TEXT: no human-origin record under {projects}; nothing could be checked"
FLAGGED = "{count} attributed quote(s) found in no human-origin record; ask the operator about each"
OK = "OK: every attributed operator quote appears in a human-origin transcript record"

type OperatorTexts = Callable[[str], list[str]]


class QuoteFiles(Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]: ...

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


def result_text(block: dict[str, Any]) -> str | None:
    content = block.get(claude_code_protocol.CONTENT)
    if isinstance(content, list):
        return "".join(part[TEXT] for part in content if isinstance(part, dict) and isinstance(part.get(TEXT), str))
    return content if isinstance(content, str) else None


def human_origin(record: dict[str, Any]) -> bool:
    origin = record.get(claude_code_protocol.ORIGIN)
    return not isinstance(origin, dict) or origin.get(KIND) == HUMAN


def tool_result_operator_texts(path: str, files: QuoteFiles) -> list[str]:
    texts: list[str] = []
    try:
        for line in files.stream_lines(path, errors=text_lines.REPLACE):
            if TOOL_RESULT_NEEDLE in line:
                texts += line_operator_texts(line)
    except OSError:
        return texts
    return texts


def line_operator_texts(line: str) -> list[str]:
    try:
        record = json.loads(line)
    except ValueError:
        return []
    message = record.get(claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT) if isinstance(message, dict) else None
    blocks = [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    if not any(block.get(TYPE) == claude_code_protocol.TOOL_RESULT for block in blocks):
        return []
    return [text for text in (block_operator_text(block, record) for block in blocks) if text is not None]


def block_operator_text(block: dict[str, Any], record: dict[str, Any]) -> str | None:
    if block.get(TYPE) == claude_code_protocol.TOOL_RESULT:
        text = result_text(block)
        if text is None:
            return None
        if (
            block.get(claude_code_protocol.IS_ERROR)
            and text.startswith(REJECTION_LEADS)
            and claude_code_protocol.REJECTION_SAID in text
        ):
            return plain_words.before(plain_words.after(text, claude_code_protocol.REJECTION_SAID), REJECTION_TRAILER)
        if not block.get(claude_code_protocol.IS_ERROR) and text.startswith(ANSWER_LEADS):
            return text
        return None
    if block.get(TYPE) == TEXT and human_origin(record):
        rider = block.get(TEXT)
        if isinstance(rider, str) and rider.strip() and not rider.lstrip().startswith(HARNESS_NOTICE):
            return rider
    return None


def operator_corpus(projects_dir: str, files: QuoteFiles, operator_texts: OperatorTexts) -> str:
    said: list[str] = []
    for root, _, names in files.walk(projects_dir):
        for name in (name for name in names if name.endswith(claude_code_protocol.TRANSCRIPT_SUFFIX)):
            path = os.path.join(root, name)
            said += [PASTED.sub(BLANK, text) for text in operator_texts(path)]
            said += [PASTED.sub(BLANK, text) for text in tool_result_operator_texts(path, files)]
    return text_lines.LINE_END.join(normalised_words(text) for text in said)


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
    corpus = operator_corpus(projects_dir, files, operator_texts)
    flags = unsourced(memory_dir, corpus, files)
    lines = [UNSOURCED.format(name=name, number=number, quote=quote) for name, number, quote in flags]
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
