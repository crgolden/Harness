import re
from datetime import datetime
from typing import NamedTuple, Protocol

from harness.hooks import recorded_questions
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

AUDIT_STEMS = ("audit", "review", "measure", "assess")
RE_AUDIT_GOAL = re.compile(r"\b(?:" + "|".join(AUDIT_STEMS) + r")\w*", re.IGNORECASE)


class GoalStart(Protocol):
    def __call__(self, transcript: handle.Session) -> datetime | None: ...


class ReportTimes(Protocol):
    def __call__(self, transcript: handle.Session) -> list[datetime]: ...


class Reports(NamedTuple):
    goal_set_at: GoalStart
    produced: ReportTimes


def audit_goal(goal: str | None) -> bool:
    return bool(goal and RE_AUDIT_GOAL.search(goal))


def process_reports(adapters: Adapters) -> Reports:
    def goal_set_at(transcript: handle.Session) -> datetime | None:
        return session.known(session.goal_set_at(transcript, transcripts=adapters))

    def produced(transcript: handle.Session) -> list[datetime]:
        times = recorded_questions.report_times(session.session_id(transcript), adapters=adapters)
        return [datetime.fromisoformat(at) for at in times.values()]

    return Reports(goal_set_at, produced)


def reported_since_goal(transcript: handle.Session, *, reports: Reports | Adapters) -> bool:
    reads = built(reports, process_reports)
    start = reads.goal_set_at(transcript)
    return start is not None and any(at >= start for at in reads.produced(transcript))
