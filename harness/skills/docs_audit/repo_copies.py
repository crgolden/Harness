import argparse
import os
import re
from typing import Protocol

from harness.ports import FolderChecks, PathChecks
from harness.shared import exit_codes, plain_words, text_lines
from harness.skills.docs_audit import citers

WHITESPACE = re.compile(r"\s+")
LIST_SEPARATOR = ", "
MIN_WORDS = 4
HIT_WIDTH = 160

NOT_A_DIRECTORY = "{path} is not a directory"
TOO_SHORT = "phrase too short to discriminate: {phrase!r}"
SWEPT = "swept: {names}"
PHRASE = "phrase: {phrase}"
NO_HIT = "  NONE"
HIT = "  {path}:{number}: {text}"
REFUSED_EXIT = 1

WORKSPACE = "--workspace"
REPO = "--repo"
PHRASES = "phrases"

type Hits = dict[str, list[tuple[str, int, str]]]


class Refused(Exception): ...


class CopyFiles(FolderChecks, PathChecks, Protocol):
    def read_lines(self, path: str, errors: str = text_lines.STRICT) -> list[str]: ...


def normalize(text: str) -> str:
    return WHITESPACE.sub(plain_words.SPACE, text).strip().lower()


def phrase_hits(phrases: list[str], texts: dict[str, list[str]]) -> Hits:
    results: Hits = {}
    for phrase in phrases:
        if len(phrase.split()) < MIN_WORDS:
            raise Refused(TOO_SHORT.format(phrase=phrase))
        needle = normalize(phrase)
        results[phrase] = [
            (path, number, line.strip())
            for path, lines in texts.items()
            for number, line in enumerate(lines, text_lines.FIRST_LINE)
            if needle in normalize(line)
        ]
    return results


def sweep(repo_dir: str, phrases: list[str], files: CopyFiles) -> tuple[list[str], Hits]:
    if not files.is_dir(repo_dir):
        raise Refused(NOT_A_DIRECTORY.format(path=repo_dir))
    found = [
        os.path.join(repo_dir, name) for name in citers.REPO_TOP_LEVEL if files.exists(os.path.join(repo_dir, name))
    ]
    return found, phrase_hits(phrases, {path: files.read_lines(path, errors=text_lines.REPLACE) for path in found})


def report_lines(swept: list[str], results: Hits) -> list[str]:
    lines = [SWEPT.format(names=LIST_SEPARATOR.join(os.path.basename(path) for path in swept))]
    for phrase, hits in results.items():
        lines.append(PHRASE.format(phrase=phrase))
        lines += [HIT.format(path=path, number=number, text=text[:HIT_WIDTH]) for path, number, text in hits]
        lines += [] if hits else [NO_HIT]
    return lines


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(WORKSPACE, required=True)
    found.add_argument(REPO, required=True)
    found.add_argument(PHRASES, nargs="+")
    return found


def run(repo_dir: str, phrases: list[str], files: CopyFiles) -> tuple[int, list[str]]:
    try:
        return exit_codes.SUCCEEDED, report_lines(*sweep(repo_dir, phrases, files))
    except Refused as refusal:
        return REFUSED_EXIT, [str(refusal)]
