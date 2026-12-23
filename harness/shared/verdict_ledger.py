import os
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from harness.ports import LedgerFiles
from harness.shared import exit_codes, plain_words, text_lines

ROUTED_ARGUMENTS = 2
ADD_VALUES = 2
FIRST_ROW = 1
LAST_COLUMN = 1
NONE_COUNTED = 0
ONE_ROW = 1

type Latest = dict[str, tuple[str, str, str | None]]
type Row = tuple[str, str, str]

STAMP = "%Y-%m-%dT%H:%M:%SZ"
UNRESOLVED = "UNRESOLVED"
OPEN = "OPEN"
VERDICTS_FILE = "verdicts.tsv"
TAB = "\t"
COMMENT = "#"
BULK_COLUMNS = 3
VERDICT_COLUMNS = 4
EXTRA_COLUMNS = 5
ADD = "add"
BULK = "bulk"
STATUS = "status"
CHECK = "check"
REFUSED_EXIT = 1
OUTSIDE_EXIT = 2
COMPLETE_LINE = "ledger complete"
ADDED = "{row_id} {verdict}"
APPENDED = "{count} verdicts appended from {path}"
COUNT = "{key}={value}"
COUNT_SEPARATOR = ", "
NO_ROWS = "no {noun}s"
OPEN_IDS = "open: {ids}"
UNJUDGED = "{count} {noun}(s) without a verdict"
NOTE = "NOTE  {row_id} UNRESOLVED ({evidence}); report it, it does not block done"
BLOCK = "BLOCK {problem}"
INCOMPLETE = "{count} blocking problem(s): the ledger is not complete"
NO_ROWS_FILE = "no {rows_file} in {folder}"
UNKNOWN_VERDICT = "verdict must be one of {verdicts}"
UNKNOWN_ID = "{row_id} is not a {noun} id in {rows_file}"
NO_PROOF = "{verdict} evidence does not name its proof: {evidence!r}"
BULK_ROW = "{path}:{number}: expected id<TAB>VERDICT<TAB>evidence"
BULK_WHERE = "{path}:{number}: "
EMPTY_BULK = "{path} holds no verdict rows"


