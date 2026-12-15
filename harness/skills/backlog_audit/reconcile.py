import argparse
import os
import re
from collections import defaultdict
from collections.abc import Iterator
from typing import Protocol

from harness.ports import ListedTextFiles, PathChecks
from harness.shared import exit_codes, plain_words, text_lines

VERB_GROUP = 1
NEXT_COMMIT = 1
TITLE_GROUP = 2
NONE_UNMATCHED = 0
ONE_CLAIM = 1
MIN_OVERLAP_HELP = "shared content words required to pair two inverse commits"
CLAIM_OVERLAP_HELP = "shared words required to call a completion claim matched"

type Row = dict[str, str]
type ReversalPair = tuple[str, Row, Row, list[str]]

INVERSE = (
    ("add", "remove"),
    ("add", "drop"),
    ("add", "delete"),
    ("add", "revert"),
    ("remove", "restore"),
    ("remove", "re-add"),
    ("remove", "reinstate"),
    ("remove", "bring back"),
    ("delete", "restore"),
    ("drop", "restore"),
    ("drop", "re-add"),
    ("enable", "disable"),
    ("introduce", "revert"),
    ("consolidate", "split"),
)
REVERT = "revert"

STOP = (
    "a",
    "an",
    "the",
    "and",
    "or",
    "but",
    "for",
    "to",
    "of",
    "in",
    "on",
    "at",
    "by",
    "with",
    "from",
    "into",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "this",
    "that",
    "these",
    "those",
    "it",
    "its",
    "as",
    "not",
    "no",
    "than",
    "then",
    "so",
    "if",
    "when",
    "while",
    "do",
    "does",
    "did",
    "our",
    "your",
    "their",
    "run",
    "runs",
    "ran",
    "use",
    "uses",
    "used",
    "make",
    "makes",
    "made",
    "get",
    "gets",
    "got",
    "set",
    "sets",
    "fix",
    "fixes",
    "fixed",
    "update",
    "updates",
    "updated",
    "stop",
    "stops",
    "stopped",
)
WORD = re.compile(r"[a-z][a-z-]{2,}")
LEAD_VERB = re.compile(r"\s*([A-Za-z-]+)")

BRANCH_WORD = "branch"
WORKTREE = "worktree"
UNDER_WORD = "under"
BOLD_LEADS = ("on", "the")
BRANCHY = re.compile(
    r"(?:"
    r"`(?P<tick>[A-Za-z0-9][\w./-]{2,})`\s+"
    + BRANCH_WORD
    + r"|"
    + BRANCH_WORD
    + r"\s+`(?P<tick2>[A-Za-z0-9][\w./-]{2,})`"
    + r"|(?:"
    + "|".join(BOLD_LEADS)
    + r")\s+\*\*`?(?P<bold>[A-Za-z0-9][\w./-]{2,})`?\*\*\s+"
    + BRANCH_WORD
    + r"|"
    + WORKTREE
    + r"s?\s+"
    + UNDER_WORD
    + r"\s+`?(?P<wt>[^`\s,.]+)`?"
    r")"
)
BRANCH_SHAPE = re.compile(r"^[A-Za-z0-9][\w.]*[-/][\w./-]+$")
NOT_A_BRANCH = (
    "else",
    "if",
    "then",
    "update",
    "insert",
    "delete",
    "select",
    "case",
    "switch",
    "default",
    "try",
    "catch",
    "true",
    "false",
    "production",
    "development",
    "staging",
    "main",
    "master",
)
NAME_MARKS = "`*>_ "
BACKSLASH = "\\"
SLASH = "/"

COMPLETION_TOKENS = (
    "DONE",
    "CLOSED",
    "BUILT",
    "SHIPPED",
    "FIXED",
    "REMOVED",
    "RENAMED",
    "RESOLVED",
    "COMPLETE",
    "LANDED",
    "DEPLOYED",
)
COMPLETION = re.compile(r"\b(" + "|".join(COMPLETION_TOKENS) + r")\b")
HEADING = re.compile(r"^(#{1,6})[^\S\n]+(\S.*)?$")
PREAMBLE = "(preamble)"
UNTITLED = "(untitled)"

