import argparse
import os
import re
from dataclasses import dataclass
from typing import Protocol

from harness.ports import ReportedGit
from harness.shared import allowed_paths, argparse_words, exit_codes, plain_words, run_output, text_lines, utc_marks

REPO_HELP = "the checkout whose edits to audit"
STAGED_HELP = "audit the staged diff in place of the working tree"
PATHS_HELP = "each path in the repo to audit"

REPO_ARGUMENT = "repo"
PATHS_ARGUMENT = "paths"
STAGED_OPTION = "--staged"

ISO_DATE = "iso-date"
TIMESTAMP = "timestamp"
RUN_NARRATIVE = "run-narrative"
PRESENT_STATUS = "present-status"
PENDING_WORK = "pending-work"
INCIDENT_COUNT = "incident-count"
MEASURED_FIGURE = "measured-figure"
FIRST_PERSON = "first-person"
RECURRENCE_TALLY = "recurrence-tally"

TIME_SEPARATOR = ":"
RUN_NARRATIVE_WORDS = (
    "in one run",
    "in a recent run",
    "a recent run",
    "recently",
    "this run",
    "last run",
    "this session",
)
PRESENT_LEAD = "now"
PRESENT_VERBS = ("fails", "passes", "checks", "has", "is", "does", "holds")
PENDING_WORDS = ("pending commit", "uncommitted", "in the working tree", "in the working trees")
NOT_YET = "not yet"
NOT_YET_STATES = ("landed", "deployed", "committed")
COUNT_WORDS = ("three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "twenty")
COUNTED_NOUNS = ("false", "claims", "files", "prompts", "losses", "controls", "violations", "rows", "edits")
PERCENT = "%"
SHARE_OF = "of"
HYPHEN = "-"
CHARACTER = "character"
SIZE_UNITS = ("KB", "MB")
SIZE_NOUNS = ("live", "file", "doc")
FIRST_PERSON_SUBJECT = "I"
FIRST_PERSON_VERBS = ("wrote", "found", "ran", "measured", "caught", "had", "did", "forgot")
RECURRENCE_WORDS = ("RECURRING", "RECURRED")
TALLY_MARK = "x"
QUOTE = '"'


FIELD_DIGITS = 2
SHARE_DIGITS = 3
LENGTH_DIGITS = 3
FIELD = r"\d{" + str(FIELD_DIGITS) + "}"
DATE_PATTERN = r"\b" + utc_marks.CENTURY + FIELD + (utc_marks.DATE_SEPARATOR + FIELD) * 2 + r"\b"
TIME_PATTERN = r"\b" + FIELD + (TIME_SEPARATOR + FIELD) * 2 + r"\b"
BANNED: list[tuple[str, re.Pattern[str]]] = [
    (ISO_DATE, re.compile(DATE_PATTERN, re.I)),
    (TIMESTAMP, re.compile(TIME_PATTERN, re.I)),
    (RUN_NARRATIVE, re.compile(r"\b" + plain_words.either(RUN_NARRATIVE_WORDS) + r"\b", re.I)),
    (PRESENT_STATUS, re.compile(r"\b" + PRESENT_LEAD + " " + plain_words.either(PRESENT_VERBS) + r"\b", re.I)),
    (
        PENDING_WORK,
        re.compile(
            r"\b(?:"
            + plain_words.either(PENDING_WORDS)
            + "|"
            + NOT_YET
            + " "
            + plain_words.either(NOT_YET_STATES)
            + r")\b",
            re.I,
        ),
    ),
    (
        INCIDENT_COUNT,
        re.compile(r"\b" + plain_words.either(COUNT_WORDS) + r"\s+" + plain_words.either(COUNTED_NOUNS) + r"\b", re.I),
    ),
    (
        MEASURED_FIGURE,
        re.compile(
            r"\b\d{1,"
            + str(SHARE_DIGITS)
            + "}"
            + re.escape(PERCENT)
            + r"\s+"
            + SHARE_OF
            + r"\b|\b\d{"
            + str(LENGTH_DIGITS)
            + ",}"
            + HYPHEN
            + CHARACTER
            + r"\b|\b\d+"
            + plain_words.either(SIZE_UNITS)
            + r"\s+"
            + plain_words.either(SIZE_NOUNS)
            + r"\b",
            re.I,
        ),
    ),
    (
        FIRST_PERSON,
        re.compile(r"(?<![A-Za-z])" + FIRST_PERSON_SUBJECT + " " + plain_words.either(FIRST_PERSON_VERBS) + r"\b"),
    ),
    (
        RECURRENCE_TALLY,
        re.compile(r"\b" + plain_words.either(RECURRENCE_WORDS) + r"\b|\(\d+" + TALLY_MARK + r"\)", re.I),
    ),
]
QUOTED = re.compile(QUOTE + "[^" + QUOTE + "]*" + QUOTE)
DIFF_ADDED = "+"
DIFF_HEADER = "+++"

DIFF = "diff"
NO_CONTEXT = "-U0"
CACHED = "--cached"
PATHS_FOLLOW = "--"
LS_FILES = "ls-files"
OTHERS = "--others"
EXCLUDE_STANDARD = "--exclude-standard"

GIT_DIFF_FAILED = "git diff failed: {error}"
CANNOT_READ = "cannot read untracked {rel}: {error}"
UNTRACKED = "untracked files read in full: {files}"
NAME_SEPARATOR = ", "
ADDED_COUNT = "added lines under audit: {count}"
PROVES_NOTHING = "NOTE: no added lines, so this run proves nothing about your edit."
HITS = "\nBANNED SHAPES IN ADDED LINES: {count}"
HIT = "  [{label}] {line}"
HIT_WIDTH = 150
REWRITE = (
    "\nRewrite each as the durable shape: keep the rule and the mechanism,",
    "drop who, when, how many, and any present-tense status claim.",
)
CLEAN = (
    "CLEAN: no dates, timestamps, run narrative, present-tense status, pending-work",
    "       claims, incident counts, measured figures, first person, or tallies.",
)


class EditFiles(Protocol):
    def real_path(self, path: str) -> str: ...

    def read_text(self, path: str, *, errors: str) -> str: ...


@dataclass(frozen=True)
class Options:
    repo: str
    paths: list[str]
    staged: bool


def naming_not_asserting(line: str) -> str:
    return QUOTED.sub(QUOTE + QUOTE, line)


def scan(line: str) -> str | None:
    probe = naming_not_asserting(line)
    return next((label for label, pattern in BANNED if pattern.search(probe)), None)


def added_lines(diff: str) -> list[str]:
    return [
        line.removeprefix(DIFF_ADDED)
        for line in diff.splitlines()
        if line.startswith(DIFF_ADDED) and not line.startswith(DIFF_HEADER)
    ]


def diff_command(paths: list[str], staged: bool) -> list[str]:
    return [DIFF, NO_CONTEXT, *([CACHED] if staged else []), PATHS_FOLLOW, *paths]


def untracked_command(paths: list[str]) -> list[str]:
    return [LS_FILES, OTHERS, EXCLUDE_STANDARD, PATHS_FOLLOW, *paths]


def run(options: Options, files: EditFiles, git: ReportedGit) -> tuple[int, list[str]]:
    listed = git.git(options.repo, *untracked_command(options.paths))
    untracked = run_output.output_lines(listed)
    diff = git.git(options.repo, *diff_command(options.paths, options.staged))
    printed = run_output.succeeded_output(diff)
    if printed is None:
        return exit_codes.FAILED, [GIT_DIFF_FAILED.format(error=run_output.stripped_error(diff))]
    added = added_lines(printed)
    for rel in untracked:
        try:
            full = allowed_paths.confined_in(os.path.join(options.repo, rel), [options.repo], files)
            added += files.read_text(full, errors=text_lines.REPLACE).splitlines()
        except (OSError, ValueError) as error:
            return exit_codes.FAILED, [CANNOT_READ.format(rel=rel, error=error)]
    lines = [UNTRACKED.format(files=NAME_SEPARATOR.join(untracked))] if untracked else []
    lines.append(ADDED_COUNT.format(count=len(added)))
    if not added:
        return exit_codes.SUCCEEDED, [*lines, PROVES_NOTHING]
    hits = [(label, line.strip()) for line in added if (label := scan(line)) is not None]
    if hits:
        lines.append(HITS.format(count=len(hits)))
        lines += [HIT.format(label=label, line=line[:HIT_WIDTH]) for label, line in hits]
        return exit_codes.FAILED, [*lines, *REWRITE]
    return exit_codes.SUCCEEDED, [*lines, *CLEAN]


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser()
    command.add_argument(REPO_ARGUMENT, help=REPO_HELP)
    command.add_argument(STAGED_OPTION, action=argparse_words.STORE_TRUE, help=STAGED_HELP)
    command.add_argument(PATHS_ARGUMENT, nargs=argparse_words.ONE_OR_MORE, help=PATHS_HELP)
    return command
