import re
import time
from collections.abc import Callable
from typing import Protocol

from harness.ports import LedgerFiles
from harness.shared import plain_words, verdict_ledger, workspace_names

CLAIMS_FILE = "claims.tsv"
NOUN = "claim"
VERIFIED = "VERIFIED"
FALSE = "FALSE"
DELETE = "DELETE"
MIGRATE = "MIGRATE"
COMMAND_MARK = "$ "
VENDOR_PREFIX = "vendor:"
DOC_PREFIX = "doc: "
SETTLE = "settle:"
CRITERIA = ("3a", "3b", "3c", "3d", "4", "5", "6")
PROOF = (
    re.compile(r"[\w./\\-]+\.(?!" + workspace_names.MARKDOWN_EXTENSION + r":)[a-z0-9]{1,12}:\d+"),
    re.compile(r"(?<!\S)" + re.escape(COMMAND_MARK) + r"[A-Za-z]"),
    re.compile(r"https?://"),
    re.compile(r"\b" + re.escape(VENDOR_PREFIX)),
    re.compile(r"\b" + re.escape(DOC_PREFIX) + r"\S+\." + workspace_names.MARKDOWN_EXTENSION + r":\d+"),
)
EVIDENCE = {
    VERIFIED: PROOF,
    FALSE: PROOF,
    DELETE: (re.compile(r"\b(?:" + "|".join(CRITERIA) + r")\b"),),
    MIGRATE: (re.compile(r"\S+\." + workspace_names.MARKDOWN_EXTENSION + r"\b"),),
    verdict_ledger.UNRESOLVED: (re.compile(r"\b" + re.escape(SETTLE)),),
}
EVER_FALSE = "ever FALSE (the audit's yield, whatever the latest verdict says): {ids}"
STALE = "claims.tsv is newer than the last verdict; the ids may no longer name the same lines"
USAGE = (
    "Usage:\n"
    "  python claim_ledger.py add    <ledger dir> <claim id> <VERDICT> <evidence...>\n"
    "  python claim_ledger.py bulk   <ledger dir> <verdicts file: id<TAB>VERDICT<TAB>evidence per line, # comments>\n"
    "  python claim_ledger.py status <ledger dir>\n"
    "  python claim_ledger.py check  <ledger dir>\n"
)


class ClaimFiles(LedgerFiles, Protocol):
    def modified(self, path: str) -> float: ...


def ever_false(ledger: verdict_ledger.Ledger, folder: str) -> set[str]:
    return {row_id for _, row_id, verdict, _, _ in ledger.history(folder) if verdict == FALSE}


def disproved_note(ledger: verdict_ledger.Ledger, folder: str) -> list[str]:
    disproved = sorted(ever_false(ledger, folder))
    return [EVER_FALSE.format(ids=plain_words.SPACE.join(disproved))] if disproved else []


def stale_claims(ledger: verdict_ledger.Ledger, folder: str, files: ClaimFiles) -> list[str]:
    verdicts = ledger.verdicts_path(folder)
    if files.exists(verdicts) and files.modified(ledger.rows_path(folder)) > files.modified(verdicts):
        return [STALE]
    return []


def ledger(files: ClaimFiles, now: Callable[[], time.struct_time]) -> verdict_ledger.Ledger:
    return verdict_ledger.Ledger(
        CLAIMS_FILE,
        NOUN,
        EVIDENCE,
        files=files,
        now=now,
        problems=lambda held, folder, _: stale_claims(held, folder, files),
        notes=disproved_note,
    )