COMMITS_FILE = "commits.tsv"
DIRTY_FILE = "dirty.tsv"
BRANCHES_FILE = "branches.tsv"
SUMMARY_FILE = "summary.txt"
DUMP_SUFFIX = ".txt"
TAB = "\t"
REPO = "repo"
HASH = "hash"
DATE = "date"
SUBJECT = "subject"
BRANCH = "branch"
STATE = "state"
CODE = "code"
PATH = "path"
PRESENT_STATE = "PRESENT"
LISTED_DIRTY = 12
SHOWN_REJECTED = 12
SHOWN_SECTION = 60
SHOWN_CLAIM = 130
MIN_OVERLAP = 2
CLAIM_OVERLAP = 3

DOC = "doc"
DUMP = "dump"
OUT = "--out"
MIN_OVERLAP_OPTION = "--min-overlap"
CLAIM_OVERLAP_OPTION = "--claim-overlap"

MISSING_COMMITS = "missing {path} - run repo_truth.py first"
TITLE = "# Reconcile: {name}"
WINDOW = "{commits} commits across {repos} repos in the window."
PHANTOM_HEADING = "## PHANTOM BRANCH / WORKTREE"
NO_BRANCH = "The document names no branch-shaped identifier. Nothing to check."
IGNORED = "Ignored as not branch-shaped ({count}): {names}"
PROBED_PRESENT = "- ok        `{name}` was probed and is PRESENT in at least one repo."
PHANTOM = (
    "- **PHANTOM** `{name}` was probed against {count} repo(s) and is ABSENT in every one. "
    "Delete the provenance claim that names it."
)
LISTED = "- ok        `{name}` appears in a worktree listing."
UNPROBED = (
    "- **UNPROBED** `{name}` is named as a branch but was not probed. Re-run repo_truth.ps1 with "
    "`-Branches {base}` before trusting or deleting the claim."
)
REVERSAL_HEADING = "## REVERSAL PAIRS (leads - verify each by hand)"
NO_REVERSAL = (
    "None detected. This detector is conservative; a reversal with unrelated wording will",
    "not appear here, so it is not proof that none happened.",
)
REVERSAL_FIRST = "- **{repo}**: `{hash}` {date} {subject}"
REVERSAL_SECOND = "  <-> `{hash}` {date} {subject}"
REVERSAL_SHARED = "  shared: {words}"
REVERSAL_ADVICE = (
    "  -> If the document records this as done, it may have been undone. Check the doc, "
    "then apply ground rule 3 (a reverted closure is deleted, not reopened)."
)
DIRTY_HEADING = "## UNCOMMITTED-DONE (leads)"
NO_DIRTY = "No dirty working trees. Any DONE claim rests on committed work or on nothing."
DIRTY_REPO = "- **{repo}** dirty: {count} path(s)"
DIRTY_PATH = "    {code} {path}"
DIRTY_MORE = "    ... {count} more"
DIRTY_ADVICE = (
    "  -> Read this diff before judging any entry about {repo}. Uncommitted work can be the "
    "real status of an item the doc calls untouched."
)
UNMATCHED_HEADING = "## UNMATCHED COMPLETION CLAIMS (leads)"
UNMATCHED_CLAIM = "- L{line} ({section}): {text}"
UNMATCHED_OVERLAP = "  overlap with commit subjects: {count} word(s) - below threshold."
ALL_MATCHED = (
    "Every completion claim shares vocabulary with at least one commit in the window.",
    "That is weak evidence of truth, not proof - it does not check *which* commit.",
)
UNMATCHED_COUNT = (
    "{count} claim(s) below threshold. Either the work predates `--since` "
    "(widen the window and re-run) or the claim is false."
)
THRESHOLDS = "_Thresholds: reversal pairs {pairs} shared content words, completion claims {claims}._"
WROTE = "wrote {path}"
LIST_SEPARATOR = ", "


class DumpFiles(ListedTextFiles, PathChecks, Protocol):
    def read_lines(self, path: str) -> list[str]: ...


def branch_candidates(text: str) -> tuple[set[str], set[str]]:
    found: set[str] = set()
    rejected: set[str] = set()
    for match in BRANCHY.finditer(text):
        for group in match.groupdict().values():
            name = group.strip(NAME_MARKS) if group else None
            if not name:
                continue
            if name.lower() in NOT_A_BRANCH or not BRANCH_SHAPE.match(name) or BACKSLASH in name:
                rejected.add(name)
            else:
                found.add(name)
    return found, rejected


