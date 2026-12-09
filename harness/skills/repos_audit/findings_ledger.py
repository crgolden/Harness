import json
import os
import re
import time
from collections.abc import Callable
from typing import Protocol

from harness.ports import LedgerFiles
from harness.shared import plain_words, verdict_ledger

FINDINGS_TSV = "findings.tsv"
INVENTORY_JSON = "inventory.json"
ID_COLUMN = "id"
KIND_COLUMN = "kind"
SEVERITY_COLUMN = "severity"
FILE_COLUMN = "file"
LINE_COLUMN = "line"
DETAIL_COLUMN = "detail"
COLUMN_SEPARATOR = "\t"
FINDINGS_COLUMNS = (ID_COLUMN, KIND_COLUMN, SEVERITY_COLUMN, FILE_COLUMN, LINE_COLUMN, DETAIL_COLUMN)
FINDINGS_HEADER = COLUMN_SEPARATOR.join(FINDINGS_COLUMNS)
CONTENT_KEY = "content"
NOUN = "finding"
CONFIRMED = "CONFIRMED"
FIXED = "FIXED"
FALSE_POSITIVE = "FALSE_POSITIVE"
COMMAND_MARK = "$ "
SETTLE = "settle:"
PROOF = (
    re.compile(r"[\w./\\-]+\.[A-Za-z0-9]{1,12}:\d+"),
    re.compile(r"(?<!\S)" + re.escape(COMMAND_MARK) + r"[A-Za-z]"),
    re.compile(r"https?://"),
)
EVIDENCE = {
    CONFIRMED: PROOF,
    FALSE_POSITIVE: PROOF,
    FIXED: PROOF,
    verdict_ledger.UNRESOLVED: (re.compile(r"\b" + re.escape(SETTLE)),),
}
STILL_REPORTED = "{finding_id} is marked FIXED but the current inventory still reports it"
CONTENT_CHANGED = "{finding_id} is FALSE_POSITIVE for content that has since changed; verify it again"
USAGE = (
    "Usage:\n"
    "  python findings_ledger.py add    <repo dir> <finding id> <VERDICT> <evidence...>\n"
    "  python findings_ledger.py bulk   <repo dir> <verdicts file: id<TAB>VERDICT<TAB>evidence per line, # comments>\n"
    "  python findings_ledger.py status <repo dir>\n"
    "  python findings_ledger.py check  <repo dir>\n"
)


class FindingFiles(LedgerFiles, Protocol):
    def read_text(self, path: str) -> str: ...


def current_content(folder: str, files: FindingFiles) -> dict[str, str]:
    path = os.path.join(folder, INVENTORY_JSON)
    if not files.exists(path):
        return {}
    try:
        inventory = json.loads(files.read_text(path).lstrip(plain_words.BYTE_ORDER_MARK))
    except ValueError:
        return {}
    content = inventory.get(CONTENT_KEY) if isinstance(inventory, dict) else None
    return content if isinstance(content, dict) else {}


def stale_verdicts(folder: str, latest: verdict_ledger.Latest, files: FindingFiles) -> list[str]:
    content = current_content(folder, files)
    problems = []
    for finding_id, (verdict, _, judged_on) in sorted(latest.items()):
        if verdict == FIXED:
            problems.append(STILL_REPORTED.format(finding_id=finding_id))
        if verdict == FALSE_POSITIVE and content.get(finding_id) != judged_on:
            problems.append(CONTENT_CHANGED.format(finding_id=finding_id))
    return problems


def ledger(files: FindingFiles, now: Callable[[], time.struct_time]) -> verdict_ledger.Ledger:
    return verdict_ledger.Ledger(
        FINDINGS_TSV,
        NOUN,
        EVIDENCE,
        files=files,
        now=now,
        extra=lambda folder: current_content(folder, files),
        problems=lambda _, folder, latest: stale_verdicts(folder, latest, files),
    )