class Refused(Exception):
    def __init__(self, message: str | None, code: int = REFUSED_EXIT, lines: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.lines = list(lines)


@dataclass(frozen=True)
class Request:
    command: str
    folder: str
    row_id: str | None = None
    verdict: str | None = None
    evidence: str | None = None
    source: str | None = None


def located(where: str | None, refusal: str) -> str:
    return where + refusal if where else refusal


def route(arguments: Sequence[str]) -> Request | None:
    if len(arguments) < ROUTED_ARGUMENTS:
        return None
    name, folder, *rest = arguments
    if name == ADD and len(rest) >= ADD_VALUES:
        row_id, verdict, *evidence = rest
        return Request(ADD, folder, row_id, verdict, plain_words.SPACE.join(evidence))
    if name == BULK and len(arguments) == BULK_COLUMNS:
        (source,) = rest
        return Request(BULK, folder, source=source)
    if name in (STATUS, CHECK):
        return Request(name, folder)
    return None


class Ledger:
    def __init__(
        self,
        rows_file: str,
        noun: str,
        evidence: Mapping[str, Sequence[re.Pattern[str]]],
        *,
        files: LedgerFiles,
        now: Callable[[], time.struct_time],
        extra: Callable[[str], Mapping[str, str]] | None = None,
        problems: Callable[[Ledger, str, Latest], list[str]] | None = None,
        notes: Callable[[Ledger, str], Iterable[str]] | None = None,
    ) -> None:
        self.rows_file = rows_file
        self.noun = noun
        self.evidence = evidence
        self.files = files
        self.now = now
        self.extra = extra
        self.problems = problems
        self.notes = notes

    def rows_path(self, folder: str) -> str:
        return os.path.join(folder, self.rows_file)

    def verdicts_path(self, folder: str) -> str:
        return os.path.join(folder, VERDICTS_FILE)

    def ids(self, folder: str) -> list[str]:
        try:
            lines = self.files.read_lines(self.rows_path(folder))
        except OSError as error:
            raise Refused(NO_ROWS_FILE.format(rows_file=self.rows_file, folder=folder)) from error
        return [plain_words.before(line.rstrip(text_lines.LINE_END), TAB) for line in lines[FIRST_ROW:] if line.strip()]

    def history(self, folder: str) -> list[tuple[str, str, str, str, str | None]]:
        path = self.verdicts_path(folder)
        if not self.files.exists(path):
            return []
        rows = []
        for line in self.files.stream_lines(path):
            parts = line.rstrip(text_lines.LINE_END).split(TAB)
            if len(parts) >= VERDICT_COLUMNS:
                stamp, row_id, verdict, evidence, *more = parts
                rows.append((stamp, row_id, verdict, evidence, next(iter(more), None) or None))
        return rows

    def latest(self, folder: str) -> Latest:
        return {row_id: (verdict, evidence, extra) for _, row_id, verdict, evidence, extra in self.history(folder)}

    def names_its_proof(self, verdict: str, evidence: str) -> bool:
        return any(pattern.search(evidence) for pattern in self.evidence[verdict])

    def validated(self, ids: set[str], row_id: str, verdict: str, evidence: str, where: str | None = None) -> Row:
        verdict = verdict.strip().upper()
        if verdict not in self.evidence:
            raise Refused(located(where, UNKNOWN_VERDICT.format(verdicts=sorted(self.evidence))))
        if row_id not in ids:
            raise Refused(located(where, UNKNOWN_ID.format(row_id=row_id, noun=self.noun, rows_file=self.rows_file)))
        if not self.names_its_proof(verdict, evidence):
            raise Refused(located(where, NO_PROOF.format(verdict=verdict, evidence=evidence)))
        return row_id, verdict, evidence.replace(TAB, plain_words.SPACE)

    def append(self, folder: str, rows: Iterable[Row]) -> None:
        stamp = time.strftime(STAMP, self.now())
        extra = self.extra(folder) if self.extra else None
        text = "".join(
            TAB.join([stamp, row_id, verdict, evidence, *([extra[row_id]] if extra and row_id in extra else [])])
            + text_lines.LINE_END
            for row_id, verdict, evidence in rows
        )
        self.files.append_text(self.verdicts_path(folder), text, newline=text_lines.LINE_END)

    def add(self, folder: str, row_id: str, verdict: str, evidence: str) -> list[str]:
        row = self.validated(set(self.ids(folder)), row_id, verdict, evidence)
        self.append(folder, [row])
        added_id, added_verdict, _ = row
        return [ADDED.format(row_id=added_id, verdict=added_verdict)]

    def bulk(self, folder: str, path: str) -> list[str]:
        ids = set(self.ids(folder))
        rows = []
        for number, line in enumerate(self.files.read_lines(path), text_lines.FIRST_LINE):
            if not line.strip() or line.startswith(COMMENT):
                continue
            parts = line.rstrip(text_lines.LINE_END).split(TAB, BULK_COLUMNS - LAST_COLUMN)
            if len(parts) != BULK_COLUMNS:
                raise Refused(BULK_ROW.format(path=path, number=number))
            where = BULK_WHERE.format(path=path, number=number)
            row_id, verdict, evidence = parts
            rows.append(self.validated(ids, row_id.strip(), verdict, evidence.strip(), where))
        if not rows:
            raise Refused(EMPTY_BULK.format(path=path))
        self.append(folder, rows)
        return [APPENDED.format(count=len(rows), path=path)]

    def status(self, folder: str) -> tuple[list[str], list[str]]:
        ids = self.ids(folder)
        verdicts = self.latest(folder)
        counts: dict[str, int] = {}
        for row_id in ids:
            key, _, _ = verdicts.get(row_id, (OPEN, None, None))
            counts[key] = counts.get(key, NONE_COUNTED) + ONE_ROW
        summary = COUNT_SEPARATOR.join(COUNT.format(key=key, value=value) for key, value in sorted(counts.items()))
        lines = [summary or NO_ROWS.format(noun=self.noun), *(self.notes(self, folder) if self.notes else [])]
        open_ids = [row_id for row_id in ids if row_id not in verdicts]
        if open_ids:
            lines.append(OPEN_IDS.format(ids=plain_words.SPACE.join(open_ids)))
        return open_ids, lines

    def check(self, folder: str) -> list[str]:
        open_ids, lines = self.status(folder)
        problems = [UNJUDGED.format(count=len(open_ids), noun=self.noun)] if open_ids else []
        current = set(self.ids(folder))
        latest = {row_id: value for row_id, value in self.latest(folder).items() if row_id in current}
        problems.extend(self.problems(self, folder, latest) if self.problems else [])
        lines += [
            NOTE.format(row_id=row_id, evidence=evidence)
            for row_id, (verdict, evidence, _) in sorted(latest.items())
            if verdict == UNRESOLVED
        ]
        lines += [BLOCK.format(problem=problem) for problem in problems]
        if problems:
            raise Refused(INCOMPLETE.format(count=len(problems)), lines=lines)
        return [*lines, COMPLETE_LINE]

    def run(self, request: Request) -> list[str]:
        if request.command == ADD and request.row_id and request.verdict and request.evidence is not None:
            return self.add(request.folder, request.row_id, request.verdict, request.evidence)
        if request.command == BULK and request.source is not None:
            return self.bulk(request.folder, request.source)
        if request.command == STATUS:
            _, lines = self.status(request.folder)
            return lines
        return self.check(request.folder)


@dataclass(frozen=True)
class Answer:
    code: int
    lines: list[str]
    error: str | None = None


def answer(arguments: Sequence[str], ledger: Ledger, usage: str | None, confined: Callable[[str], str]) -> Answer:
    request = route(arguments)
    if request is None:
        return Answer(REFUSED_EXIT, [], usage or text_lines.LINE_END)
    try:
        source = None if request.source is None else confined(request.source)
        request = replace(request, folder=confined(request.folder), source=source)
    except ValueError as refusal:
        return Answer(OUTSIDE_EXIT, [], str(refusal) + text_lines.LINE_END)
    try:
        return Answer(exit_codes.SUCCEEDED, ledger.run(request))
    except Refused as refusal:
        return Answer(refusal.code, refusal.lines, str(refusal) + text_lines.LINE_END)