def words(text: str) -> set[str]:
    return {word for word in WORD.findall(text.lower()) if word not in STOP}


def lead_verb(subject: str) -> str | None:
    match = LEAD_VERB.match(subject)
    return match.group(VERB_GROUP).lower() if match else None


def inverse_verbs(first: str | None, second: str | None) -> bool:
    if first is None or second is None:
        return False
    return any(
        (first.startswith(one) and second.startswith(other)) or (first.startswith(other) and second.startswith(one))
        for one, other in INVERSE
    )


def tsv_rows(lines: list[str]) -> list[Row]:
    if not lines:
        return []
    first, *rest = lines
    header = first.rstrip(text_lines.LINE_END).split(TAB)
    rows = [line.rstrip(text_lines.LINE_END).split(TAB) for line in rest]
    return [dict(zip(header, parts, strict=True)) for parts in rows if len(parts) == len(header)]


def load_tsv(dump: str, name: str, files: DumpFiles) -> list[Row]:
    path = os.path.join(dump, name)
    return tsv_rows(files.read_lines(path)) if files.exists(path) else []


def load_dumps(dump: str, files: DumpFiles) -> dict[str, str]:
    return {
        name.removesuffix(DUMP_SUFFIX): files.read_text(os.path.join(dump, name))
        for name in sorted(files.list_dir(dump))
        if name.endswith(DUMP_SUFFIX) and name != SUMMARY_FILE
    }


def reversal_overlap(subject_a: str, subject_b: str) -> set[str] | None:
    first, second = lead_verb(subject_a), lead_verb(subject_b)
    if not inverse_verbs(first, second) and REVERT not in (subject_a + " " + subject_b).lower():
        return None
    return (words(subject_a) & words(subject_b)) - {verb for verb in (first, second) if verb is not None}


def find_reversals(commits: list[Row], min_overlap: int) -> list[ReversalPair]:
    pairs: list[ReversalPair] = []
    by_repo: defaultdict[str, list[Row]] = defaultdict(list)
    for commit in commits:
        by_repo[commit[REPO]].append(commit)
    for repo, repo_commits in by_repo.items():
        for index, first in enumerate(repo_commits):
            for second in repo_commits[index + NEXT_COMMIT :]:
                shared = reversal_overlap(first[SUBJECT], second[SUBJECT])
                if shared is not None and len(shared) >= min_overlap:
                    pairs.append((repo, first, second, sorted(shared)))
    return pairs


def branch_verdict(name: str, probed: list[Row], dumps: dict[str, str]) -> tuple[bool, str]:
    base = plain_words.after_last(name.replace(BACKSLASH, SLASH).rstrip(SLASH), SLASH)
    probe = [row for row in probed if row.get(BRANCH) == name]
    if any(row[STATE] == PRESENT_STATE for row in probe):
        return False, PROBED_PRESENT.format(name=name)
    if probe:
        return True, PHANTOM.format(name=name, count=len(probe))
    if any(base in text and WORKTREE in text.lower() for text in dumps.values()):
        return False, LISTED.format(name=name)
    return False, UNPROBED.format(name=name, base=base)


def phantom_paragraphs(text: str, probed: list[Row], dumps: dict[str, str]) -> tuple[bool, list[str]]:
    named, rejected = branch_candidates(text)
    verdicts = [branch_verdict(name, probed, dumps) for name in sorted(named)]
    body = [line for _, line in verdicts] if named else [NO_BRANCH]
    ignored = (
        [IGNORED.format(count=len(rejected), names=LIST_SEPARATOR.join(sorted(rejected)[:SHOWN_REJECTED]))]
        if rejected
        else []
    )
    return any(phantom for phantom, _ in verdicts), text_lines.paragraphs([PHANTOM_HEADING], body, ignored)


