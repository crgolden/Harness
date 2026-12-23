import argparse
import collections
import itertools
import os
import re
from typing import Protocol

from harness.shared import argparse_words, git_args, plain_words, text_lines, workspace_names

THEME_PAIR = 2
DIRS_HELP = "each folder whose markdown files to read"

DIRS_ARGUMENT = "dirs"
FRONTMATTER_MARK = "---"
CENTURY = "20"
DATE_SEPARATOR = "-"
SCHEME_END = "://"
URL_SCHEMES = ("http", "https")
QUOTE_MIN = 15
SHORTEST_TOKEN = 3
TERMS_SHOWN = 60
BIGRAMS_SHOWN = 40
PAIRS_SHOWN = 20

STOP = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "for",
    "with",
    "by",
    "at",
    "from",
    "as",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "it",
    "its",
    "this",
    "that",
    "these",
    "those",
    "not",
    "no",
    "never",
    "into",
    "than",
    "then",
    "so",
    "if",
    "when",
    "which",
    "who",
    "whom",
    "whose",
    "what",
    "how",
    "why",
    "where",
    "there",
    "here",
    "they",
    "them",
    "their",
    "you",
    "your",
    "we",
    "our",
    "i",
    "me",
    "my",
    "us",
    "he",
    "she",
    "his",
    "her",
    "do",
    "does",
    "did",
    "done",
    "doing",
    "has",
    "have",
    "had",
    "having",
    "will",
    "would",
    "can",
    "could",
    "should",
    "shall",
    "may",
    "might",
    "must",
    "also",
    "just",
    "only",
    "one",
    "two",
    "all",
    "any",
    "each",
    "both",
    "more",
    "most",
    "other",
    "some",
    "such",
    "very",
    "too",
    "via",
    "per",
    "vs",
    "up",
    "out",
    "over",
    "under",
    "before",
    "after",
    "again",
    "further",
    "once",
    "about",
    "above",
    "below",
    "between",
    "through",
    "during",
    "off",
    "down",
    "while",
    "use",
    "used",
    "using",
    "uses",
    "get",
    "got",
    "gets",
    "set",
    "sets",
    "run",
    "runs",
    "running",
    "ran",
    "see",
    "say",
    "said",
    "make",
    "made",
    "makes",
    "like",
    "need",
    "needs",
    "needed",
    "want",
    "wants",
    "first",
    "new",
    "old",
    "same",
    "own",
    "way",
    "well",
    "even",
    "still",
    "back",
    "yet",
    "because",
    "but",
    "however",
    "instead",
    "rather",
    "metadata",
    "node_type",
    "memory",
    "originsessionid",
    "modified",
    "type",
    "description",
    "feedback",
    "project",
    "reference",
    "true",
    "false",
    "related",
    "already",
    "every",
    "real",
    "actually",
    "nothing",
    "something",
    "anything",
    "without",
    "against",
    "time",
    "now",
    "file",
    "files",
    "line",
    "lines",
    "name",
    "names",
    "note",
    "notes",
    "user",
}

EPISTEMICS = "epistemics"
THEMES: list[tuple[str, tuple[str, ...]]] = [
    (EPISTEMICS, ("verify", "guess", "assume", "evidence", "diagnos", "conclude", "research", "proof", "prove")),
    ("testing/ci", (r"\btest", "coverage", "build", "lint", "ruff", r"\bci\b", "xunit", "sonar", "playwright", "e2e")),
    ("azure/prod", ("azure", "kudu", "app service", "key vault", r"\baz ", r"prod\b", "production")),
    ("server-ops", ("wbadmin", "storage pool", "nssm", r"\bwsl", "elastic", "kibana", "mongodb", "redis", "postgres")),
    ("docs", ("readme", r"agents\.md", "markdown", r"testing\.md", "code-style", "docstring", "comment")),
    ("domain", (r"\bpsn", "curator", "librarian", "playstation", "rawg", "opencritic")),
    ("shell/perms", ("powershell", r"\bbash", "pwsh", "permission", "approval", "prompt", "hook", "whitelist")),
    ("sync/machines", ("syncthing", "onedrive", "junction", "sync-conflict", "machine")),
    (git_args.GIT, ("commit", "push", r"\bgit\b")),
    ("telemetry", ("telemetry", "grafana", "alloy", "otlp", "tempo", "logs-app", "prometheus", "gcx")),
    ("cadence", ("narrat", r"stop\b", "continue", r"ask(?:ing)? (?:me|permission)", "silence", "status report")),
    ("agents", ("subagent", "background agent", r"\bfork\b", "delegat")),
]
THEME_PATTERNS = [(name, re.compile("|".join(words))) for name, words in THEMES]
NARRATIVE_WORDS = ("incident", "occurrence", "RECURRING", "this session", "that session", "in one session")
NARRATIVE_PATTERNS = (
    r"recurr\w*",
    r"user (?:said|pushed back|rejected|asked|called|caught|stopped)",
    r"the user's (?:words|reaction|response)",
)

