import hashlib
import json
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from harness.ports import ReadFiles
from harness.transcripts import store
from harness.shared import (
    claude_code_protocol,
    json_fields,
    messages,
    path_parts,
    plain_words,
    session_home,
    text_lines,
)

NO_TOOL_USES = 0
REVIEWER_KIND = "bugged reviewer"
REVIEWER_LINES = store.Query(types=frozenset({claude_code_protocol.USER, claude_code_protocol.ASSISTANT}))
REVIEWER_NEEDLES = ()
FIRST_USER = "firstUser"
LAST_ASSISTANT = "lastAssistant"
TOOL_USES = "toolUses"
NEVER_REVIEWED = 0

VERDICTS = "verdicts"
VERDICT = "verdict"
REFUSALS = "refusals"
DECLARATIONSHA256 = "declarationSha256"
REASONS = "reasons"
REVIEWEDAT = messages.Fixed("stop_bugged.REVIEWEDAT", "reviewedAt")
REVIEWERSESSIONID = "reviewerSessionId"
CLAIMSHA256 = "claimSha256"
USER = "user"
TEXT = "text"
DECISIONS_LOG = "decisions.log"
REASONS_SHOWN = 300
NO_DECLARATION_DIGEST = "none"

REVIEW_SCRIPT = "review_bugged_stop.py"
BUGGED_DIRECTORY = "bugged"
BUGGED_AGREE = messages.Fixed("stop_bugged.BUGGED_AGREE", "AGREE")
BUGGED_DISAGREE = "DISAGREE"
BUGGED_REVIEW_SENTINEL = (
    "Answer with exactly one word on the first line, AGREE or DISAGREE, then your reasons in plain prose."
)
BUGGED_CLAIM_OPEN = "<<<CLAIM"
BUGGED_CLAIM_CLOSE = "CLAIM>>>"

NO_LINE = messages.Message("stop_bugged.NO_LINE", "the message carries no BUGGED: line")
OPEN_WORK = messages.Message(
    "stop_bugged.OPEN_WORK",
    "your declaration holds an open item waiting on no parked question: that is work, not a defect",
)
NO_VERDICT = messages.Message("stop_bugged.NO_VERDICT", "no reviewer verdict for this session at {path}")
NO_REVIEWS = messages.Message("stop_bugged.NO_REVIEWS", "the verdict file at {path} holds no reviews")
DISAGREED = messages.Message(
    "stop_bugged.DISAGREED",
    "a reviewer disagreed since the operator last wrote ({reasons}); the claim is not reviewed again until they write",
)
NO_REASONS = messages.Message("stop_bugged.NO_REASONS", "no reasons recorded")
OTHER_CLAIM = messages.Message(
    "stop_bugged.OTHER_CLAIM",
    "the newest verdict at {path} judged a different claim than this BUGGED: line",
)
NOT_AGREED = messages.Message("stop_bugged.NOT_AGREED", "the newest verdict does not say {agree}")
DECLARATION_CHANGED = messages.Message(
    "stop_bugged.DECLARATION_CHANGED",
    "the declaration changed since the review, so the claim must be reviewed again",
)
UNLOGGED_REFUSAL = messages.Message(
    "stop_bugged.UNLOGGED_REFUSAL",
    "the review quoted a refusal this gate never logged",
)
NO_OTHER_REVIEWER = messages.Message(
    "stop_bugged.NO_OTHER_REVIEWER",
    "the verdict names no reviewer session other than this one",
)
NO_REVIEW_TIME = messages.Message("stop_bugged.NO_REVIEW_TIME", "the verdict carries no readable {field}")
PREDATES = messages.Message(
    "stop_bugged.PREDATES",
    "the verdict predates the operator's newest message, so the claim must be reviewed again",
)
NO_TRANSCRIPT = messages.Message(
    "stop_bugged.NO_TRANSCRIPT",
    "no transcript of reviewer session {reviewer} beside this session's",
)
UNREADABLE_TRANSCRIPT = messages.Message(
    "stop_bugged.UNREADABLE_TRANSCRIPT",
    "the reviewer transcript {path} could not be read",
)
NO_INSTRUCTIONS = messages.Message(
    "stop_bugged.NO_INSTRUCTIONS",
    "the reviewer's prompt does not carry the review instructions this gate prescribes",
)
NO_FENCE = messages.Message(
    "stop_bugged.NO_FENCE",
    "the reviewer's prompt does not carry this BUGGED: claim inside its fence",
)
USED_TOOLS = messages.Message(
    "stop_bugged.USED_TOOLS",
    "the reviewer session used {count} tool(s); a review runs with none",
)
NO_AGREE_END = messages.Message("stop_bugged.NO_AGREE_END", "the reviewer transcript does not end in {agree}")