def reversal_paragraphs(pairs: list[ReversalPair]) -> list[str]:
    body = list(NO_REVERSAL) if not pairs else []
    for repo, first, second, shared in pairs:
        body += [
            REVERSAL_FIRST.format(repo=repo, hash=first[HASH], date=first[DATE], subject=first[SUBJECT]),
            REVERSAL_SECOND.format(hash=second[HASH], date=second[DATE], subject=second[SUBJECT]),
            REVERSAL_SHARED.format(words=LIST_SEPARATOR.join(shared)),
            REVERSAL_ADVICE,
        ]
    return text_lines.paragraphs([REVERSAL_HEADING], body)


def uncommitted_paragraphs(dirty: list[Row]) -> list[str]:
    by_repo: defaultdict[str, list[Row]] = defaultdict(list)
    for row in dirty:
        by_repo[row[REPO]].append(row)
    body = [NO_DIRTY] if not by_repo else []
    for repo, rows in sorted(by_repo.items()):
        body.append(DIRTY_REPO.format(repo=repo, count=len(rows)))
        body += [DIRTY_PATH.format(code=row[CODE], path=row[PATH]) for row in rows[:LISTED_DIRTY]]
        if len(rows) > LISTED_DIRTY:
            body.append(DIRTY_MORE.format(count=len(rows) - LISTED_DIRTY))
        body.append(DIRTY_ADVICE.format(repo=repo))
    return text_lines.paragraphs([DIRTY_HEADING], body)


def completion_lines(lines: list[str]) -> Iterator[tuple[int, str, str]]:
    section = PREAMBLE
    for number, line in enumerate(lines, text_lines.FIRST_LINE):
        heading = HEADING.match(line)
        if heading:
            title = heading.group(TITLE_GROUP)
            section = title.strip() if title else UNTITLED
        elif COMPLETION.search(line):
            yield number, line, section


def unmatched_paragraphs(lines: list[str], corpus_words: set[str], claim_overlap: int) -> list[str]:
    claims: list[str] = []
    unmatched = NONE_UNMATCHED
    for number, line, section in completion_lines(lines):
        overlap = words(line) & corpus_words
        if len(overlap) < claim_overlap:
            unmatched += ONE_CLAIM
            claims += [
                UNMATCHED_CLAIM.format(line=number, section=section[:SHOWN_SECTION], text=line.strip()[:SHOWN_CLAIM]),
                UNMATCHED_OVERLAP.format(count=len(overlap)),
            ]
    closing = [UNMATCHED_COUNT.format(count=unmatched)] if unmatched else list(ALL_MATCHED)
    return text_lines.paragraphs([UNMATCHED_HEADING], claims, closing)


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(DOC)
    found.add_argument(DUMP)
    found.add_argument(OUT)
    found.add_argument(
        MIN_OVERLAP_OPTION,
        type=int,
        default=MIN_OVERLAP,
        help=MIN_OVERLAP_HELP,
    )
    found.add_argument(
        CLAIM_OVERLAP_OPTION,
        type=int,
        default=CLAIM_OVERLAP,
        help=CLAIM_OVERLAP_HELP,
    )
    return found


def run(options: argparse.Namespace, files: DumpFiles) -> tuple[int, list[str]]:
    commits_path = os.path.join(options.dump, COMMITS_FILE)
    if not files.exists(commits_path):
        return exit_codes.FAILED, [MISSING_COMMITS.format(path=commits_path)]
    text = files.read_text(options.doc)
    commits = load_tsv(options.dump, COMMITS_FILE, files)
    dumps = load_dumps(options.dump, files)
    failed, phantoms = phantom_paragraphs(text, load_tsv(options.dump, BRANCHES_FILE, files), dumps)
    corpus = words(" ".join(commit[SUBJECT].lower() for commit in commits))
    report = [
        TITLE.format(name=os.path.basename(options.doc)),
        WINDOW.format(commits=len(commits), repos=len(dumps)),
        *phantoms,
        *reversal_paragraphs(find_reversals(commits, options.min_overlap)),
        *uncommitted_paragraphs(load_tsv(options.dump, DIRTY_FILE, files)),
        *unmatched_paragraphs(text.split(text_lines.LINE_END), corpus, options.claim_overlap),
        THRESHOLDS.format(pairs=options.min_overlap, claims=options.claim_overlap),
    ]
    code = exit_codes.FAILED if failed else exit_codes.SUCCEEDED
    if options.out:
        files.write_text(options.out, text_lines.printed(report))
        return code, [*report, WROTE.format(path=options.out)]
    return code, report
