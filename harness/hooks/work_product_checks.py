import os
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import operator_words
from harness.hooks.goal_pin import normalised_words, operator_text
from harness.hooks.question_mentions import RE_FENCE
from harness.hooks.stop_tokens import REFUSING, token_line
from harness.ports import ErrorRecorder
from harness.shared import claude_code_protocol as protocol
from harness.shared import (
    claude_temp,
    gates_checkout,
    hook_errors,
    messages,
    plain_words,
    session_home,
    text_lines,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built

NEWEST_SOURCE = -1

type Record = dict[str, Any]
type LineStep = Callable[[Any, bytes, int], Any]
type Readers = tuple[Callable[..., Any], ...]
type Groups = Sequence[Sequence[bytes]]
type LineFold = Callable[[str, str, Groups, Callable[[], Any], LineStep, Readers], Any]

TEXTS = "texts"
CORPUS_KIND = "operator corpus"
BLOCKQUOTE = ">"
WORD_SPACE = " "
CLAIM_WIDTH = 120
QUOTE_WIDTH = 80
REFUSAL_QUOTE_WORDS = 4

YOU_FORMS = ("you", "you've", "you have", "you had")
CLAIM_VERBS = (
    "paused",
    "stopped",
    "halted",
    "asked",
    "said",
    "told",
    "wanted",
    "rejected",
    "denied",
    "approved",
    "decided",
    "chose",
    "instructed",
    "directed",
    "ruled",
)
PER_YOUR = "per your"
AS_YOU = "as you"
AS_YOU_VERBS = ("said", "asked", "wanted", "requested", "directed", "instructed")
YOUR = "your"
YOUR_ACTS = ("pause", "ruling")
AT_YOUR = "at your"
AT_YOUR_ACTS = ("request", "direction")
YOUR_MESSAGES = ("rejection", "message", "answer", "reply", "request")
MESSAGE_VERBS = ("asked", "said", "told", "wanted", "was")
YOUR_RULINGS = ("instruction", "direction", "decision")
RULING_LINKS = ("was", "were", "is", "are", "to", "that")
PLURAL = "s"

QUOTES_NOTHING_IT_RESTS_ON = messages.Message(
    "work_product_checks.QUOTES_NOTHING_IT_RESTS_ON", "quotes nothing it rests on"
)
UNQUOTED_CLAIM = messages.Message(
    "work_product_checks.UNQUOTED_CLAIM",
    'says what the operator did without quoting them: "{line}"',
)
NOT_THEIR_WORDS = messages.Message(
    "work_product_checks.NOT_THEIR_WORDS",
    'says what the operator asked, said or did, but none of its quotes is their words ("{quote}" is in no operator '
    "message): quote four or more of their own words on that line, or drop the claim; other quoted text on the "
    "line may stay beside it",
)
WORK_LEFT = messages.Message(
    "work_product_checks.WORK_LEFT",
    'declines nothing the operator asked while your declared item "{item}" waits on nothing: work it, or have the '
    "operator drop it",
)
REQUEST_WORKED_PROBLEM = messages.Message(
    "work_product_checks.REQUEST_WORKED_PROBLEM",
    "comes after a tool call that worked the operator's newest message, so it declines nothing they asked: a "
    "refusal is written instead of working a request, never after it",
)
EARLIER_MESSAGE = messages.Message(
    "work_product_checks.EARLIER_MESSAGE",
    'quotes "{quote}", an earlier operator message, and nothing of their newest one, so it declines nothing they '
    "just asked",
)
WRITTEN_RULE = messages.Message(
    "work_product_checks.WRITTEN_RULE",
    'quotes "{quote}", a written rule, and no operator message',
)
NO_OPERATOR_MESSAGE = messages.Message(
    "work_product_checks.NO_OPERATOR_MESSAGE",
    'quotes "{quote}", which is in no operator message',
)
UNCHECKED = messages.Message("work_product_checks.UNCHECKED", "could not be checked ({error})")

RE_REFUSING_LINE = token_line(REFUSING)
OPENERS = plain_words.DOUBLE_QUOTE + plain_words.CURLY_OPEN
CLOSERS = plain_words.DOUBLE_QUOTE + plain_words.CURLY_CLOSE
NOT_A_MARK = "[^" + plain_words.DOUBLE_QUOTE + plain_words.CURLY_OPEN + plain_words.CURLY_CLOSE
RE_QUOTE_SPAN = re.compile("[" + OPENERS + "](" + NOT_A_MARK + "\\n]{8,}?)[" + CLOSERS + "]")
RE_ANY_QUOTE_SPAN = re.compile("[" + OPENERS + "](" + NOT_A_MARK + "\\n]+?)[" + CLOSERS + "]")
RE_BLOCKQUOTE_LINE = re.compile(r"^\s*" + re.escape(BLOCKQUOTE))


RE_OPERATOR_CLAIM = re.compile(
    plain_words.WORD_EDGE
    + plain_words.either(YOU_FORMS)
    + " "
    + plain_words.either(CLAIM_VERBS)
    + plain_words.WORD_EDGE
    + r"|\b"
    + re.escape(PER_YOUR)
    + plain_words.WORD_EDGE
    + r"|\b"
    + re.escape(AS_YOU)
    + " "
    + plain_words.either(AS_YOU_VERBS)
    + plain_words.WORD_EDGE
    + r"|\b"
    + YOUR
    + " "
    + plain_words.either(YOUR_ACTS)
    + plain_words.WORD_EDGE
    + r"|\b"
    + re.escape(AT_YOUR)
    + " "
    + plain_words.either(AT_YOUR_ACTS)
    + plain_words.WORD_EDGE
    + r"|\b"
    + YOUR
    + " "
    + plain_words.either(YOUR_MESSAGES)
    + r"\s+"
    + plain_words.either(MESSAGE_VERBS)
    + plain_words.WORD_EDGE
    + r"|\b"
    + YOUR
    + " "
    + plain_words.either(YOUR_RULINGS)
    + PLURAL
    + r"?\s+"
    + plain_words.either(RULING_LINKS)
    + plain_words.WORD_EDGE,
    re.IGNORECASE,
)

CORPUS_NEEDLES: tuple[tuple[bytes, ...], ...] = (
    ((plain_words.DOUBLE_QUOTE + protocol.HUMAN + plain_words.DOUBLE_QUOTE).encode(),),
    (
        (plain_words.DOUBLE_QUOTE + protocol.TOOL_RESULT + plain_words.DOUBLE_QUOTE).encode(),
        (plain_words.DOUBLE_QUOTE + protocol.TEXT + plain_words.DOUBLE_QUOTE).encode(),
    ),
    *((needle,) for needle in operator_words.REJECTION_NEEDLES),
)


class RuleFiles(ports.FileChecks, ports.PathChecks, Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def files_under(self, folder: str) -> list[str]: ...

    def read_text(self, path: str, *, errors: str) -> str: ...


@dataclass(frozen=True)
class Checks:
    files: RuleFiles
    fold: LineFold
    environ: Mapping[str, str]
    record: ErrorRecorder


def process_checks(adapters: Adapters) -> Checks:
    from harness.hooks import transcript_fold, transcript_index

    def fold(path: str, kind: str, groups: Groups, initial: Callable[[], Any], step: LineStep, readers: Readers) -> Any:
        return transcript_fold.fold_lines(
            path,
            kind,
            initial,
            step,
            transcript_fold.reader_digest(*readers),
            folds=adapters,
            groups=transcript_index.as_groups(tuple(tuple(group) for group in groups)),
        )

    return Checks(files=adapters.files, fold=fold, environ=adapters.environ, record=adapters.record)


def corpus_text(record: Record) -> str | None:
    return operator_text(record) or operator_words.rejection_text(record)


def corpus_step(state: Record, line: bytes, _offset: int) -> Record:
    record = operator_words.line_record(line)
    text = corpus_text(record) if record is not None else None
    if text:
        state[TEXTS].append(normalised_words(text))
    return state


def empty_corpus() -> Record:
    return {TEXTS: []}


def operator_corpus(transcript_path: str | None, *, checks: Checks | Adapters) -> list[str]:
    checks = built(checks, process_checks)
    if not transcript_path or not checks.files.is_file(transcript_path):
        return []
    readers = (operator_corpus, corpus_step, corpus_text, operator_text, normalised_words)
    state = checks.fold(transcript_path, CORPUS_KIND, CORPUS_NEEDLES, empty_corpus, corpus_step, readers)
    return list(state[TEXTS])


def gates_rule_docs(gates: str | None, *, checks: Checks | Adapters) -> list[str]:
    if not gates:
        return []
    try:
        names = built(checks, process_checks).files.list_dir(gates)
    except OSError:
        return []
    return [
        os.path.join(gates, name) for name in sorted(names) if name.lower().endswith(workspace_names.MARKDOWN_SUFFIX)
    ]


def rule_corpus(
    workspace: str | None, home: str | None = None, gates: str | None = None, *, checks: Checks | Adapters
) -> list[str]:
    checks = built(checks, process_checks)
    files = checks.files
    home = claude_temp.home_in(checks.environ) if home is None else home
    paths = [os.path.join(home, claude_temp.CLAUDE_FOLDER, workspace_names.CLAUDE_MD)]
    workspace = workspace or session_home.workspace_root(checks.environ)
    paths.extend(
        found
        for found in (
            session_home.workspace_doc(workspace_names.CLAUDE_MD, workspace, files=files),
            session_home.workspace_doc(workspace_names.AGENTS_MD, workspace, files=files),
        )
        if found
    )
    paths.extend(gates_rule_docs(gates_checkout.root(checks.environ) if gates is None else gates, checks=checks))
    folder = session_home.docs_folder_in(checks.environ)
    docs = session_home.workspace_doc(folder, workspace, files=files, docs_folder=folder) if folder else None
    paths.extend(
        path
        for path in (files.files_under(docs) if docs else [])
        if path.lower().endswith(workspace_names.MARKDOWN_SUFFIX)
    )
    corpus = []
    for path in paths:
        try:
            corpus.append(normalised_words(files.read_text(path, errors=text_lines.REPLACE)))
        except OSError:
            continue
    return corpus


def claim_lines(text: str | None) -> list[str]:
    lines = RE_FENCE.sub("", text).splitlines() if text else []
    return [line for line in lines if not RE_BLOCKQUOTE_LINE.match(line) and RE_OPERATOR_CLAIM.search(line)]


def long_quotes(spans: Sequence[str]) -> list[str]:
    return [quote for quote in spans if len(normalised_words(quote).split()) >= REFUSAL_QUOTE_WORDS]


def unquoted_claim(line: str, corpus: Collection[str]) -> str | None:
    quotes = long_quotes(RE_QUOTE_SPAN.findall(line))
    if not quotes:
        return messages.text(UNQUOTED_CLAIM, line=line.strip()[:CLAIM_WIDTH])
    if any(normalised_words(quote) in source for quote in quotes for source in corpus):
        return None
    return messages.text(NOT_THEIR_WORDS, quote=next(iter(quotes))[:QUOTE_WIDTH])


def operator_claim_problem(text: str | None, transcript_path: str | None, *, checks: Checks | Adapters) -> str | None:
    try:
        checks = built(checks, process_checks)
        claims = claim_lines(text)
        if not claims:
            return None
        corpus = operator_corpus(transcript_path, checks=checks)
        return next((problem for problem in (unquoted_claim(line, corpus) for line in claims) if problem), None)
    except Exception as hook_error:
        hook_errors.record_through(checks, hook_error)
        return None


def refusal_with_work_left(workable_item: str | None) -> str | None:
    if not workable_item:
        return None
    return messages.text(WORK_LEFT, item=workable_item)


def quotes_the_request(quote: str, newest: str) -> bool:
    return quote == newest or (len(quote.split()) >= REFUSAL_QUOTE_WORDS and quote in newest)


def refusal_basis_problem(
    text: str | None,
    transcript_path: str | None,
    workspace: str | None,
    home: str | None = None,
    worked: Callable[[], bool] | None = None,
    gates: str | None = None,
    *,
    checks: Checks | Adapters,
) -> str | None:
    try:
        checks = built(checks, process_checks)
        lines = RE_REFUSING_LINE.findall(RE_FENCE.sub("", text)) if text else []
        spans = [normalised_words(quote) for line in lines for quote in RE_ANY_QUOTE_SPAN.findall(line)]
        sources = operator_corpus(transcript_path, checks=checks)
        if any(quotes_the_request(span, source) for span in spans for source in sources[NEWEST_SOURCE:]):
            return messages.text(REQUEST_WORKED_PROBLEM) if worked is not None and worked() else None
        quotes = long_quotes([quote for line in lines for quote in RE_QUOTE_SPAN.findall(line)])
        if not quotes:
            return messages.text(QUOTES_NOTHING_IT_RESTS_ON)
        shown = next(iter(quotes))[:QUOTE_WIDTH]
        if any(normalised_words(quote) in source for quote in quotes for source in sources):
            return messages.text(EARLIER_MESSAGE, quote=shown)
        rules = rule_corpus(workspace, home, gates, checks=checks)
        if any(normalised_words(quote) in source for quote in quotes for source in rules):
            return messages.text(WRITTEN_RULE, quote=shown)
        return messages.text(NO_OPERATOR_MESSAGE, quote=shown)
    except Exception as error:
        return messages.text(UNCHECKED, error=type(error).__name__)