def claim_digest(payloads: list[str]) -> str:
    return hashlib.sha256(" ".join(" ".join(payloads).split()).encode(text_lines.UTF8)).hexdigest()


def verdict_path(state_root: str, safe_id: str) -> str:
    return os.path.join(state_root, BUGGED_DIRECTORY, safe_id + session_home.JSON_SUFFIX)


def reviewer_transcript_path(transcript_path: str, reviewer_id: str) -> str:
    folder = os.path.dirname(os.path.abspath(transcript_path))
    return os.path.join(folder, str(reviewer_id) + claude_code_protocol.TRANSCRIPT_SUFFIX)


def iso_seconds(value: object) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        stamp = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return stamp.timestamp()


def record_texts(record: object) -> list[str]:
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT)
    if isinstance(content, str):
        return [content]
    return [
        block[TEXT]
        for block in content or []
        if isinstance(block, dict) and block.get(claude_code_protocol.TYPE) == TEXT and isinstance(block.get(TEXT), str)
    ]


type ReviewerFold = Callable[
    [str, str, store.Query, tuple[bytes, ...], Callable[[], dict[str, Any]], Callable[[Any, Any], Any]],
    dict[str, Any],
]


def reviewer_transcript_problem(
    transcript_path: str, reviewer_id: str, payloads: list[str], files: ReadFiles, fold: ReviewerFold
) -> str | None:
    path = reviewer_transcript_path(transcript_path, reviewer_id)
    if not files.is_file(path):
        return messages.text(NO_TRANSCRIPT, reviewer=reviewer_id)
    try:
        first_user, last_assistant, tool_uses = reviewer_session(path, fold)
    except OSError:
        return messages.text(UNREADABLE_TRANSCRIPT, path=path)
    if first_user is None:
        return messages.text(NO_INSTRUCTIONS)
    prompt = " ".join(first_user.split())
    if BUGGED_REVIEW_SENTINEL not in prompt:
        return messages.text(NO_INSTRUCTIONS)
    if fenced(payloads) not in prompt:
        return messages.text(NO_FENCE)
    if tool_uses:
        return messages.text(USED_TOOLS, count=tool_uses)
    if not last_assistant or not plain_words.before(
        last_assistant.strip(), text_lines.LINE_END
    ).strip().upper().startswith(BUGGED_AGREE):
        return messages.text(NO_AGREE_END, agree=BUGGED_AGREE)
    return None


def fenced(payloads: list[str]) -> str:
    return " ".join(" ".join((BUGGED_CLAIM_OPEN, " ".join(payloads), BUGGED_CLAIM_CLOSE)).split())


def tool_use_count(record: object) -> int:
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    return len(
        [
            block
            for block in message.get(claude_code_protocol.CONTENT) or []
            if isinstance(block, dict) and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE
        ]
    )


def no_reviewer_session() -> dict[str, Any]:
    return {FIRST_USER: None, LAST_ASSISTANT: None, TOOL_USES: NO_TOOL_USES}


