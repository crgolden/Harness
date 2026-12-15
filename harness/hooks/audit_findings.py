import json
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from harness.shared import json_fields, messages, plain_words, session_home, text_lines, utc_marks

REASON = "reason"
KEY = "key"
DETAIL = "detail"
AT = "at"
ROWS = "rows"
REPOS = "repos"
OWED_ROW = "{key}"
OWED_DETAIL = " ({detail})"
KEY_SEPARATOR = ":"
STALE_RUN = messages.Message("audit_findings.STALE_RUN", "{skill} last ran at {at}, more than a day ago")
SESSION_AUDIT_FILE = "session-audit-{session}"
KEY_PARTS = 3
DEFERRED = "deferred"
DROPPED = "dropped"
REPO_AUDIT = "repo-audit"
FLEET_AUDIT = "fleet-audit"
VERSION_AUDIT = "version-audit"
OPEN_FINDINGS = "open-findings"

DAILY_AUDITS = (FLEET_AUDIT, REPO_AUDIT, VERSION_AUDIT)
MAX_AGE = timedelta(hours=26)
HANDOFF_PREFIX = "handoff:"
RE_DEFERRAL_HOLDER = re.compile(r"\b" + re.escape(HANDOFF_PREFIX) + r"\S+|\bq\d+\b", re.IGNORECASE)


NO_RUN_FINDING = messages.Message("audit_findings.NO_RUN_FINDING", "{skill} has no run on record")


class FindingsFiles(Protocol):
    def read_text(self, path: str, *, errors: str = text_lines.STRICT) -> str: ...


def findings_directory(audits_root: str) -> str:
    return os.path.join(audits_root, OPEN_FINDINGS)


def read_findings(skill: str, audits_root: str, files: FindingsFiles) -> dict[str, Any] | None:
    path = os.path.join(findings_directory(audits_root), skill + session_home.JSON_SUFFIX)
    try:
        record = json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except OSError, ValueError:
        return None
    return record if isinstance(record, dict) else None


def run_at(record: dict[str, Any]) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(record.get(AT)).replace(utc_marks.ZULU, utc_marks.UTC_OFFSET))
    except TypeError, ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def fresh(record: dict[str, Any] | None, now: datetime) -> bool:
    at = run_at(record) if record else None
    return at is not None and now - at <= MAX_AGE


def rows(record: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [row for row in (record or {}).get(ROWS) or [] if isinstance(row, dict) and row.get(KEY)]


def deferral_holders(reason: str) -> list[str]:
    return [holder.lower() for holder in RE_DEFERRAL_HOLDER.findall(reason)]


def covering_parts(data: object, holder_live: Callable[[str], bool] | None = None) -> list[str]:
    if not isinstance(data, dict):
        return []
    parts = [json.dumps(data.get(REPOS) or {}), json.dumps(data.get(DROPPED) or {})]
    for entry in data.get(DEFERRED) or []:
        reason = json_fields.text(entry, REASON)
        holders = deferral_holders(reason) if reason else []
        if holders and (holder_live is None or any(holder_live(holder) for holder in holders)):
            parts.append(str(entry.get(KEY)))
    return parts


def covering_text(data: object, holder_live: Callable[[str], bool] | None = None) -> str:
    return text_lines.LINE_END.join(covering_parts(data, holder_live))


def session_audit_file(session_id: str) -> str:
    return SESSION_AUDIT_FILE.format(session=session_id)


REACH_CHECK = "reach"


def row_host(row: dict[str, Any]) -> str | None:
    key = json_fields.text(row, KEY)
    parts = key.split(KEY_SEPARATOR) if key else []
    if len(parts) < KEY_PARTS:
        return None
    _, host, *_ = parts
    return host.lower()


def unreachable_hosts(fleet_record: dict[str, Any] | None) -> set[str | None]:
    return {
        row_host(row)
        for row in rows(fleet_record)
        if plain_words.after_last(str(row[KEY]), KEY_SEPARATOR) == REACH_CHECK
    }


def owed(row: dict[str, Any]) -> str:
    line = OWED_ROW.format(key=row[KEY])
    detail = row.get(DETAIL)
    return line + OWED_DETAIL.format(detail=detail) if detail else line


def uncovered_rows(
    data: object,
    audits_root: str,
    now: datetime | None = None,
    session_id: str | None = None,
    holder_live: Callable[[str], bool] | None = None,
    *,
    files: FindingsFiles,
) -> list[str]:
    now = now or datetime.now(UTC)
    text = covering_text(data, holder_live)
    fleet = read_findings(FLEET_AUDIT, audits_root, files)
    asleep = unreachable_hosts(fleet) if fleet is not None and fresh(fleet, now) else set()
    problems = []
    if session_id:
        own = read_findings(session_audit_file(session_id), audits_root, files)
        problems += [owed(row) for row in rows(own) if str(row[KEY]) not in text]
    for skill in DAILY_AUDITS:
        record = read_findings(skill, audits_root, files)
        if record is None:
            problems.append(messages.text(NO_RUN_FINDING, skill=skill))
        elif not fresh(record, now):
            problems.append(messages.text(STALE_RUN, skill=skill, at=record.get(AT)))
        else:
            problems += [owed(row) for row in rows(record) if str(row[KEY]) not in text and row_host(row) not in asleep]
    return problems
