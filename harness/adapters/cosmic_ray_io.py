from collections.abc import Mapping

from cosmic_ray.work_db import WorkDB, use_db
from cosmic_ray.work_item import WorkItem, WorkResult


def pending(session: str) -> list[WorkItem]:
    with use_db(session, WorkDB.Mode.open) as db:
        return list(db.pending_work_items)


def completed(session: str) -> list[tuple[WorkItem, WorkResult]]:
    with use_db(session, WorkDB.Mode.open) as db:
        return list(db.completed_work_items)


def record(session: str, results: Mapping[str, WorkResult]) -> None:
    with use_db(session, WorkDB.Mode.open) as db:
        for job_id, result in results.items():
            db.set_result(job_id, result)