def reviewer_step(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    texts = record_texts(record)
    if record.get(claude_code_protocol.TYPE) == USER and state[FIRST_USER] is None:
        return {**state, FIRST_USER: "\n".join(texts) if texts else None}
    if record.get(claude_code_protocol.TYPE) == claude_code_protocol.ASSISTANT:
        return {
            **state,
            TOOL_USES: state[TOOL_USES] + tool_use_count(record),
            LAST_ASSISTANT: next(reversed(texts), state[LAST_ASSISTANT]),
        }
    return state


def reviewer_session(path: str, fold: ReviewerFold) -> tuple[str | None, str | None, int]:
    state = fold(path, REVIEWER_KIND, REVIEWER_LINES, REVIEWER_NEEDLES, no_reviewer_session, reviewer_step)
    return state[FIRST_USER], state[LAST_ASSISTANT], state[TOOL_USES]


def logged_decisions(state_root: str, files: ReadFiles) -> set[str]:
    try:
        lines = files.stream_lines(os.path.join(state_root, DECISIONS_LOG), errors=text_lines.REPLACE)
        return {line.rstrip("\r\n") for line in lines if line.strip()}
    except OSError:
        return set()


def bugged_problem(
    payloads: list[str],
    transcript_path: str,
    state_root: str,
    session_id: str,
    safe_id: str,
    work_left: Callable[[], bool],
    uncovered_edit: Callable[[], str | None],
    operator_time: Callable[[], float | None],
    declaration_sha: Callable[[], str],
    files: ReadFiles,
    fold: ReviewerFold,
) -> str | None:
    if not payloads:
        return messages.text(NO_LINE)
    if work_left():
        return messages.text(OPEN_WORK)
    uncovered = uncovered_edit()
    if uncovered:
        return uncovered
    path = verdict_path(state_root, safe_id)
    verdicts, problem = recorded_verdicts(path, files)
    if verdicts is None:
        return problem
    operator_at = operator_time()
    return (
        disagreement_since(verdicts, operator_at)
        or newest_verdict_problem(next(reversed(verdicts)), payloads, path, state_root, declaration_sha, files)
        or reviewer_problem(next(reversed(verdicts)), payloads, transcript_path, session_id, operator_at, files, fold)
    )


def says_agree(entry: dict[str, Any]) -> bool:
    verdict = json_fields.text(entry, VERDICT)
    return verdict is not None and verdict.strip().upper() == BUGGED_AGREE


def recorded_verdicts(path: str, files: ReadFiles) -> tuple[list[dict[str, Any]] | None, str | None]:
    try:
        data = json.loads(files.read_text(path))
    except OSError, ValueError:
        return None, messages.text(NO_VERDICT, path=path)
    verdicts = data.get(VERDICTS) if isinstance(data, dict) else None
    if not isinstance(verdicts, list) or not verdicts or not all(isinstance(entry, dict) for entry in verdicts):
        return None, messages.text(NO_REVIEWS, path=path)
    return verdicts, None


def disagreement_since(verdicts: list[dict[str, Any]], operator_at: float | None) -> str | None:
    since_operator = [
        entry
        for entry in verdicts
        if operator_at is None or (iso_seconds(entry.get(REVIEWEDAT)) or NEVER_REVIEWED) > operator_at
    ]
    disagreed = [entry for entry in since_operator if not says_agree(entry)]
    if not disagreed:
        return None
    recorded = next(reversed(disagreed)).get(REASONS)
    reasons = re.sub(plain_words.WHITESPACE_RUN, " ", str(recorded))[:REASONS_SHOWN] if recorded else None
    return messages.text(DISAGREED, reasons=reasons or messages.text(NO_REASONS))


def newest_verdict_problem(
    verdict: dict[str, Any],
    payloads: list[str],
    path: str,
    state_root: str,
    declaration_sha: Callable[[], str],
    files: ReadFiles,
) -> str | None:
    if verdict.get(CLAIMSHA256) != claim_digest(payloads):
        return messages.text(OTHER_CLAIM, path=path)
    if not says_agree(verdict):
        return messages.text(NOT_AGREED, agree=BUGGED_AGREE)
    if verdict.get(DECLARATIONSHA256) != declaration_sha():
        return messages.text(DECLARATION_CHANGED)
    logged = logged_decisions(state_root, files)
    quoted = verdict.get(REFUSALS) if isinstance(verdict.get(REFUSALS), list) else None
    if quoted is None or any(str(line) not in logged for line in quoted):
        return messages.text(UNLOGGED_REFUSAL)
    return None


def reviewer_problem(
    verdict: dict[str, Any],
    payloads: list[str],
    transcript_path: str,
    session_id: str,
    operator_at: float | None,
    files: ReadFiles,
    fold: ReviewerFold,
) -> str | None:
    named = json_fields.text(verdict, REVIEWERSESSIONID)
    reviewer = named.strip() if named is not None else None
    own = {session_id, path_parts.stem(transcript_path)}
    if not reviewer or reviewer in own:
        return messages.text(NO_OTHER_REVIEWER)
    problem = reviewer_transcript_problem(transcript_path, reviewer, payloads, files, fold)
    if problem:
        return problem
    reviewed_at = iso_seconds(verdict.get(REVIEWEDAT))
    if reviewed_at is None:
        return messages.text(NO_REVIEW_TIME, field=REVIEWEDAT)
    if operator_at is not None and reviewed_at <= operator_at:
        return messages.text(PREDATES)
    return None
