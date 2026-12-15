import argparse
import os
import re
from typing import Protocol

from harness.ports import PathChecks
from harness.shared import exit_codes, text_lines

TAB_FIELDS = 2
NO_HITS = 0

MIN_LEN = 12
MAX_HITS = 25
FEW_HITS = 3
SHOWN_LINE = 80
SHOWN_PHRASE = 60
SHOWN_WEAK = 50
TAB = "\t"
COMMENT = "#"

MAP = "map"
ROOT = "--root"
MIN_LEN_OPTION = "--min-len"
MAX_HITS_OPTION = "--max-hits"

SKIP = "skip"
OK = "ok"
MISSING = "missing"
WEAK = "weak"

BAD_LINE = "  BAD LINE (need phrase<TAB>target): {raw}"
MISSING_FILE = "  MISSING FILE   {target:24} <- {phrase}"
MISSING_PHRASE = "  MISSING        {target:24} <- {phrase}"
UNFALSIFIABLE = "  UNFALSIFIABLE  {target:24} matches {hits}x, too generic to be evidence: {phrase!r}"
VERIFIED = "  ok ({hits}x)      {target:24} <- {phrase}"
SUMMARY = "{ok} verified, {missing} missing, {weak} unfalsifiable"
MISSING_ADVICE = (
    "A MISSING row means the document claims a rule lives somewhere it does not. Either the",
    "migration never happened, or the phrase does not match how the target actually words it -",
    "read the target before editing either file.",
)
WEAK_ADVICE = "An UNFALSIFIABLE row proves nothing. Lengthen the phrase to something only that rule says."


class MigratedFiles(PathChecks, Protocol):
    def read_text(self, path: str, *, errors: str) -> str: ...

    def read_lines(self, path: str) -> list[str]: ...


def judge_row(
    raw: str, root: str, cache: dict[str, str | None], limits: tuple[int, int], files: MigratedFiles
) -> tuple[str, str | None]:
    if not raw.strip() or raw.lstrip().startswith(COMMENT):
        return SKIP, None
    parts = raw.split(TAB)
    if len(parts) < TAB_FIELDS:
        return MISSING, BAD_LINE.format(raw=raw[:SHOWN_LINE])
    phrase, target, *_ = (part.strip() for part in parts)
    text = target_text(os.path.join(root, target), cache, files)
    if text is None:
        return MISSING, MISSING_FILE.format(target=target, phrase=phrase[:SHOWN_PHRASE])
    hits = len(re.findall(re.escape(phrase), text, re.IGNORECASE))
    if hits == NO_HITS:
        return MISSING, MISSING_PHRASE.format(target=target, phrase=phrase[:SHOWN_PHRASE])
    if not specific(phrase, hits, *limits):
        return WEAK, UNFALSIFIABLE.format(target=target, hits=hits, phrase=phrase[:SHOWN_WEAK])
    return OK, VERIFIED.format(hits=hits, target=target, phrase=phrase[:SHOWN_PHRASE])


def target_text(path: str, cache: dict[str, str | None], files: MigratedFiles) -> str | None:
    if path not in cache:
        cache[path] = files.read_text(path, errors=text_lines.REPLACE) if files.exists(path) else None
    return cache[path]


def specific(phrase: str, hits: int, min_len: int, max_hits: int) -> bool:
    return hits <= max_hits and (len(phrase) >= min_len or hits <= FEW_HITS)


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(MAP)
    found.add_argument(ROOT)
    found.add_argument(MIN_LEN_OPTION, type=int, default=MIN_LEN)
    found.add_argument(MAX_HITS_OPTION, type=int, default=MAX_HITS)
    return found


def run(options: argparse.Namespace, files: MigratedFiles) -> tuple[int, list[str]]:
    root = options.root or os.path.dirname(options.map)
    cache: dict[str, str | None] = {}
    limits = (options.min_len, options.max_hits)
    judged = [judge_row(raw.rstrip("\n"), root, cache, limits, files) for raw in files.read_lines(options.map)]
    verdicts = [verdict for verdict, _ in judged]
    ok, missing, weak = (verdicts.count(name) for name in (OK, MISSING, WEAK))
    rows = [line for _, line in judged if line is not None]
    summary = [SUMMARY.format(ok=ok, missing=missing, weak=weak)]
    if missing:
        summary += MISSING_ADVICE
    if weak:
        summary.append(WEAK_ADVICE)
    return (exit_codes.FAILED if (missing or weak) else exit_codes.SUCCEEDED), text_lines.paragraphs(rows, summary)