FRONTMATTER = re.compile("^" + re.escape(FRONTMATTER_MARK) + ".*?" + re.escape(FRONTMATTER_MARK), re.S)
FENCE = re.compile(re.escape(plain_words.FENCE) + ".*?" + re.escape(plain_words.FENCE), re.S)
URL = re.compile("(?:" + "|".join(URL_SCHEMES) + ")" + re.escape(SCHEME_END) + r"\S+")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9_\-\.]+")
WORD_EDGES = ".-_"
DATE = re.compile(re.escape(CENTURY) + r"\d\d" + DATE_SEPARATOR + r"\d\d(?:" + DATE_SEPARATOR + r"\d\d)?")
QUOTED = re.compile(
    "["
    + plain_words.DOUBLE_QUOTE
    + plain_words.CURLY_OPEN
    + "]([^"
    + plain_words.DOUBLE_QUOTE
    + plain_words.CURLY_CLOSE
    + "]{"
    + str(QUOTE_MIN)
    + ",}?)["
    + plain_words.DOUBLE_QUOTE
    + plain_words.CURLY_CLOSE
    + "]"
)
NARRATIVE = re.compile(
    r"\b(" + "|".join([*(re.escape(word) for word in NARRATIVE_WORDS), *NARRATIVE_PATTERNS]) + r")\b", re.I
)

HEADER = f"{'bytes':>7} {'dates':>5} {'quote':>5} {'narr':>4}  file"
ROW = "{size:>7} {dates:>5} {quotes:>5} {narrative:>4}  {name}"
TOTALS = "\nfiles: {files}  total bytes: {size}"
TOP_TERMS = "\nTOP TERMS: {terms}"
TERM = "{word}:{count}"
TERM_SEPARATOR = ", "
TOP_BIGRAMS = "\nTOP BIGRAMS: {bigrams}"
BIGRAM = "{first} {second}:{count}"
BIGRAM_SEPARATOR = " | "
THEME_SIZES = "\nTHEME SIZES: {sizes}"
CO_OCCURRENCE = "\nTHEME CO-OCCURRENCE (files tagged with both):"
PAIR = "  {shared:>4}  {first} + {second}"


class CorpusFiles(Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def read_text(self, path: str, *, errors: str) -> str: ...


def tokens(text: str) -> list[str]:
    text = FRONTMATTER.sub(plain_words.SPACE, text)
    text = FENCE.sub(plain_words.SPACE, text)
    text = URL.sub(plain_words.SPACE, text)
    out: list[str] = []
    for found in WORD.findall(text):
        word = found.strip(WORD_EDGES).lower()
        if len(word) >= SHORTEST_TOKEN and word not in STOP and not word.isdigit():
            out.append(word)
    return out


def anecdote_load(text: str) -> tuple[int, int, int]:
    body = FRONTMATTER.sub(plain_words.SPACE, text)
    return len(DATE.findall(body)), len(QUOTED.findall(body)), len(NARRATIVE.findall(body))


def markdown_docs(dirs: list[str], files: CorpusFiles) -> dict[str, str]:
    docs: dict[str, str] = {}
    for folder in dirs:
        for name in sorted(files.list_dir(folder)):
            if name.endswith(workspace_names.MARKDOWN_SUFFIX):
                docs[os.path.join(folder, name)] = files.read_text(
                    os.path.join(folder, name), errors=text_lines.REPLACE
                )
    return docs


def themes_of(text: str) -> list[str]:
    low = text.lower()
    return [name for name, pattern in THEME_PATTERNS if pattern.search(low)]


def report(dirs: list[str], files: CorpusFiles) -> list[str]:
    docs = markdown_docs(dirs, files)
    terms: collections.Counter[str] = collections.Counter()
    bigrams: collections.Counter[tuple[str, str]] = collections.Counter()
    theme_docs: dict[str, set[str]] = {name: set() for name, _ in THEMES}
    rows = []
    for path, text in docs.items():
        found = tokens(text)
        terms.update(found)
        bigrams.update(itertools.pairwise(found))
        dates, quotes, narrative = anecdote_load(text)
        rows.append((dates + quotes + narrative, len(text.encode(text_lines.UTF8)), dates, quotes, narrative, path))
        for name in themes_of(text):
            theme_docs[name].add(path)
    lines = [HEADER]
    lines += [
        ROW.format(size=size, dates=dates, quotes=quotes, narrative=narrative, name=os.path.basename(path))
        for _, size, dates, quotes, narrative, path in sorted(rows, reverse=True)
    ]
    lines.append(TOTALS.format(files=len(docs), size=sum(size for _, size, *_ in rows)))
    shown = terms.most_common(TERMS_SHOWN)
    lines.append(
        TOP_TERMS.format(terms=TERM_SEPARATOR.join(TERM.format(word=word, count=count) for word, count in shown))
    )
    lines.append(
        TOP_BIGRAMS.format(
            bigrams=BIGRAM_SEPARATOR.join(
                BIGRAM.format(first=first, second=second, count=count)
                for (first, second), count in bigrams.most_common(BIGRAMS_SHOWN)
                if first != second
            )
        )
    )
    sizes = sorted(((name, len(paths)) for name, paths in theme_docs.items()), key=theme_size, reverse=True)
    lines.append(THEME_SIZES.format(sizes=sizes))
    lines.append(CO_OCCURRENCE)
    pairs = sorted(
        (
            (len(theme_docs[first] & theme_docs[second]), first, second)
            for (first, _), (second, _) in itertools.combinations(THEMES, THEME_PAIR)
        ),
        reverse=True,
    )
    lines += [
        PAIR.format(shared=shared, first=first, second=second)
        for shared, first, second in pairs[:PAIRS_SHOWN]
        if shared
    ]
    return lines


def theme_size(entry: tuple[str, int]) -> int:
    _, size = entry
    return size


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser()
    command.add_argument(DIRS_ARGUMENT, nargs=argparse_words.ONE_OR_MORE, help=DIRS_HELP)
    return command
